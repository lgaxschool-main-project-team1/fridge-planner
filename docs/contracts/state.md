# 작업 상태 계약 (agent_job · 체크포인트 · 멱등성)

> **상태: 초안 — R2 제안, R6 승인 전.** R2·R6 둘 다 승인해야 변경한다. 승인 강제(CODEOWNERS·브랜치 보호)는 아직 설정하지 않았다.
> 2026-11-24: 6\~10절을 팀 기획서(`docs/planning-review/프로젝트_기획서_1호선_원잇.pdf`) 그래프 A\~D 기준으로 갱신한 **제안**이다. R2 확인 전이다.
> 업무 흐름은 [04_서비스설계](../04_서비스설계.md) 6절(그래프 A\~D), 외부 API 형식은 [08_API명세](../08_API명세.md)를 따른다. 이 문서는 그 사이의 작업 원장·재개·중복 방지 규칙을 정한다.
> 표기: **합의**(R2·R6 확인), **제안**(R2 초안), **확인 필요**(결정 전).

## 1. 역할 분담 — 제안

| 담당 | 범위 |
| --- | --- |
| R2 | 상태 필드·상태 전이 규칙·재개 조건·확인 종류와 입력 형식, `schema_version` 관리 |
| R6 | 테이블 구조(DDL)·마이그레이션·만료/복구 주기 작업·서버 권한 검증 (`docs/03_프로젝트현황.md` 3절) |

## 2. 이름과 버전 — 제안

- 필드 이름은 영어 snake_case. 사진은 원본 대신 `image_id`만 전달한다(08 명세·04 설계와 같은 이름).
- 버전은 세 가지로 이름을 나눈다.

| 이름 | 의미 | 올리는 시점 |
| --- | --- | --- |
| `schema_version` | 상태 형식 버전 | 필드 이름 변경·삭제 시 R2가 올림. 필드 추가는 그대로 |
| `agent_job.version` | 동시 수정 방지 잠금 번호. API의 `version`·`expected_version` | 행이 바뀔 때마다 +1 |
| `plan.version` | 저녁 계획(확정 메뉴·재료 확인·검증 결과) 버전 | 계획 내용이 바뀔 때 |

- `schema_version`이 올라가면 옛 `schema_version`의 `waiting`·`resuming` 작업을 `expired`로 처리한다. `running` 작업은 실행 중인 Worker가 옛 형식으로 끝내도록 두고 만료하지 않는다(5절 전이 조건). 운영 단계에서는 "다시 시작해 주세요" 안내 화면이 필요하다(R4).

## 3. 저장 위치 — 제안

두 저장소를 모두 두고 역할을 나눈다. **원장이 기준**이며 체크포인트는 그래프 실행용이다.

| 구분 | LangGraph 체크포인트 | 작업 원장 `agent_job` |
| --- | --- | --- |
| 역할 | 그래프를 이어서 실행 | 화면 조회·권한·기한·중복 재개 방지 |
| 읽는 쪽 | LangGraph만 (`thread_id = agent_job.id`) | API·화면·알림·관리 |
| 저장 | 1주차 메모리 → 2주차 MySQL | 처음부터 MySQL |
| 구조 통제 | 라이브러리 (버전 고정) | 우리 |

- 재개 요청은 원장에서 가구·역할·상태·버전을 먼저 검사한 뒤에만 체크포인트를 사용한다.
- 체크포인트에는 알레르기 등 가족 조건이 들어간다. 작업 종료 후 삭제·보존 기간을 정한다(**확인 필요**).

### MySQL 체크포인터

- 후보: `langgraph-checkpoint-mysql` 3.0.0(커뮤니티 패키지, [저장소](https://www.github.com/tjni/langgraph-checkpoint-mysql)). PyPI 설명 기준 MySQL 8.0.19 이상이 필요하다.
- 개발 서버 MySQL은 8.4.13이다(2026-11-21 R6 확인). 요구 버전은 충족한다.
- 현재 LangGraph 1.2.24·`langgraph-checkpoint` 4.3.2와의 호환은 **미검증**이다. 전환 전 버전을 고정해 시험한다.
- 테이블 생성 `.setup()`은 마이그레이션 계정으로 한 번만 실행하고, 런타임 계정에는 DDL 권한을 주지 않는다(**제안**).

## 4. `agent_job` 필드 — 제안

컬럼 타입·인덱스는 R6가 정한다.

| 필드 | 설명 |
| --- | --- |
| `id` | UUID v4. LangGraph `thread_id`와 같다 |
| `graph` | `dinner_plan` · `meal_record` · `school_meal` · `monthly_report`(D도 원장과 Worker로 실행, #293, 7절 D) · `stock_scan`(냉장고 사진 재료 제안, 대기 없음·부모 전용, #329, 08 API 명세 재고 절) |
| `household_id` | 소유 가구. 모든 조회·재개에서 검사 |
| `created_by` | 작업을 시작한 사용자 |
| `status` | 5절 상태 |
| `version` | 잠금 번호 |
| `schema_version` | 상태 형식 버전 |
| `stage` | 화면 안내 단계 |
| `pending_type` | 대기 중인 확인 종류 (6절). `waiting`·`resuming`에서 유지하고, 그 밖의 상태에서는 `null` |
| `pending_payload` | 확인 화면에 필요한 데이터(JSON). 사진은 `image_id`만. `pending_type`과 같은 규칙으로 유지 |
| `accepted_input` | 선점에 성공한 응답 `data`(JSON). `resuming` 재등록 시 이 값으로 재개. 다음 저장 때 `null` |
| `accepted_version` | 응답이 대상으로 한 대기 버전(`expected_version`). 재등록·되돌리기 조건에 사용 |
| `accepted_by` · `accepted_at` | 응답한 사용자(역할·ID)와 시각(UTC). 서버가 기록 (R2 추가 제안) |
| `allowed_roles` | 응답 가능한 역할 |
| `deadline_at` | 응답 기한(B 식후 확인 등, 기준 확인 필요). 없으면 `null` |
| `result_status` | 종료 결과 (7절). 종료 전 `null` |
| `result` | 결과 데이터(JSON) |
| `error_code` | 실패 코드. 내부 예외 메시지·비밀 정보는 넣지 않는다 |
| `created_at` · `updated_at` · `completed_at` | 시각(UTC) |

## 5. 상태 전이 — R6 제안 → R2 수용(2026-11-21)

```text
queued ──(Worker 인수)──> running
running ──(확인 필요)──> waiting ──(응답·조건부 UPDATE 성공)──> resuming ──> running
running ──> done | failed
waiting ──(기한 초과·schema_version 변경)──> expired
waiting(submit_plate_image·confirm_taste) ──(기한 초과)──> done(approved)   # B1 ate: true 이후, 같은 트랜잭션에서 기록 저장, 제안(#87)
resuming ──(schema_version 변경)──> expired
resuming ──(일정 시간 초과)──> waiting 또는 재등록   # 복구 규칙
```

- 모든 상태 저장은 조건부 UPDATE(`WHERE id=? AND status=? AND version=?`)로 한다. Worker의 완료·대기 저장이 0행이면 다른 전이(만료 등)가 먼저 일어난 것이므로 결과를 버리고 덮어쓰지 않는다.

- 작업 생성 시 원장 상태는 `queued`이며, Worker가 작업을 인수하면 `running`으로 바꾼다(`WHERE status='queued' AND version=?`).
- **R2 추가 제안(R6 확인 필요):** 원장 저장 후 Celery 등록이 실패하면 `queued`에도 멈출 수 있다. 일정 시간이 지난 `queued`는 `resuming`과 같은 복구 규칙(재등록)으로 처리한다.
- **A10·A11은 그래프 대기가 아니다(확정: 2026-11-30 R2 결정·2안, R6 동의 #143):** 그래프 A는 A9 부모 승인에서 `done`(`result_status=approved`)으로 끝나고 `choose_followups` 대기를 만들지 않는다. 장보기 외부 연결과 가상 오븐 예열은 AI 판단이 없는 조회·외부 호출이므로, 부모가 누른 경우에만 R6 API가 처리한다(장보기 #112, 오븐 #113, 04 6-3절). 누르지 않으면 실행하지 않으므로 기한 처리가 없다. 장보기 항목은 A9 승인 저장 트랜잭션에서 `to_buy`로 `plan_id`별 한 번만 만들고(서버 재계산 없음), 외부 연결만 부모가 누를 때 한다(R6 #143).
- **기한 공통 규칙:** 처음 제출한 응답은 작업이 아직 대기 중이고 `deadline_at`이 지났거나 작업이 이미 `expired`이면 `409 DEADLINE_PASSED`다. 아래 B2·B5처럼 작업이 `done`으로 끝났으면 `409 VERSION_CONFLICT`를 반환하므로 작업을 다시 조회해 기록 결과를 확인한다. 아래 B2·B5를 뺀 다른 확인 종류의 기한 초과와 `schema_version` 변경은 그대로 `expired`다.
- **B2·B5 미응답(제안, 2026-11-27 R6 #87 요청·R2 수용):** `submit_plate_image`·`confirm_taste`는 B1에서 `ate: true`를 받은 뒤의 대기라서, 기한이 지나도 `expired`가 아니라 `done`(`result_status=approved`)으로 종료한다. 확인된 저녁이 집계에서 빠지지 않게 하기 위해서다. 전이는 `UPDATE … SET status='done', result_status='approved', version=version+1 WHERE id=? AND status='waiting' AND pending_type IN ('submit_plate_image','confirm_taste') AND version=? AND deadline_at <= :now`로 하고, **같은 트랜잭션에서** 이미 받은 `ate: true`로 식후 기록을 저장한다(사진 없음, `tasted_knowingly: null`, 맛봄 횟수 제외, 식품군은 승인된 계획 기준). 0행이면 응답이 먼저 선점한 것이므로 기록하지 않는다. 통과한 접시 사진이 있으면 원본 삭제와 달력용 자르기도 R6 만료 처리가 하며, 실패하면 정리 작업이 다시 시도한다. B1 `confirm_meal` 기한 초과만 `expired`이고, 그날 `record_key` 행이 없을 때만 `unconfirmed`를 쓴다(6절).
  - **R2 구현(#122):** R6 만료 작업이 `deadline_at <= now`를 확인한 뒤 `GraphRunner.close_on_deadline(job_id, version, save_meal_record, cleanup_plate_image)`를 부른다. 체크포인트에서 `graph_b.deadline_record()`로 기록을 만들고, 원장 조건부 전이와 `save_meal_record`를 한 단계로 처리한다(메모리 원장 `finish_waiting`, MySQL에서는 위 UPDATE와 저장을 한 트랜잭션). 저장이 실패하면 작업은 `waiting` 그대로 남아 재시도된다. 결과는 B 정상 결과와 같은 형식에 `balance: null`, `deadline_passed: true`다(정상 경로는 항상 `deadline_passed: false`, R6 #126). 운영 MySQL 만료 경로에서는 B5에서 B3를 통과한 사진의 정리 요청도 같은 트랜잭션에 남기고, API 서버 타이머가 후처리한다. **기한 검사는 호출자가 아니라 원장 UPDATE가 한다:** `close_on_deadline`과 메모리 원장은 시각을 보지 않으므로, MySQL `finish_waiting`의 조건부 UPDATE에 `deadline_at <= :now`(UTC)를 반드시 넣고, 한 연결·한 트랜잭션에서 UPDATE(1행일 때만) → `save_meal_record` → 커밋 순서로 처리한다(R6 #126).
  - **MySQL 식후 기록 보존 규칙:** B1 만료는 기존 기록이 없을 때만 `unconfirmed`를 저장한다. 일반 B 작업의 B2·B5 만료는 기록이 없거나 `unconfirmed`인 경우에 이미 확인된 식사를 반영하고, 기존 `confirmed`·`not_eaten` 기록은 보존한다.
  - **정정 B 작업의 만료(#273):** 정정 B1에 응답하지 않으면 기존 기록을 보존한다. B1에서 `ate: true`가 수락된 뒤 B2·B5에서 만료되면, 현재 기록이 없거나 같은 `plan_id`의 기록일 때 `confirmed`를 저장하고 `revision`을 한 번 올린다. 같은 계획의 기존 `confirmed` 기록에 같은 도전 채소의 맛봄 답변(`true`·`false`)이 있으면 유지하고, 그 외에는 `tasted_knowingly: null`을 저장한다. 새 맛봄 답변으로 정정을 완료하면 새 값을 저장한다. 현재 기록이 다른 계획에 속하면 보존한다. B2·B5 만료로 기록을 보존한 경우 작업 결과에 `record_preserved: true`와 기존 기록의 버전·상태를 반환한다. 같은 작업의 만료를 재실행해도 `revision`은 다시 증가하지 않는다.
  - **정상 B6 경로의 사진 정리:** Worker는 식후 기록과 정리 요청을 함께 저장한다. `calendar_crop`은 B4가 반환한 방향 보정 이미지 기준 정규화 좌표다. 없거나 형식이 틀리면 `null`을 예약한다. API 서버의 타이머가 유효한 자르기 좌표로 달력용 사진을 저장하고 원본을 삭제한다. `null`이면 원본만 삭제한다.
  - **정리 예약:** B6에서 식후 기록과 최종 사진의 정리 요청을 한 트랜잭션으로 저장한다. B3에서 거절한 사진은 API 측 삭제를 예약하고, 예약 실패 시 체크포인트의 `deferred_plate_cleanup`에 남겨 B6 또는 기한 종료에서 함께 예약하고, 같은 트랜잭션에서 해당 사진을 `deleting`으로 전환해 새 원본 조회를 차단한다. 정리 요청은 작업과 사진의 조합으로 식별한다.
  - R6 후처리 Tool은 기록 저장 후 호출하며, 가구 ID와 방향 보정 이미지 기준의 검증된 정규화 `calendar_crop` 좌표가 필요하다. `stored → finalizing → finalized`로 진행하며, 달력용 객체 키를 DB에 기록한 뒤 원본을 삭제한다. 재시도에서 기록된 키가 있으면 원본 삭제부터 이어 간다. `calendar_crop`이 `null`이고 기록된 달력용 객체 키가 없으면 원본을 삭제하고 `deleted`로 종료한다. 기록된 달력용 키가 이미 있으면 재시도 입력이 `null`이어도 보존하고 `finalized`로 종료한다. 그래프 B가 좌표를 검증해 틀리면 `null`로 바꿔 넘기고(#154), API 정리 작업은 가구와 사진 종류를 확인하고 dict를 `CalendarCrop`으로 바꿔 넘긴다(R6 #95). `finalizing` 회수는 #102에서 처리한다. 완료된 B 작업의 상세를 조회할 때 API가 해당 가구·작업의 달력용 사진 정리를 응답 전에 시도하며, 실패·미조회 요청은 기존 5분 타이머로 처리한다. 즉시 처리와 타이머는 요청마다 10분 선점을 먼저 걸어 같은 사진을 동시에 처리하지 않는다.
- 종료 상태는 `done`·`failed`·`expired`다. 승인·거절·보류는 상태가 아니라 `result_status`로 구분한다.
- `expired` 작업은 재개할 수 없다(응답은 `409`). R4 화면은 새 작업으로 다시 시작하도록 안내한다.
- **재개 규칙**
  1. 응답 형식·역할은 선점 전에 검사한다. 잘못된 응답은 `422`이며 같은 대기 버전으로 다시 보낼 수 있다. 검사는 R2 `app.graphs.runner.validate_answer(pending, answer, actor_role=, actor_id=)` 하나로 한다(`pending` = `{"kind": pending_type, **pending_payload}`, #98). `pending`은 **원장에 저장된** `pending_type`·`pending_payload`로만 만든다. 요청에 온 확인 종류는 그것과 비교만 하고, `accept_job_response`에도 같은 저장값 `pending_type`을 넘긴다(구성원이 부모 전용 대기에 구성원 종류를 적어 통과하는 일 방지). `JobForbidden` → `403`, `InvalidAnswer` → `422`. 메모리 runner(`GraphRunner.resume`)도 같은 함수를 쓰므로 규칙이 두 곳에서 갈라지지 않는다. 가구·현재 멤버십·상태·버전·기한은 호출자(재개 API)가 따로 확인한다.
  2. 조건부 UPDATE: `UPDATE agent_job SET status='resuming', version=version+1, accepted_input=?, accepted_version=? WHERE id=? AND household_id=? AND status='waiting' AND version=? AND (deadline_at IS NULL OR deadline_at > :now)` — 처음 제출하는 응답은 만료 전이 실행 여부와 관계없이 기한이 지나면 `409`로 거절한다. 이미 수락된 응답을 같은 `Idempotency-Key`와 같은 입력으로 재전송하면 기한이 지나도 저장된 최초 응답을 반환한다. 식후 기록에는 위 B1·B2·B5 만료 규칙을 적용한다. `pending_type`·`pending_payload`는 Worker가 다음 상태를 저장할 때까지 유지한다.
  3. 1행 성공했을 때만 Celery에 재개 작업(작업 ID만 전달)을 넣는다. 재개 API는 작업 행을 잠근 채(`FOR UPDATE`) UPDATE 전에 다음 순서로 판정한다(#284). ① `expired`이면 `409 DEADLINE_PASSED` ② 그 밖에 `waiting`이 아니면 `409 VERSION_CONFLICT` ③ `waiting`이고 `deadline_at <= now`이면 `409 DEADLINE_PASSED` ④ 버전이 다르면 `409 VERSION_CONFLICT`. 판정을 통과한 뒤 UPDATE가 0행이면 `409 VERSION_CONFLICT`다. 여기서 `now`는 요청 시각(UTC)이다. 같은 `Idempotency-Key`와 같은 입력의 재전송은 이 판정보다 먼저 저장된 최초 응답을 반환한다. Worker는 원장의 `accepted_input`을 읽어 재개한다.
  4. UPDATE 후 Celery 등록이 실패하면 `resuming`에 멈출 수 있다. 일정 시간이 지난 `resuming`은 둘 중 하나로 처리한다. 시간 기준·방식(outbox 등)은 **확인 필요**.
     - 재등록: `accepted_input`을 그대로 두고 작업 ID를 다시 넣는다. **기한 전에 선점된 응답은 재등록으로 보존한다**(기한이 지난 뒤에도 유효, 권장·확인 필요).
     - 되돌리기: `SET status='waiting', version=version+1, accepted_input=NULL, accepted_version=NULL WHERE id=? AND status='resuming' AND version=? AND accepted_version=? AND pending_type=? AND (deadline_at IS NULL OR deadline_at > :now)`. 갱신 행이 0개이면 되돌리지 않고 재등록한다. 조건 값은 되돌리기 직전에 읽은 행의 값이며 `version = accepted_version + 1`이어야 한다. 이는 선점 이후 다른 저장이 없었다는 뜻이고, `pending_type`·`pending_payload`는 Worker만 바꾸므로 원래 확인 지점 그대로다. 남아 있는 `pending_type`·`pending_payload`로 같은 확인 화면을 다시 보여준다. 되돌리기는 `accepted_input`을 지우므로, `deadline_at`이 지난 뒤에는 다시 보낸 응답이 2번 규칙으로 `409` 거절되어 해당 끼니가 미확인으로 남는다. 기한이 지난 `resuming`은 되돌리지 않고 재등록한다.
- Worker는 대기 지점에서 상태를 `waiting`으로 저장하고 태스크를 종료한다.
- **자동 재등록(확정, R6 #225):** `python -m app.jobs.dispatch --auto`(systemd 타이머)가 마지막 전이 뒤 2분이 지난 A·B·C `queued`·`resuming` 작업의 작업 ID를 다시 발행한다. 같은 작업은 5분 간격, 한 번에 최대 50건이다. 예약은 `next_dispatch_at`만 바꾸고 `status`·`version`·`updated_at`은 그대로 둔다. Worker는 `take_queued_job`·`take_resuming_job`의 상태·버전 조건으로만 선점하므로 같은 알림이 두 번 와도 한 번만 실행된다. 위 4번의 `resuming` 처리는 이 재등록으로 하고 되돌리기는 쓰지 않는다. `running`은 대상이 아니다(아래).
- **`running` 회수(합의, #102 R2·R6, 2026-12-03):** 오래된 `updated_at`만으로는 회수하지 않는다. Worker가 살아 있으면 회수 뒤에도 체크포인트를 계속 쓰기 때문이다.
  - **회수 시점(R6):** 운영자가 작업 ID를 지정해 실행한다. `celery inspect active`에 선점 기록 `claimed_task_id`가 없고, 그 Worker(`claimed_by`)가 `claimed_at` 뒤에 재시작됐거나 운영자가 종료를 확인했을 때만 진행한다. 확인되지 않으면 아무것도 바꾸지 않는다.
  - **재실행 지점(R2 `app.graphs.recovery.recovery_point(job, *, checkpointer) -> {"action", "reason"}`):** 원장 행(`RunningJob`: `job_id`·`graph`·`status`·`version`·`accepted_input`·`accepted_version`·`pending_type`·`pending_payload`)과 체크포인트만 읽고 아무것도 쓰지 않는다.

    | 원장 | 체크포인트 | `action` | `reason` |
    | --- | --- | --- | --- |
    | `accepted_input` 없음 | 없음 | `queued` | `not_started` |
    | `accepted_input` 없음 | 있음 | `manual` | `checkpoint_after_start`(입력을 다시 넣으면 첫 노드부터 다시 실행) |
    | 응답 수락, `version = accepted_version + 2` | 대기 interrupt 1개가 원장 `pending_type`·`pending_payload`와 같음 | `resuming` | `pending_matches`(저장된 응답을 한 번 적용) |
    | 응답 수락, B `confirm_meal` | 없음 | `resuming` | `meal_no_checkpoint`(#192, Worker가 첫 응답 때 생성) |
    | 응답 수락 | 대기 지점을 지났거나 다른 질문 | `manual` | `checkpoint_advanced`(옛 응답이 다음 질문의 답이 될 수 있음) |
    | 응답 수락, 버전 차이가 2가 아님 | — | `manual` | `version_moved` |
    | 응답 수락, B1 외 | 없음 | `manual` | `checkpoint_missing` |
    | `status`가 `running` 아님 · 알 수 없는 그래프 · 필드 불일치 | — | `manual` | `not_running` · `unknown_graph` · `ledger_inconsistent` |

    B1 비교에서는 R6가 생성 때 넣은 `child_id`·`plan_id`를 뺀다(그래프 B는 입력으로 들고 질문에는 넣지 않음). 비교는 JSON 정규화 값으로 한다.
  - **원장 변경(R6):** `queued`·`resuming`이면 `WHERE status='running' AND version=?`로 되돌리고 버전을 올린다. 알림은 위 자동 재등록이 보낸다. `manual`이면 이유만 출력하고, 운영자가 `--fail`로 다시 실행할 때만 같은 조건으로 `failed`(`WORKER_LOST`)로 끝낸다. 이전 Worker의 늦은 저장은 버전 조건으로 0행이 된다.
  - **중복 방지:** A 승인은 그래프 밖 버전 조건 트랜잭션, B `save_meal_record`·C `save_school_meals`는 멱등 저장이다. 중단된 노드는 다시 실행되므로 Vision·Tool 호출이 한 번 더 있을 수 있다(결과는 같음). 대기 지점을 지난 체크포인트를 `invoke(None)`으로 이어 가는 복구는 2차 후보다.
### 08 API 상태와의 대응 — R6 제안 → R2 수용(2026-11-21)

| 원장 `status` | API `status` |
| --- | --- |
| `queued` | `queued` |
| `running` · `resuming` | `running` |
| `waiting` | `needs_input` |
| `done` | `completed` (`result_status`와 함께 반환) |
| `failed` | `failed` |
| `expired` | `expired` (08에 추가함) |

- **대기 정보 변환 — 제안(R6 확인 필요):** 원장 형식은 R2, API 형식은 R6가 관리하고, 변환은 `backend/app/jobs/status.py`의 `job_to_api_summary` 한 곳에서만 한다. 원장 `pending["kind"]`는 API `pending_input.type`이 되고 나머지 필드는 그대로 넘긴다. `pending_input`은 원장 `waiting`일 때만 채운다(`resuming`은 원장에 대기 정보가 남아 있어도 API에서는 `running`이라 응답할 수 없으므로 `null`). `result`는 원장 값을 그대로 반환한다. 08의 `stage`는 원장에 없어 아직 반환하지 않는다(확인 필요).

그래프 A는 현재 가구의 서비스 이용 동의를 새 작업 생성·새 응답 수락·Worker 실행·최종 승인 저장에 확인한다. 동의 없는 새 요청은 `403 SERVICE_CONSENT_REQUIRED`로 거절한다. 먼저 처리된 요청의 멱등성 응답은 그대로 읽을 수 있다. 이미 발행된 작업의 Worker가 미동의 상태를 확인하면 작업을 `done/held`와 `reason: service_consent_required`로 기록한다. 최종 저장은 동의 갱신과 같은 가구 행을 잠그고, 철회가 먼저 반영된 경우 계획과 후속 작업을 만들지 않는다.

동의 철회 뒤 현재 동작(#362 R2 리뷰, 정책 **확인 필요**):
- **대기 중인 저녁 작업:** A4·A5·A9 등에서 기다리던 작업은 바로 닫지 않는다. 부모 응답은 `403 SERVICE_CONSENT_REQUIRED`로 막히고, 응답 기한이 지나면 `expired`가 된다. 그 전까지 화면에는 '응답 대기'로 남지만 계획은 만들지 않는다. 철회 즉시 `held`로 닫을지는 PM 결정이 필요하다.
- **실행 기록:** Worker가 그래프 실행 전에 동의로 보류하면 체크포인트 `agent_messages`에 줄이 남지 않는다. 타임라인에서는 작업 결과의 `reason: service_consent_required`로 확인한다.
- **이미 만든 식후 기록(B) 작업:** 승인 뒤 철회해도 이미 만든 B 작업은 그대로 진행된다. 이 PR은 그래프 A만 다루며, 철회 뒤 B 처리는 별도로 정한다.

## 6. 확인 종류 — 제안 (2026-11-26 기획서 그래프 A\~C 반영)

이름은 08 초안의 `pending_input.type`을 따른다. 역할은 제안값이며 서버가 다시 검사한다(R6). 역할 이름은 `parent`(부모)·`member`(가족 공간 구성원)를 제안한다.

### A 저녁 계획

| `pending_type` | 그래프 지점 | 응답 `data` | 응답 가능 역할 |
| --- | --- | --- | --- |
| `choose_menu` | A4 통과 후보 최대 3개 + 요리 못 해요(1개만 통과하면 그 1개 + 요리 못 해요) | `{"candidate_id": "<후보 id>"}`, 요리 못 해요는 `{"cannot_cook": true}` | 부모 |
| `choose_substitute` | A4a 검증된 대체 상품 1개. 대기 데이터 `product`에 표시할 상품과 서버가 확인한 라벨 해시를 담는다 | `{"accepted": bool}` | 부모 |
| `approve_substitute` | A4a 최신 성분 재검사를 통과한 상품의 최종 승인. 대기 데이터는 같은 `product` 형식 | `{"approved": bool}` | 부모 |
| `submit_fridge_image` | A5 재료 사진 요청·재촬영 | `{"image_id"}` | 부모 (구성원 허용 여부 확인 필요) |
| `confirm_ingredients` | A6 Vision 결과가 `uncertain`·`not_seen`인 재료 질문. 상한 이후에는 `presence`가 정해지지 않은 모든 요청 재료(마지막 사진이 `unreadable`이면 요청 재료 전체)([fridge_vision](fridge_vision.md) 5절) | `{"items": [{"ingredient_id": "broccoli", "present": true}, {"ingredient_id": "tofu", "without": true}]}` — 재료가 하나여도 `items` 배열. 항목마다 `present: true \| false` 또는 `without: true`(이 재료 없이 추천받기) 중 하나만. '모르겠어요'는 응답이 아니라 확인 위치 안내(아래, 제안) | 부모 (구성원 허용 여부 확인 필요) |
| `choose_alternative` | A7 없는 재료(또는 `without` 재료)의 대체 메뉴·장보기 | `{"option_id": "<선택지 id>"}`, 거절은 `{"option_id": null}` | 부모 |
| `resolve_ingredients` | A8 성분 미확인·알레르기 모름 | `{"items": [{"ingredient_id": "...", "resolution": "label_checked_ok" \| "exclude" \| "unresolved", "basis"?: "product_label", "product_id"?: "...", "proof_id"?: "..."}]}` — `label_checked_ok`는 `basis: "product_label"`·`product_id`·`proof_id` 필수(2026-11-26 R3·R6 #60 확정) | 부모 |
| `approve_plan` | A9 최종 승인. 승인 대기 중 가구 인원수가 바뀌면 새 분량·`to_buy`로 **`approve_plan`이 한 번 더 온다**(대기 데이터 `servings_changed: true`, 처음 화면은 `false`, #181) | `{"approved": bool}` | 부모 |

- **A5 등록 재고 우선 (#329·#330·#331):** Worker의 재고 Tool이 있는 경우 메뉴 선택 뒤 한 번 조회한다. 24시간 미만인 부모 등록 `present: true`만 유무를 채우고(`ONEEAT_STOCK_NO_EXPIRY=on`이면 기간 제한 없음, #125) R3에는 `presence_reason: stock_recent`로 전달한다. 나머지는 현재 유무를 부모에게 묻는다. 필요 재료가 전부 확인됐으면 A5 대기를 생략하고 기존 A8 재검사와 A9 승인으로 간다. A5 질문도 사진 최초 선택도 A6 합산 한도를 쓰지 않는다. A5에서만 `photo_option: true`이면 `{"use_photo": true}` 단독 응답을 받아 기존 사진 경로로 진입한다. 확인 완료 재료는 사진 대상으로 다시 보내지 않는다. A5 응답은 현재 작업에만 적용한다.
- **반찬 담기:** Worker의 `ONEEAT_SIDE_BASKET`은 기본값 `off`다. 설정이 `on`이고 A4에서 `side_selection: true`가 제공된 뒤 부모가 `include_sides: true`를 보낸 경우, 메인 선택 뒤 `choose_sides`가 대기한다. 제안된 ID를 자리별 최대 하나(`menu_ids: []`는 건너뛰기) 선택한다. 선택한 버전은 작업에 보관한다. A5에서 메인과 반찬 재료를 함께 확인하고, A8·A9에서 각 레시피를 재검사하여 모두 통과한 계획만 한 번 저장한다. 메인을 바꾸거나 부모가 메인만 진행하면 반찬 선택을 비운다.
- **A9 분량 표기:** `approve_plan`의 `ingredients[]`에는 계획 상세 조회와 같은 `display_amount`(R3 `household_reading`, 예: `약 9g`, 표기할 말이 없으면 `null`)를 함께 넣는다. 앱은 승인 화면과 오늘 저녁 화면에서 같은 표기를 보여 주고, `null`일 때만 `need_min`·`need_max`·`unit`으로 표시한다.
- **A9 아이 몫 팁(#195):** `approve_plan`의 `menu.child_tip`에는 승인 화면에 표시할 한 줄을 넣는다. `approved` 결과의 최상위 `child_tip`은 A9에서 마지막으로 재검사한 값을 저장한다. 아이 분량이 0이면 `null`이며, 기존 기록에 이 값이 없으면 상세 조회는 `null`을 반환한다.
- **A2\~A4 후보 수·재추천(확정, 2026-11-26 기획서 수정본 13쪽·20쪽):** `rank_menus`는 후보 생성과 사전 검증을 한 번에 하고, 반려된 메뉴를 뺀 통과 후보만 돌려준다. `rejected`는 걸러진 메뉴(제외 목록)이며 같은 입력으로 다시 부르지 않는다. A2\~A3은 한 번 호출하고, 후보가 0개면 `held(no_candidate)`, 1\~3개면 실제 개수 그대로 요리 못 해요와 함께 보여 준다.
- **`manual_ingredients` 확인(2026-11-26 R2·R3 합의, R2 구현 완료 #49):** 확정(코드 기준): A8 `recheck_plan`은 양념을 포함한 모든 재료의 `present`가 `true`/`false`여야 하고, 하나라도 비면 `presence_not_ready`로 차단한다. 따라서 A1\~A4 연결 시 후보의 `photo_targets`와 `manual_ingredients`(기본 양념, 사진 6개 한도를 넘은 재료)를 모두 `required_ingredients`에 넣어야 한다. 합의(#49 구현): `manual_ingredients`는 사진 요청(`submit_fridge_image`)의 `required`에서 빼고 `confirm_ingredients`에서 있어요/없어요 한 탭으로 묻는다. "모두 있어요" 한 번으로 묶는 대상은 `pantry: true`(기본 양념)만이며, 필드가 빠지면 개별 확인한다(기획서 13쪽). `pantry: false`인 사진 한도 초과 재료는 하나씩 묻는다(2026-11-26 R3, #49 답). 응답은 `presence_reason: parent_yes|parent_no`로 기록한다(사진 재료도 부모가 답하면 같은 값, Vision 사유는 `ingredient_checks`의 `vision_reason`). 구현(#49, `fridge_check`): 사진 질문이 있으면 같은 화면에 함께 묻고, 사진으로 다 확인되면 수동 재료만 따로 묻는다(횟수에 넣지 않고 `final`도 아님). 사진 대상이 없는 메뉴는 사진 없이 바로 묻는다. 질문 항목에는 `source: photo|manual`과 `pantry`가 실린다. Vision 결과는 사진으로 요청한 재료에만 반영한다.
- **A4 점심 식품군 안내(#79 기본 A, 2026-11-27 PM 결정, R2 구현):** `choose_menu` 대기 화면에 `lunch_food_groups: {"status": "ok" | "none", "lunch": [...], "to_add": [...], "partial": bool, "estimated": bool}`를 함께 싣는다. 식품군은 `곡류`·`단백질`·`채소`·`과일`·`유제품` 순서다. `build_school_meal` 결과가 확인된 점심(`ok`·`cached`·`partial`·`mapping_failed`, R3 `weekly_balance`와 같은 기준)일 때만 `lunch`(점심에 있던 식품군)와 `to_add`(저녁에 더해 볼 식품군)를 채우고, 급식 정보 없음·기록 충돌·급식 없음 확인 날·식품군을 아는 메뉴가 없으면 `status: "none"`(일반 안내만)이다. `mapping_failed`는 급식 겹침용 주재료 사전에 메뉴가 없다는 뜻일 뿐이라, R3 이름 규칙(#80)으로 식품군을 알면 안내에 쓴다(2026-11-27 R3 #83 리뷰). `partial: true`는 식품군을 모르는 점심 메뉴가 있다는 뜻으로, `to_add`에 실제로 점심에 있던 식품군이 섞일 수 있다. `estimated: true`는 R3 이름 규칙 초안(`food_group_source: "rule"`, #80)에서 온 식품군이 있다는 뜻으로 화면에 "추정"으로 표시할 수 있다(R4). 영양값 계산·섭취 단정이 아니라 식품군 안내다. 오늘 급식이 `mapping_failed`면 `choose_menu`에 `lunch_overlap_unchecked: true`를 함께 싣고(그 밖에는 필드 없음), 앱은 "오늘 급식과 겹치는지 확인하지 못했어요"라고 알린다(#429). **후보 정렬에는 아래 1안으로 오늘 점심을 반영한다**(그래프 쪽 R2 구현 #86, R6 기간 확인 필요).
- **A4 재고 순서와 카드 요약(#459):** 가족 확인 완료 후보를 우선하고, 같은 그룹에서는 R3가 이번 후보에 부여한 `stock_tier`(작을수록 우선)를 적용한다. A3는 같은 단계 내에서만 순서를 바꿀 수 있다. 단계가 없는 후보(재고 미사용·전부 미확인·기존 작업)는 0으로 처리한다. 후보의 `stock_summary: {have: int, total: int, missing_names: string[], unknown_count: int}`는 있는 경우 `choose_menu.options`에 전달한다. 미확인 재료는 구매 품목으로 표시하지 않는다.
- **`food_group_counts` 기간과 오늘 점심 반영(2026-11-27 R2 1안 채택, R3·R6 확인 필요, #83 후속):** 지금 R3 `rank_menus`는 `food_group_counts`가 적은 식품군의 후보를 앞에 둔다(동점 정리용). 이 값을 만드는 R6 코드는 아직 없고, R3 `weekly_balance(week_start, …)`는 7일 기간 안의 확인된 점심을 모두 센다(R3 #83 리뷰). 오늘이 기간 안이면 오늘 점심이 이미 들어가므로, 그래프가 한 번 더 더하면 두 번 센다.
  - **1안(채택):** R6 `load_menu_context`가 `weekly_balance(week_start=meal_date − 7일)`로 **어제까지 7일**을 집계하고, `food_group_counts = school_lunch.food_groups + dinner.food_groups`(식품군별 끼니 수 합)로 준다. R3 `next_month_menu_plan`과 같은 합산 방식이다. 그래프(A1)는 오늘 확인된 점심의 식품군(`lunch_food_groups.lunch`, 규칙 추정 포함)을 식품군마다 1씩 더해 A2에 넘긴다. 오늘 저녁은 아직 기록 전이라 들어가지 않는다. 구현(#86, `menu_choice.with_today_lunch`): 확인된 점심이 없으면 R6 값을 그대로 넘기고, 한 끼에 같은 식품군이 여러 메뉴에 있어도 1만 더한다. R6가 오늘을 포함해 주면 두 번 세므로 R6 기간 확인이 필요하다.
  - 2안(채택 안 함): R6가 오늘까지 포함해 주고 그래프는 더하지 않는다. 그래프 코드는 그대로지만, R6가 오늘 점심 확인 여부를 기간 계산에 반영해야 하고 조회 시점마다 값이 달라질 수 있다.
  - 3안(채택 안 함): 지금처럼 정렬에 오늘 점심을 쓰지 않고 A4 안내에만 쓴다.
  - 미분류 메뉴(`unclassified_items`)는 0으로 세지 않고 집계에서 빠진다. 추정(`rule`) 식품군은 정렬 동점 정리에만 쓰며 필터·A8·A9 판정에는 쓰지 않는다([영양 범위](../planning-review/nutrition-scope.md) 기본 A).
- **아이별 급식 출처와 A1 급식 문맥(2026-12-09 R4 제안, R2 동의·R3·R6 확인 필요, #125·PR #314):** 급식 출처는 아이마다 하나다(형제가 다른 초등학교·유치원·어린이집에 다닐 수 있음, [08_API명세](../08_API명세.md) 아이별 급식 출처). R6 `load_menu_context`는 `school_sources: [{"child_id", "source_id", "schedules"}]`를 준다.
  - **목록:** 프로필의 아이 순서대로 **모든 아이**를 넣는다. 출처를 아직 정하지 않은 아이는 `source_id: null`, `schedules: []`로 남긴다. `schedules`는 그 출처의 **오늘** 부모 확인 점심 행만이다.
  - **호환:** `school_source_id`·`school_schedules`는 첫째 아이(주간 집계 대상 아이)의 출처와 오늘 행이다. `school_sources`가 없는 문맥(아이별 출처 전 작업)은 이 두 값을 단일 출처로 쓴다.
  - **A1 합치기(`menu_choice.merge_lunches`):** 같은 기관을 다니는 형제는 한 번만 `build_school_meal`을 부른다. 출처가 하나뿐이고 미설정 아이가 없으면 Tool 결과를 그대로 쓴다. 그 밖에는 확인된 점심의 메뉴를 이름 기준 합집합으로 모아 급식 겹침(`meal_overlaps`)과 A4 안내에 쓴다. 상태는 `build_school_meal` 기준을 따른다: 모든 메뉴가 사전에 있으면 `ok`(모두 `cached`면 `cached`), 일부면 `partial`, 없으면 `mapping_failed`, 확인된 점심이 없으면 `none`이며 `source_ids`에 합친 출처를 싣는다.
  - **확인 범위:** `reason: "confirmed_no_meal"`은 **모든 아이**가 그날 '급식 없음'을 확인했을 때만 붙는다. 출처 미설정 아이는 자료 없음(사유 없음)으로 합쳐지므로, 한 아이의 '급식 없음' 확인이 가구 전체의 확인으로 전달되지 않는다. 확인된 점심이 없고 어느 출처라도 `conflicting_records`면 그 사유를 싣는다. 둘 다 아니면 사유 없는 `none`('급식 정보 없음'으로 계속)이다.
  - **집계 범위:** `food_group_counts`(어제까지 7일)는 첫째 아이의 출처 점심과 그 아이의 확인된 저녁만 센다. 오늘 점심 반영(`with_today_lunch`)과 A4 `lunch_food_groups`는 모든 아이의 점심을 합친 결과로 식품군마다 1씩 더한다. 주간 균형 화면(`weekly-balance`)은 요청한 아이의 출처만 쓴다. 발표에서는 "지난 7일은 첫째 아이 기준, 오늘 점심은 모든 아이 합산"으로 구분해 설명한다.
- **조건부 B 영양값 연결(제안, R6·R3 확인 필요, #79):** 저장 정책은 R6·R2·R3 합의 전이다. R2는 그래프에서 영양값을 계산하지 않는다. 합의되면 R6 `load_menu_context`가 검증 상태가 붙은 점심 영양 자료(예: `lunch_nutrition: {"status": "verified" | "unverified" | "none", "source", "items", "reason"}`)를 주고, 비교는 R3 Tool이 하며, 그래프는 결과를 A4 안내에 그대로 싣는 방식을 제안한다. `verified`가 아니면 A4는 기본 A(식품군 안내)만 보여 준다. 그전까지 B는 '미연결'로 표시한다.
- `choose_menu`에는 사전 검증을 통과한 후보만 넣는다. `choose_alternative`의 선택지에는 알레르기 조건 완화를 넣지 않는다.
- **어제 저녁 메뉴(#464, R5 결정 2026-12-18: 직전 1일):** R6 `load_menu_context`가 최상위에 `yesterday_menu_ids`(식사일 전날, 지금 가족의 아이 중 한 명이라도 먹었다고 확인한 저녁의 메뉴 ID, 미확인 끼니 제외, 없으면 빈 목록)를 준다. R2는 A1에서 상태에 담아 목록이 있을 때만 `rank_menus(..., yesterday_menu_ids=…)`로 넘긴다(필드가 없던 작업·Tool은 이전 호출 그대로). A3 뒤 그래프 재정렬 키는 `(어제 메뉴, not family_confirmed, stock_tier)`다. 가족 확인을 마친 어제 메뉴도 확인 전 다른 후보보다 뒤에 둔다(#474 R6 리뷰). 그래프 A는 후보를 한 번만 뽑고 이 순서를 체크포인트에 둔다. R3(#473)는 어제 메뉴를 재고와 관계없이 다른 후보로 3개를 채우지 못할 때만 넣고, 그 메뉴에는 다른 후보보다 큰 `stock_tier`를 붙여 그래프 재정렬 뒤에도 뒤에 남게 한다. A7 대안·월간 계획에는 넘기지 않는다. 병합 순서는 R3 → R2·R6.
- **재료 이름(#328 V1, 2026-12-11):** `choose_alternative`의 장보기 선택지 `items`는 R3 구매안(`ingredient_id`·`unit`·`need_min`·`need_max`)에 그래프 A가 처음 메뉴의 `required_ingredients` 이름을 `name`으로 더한다. `ingredient_checks`의 각 줄에도 확인할 때의 `name`을 남겨, A7로 메뉴가 바뀐 뒤 계획 상세(`GET /dinner-plans/{plan_id}`)에서도 처음 메뉴 재료(기본 양념 포함)가 이름으로 보이게 한다. 이름을 모르면 필드를 생략하고 앱은 기존처럼 다른 이름이나 ID로 대신한다.
- `resolve_ingredients`의 `label_checked_ok`는 부모가 제품 표시를 확인한 기록이다. 응답에 `basis: "product_label"`, 현재 제품의 `product_id`, 성분표 증빙 `proof_id`가 모두 있어야 한다(R3 `apply_ingredient_resolutions` 코드 기준, 2026-11-26 확정). 대기 데이터의 성분표 확인 항목(`items[].checks[]`, `type: label_unchecked`)에는 확인할 현재 제품 `product_id`가 실린다(R3 #186·#187). 응답의 `product_id`가 화면에 보여 준 값과 다르면 선점 전에 `422`로 거부하고 같은 버전으로 다시 보낼 수 있다. 현재 제품이 없으면 `product_id: null`이고 `allowed`에 `label_checked_ok`가 없다(`exclude`·`unresolved`만). R3 #186 전에 저장된 대기(항목에 `product_id` 키 없음)는 이 비교 없이 기존 검사만 한다. 서버가 `confirmed_by`(역할·사용자 ID)·`confirmed_at`(UTC)을 붙이고 클라이언트가 이 키를 보내면 `422`다(04 3절 "확인자·시각·근거 저장"). `unresolved`가 남거나 응답하지 않은 항목이 있으면 `held(needs_confirmation)`로 종료한다. 재검증은 **1회**로 제한한다(R3 `recheck_count` 0→1). **등록된 알레르기 재료는 이 응답으로 해제할 수 없으며** `exclude` 또는 다른 메뉴만 가능하다. 알레르기 '모름' 항목은 `exclude`·`unresolved`만 허용한다. 응답 후 A8 재검사를 다시 실행하고, 현재 메뉴의 재료를 `exclude`했으면 A7로 간다.
- **성분표 증빙 조회(2026-11-26 R6 #60 답, 제안):** R6가 `load_label_context(household_id, ingredient_ids) -> {"current_product_ids": {ingredient_id: product_id}, "label_proofs": {proof_id: {"ingredient_id", "product_id", "status": "confirmed", "allergens": [...], "label_hash"?}}, "product_facts": {ingredient_id: {...}}}`를 제공한다. `product_facts`는 제품 원본 값(원문 번호·플래그·미매핑 코드·원재료명·출처, #52 R6 제안)이며 형식과 R3 판정은 [planning_tools](planning_tools.md) 2절 "제품 원본 값"을 따른다. 그래프는 `product_facts`를 `conditions.product_facts`로 R3에 그대로 넘긴다(2026-11-26 R3 제안). 이번 메뉴 재료만 조회하고, `label_proofs`에는 부모가 확인한 증빙만 넣는다. 서버는 `proof_id`가 같은 가구·재료·현재 제품의 확인된 증빙인지 검사하며, 제품이 바뀌면 이전 증빙은 재사용하지 않는다. 성분표 사진은 비공개 Object Storage에만 둔다. 상품·성분표 테이블 전까지는 Mock으로 제공한다. 격리 시연에서 현재 제품 ID, 원본 원문 번호·플래그, 증빙을 동일한 Mock 원본에서 계산한다. A8이 표시한 `checks[].label_hash`를 확인 응답에 그대로 넣는다. 기본 팩토리는 부모 제품 표시 확인(#400)으로 증빙을 만든다: 재료별 `current_product_ids`는 `family:{job_id}:{ingredient_id}:p{프로필 버전}`, `product_facts`는 빈 값, `label_proofs`는 이 작업에서 부모가 `label_checked_ok`로 답해 `dinner_label_declaration`에 저장된 행 중 현재 프로필 버전과 같은 것만 `{proof_id: {"product_id", "ingredient_id", "status": "confirmed", "allergens": [], "basis": "parent_declaration"}}`로 돌려준다. `allergens: []`는 그 프로필 버전에 등록된 알레르기가 표시에 없었다는 부모 확인이며 제품에 알레르기 성분이 없다는 뜻이 아니다. 저장소 오류 때는 빈 스냅샷이라 확인할 수 없고 보류된다.
- **가구 도전 채소(#125·#198):** 부모가 설정에서 첫 선택 또는 교체를 확정하면 R6 API가 최신 조건으로 후보를 재검증하고 확정일(KST)을 `start_date`로 저장한다. 14일이 지나 `suggest`가 된 경우와 기간 중 `current_invalid`가 된 경우에는 부모가 설정에서 교체할 수 있다. 첫 사용에서 ‘나중에’를 고르면 저장 행 없이 `no_current`로 유지한다.
- A1과 A9는 `load_menu_context`에서 저장된 설정을 읽어 식사일 기준으로 검사한다. `keep`일 때 저장된 채소를 메뉴 조건에 적용한다. `choose_menu.challenge_status`는 상태와 후보 정보를 전달한다. A9의 `challenge_vegetable`은 이번 저녁에 실제 반영된 채소를 B로 전달하는 값이다. 저녁 계획 승인 저장은 가구 도전 설정의 수명 주기와 독립적이다.
- **A8 결과 분기(2026-11-26 R3 #60 답, 제안):** 부모가 실제 제품 표시로 확인할 수 있는 것은 `needs_confirmation`(성분표 미확인, 알레르기 모름, 원문 번호·플래그 불일치, 미매핑 코드, 원재료 미확인), 이미 아는 위반은 `issues`다. `issues` 중 메뉴만의 문제(`allergen_hit`, 급식 겹침, 가전 미충족, `menu_unavailable`, 도전 채소 옵션 없음 `challenge_unavailable`, 알림 방법 없음 `challenge_awareness_missing`, 인원 범위 밖 `portion_out_of_range`; 뒤 셋은 2026-11-26 R3 #64 답)는 A7 대안, 조건 자체의 문제(`allergy_status_missing`, `allergy_unresolved`, `exclusion_unresolved`, `conditions_invalid`, `combination_not_verified`)는 `held(validation_failed)`다. `presence_not_ready`는 그래프 오류(`failed`). 불일치·미매핑을 받는 입력 형식은 R3·R6가 `load_label_context`와 함께 정한 뒤 구현한다(그전에는 `label_unconfirmed`로 보류).
- **어른 목표(2026-11-26 R3 #60 답, 제안·R5 확인 필요):** `adult_goal`은 분량 계산에 넣지 않고 A9 안내 문구로만 쓴다. 검수 메뉴에 목표별 분량이 없어 근거 없는 숫자가 되기 때문이다. 어른 몫 팁 한 줄은 R3·R5 메뉴 검수 때 정한다.
- **A6 Vision 출력·분기 — 2026-11-24 R1·R2·R3·R6 합의([fridge_vision](fridge_vision.md)):** 재료 상태 `confirmed`·`uncertain`·`not_seen`과 코드표는 **확정**이다. `not_seen`은 '없음'이 아니며 실제 유무는 `confirm_ingredients`로 부모가 확인한다. 재촬영·질문 여부는 감독(R2)이 정한다.
  - 분기(제안, fridge_vision 5절 R2 보완): 처음 맞는 규칙 하나만 적용한다. ① `unreadable` → 전체 재촬영 ② `uncertain` + 힌트 → 해당 칸 재촬영 ③ 사진 이슈가 있는 `uncertain`·`not_seen` → 이슈 영역 재촬영 ④ 그 밖의 `uncertain`·`not_seen`(기본값) → 한 탭 질문. 재촬영 대상과 질문 대상이 함께 나오면 재촬영을 먼저 한다.
  - **계획 AI(A3, #328, 기본값 끔):** `ONEEAT_PLANNER_AI=on`이면 `propose_candidates`에서 `rank_menus`가 돌려준 후보(최대 3개)의 **순서만** 에이전트가 정한다. 후보를 추가·제외·수정하지 않으므로 알레르기·제외·급식 겹침·아이 몫 보류 필터와 `rank_menus` 1회 호출, 0개 보류는 그대로다. 단계: ① 계획이 부모가 하기 쉬운 순서(승인 전 확인 없는 메뉴·익숙한 메뉴 먼저, 새 메뉴는 1개 정도)로 정렬한다 ② 감독이 계획이 보지 않는 오늘 점심·주간 식품군 균형과 도전 채소로 맨 앞 메뉴를 점검해 받아들이거나, 이유를 계획에 전달한다(더 나은 메뉴가 확인이 필요하고 맨 앞 메뉴는 아니면 받아들인다) ③ 돌려보내면 계획이 같은 목록을 1회 다시 정렬한다(R3 재호출 없음). 같은 스위치로 켜고 끄며, 호출마다 최대 8초, A3 전체 20초다(남은 시간이 8초 미만이면 다음 호출을 하지 않는다). 후보가 2개 미만이면 호출하지 않고, 어느 단계든 실패·시간 초과·형식 오류·받은 후보의 순열이 아닌 답이면 R3 순서를 쓴다. 계획의 첫 순서는 항상 감독 검토를 거치고, 1회 다시 정렬한 순서는 순열 검사만 받는다(두 번째 감독 검토 없음, A8 재검사는 그대로). 단계마다 `agent_messages`에 한 줄(`planner/order`·`supervisor/review`·`planner/reorder`, 실패 단계는 `source: failed`, R3 순서로 돌아가면 `code/fallback`)을 남긴다. AI에는 메뉴 이름·주 식품군·새 메뉴(단골이 아니고 최근에 먹지 않은 메뉴)·도전 채소 포함 여부(R3 후보 재료에서 코드가 계산)·승인 전 확인 필요 여부, 오늘 점심 식품군, 주간 식품군 횟수, 도전 채소 이름만 보낸다(가구·메뉴 ID·알레르기 원문 제외). `planner_decisions`(체크포인트)와 Worker 로그에 R3 순서와 선택 순서를 남기고, 이유 문구는 화면에 내보내지 않는다. 켤지 여부는 12/19 리허설에서 PM이 정한다(예정, #328).
  - **반찬 선택과 A7 조율:** 감독에는 화면에 표시할 대체 메뉴와 장보기안만 넘긴다. `main_only`(반찬을 빼고 메인만 준비)는 AI 조율 뒤에 부모 선택으로 별도 표시한다. A8 재검사 문제로 A7로 돌아왔을 때는 장보기안을 제시하지 않는다.
  - **A7 조율 AI(#328, 기본값 끔, A3와 별도 스위치):** `ONEEAT_A7_AI=on`이면 `suggest_alternatives`와 `choose_alternative` 사이에 `coordinate_alternatives` 노드가 들어간다(끄면 노드 자체가 없다). R3 `suggest_alternatives`는 그대로 1회이고, 급식 겹침·알레르기·제외는 R3가 먼저 거른다. 단계: ① 감독이 계획만 물을지, 계획·장보기를 함께 물을지 고른다(장보기안이 없으면 코드가 계획만으로 정함) ② 계획이 대체 메뉴 1개를 고르고 ③ 장보기가 Tool이 계산한 구매안에 의견을 낸다(②·③ 동시) ④ 감독이 계획이 보지 않는 주간 식품군 균형·도전 채소로 점검해 받아들이거나, 이유를 계획에 전달하고 남은 메뉴 안에서 1회 다시 고르게 한다(R3 재호출 없음). 계획은 원래 메뉴 식품군·확인 질문 수·익숙함으로 고른다 ⑤ 감독이 최종 계획안·장보기 의견의 이유와 이전 감독 검토(검토한 후보·결정·이유)를 함께 받아 추천 1개·대안 1개를 고르고 ⑥ 코드가 그 둘을 앞으로 옮긴다. 대체 메뉴가 있으면 대체 메뉴를 먼저 보이므로, 감독이 장보기를 추천해도 코드가 대체 메뉴와 자리를 바꾸고 `code/menu_first` 줄을 남긴다(PM, #328, 2026-12-10). 부모가 원래 메뉴를 유지하겠다고 밝힌 경우 장보기를 먼저 보이는 기준은 A7에 그 입력이 아직 없어 미구현이다. 부족 재료가 하나라는 사실은 준비 부담을 비교하는 참고 정보로만 쓴다. 선택지는 더하거나 빼거나 고치지 않고, `choose_alternative` 페이로드 형식도 같다. 선택지가 1개 이하면 호출하지 않는다. 호출마다 최대 8초, A7 전체 20초이며, 어느 단계든 형식 오류·목록 밖 답·시간 초과면 R3 순서를 쓴다. 부모 선택 → A8 재검사 → A9 승인은 그대로다. 노드에 중단이 없어 `choose_alternative` 재개 때 AI를 다시 부르지 않는다. 새 A7 회차마다 `alternative_order`를 비운다. 에이전트에는 원래 메뉴 이름·주 식품군, 대체 메뉴 이름·주 식품군·새 메뉴·도전 채소 포함 여부(코드 계산)·확인 질문 수, 없는 재료 이름, 구매 품목 이름·단위·필요량, 오늘 점심·주간 식품군, 도전 채소를 보낸다(ID·알레르기 원문 제외). 최종 조율에서는 앞 단계의 이유를 참고하되 코드가 계산한 값을 우선한다. 단계마다 `agent_messages`(체크포인트, `{point, agent, step, choice, reason, source, elapsed_ms}`)와 Worker 로그(`A7 agent=… step=… source=…`)를 남기며, 이유 문구는 화면에 내보내지 않는다(PM, #328).
  - **실행 기록 `agent_messages`(#328, 리허설용):** 스위치와 상관없이 그래프 A의 단계마다 한 줄을 체크포인트에 더한다. A3 계획 순서, A4 부모 선택, A6 감독 판단(회차마다), A7 에이전트 단계와 부모 선택, A8 재검사 결과(`ok`·`menu_issue`·`needs_confirmation`·보류 사유), A9 부모 승인·거절과 최종 재검사 결과다. 형식은 `{point, agent, step, choice, reason, source, elapsed_ms, …}`이고 `source`는 `ai`·`rule`·`rule_fallback`·`failed`·`code`·`parent` 중 하나다. 메뉴 이름과 판단만 남기고 가구·사용자 ID는 넣지 않는다. `agent`는 그 판단을 실제로 한 주체다. 에이전트 호출이 실패해 R3 순서로 돌아가거나(`fallback`) 선택지가 1개 이하라 조율을 건너뛰는(`skip`) 줄은 감독이 아니라 코드 안전장치가 한 일이므로 `agent: code`로 남긴다. 기존 `supervisor_decisions`·`planner_decisions`는 그대로 둔다. `agent_messages`와 `supervisor_decisions`·`planner_decisions`(이유 문구 포함)는 모두 API 응답에 내보내지 않는다.
  - **감독 AI(#328, 2026-12-09 PM 결정, 기본값 끔):** `ONEEAT_SUPERVISOR_AI=on`이면 위 순서 대신 감독 AI가 코드가 나열한 행동 중 하나를 고른다. 선택지는 사진 품질이 `ok`이고 합산 횟수가 남았으며 힌트·이슈 재촬영이 하나 이상 있을 때만 생긴다: Vision 힌트가 있는 `uncertain` 재료의 칸 재촬영, 미확인 재료가 남았을 때 위치가 있는 사진 이슈 영역 재촬영, 위 순서(규칙)가 고른 재촬영(위치 없는 첫 사진 이슈 포함), 한 탭 질문(`final: false`). 규칙의 선택은 항상 선택지에 들어간다(#334 R3 리뷰). 재촬영 위치는 Vision 힌트·이슈에서만 오며 #322 치즈 보정 재료는 힌트가 비워져 질문으로만 간다. 합산 상한·최종 묶음 질문·`vision_unavailable`·`photo_unavailable`·품질 불량 분기, 합산 횟수 계산, `pending_input.reason`(#327)은 스위치와 관계없이 코드 규칙 그대로다. 호출은 판단 지점당 1회, 재시도 없음, 호출 전체 8초 제한(소켓 단계별 제한과 별도)·출력 512토큰이며 실패하면 위 순서 결과를 쓴다. 판단마다 `supervisor_decisions`(체크포인트)와 Worker 로그에 `source: ai | rule | rule_fallback`과 규칙 판단을 남기고, AI 이유 문구는 화면에 내보내지 않는다(R4 확인 전).
  - 상한(확정, 2026-11-26 기획서 수정본 13쪽): 재촬영·사진 질문 **합산 최대 2회**. 상한에 도달하면 남은 재료를 한 번의 `confirm_ingredients`로 묻고, 이 확인은 합산에서 제외한다(안 보이는 재료를 확인 없이 '없음'으로 확정하지 않기 위함). Vision 스키마 실패 재호출 1회도 이 횟수에 넣지 않는다.
  - **부모가 고칠 수 없는 실패(R2 결정, #244 리뷰, 2026-12-03):** R6 Tool의 `vision_unavailable`(Vision 미설정, 동의·문구 버전 불일치, 조회 실패, 공급자 장애·거부, 형식 오류 2회)은 재촬영 없이 바로 최종 `confirm_ingredients`로 묻는다(합산 미포함, `final: true`, `reason: "vision_unavailable"`). `photo_unavailable`(사진 없음·이 가구의 저장 완료 사진 아님)은 아직 재촬영을 쓰지 않았으면 전체 재촬영 1회를 요청하고, 이유와 관계없이 합산 횟수를 한 번이라도 쓴 뒤라면(예: 흐린 사진으로 재촬영한 뒤 `photo_unavailable`) 바로 최종 질문으로 간다(`reason: "photo_unavailable"`, #245 R6 리뷰). 여기서 합산 횟수(`fridge_rounds`)는 재촬영과 상한 이전의 사진 질문을 함께 센 값이다. 흐림·어두움·얼굴 감지 같은 사진 문제는 기존대로 재촬영(합산 최대 2회)이다. `confirm_ingredients` 대기는 이 두 사유일 때만 `reason`을 싣고, 일반 질문에는 없다. **합산 2회를 이미 쓴 상태에서 두 사유가 나와도** 최종 질문에 같은 `reason`을 싣는다(#245 R6 리뷰, 흐림 등 일반 사유는 싣지 않음). 최종 질문이므로 `confirmation_budget_exhausted: true`로 R3에 넘긴다.
  - R3 전달(확정): Vision `confirmed` → `presence: true`, `uncertain`·`not_seen` → `presence: null`, `presence_reason = reason`. 부모 응답 `present: true|false`가 `presence`를 확정한다.
  - **'모르겠어요' 처리 — 2026-11-24 R3 답(PR #40, 제안):** 유무 응답은 있어요/없어요 두 선택만 받는다(02 도메인규칙 1절 2번). `present: null`(모름)은 받지 않는다.
    - '모르겠어요'는 최종 응답이 아니라 **확인 위치 안내**다. 서버는 `pending_payload`의 재료별 항목에 현재 사진의 `retake_hint`(`fridge_zone`·`frame_region`)를 넣고, 앱(R4)이 서버 호출 없이 "야채칸을 확인해 주세요"처럼 안내한다. 부모가 직접 보고 있어요/없어요를 고르면 그때 `present`를 확정한다.
    - 힌트가 없는 재료(`not_seen`은 힌트가 항상 `null`)는 재료명을 넣어 "냉장고에 브로콜리가 있는지 직접 확인해 주세요"처럼 안내한다(R3 동의, 문구는 R4 확인). 같은 화면에서 "이 재료 없이 추천받기"를 고를 수 있다.
    - 바로 확인하기 어려우면 부모가 **"이 재료 없이 추천받기"**(`without: true`)를 고른다. R2는 이 재료 ID를 모아 A7 Tool에 **`without_ingredient_ids`**로 넘긴다. R3는 `presence: null`을 유지한 채 그 재료를 쓰는 메뉴와 장보기 후보에서 제외한다(`없어요` 재료와 다름). '없음'으로 기록하지 않는다.
    - **A7 대체 메뉴의 재료 확인(R3 답):** 대체 메뉴를 고른 뒤 그 메뉴의 재료 중 유무가 정해지지 않은 것만 `confirm_ingredients` 한 화면으로 묻는다. 이미 확인한 재료는 재사용하고 A5 사진 요청으로 돌아가지 않는다. 새로 '없어요'나 "이 재료 없이"가 나오면 그 조건으로 A7에서 다시 대안을 찾는다.
    - **확인 기회 소진(R3 답):** 상한 밖 최종 묶음 질문까지 썼으면 R2가 A7에 `confirmation_budget_exhausted: true`를 넘긴다. R3는 보유가 이미 확인된 재료만으로 만들 수 있는 대체 메뉴만 반환하고, 없으면 `held(no_safe_menu)`로 보류한다. R2 구현(제안): A7 뒤 재확인 질문도 최종 질문으로 세어, 두 번째 A7부터는 확인된 재료만 쓰므로 흐름이 반드시 끝난다.
    - A8은 **선택한 메뉴의 재료 유무가 모두 `true`/`false`로 확인됐을 때만** 시작한다. `without` 재료는 선택한 메뉴에 없으므로 A8 조건에 들지 않는다.
    - **A8 진입 조건(R6 #42 리뷰):** A5\~A6 루프(`fridge_check`) 결과의 `unresolved_ingredient_ids == []`일 때만 A8로 간다. 결과 `status`가 `approved`여도 이 목록이 비어 있지 않으면(확인 기회를 다 쓴 뒤 미확인 재료가 남음) A8로 가지 않고 A7(`confirmation_budget_exhausted: true`)으로 보내며, 확인된 재료만으로 만들 메뉴가 없으면 `held(no_safe_menu)`로 끝낸다.
    - 이전 촬영의 확인 위치·시각을 저장해 안내에 쓰는 것은 후속 논의다.
    - 앞서 검토한 선택지 (a) 모름 불허, (b) 재질문 후 `held`(R6 제안), (c) A7 대안 중 R3 안은 (a)에 '위치 안내'와 '이 재료 없이 추천받기'를 더한 형태다.
- A10 후속 선택은 대기 종류가 아니다(확정: 2026-11-30 R2 결정·2안, R6 동의 #143). 장보기·오븐은 A9 `approved` 결과(`plan_id`, `to_buy`)를 받아 R6 API가 처리한다(5절).

**A7 감독 검토 입력(#328).** 서버가 후보별 주간 최다 식품군 여부(`week_most_eaten`, 동률 포함)와 오늘 점심 겹침 여부(`same_as_lunch`, 고른 메뉴와 남은 메뉴 모두. 감독은 점심 겹침이 새로 생기는 메뉴로는 다시 고르게 하지 않는다), 현재 선택 대비 주간 기록이 적은지(`week_less_than_picked`), 확인 질문 수 차이(`questions_more_than_picked`)를 계산한다. 주간 집계에서 이미 포함된 오늘 점심은 한 번 빼고, 근거가 없는 비교값은 `null`로 보낸다.

### B 식후 기록 · C 급식 등록

| `pending_type` | 그래프 지점 | 응답 `data` | 응답 가능 역할 |
| --- | --- | --- | --- |
| `confirm_meal` | B1 식후 한 탭 | `{"ate": bool}` | 부모·구성원 (2026-11-27 R2가 R5 대행 결정, #87) |
| `submit_plate_image` | B2 선택 접시 사진·재촬영 | `{"image_id"}`, 건너뛰기는 `{"image_id": null}` | 부모·구성원 (2026-11-27 R2가 R5 대행 결정, #87) |
| `confirm_taste` | B5 맛봄 확인 | `{"tasted_knowingly": bool}` — 아이가 알고 자발적으로 맛봤는지. 대기 데이터 `plate_state`는 참고값 `unchanged`·`reduced`·`almost_none`·`indeterminate`(R1 값, #153) 또는 `null`(사진 없음) | 부모 (구성원 불가, 2026-11-27 R2 결정, #87) |
| `submit_schedule_image` | C3 식단표 사진·재촬영(제안) | `{"image_id"}` | 부모 |
| `confirm_schedule_cells` | C6 NEIS·식단표 공통 부모 확인 | 제안(2026-11-26 R2, R3·R6 #65 답 반영): `{"period": {"year", "month"}, "cells": [{"cell_id"?, "date": "YYYY-MM-DD", "meal": "lunch" \| "dinner" \| "snack" \| "am_snack" \| "pm_snack", "menus": [{"name", "allergy_numbers": [int] \| null}], "confirmed_empty"?: true}], "ranges": [{"issue_id", "resolved": true}]}`. 메뉴가 여럿일 수 있고, 알레르기 번호가 없으면 `null`(미확인). 부모가 '없음'으로 확인한 칸은 `menus: []`와 `confirmed_empty: true`. 질문한 칸(`cell_id`)과 잘린 범위(`issue_id`)를 모두 답해야 확인 완료 | 부모 |

- **C 급식 확인(제안):** C6 대기 데이터에는 NEIS 또는 R1 출력에서 만든 칸 목록과 함께 `needs_review` 칸(`cell_id`), 기간 불명(`period_unknown`), 잘린 범위(`cropped` 영역마다 `issue_id`, R6·CodeRabbit #65)를 따로 싣는다. 부모가 직접 입력한 칸도 같은 형식으로 받는다. 서버가 발급한 `issue_id`는 같은 대기 요청을 재전송해도 유지한다. `ranges`에는 현재 대기에 있는 각 `issue_id`의 확인 결과가 정확히 한 번 들어가야 한다. runner와 R6 `validate_answer`는 중복 ID, 현재 대기에 없는 ID, 누락 또는 `resolved: true`로 확인되지 않은 범위를 검사한다. 형식이 유효해도 질문한 칸이나 범위가 미확인으로 남으면 C7로 이동하지 않고 `held(needs_confirmation)`로 종료한다(R1 계약 "보완 확인 전 미확인 유지").
- `confirm_meal`에 기한 내 응답이 없으면 '먹지 않음'이 아니라 미확인으로 남기고 집계에서 제외한다. R6 만료 처리가 같은 트랜잭션에서 그날 `record_key` 행이 없을 때만 `unconfirmed`를 쓴다. 기한은 다음 날 12:00(KST), 알림은 홈 카드(푸시 범위 밖)로 제안(R6, #87).
- **B2·B5 기한 초과(제안, R6 #87 요청·R2 수용):** `ate: true`를 받은 뒤 `submit_plate_image`·`confirm_taste`에서 기한이 지나면 `expired`가 아니라 이미 받은 `ate: true`로 기록(사진 없음, `tasted_knowingly: null`)하고 `done`(`result_status=approved`)으로 끝낸다.
- **B 흐름(제안, 2026-11-27 R2, 노드 세부는 04 6-4절):** `confirm_meal`이 `false`면 `confirm_taste`를 묻지 않고 `not_eaten`으로 기록한다. `submit_plate_image`는 재촬영을 포함해 최대 3번(처음 1번 + 재촬영 2번) 대기하고, 넘으면 사진 없이 다음으로 간다(보류 아님). 업로드 API가 품질·얼굴 검사를 통과한 사진에만 `image_id`를 주므로 얼굴 사진은 저장·Vision 호출 전에 거부된다. B3 `check_plate_photo`는 이중 확인이며, 걸리면 바로 삭제하고 Vision을 부르지 않는다(R6 #87). `confirm_taste`는 `ate: true`이고 승인된 계획에 도전 채소가 있을 때만 대기한다.

## 7. 결과 `result_status` — 2026-11-21 R2 수용, 2026-11-24 변경분은 제안(R2 확인 후 합의로 전환)

| 값 | 의미 |
| --- | --- |
| `approved` | A: 부모 승인으로 메뉴 확정 / B·C: 기록·저장 완료 / D: 리포트 생성 완료 |
| `substitute` | A4a: 부모가 최종 승인한 대체 상품. `accepted: true`, `product`, `menu.name`, 검수된 `food_groups`, `challenge_vegetable: null`을 반환한다. R6가 승인 저장 시 `plan_id`를 발급하면 B를 시작할 수 있다(#101·#111). 선택 또는 승인에서 거절하면 `rejected`다. |
| `rejected` | 부모 거절 |
| `held` | 보류. `result.reason`에 사유 |

`held` 사유(2026-11-24 변경분은 제안): `validation_failed`(검증 실패, 아래 설명), `no_candidate`(사전 검증 통과 후보 0개. `rank_menus`가 후보 생성과 반려를 한 번에 처리하므로 같은 입력으로 다시 호출하지 않는다, 2026-11-26 기획서 수정본 13쪽), `alternative_declined`(없는 재료의 대안 거절), `needs_confirmation`(성분·알레르기 또는 급식 등록의 기간·칸·잘린 범위가 미확인), `no_safe_menu`(확인 기회를 모두 쓴 뒤 보유가 확인된 재료만으로 만들 수 있는 대체 메뉴가 없음, R3 제안·6절), `schedule_unreadable`(C 식단표 사진을 재촬영 2회 뒤에도 판독할 수 없음. 저장할 행이 없으므로 이 작업의 사진을 바로 삭제, 2026-11-26 R6 #65 답), `schedule_reader_unavailable`(C에서 ‘급식 없음’ 확인 행을 처리할 수 없는 배포 환경. 저장 없이 보류로 종료하고 호환 버전 배포 후 새 등록 안내. 원본 사진 삭제는 04 설계 6-5절), `next_step_not_built`(초안 기간 전용: 그래프 A의 A4a 대체 상품이 아직 없어 그 지점에서 멈춤. `result.next_step`에 다음 노드를 담고 `approved`는 반환하지 않는다. A4a가 들어오면 삭제. A8·A9는 2026-11-26 구현, A10은 A9 `approved` 결과의 `to_buy`로 넘긴다. R6는 그 전까지 운영 서버에서 `ONEEAT_JOB_READER=mysql`과 Tool 팩토리를 켜지 않는다, 2026-11-26 R6 #59 리뷰). NEIS 실패로 급식 정보가 없는 경우는 보류 사유가 아니며 '급식 정보 없음'으로 계속 진행한다.

- `validation_failed`는 별도 대기 지점 없이 종료한다. `held`의 `validation_failed` 사유로 `result.details`에 실패 사유와 확인할 조건(검증 결과의 `issues`)을 담아 보호자에게 보여준다. 보호자는 조건을 수정한 뒤 **새 작업**을 시작한다.
  - 예외(제안, 2026-11-30 R6 #121): A9의 `menu_name_missing`(마지막 재검사와 선택한 메뉴 모두에 이름이 없음)은 부모가 조건을 고쳐도 풀리지 않는 **메뉴 데이터 문제**다. 화면은 "메뉴 정보를 확인하고 있어요"처럼 안내하고 조건 수정을 요청하지 않으며, R3·R5 메뉴 검수 대상으로 기록한다.
- **공개 형식(확정, R6 #231 `5f0336e`, `app/jobs/status.py`):** 원장 `result`는 그대로 두고 조회·재개 응답만 거른다. 모든 역할에서 `confirmed_by`를 뺀다. `details.issues`는 항목마다 `code`·`message`와 `target.ingredient_id`만 남기며, 부모는 R3 `message`를 그대로 받는다. 부모가 아닌 구성원은 알레르기 관련 값(`allergen`·`allergens`·`member_alias`)을 받지 않는다. `issues`·`rejected_codes`는 공개 가능 사유(`appliance_unavailable`·`challenge_unavailable`·`meal_overlap`·`menu_unavailable`)만 고정 문구로, `needs_confirmation`·`checks`는 성분표 확인 항목(`label_unchecked`의 `type`·`ingredient_id`·`product_id`·`label_hash`·`allowed`)만 받는다.

- **A4a 보류:** 제휴 동의가 없거나 후보·최신 상품을 찾을 수 없으면 `no_substitute`, 성분표가 바뀌거나 확인이 필요하면 `needs_confirmation`, 최신 조건과 충돌하면 `validation_failed`로 종료한다. 선택과 최종 승인 응답 후에 상품 ID로 현재 원본과 제휴 동의를 다시 확인한다. 비교에 쓰는 해시는 그래프가 기록한 값이다.
- **C NEIS 조회 종료(`school_meal`):** 조회 성공 응답(`ok`)에 행이 없으면 결과는 `status: approved`, `lookup_status: no_data`다. 조회 실패(`unavailable`)와 부모 확인 저장값 대체 조회(`cached`)는 각 상태를 그대로 전달한다. 세 경우 모두 부모 확인 대기와 새 급식 저장 없이 종료한다. 행이 있는 정상 조회는 C6 부모 확인으로 이어진다.
- **C 급식 등록 결과(`school_meal`, 2026-12-01 R2·R6 결정 #100, 구현 #164·#165):** `approved` 결과의 `saved_count`는 **이번 작업이 실제로 추가하거나 최신 확인으로 교체한 급식 행 수**다. 같은 기관·날짜·끼니에 더 최신(또는 같은 시각) 부모 확인이 이미 저장돼 건너뛴 행은 세지 않는다. 같은 작업의 재실행은 처음 확정한 수를 돌려준다. 마이그레이션 012 이전에 저장한 작업은 재실행 시 기본값 0을 돌려준다. **0이어도 `status: approved`**이며, 화면(R4)은 "이번 요청으로 변경된 급식이 없어요"로 안내한다. 저장 Tool이 `0`~요청 행 수 범위의 정수가 아닌 값을 돌려주면 그래프는 작업을 `failed`로 끝낸다(저장은 이미 커밋된 뒤이므로, R6 #95 어댑터는 Tool 반환값을 그대로 넘긴다). `cleanup_pending_image_ids`는 작업 종료 시점의 식단표 원본 정리 대상 ID다. 예약된 경우 `cleanup_status: queued`를 함께 반환한다. 실제 삭제와 재시도는 API 서버의 사진 정리 작업이 수행한다.
- **재고 사진 등록(`stock_scan`, R6 구현, #329):** 노드 `scan` 하나다. 입력은 `image_id`이고 OpenCV 품질·얼굴 검사 → Vision 재료 이름 목록 → JSON 검증 → 시드 사전 이름 매핑(정확 일치, 복수 ID는 부모 선택, #352) 후 `result`(`ok`·`retake`·`unavailable`)로 끝난다. 중단·재개가 없고 재고를 쓰지 않는다. 시작 API는 `ONEEAT_STOCK_SCAN=on`일 때만 열린다(기본값 끔). 저장은 부모가 화면에서 고른 재료만 재고 `PUT`으로 한다. A5 사진 결과를 재고에 저장할지 묻는 단계는 포함하지 않는다(PM 결정 필요).
- **저녁 추천 메뉴 범위(`ONEEAT_DINNER_REVIEWED_MENUS`, 기본값 끔, PM 2026-12-11, #375):** 켜면 A1 `rank_menus`·월간 계획·도전 채소가 최신 `verified`에 더해 팀 데이터 검수가 끝난 메인 메뉴(식품안전나라 변환 포함)를 후보로 쓴다. A7·A8·A9 재검사와 '처음 목록으로' 복원도 같은 자격 판정을 쓴다. 가족 `required_exclusions`가 있으면 변환 메뉴는 후보에서 빠지고 재검사에서 `menu_unavailable`이다. 변환 메인 메뉴에는 시드의 '접시에 따로 놓기' 도전 채소(브로콜리·당근·파프리카·애호박) 공통 옵션이 붙는다(메뉴에 그 채소가 있으면 제외). 반찬과 검수 기록 없는 메뉴는 제외하고, 후보 통과·보류·1회 호출·알레르기·라벨 확인 규칙은 같다. 메뉴의 `status`는 바꾸지 않는다. A4 `choose_menu` 선택지와 A7 대체 메뉴는 `cooking_confirmed`(`verified`면 `true`, 스위치 없이도 항상 실림)로 '조리 확인 전'을 구분한다.
- **추천 재고 반영(`ONEEAT_STOCK_RANKING`, 기본값 끔, #329·#351):** 켜면 A3 `propose_candidates`가 최근 부모 확인 재고를 `rank_menus(stock=…)`에 넘기고 `ranking_stock_count`(체크포인트)에 반영 행 수를 남긴다. 후보 통과·보류·1회 호출 규칙은 같다.
- **여러 가정의 맛봄 비율 반영(`challenge_success`, #309):** A1이 "도전 채소 맛봄 기록을 추천에 활용하기"(`product_improvement`)에 동의한 가구의 집계 비율을 한 번 읽어 체크포인트에 저장하고, A3 `rank_menus(challenge_success=…)`에 넘긴다. 답한 가구가 5곳(가설) 미만이면 빈 목록이며 순서가 바뀌지 않는다. 후보 통과·보류·1회 호출 규칙은 같다.
- **D 월간 리포트(`monthly_report`, 확정, 설계 #142, 구현 #293):**
  - **시작 입력:** `child_id`(별칭 ID), `month`(`YYYY-MM`), `as_of`(선택, `YYYY-MM-DD`). **`as_of`는 서버만 정한다**(요청 본문에 와도 쓰지 않음, R6 #117). 이번 달(KST)이면 오늘(KST), 지난 달이면 넣지 않는다. 다음 달 이후는 API가 `422`로 거절하고, 그래프도 `as_of`가 대상 월 시작보다 앞이면 `failed`로 끝낸다(빈 '0일 리포트' 방지).
  - **결과(`approved`):** `month`, `end_date`(집계 마지막 날, 화면 "○일까지 기준"), `complete`(한 달 전체 집계면 `true`), `basis: "recorded_meals"`, `data_source`(`mock`·`stored`·`null`, `mock`이면 "가상 30일 데이터"), `school_lunch`·`dinner`·`tastes`·`taste_total`·`conflicts`·`weeks`(R3 `monthly_report`), `next_month_menus`, `next_month_note`(빈 이유: `allergy_unconfirmed`·`no_reviewed_menu`·`needs_confirmation`·`excluded`, 메뉴가 있으면 `null`), `next_month_held`(`{"needs_confirmation", "excluded"}` 메뉴 수), `auto_send: false`.
  - **가상 30일 입력(#103·#117):** `load_report_data`는 대상 월 1일부터 최대 30일까지 합성 패턴을 적용한다. 31일은 합성 기록에 포함되지 않고, 30일 미만인 달은 말일까지 쓴다. 합성 급식은 `build_school_meal`, 합성 저녁은 `build_meal_record`로 변환하며, 미확인 끼니는 집계에서 제외한다.
  - **Tool 반환:** `school_meals`, `dinners`, `school_source_id: "demo:monthly-report"`, `recent_menu_ids: []`, `data_source: "mock"`. 실제 가족의 급식·식후 기록·알레르기를 읽지 않는다. 가족 조건을 제공하지 않아 다음 달 메뉴는 `allergy_unconfirmed`로 보류한다.
  - **실행:** 대기 지점이 없다. 정상 실행은 `queued → running → done`, 오류는 `failed`로 끝난다.
  - **작업 재사용:** 작업은 가구·아이·월마다 하나다(`monthly_report_job`의 기본 키). 같은 요청은 진행 중이거나 완료된 작업 ID를 돌려주고, 기존 작업이 `failed`일 때만 새 작업을 만들어 연결을 바꾼다. 이 중복 방지는 8절의 요청 키 없이 동작한다.
  - **집계 기준일:** 새 작업을 만들 때만 서버가 `as_of`를 정한다. 완료된 리포트는 다시 요청해도 기준일이 바뀌지 않으므로, 이번 달 리포트를 월초에 만들면 월말에도 그날까지의 결과가 나온다. 시연에는 종료된 달을 사용한다.
  - **조회 권한:** 부모만 리포트를 만들고 조회한다. 일반 작업 목록·상세에서도 구성원에게는 D 작업을 보여 주지 않는다(상세는 `404 JOB_NOT_FOUND`).

## 8. 작업 ID와 멱등성 — 제안

- 작업 ID: UUID v4, `agent_job.id = thread_id`.
- **요청 키:** 앱이 버튼을 누를 때 UUID를 만들어 `Idempotency-Key` 헤더로 보낸다. 재전송은 같은 값이다.
- **작업 키:** 서버가 `{job_id}:{동작}:{대상}` 형식으로 만든다(예: `…:meal_record`, `…:taste_record`, `…:shopping_add:{ingredient_id}`).
- `idempotency_record`
  - 키 범위는 사용자·가구·경로로 묶는다(08 공통 규칙). 같은 키·같은 입력은 원래 결과를, 입력이 다르면 `409`를 반환한다.
  - `request_hash`, `result`(JSON), `created_at`을 저장하고 7일 보관한다.
- 식후 기록·맛봄 기록·장보기 추가·리포트 생성은 7일 뒤에도 중복되면 안 된다. 업무 테이블에 `UNIQUE(plan_id, 동작)`·`UNIQUE(household_id, 아이 ID, 날짜, 끼니)`(아이가 둘 이상인 가구, 제안) 같은 영구 제약을 함께 둔다. 단, 식후 기록은 늦은 정정을 같은 계획의 **새 B 작업**으로 처리하므로 `UNIQUE(plan_id, 동작)`을 적용하지 않는다. `record_key`(가구·아이·날짜·저녁) 한 행만 두고, 같은 작업의 재실행은 그대로 두며 다른 작업의 정정은 `revision`을 올려 갱신한다(R6 #87).

## 9. 미결 사항

2026-11-21 합의에 따라 원장에 `queued`를 두고 Worker가 인수하면 `running`으로 전환한다. 만료된 작업은 재개 요청에 `409`를 반환하고 새 작업 시작을 안내한다. 성분 확인 후 재검증은 1회로 제한하고 미해결 항목이 있으면 보류하는 안은 **제안**이며 R3 확인이 필요하다. `validation_failed`는 별도 대기 지점 없이 종료한다(7절). 11월 24일 그래프에 맞춘 성분 응답 형식과 `held` 사유 변경은 아직 제안이다.


1. `queued`·`resuming`의 큐 등록 실패 복구 기준과 시간 기준·방식(5절 재개 규칙 4)
2. `resolve_ingredients`의 응답 형식 및 근거 필드: 2026-11-26 #60에서 확정(6절, `product_id`·`proof_id`). 불일치·미매핑 입력 형식은 R3·R6 합의 남음
3. 체크포인트 삭제·보존 기간
4. 구성원(`member`)의 응답 권한 범위(사진 제출·식후 한 탭·맛봄 확인)
5. ~~`choose_followups`의 위치~~ → 그래프 밖 별도 API로 정함(확정: 2026-11-30 R2 결정·2안, R6 동의 #143). 장보기·예열 API 경로는 R6가 08 명세에 정한다
6. B 식후 확인 기한·알림 시각과 채널
7. ~~D 리포트 작업 원장과 가상 30일 데이터 형식~~ → 7절 D에 반영(#89·#103·#117).
8. 승인 강제 설정(CODEOWNERS·브랜치 보호)

## 10. 현재 코드와의 차이

`backend/app/graphs/`의 1주차 코드는 이 계약과 2026-11-24 기획서 이전(재고·허용 조합·통합 준비표 기준)에 작성됐다. 합의 후 다음을 맞춘다.

> 2026-11-26 반영: 예전 그래프는 #60에서, R3 `R3DinnerTools`(허용 조합 검색·준비표 Tool)는 R3 정리 PR에서 삭제했다. 아래 Tool 인터페이스 항목은 `R3MenuTools`로 교체 완료([planning_tools](planning_tools.md) 8절).

- 그래프 흐름: 재고 확인 → 허용 조합 검색 → 조건 변경 → 준비표 구성을 **조회 → 후보·사전 검증(Tool 1회) → 메뉴 선택 → 필요 재료 확인 → (대안) → 재검사 → 승인 → 후속 선택**으로 변경(04 6-3절)
- Tool 인터페이스: `search_allowed_combinations`·`suggest_condition_changes`·`apply_condition_change`·`compose_plan`을 단골 메뉴 검색·후보 생성·사전 검증·부족량 계산 Tool로 교체. `recognize_fridge`는 재고 후보 대신 필요 재료별 `confirmed`/`uncertain`/`not_seen` 반환([fridge_vision](fridge_vision.md), `not_seen`은 '없음'이 아님)
- **반영(#293):** `GraphName`의 `monthly_report`를 Worker Tool과 월간 리포트 API에 연결했다
- `resolve_ingredients`: `basis` 필수·`unresolved`·서버 부여 `confirmed_by`·`confirmed_at`·재검증 1회 상한 유지(PR #30 코드와 일치, 제안)
- **반영(2026-12-07, #284):** 재개 거절에서 `DEADLINE_PASSED`와 `VERSION_CONFLICT`를 구분한다(5절 재개 규칙 3)
- PR #30에서 `queued`·`resuming`·`expired`와 `done` 및 `result_status` 분리를 반영했다. 기존 성분 확인은 사용자 ID·시각·근거를 기록하며, 부분 확인 후 보류 결과에도 확인 기록을 보존한다
- **반영(2026-11-24):** 확인 종류 `photo`→`submit_fridge_image`, `condition_choice`→`choose_alternative`, `guardian_approval`→`approve_plan`, 역할 `guardian`→`parent`·`caregiver`→`member`. `member`는 9절 4번 합의 전까지 어떤 확인에도 응답할 수 없다. 대안 거절은 `{"option_id": null}`만 허용하고, 선택지에 없는 값은 선점 전에 `422`로 거부한다
- **반영(2026-11-24, A5\~A6):** `backend/app/graphs/fridge_check.py`에 A5\~A6 루프를 단독 그래프로 구현했다. fridge_vision 출력을 받는 `recognize_ingredients`, 분기 `decide()`, 합산 상한 2회와 상한 밖 최종 묶음 질문, `confirm_ingredients`(`items`, `present` 또는 `without`, 확인자 ID 필수), A7 뒤 사진 없는 재확인, R3 전달(`presence`·`presence_reason`·`without_ingredient_ids`·`confirmation_budget_exhausted`).
- **반영(2026-11-26):** 예전 그래프(`dinner_plan.py`)와 `inventory_confirm`·재고 수량 입력을 삭제했다. Worker는 그래프 레지스트리(`graphs/registry.py`)로 그래프 A를 실행한다.
- **반영(2026-11-26, A8·A9):** runner의 `resolve_ingredients` 응답 검사를 6절 형식(`items`·`resolution`·`basis`·`product_id`·`proof_id`, 항목별 `allowed` 안에서만)으로 바꿨다. 그래프 A에 A8 재검사(`recheck_plan`, 최신 `current_product_ids`)·성분 확인 1회·A9 승인 시 최신 조건 재검사를 넣었다. A9 `approved` 결과에 A10용 `to_buy`를 담는다
- **반영(2026-11-27, A9 → 그래프 B 시작 입력, R3 #91):** A9 `approved` 결과에 마지막 재검사(`recheck_plan`)의 `menu.name`·`challenge_vegetable`·`food_groups`를 싣는다. `challenge_vegetable`은 R3가 이 메뉴에 도전 옵션으로 실제 넣었을 때만 값이 있고, 비었거나 형식이 틀리면 `null`이다. `food_groups`는 글자 값만 중복 없이 남기고 모르면 `[]`다(추측 없음). `challenge_guide`(2026-12-11, #375)는 `challenge_vegetable`이 있을 때만 그 도전 옵션의 `form`·`prep`·`serve` 중 글자 값을 싣고, 없거나 형식이 틀리면 `null`이다. 이름은 R3 값이 없으면 선택한 메뉴 이름을 쓴다. `plan_id`는 R6가 승인 저장 때 붙이고, B 시작 입력은 서버가 저장된 계획에서 만든다(R6 #87 제안). 이름이 끝내 없으면 승인하지 않고 `held(validation_failed)`, `details.issues`에 `menu_name_missing`(데이터 문제, 7절, R6 #121).
- **반영(2026-12-01, A8·A9 인원수, #181, R6 #180 동의):** A7·A8(성분 확인 뒤 재검사 포함)은 최신 알레르기와 함께 가구 프로필의 최신 인원수(`servings`)로 계산하고, 프로필에 인원 정보가 없으면 R3 기본값을 쓴다. A9 승인 재검사의 `basis_servings`가 승인 화면과 다르면 승인하지 않고 갱신한 계획으로 `approve_plan`을 다시 띄운다(`servings_changed: true`). 부모가 본 분량·`to_buy`와 다른 계획은 `approved`가 되지 않는다. R4는 `servings_changed`일 때 "가족 인원이 바뀌어 분량을 다시 계산했어요"처럼 이유를 안내한다(문구는 R4·R5).
- **남음:** A4a 대체 상품(#124), A10 장보기·오븐 API 연결(R6 #112·#113, 그래프 밖), 불일치·미매핑 코드 입력 형식(R3·R6)
- 메모리 원장 → MySQL `agent_job`. 원자적 선점(`claim_waiting`)·최초 생성(`create_if_absent`)·상태·버전 조건 저장(`update_if`)은 메모리 원장에 구현돼 있으며 조건부 UPDATE·INSERT로 옮긴다


## 11. PR #52 후속: PM 결정과 제품 라벨 입력 제안 (2026-11-26)

**확정 기획(PM 최지훈):** 제품이 지정되지 않은 재료는 A8에서 필요할 때 제품 선택·실제 표시 확인을 요청한다. 미선택은 `label_unchecked`로 보류한다. 단골 설정의 제품 등록은 필수가 아니다. 등록 알레르기와 겹치는 혼입 우려는 실제 함유와 분리하여 부모에게 명시하고 확인 근거를 기록한 뒤 재검사한다. 무응답·미확인은 보류한다. **실제 함유(`allergen_hit`)는 부모 확인으로 해제할 수 없다.** 혼입 우려 확인을 기존 `label_checked_ok`에 자동 대응시키지 않는다. 응답 필드·증빙·재개 검사는 R2·R3·R6 합의 후 구현한다.

**R3·R6 협의, 구현 계약 검증 필요:** R6는 원문·파싱 값·출처를 전달하고 R3는 번호·플래그·원재료 근거를 대조하여 `issues`와 `needs_confirmation`을 분류한다. `source_flagged_allergens`만으로 판정하지 않는다. 원재료 직접 근거가 등록 알레르기와 일치하면 `allergen_hit`로 제외하고, 불명확한 원재료는 부모 확인 대상으로 둔다. 알레르기 번호 파싱 실패·빈 원문은 `null`, 의미 미확인 코드는 `sfic:cd20`처럼 보존한다. 빈 값은 없음이 아니다.

제안 필드와 제품 ID·내용 해시, 원재료 근거 범위 및 남은 문제는 [배치 README](../../data/allergy/2026-11-26/README.md)에 기록했다. 부모 확인 기록을 `product_id + label_hash`에 묶는 안은 R6 운영 직렬화·증빙 검증 합의가 필요하다. SFIC 이용 허락 확인 전에는 Mock을 사용한다. 기획서 22쪽 후속 개정을 함께 적용하며, 6절과 9절의 미합의 계약은 이번 기획 결정만으로 구현 완료가 되지 않는다.


### PM 결정 출처

2026-11-26 Codex 프로젝트 대화에서 R5·PM 최지훈이 직접 선택한 답변: **“A8에서 필요할 때 선택 + 혼입 우려 부모 확인”**. [데이터 배치 README의 PM 결정 절](../../data/allergy/2026-11-26/README.md#pm-결정-2026-11-26)에 해당 대화 결정을 기록했다. 따라서 두 항목은 PM 결정이며, 결정 이전 R3·R6 댓글의 대기 상태와 구분한다. GitHub 별도 승인이나 앱 구현 완료를 뜻하지 않는다. 실제 함유(`allergen_hit`)를 부모 확인으로 해제할 수 없다는 원칙은 유지한다.

### PR #52 후속 합의와 검증 상태

2026-11-26 R3 댓글(issuecomment-7184413618)에서 R6 입력 제안 수용을 확인했다. 부모 확인은 현재 `product_id`와 `label_hash`가 **모두 같은 경우에만** 인정한다. `allergy_numbers: null`은 미확인이고 `[]`도 없음으로 확정하지 않는다. `unknown_components`는 출처 코드 그대로 보존한다. `shellfish`는 하위 등록(`oyster`, `abalone`, `mussel`)까지 제외 대조한다. 위는 역할·판정 방향 합의이며, 운영 해시 직렬화·증빙 검증·R3 입력 구현과 앱 연결은 별도 확인 필요다. PM이 정한 A8 제품 선택·혼입 우려 부모 확인은 유지한다.

기획서 21~22쪽은 생성 전 총수·ID 유일성·제외 대상 검사 및 실패 시 중단을 요구한다. 현재 생성기와 기존 회귀 검사 4개에는 동일 행 수를 유지한 중복 ID 등의 오류 주입 검증이 없으며, `checks_passed` 고정 기록 문제는 미수정이다(discussion_r4704667300). 문서 반영만으로 데이터 생성 검증 완료로 간주하지 않는다.

## 12. 그래프 C 부모 확인 결정 — #65 (2026-11-26)

**확정(PM 최지훈):** NEIS 결과도 C6 부모 확인을 거친 뒤 C7에서 확정 급식으로 저장한다. NEIS 조회 성공만으로 `confirmed: true`를 부여하지 않는다. 사진 경로와 동일하게 기관·기간·날짜·끼니·메뉴를 확인·수정하며, 미확인 초안은 추천·균형 집계에서 제외한다. 부모 확인은 제공 식단 등록 확인이며 실제 섭취·알레르기 없음의 확인이 아니다. 번호 누락은 확인 후에도 `null`로 유지한다.

확인 대기 시 MySQL에 작업 상태를 저장하고 Worker 태스크를 종료한다. 응답은 부모 권한·가구·상태 버전을 검사한 후 재개한다. NEIS 실패 시 부모가 확인한 동일 학교·날짜·끼니 저장값만 재사용하고, 없으면 '급식 정보 없음'으로 계속한다. 사진 원본 정리는 급식 저장과 같은 트랜잭션에서 예약하므로 저장 실패 시 원본이 유지된다. 재촬영 뒤에도 판독할 수 없어 보류한 작업은 급식 저장 없이 정리만 예약한다. 두 경로 모두 종료 시점의 정리 대상 ID를 `cleanup_pending_image_ids`에 남긴다. API 서버의 `cleanup_meal_photos`가 S3 삭제를 수행하고 일시 실패 시 재시도한다. 판독 불가 작업의 DB 예약이 재시도 뒤에도 실패하면 `held(schedule_unreadable)`과 정리 대상 ID를 보존하고 `cleanup_status: deferred`를 반환한다. 운영자가 해당 작업 ID로 예약을 다시 넣으면 예약과 같은 트랜잭션에서 결과를 `queued`로 갱신한다. 작업 상세 조회에서 같은 가구의 대상 원본이 모두 정리된 것을 확인하면 `cleanup_status: completed`와 빈 `cleanup_pending_image_ids`를 반환한다. 작업 버전과 급식 저장 결과는 유지한다.

**계약 확인 필요:** #65의 `submit_schedule_image`, 다중 메뉴·`confirmed_empty` 응답, 잘린 범위별 식별자와 응답 매칭, 변환 Tool 담당·보류 사유 코드는 R1·R2·R3·R6 합의 전이다. 미응답 범위를 확인 완료로 처리하지 않는 동작은 요구사항이며, 필드명이나 백엔드 구현이 이번 기획 수정으로 확정·완료되지는 않는다. 상세 흐름은 기획서 23쪽과 04 6-5절을 따른다.

## #125 도전 채소 정책 연결 (2026-12-02, PM 기획 확정·필드 계약 미확정)

[도전 정책](../planning-review/challenge-policy.md)·기획서 28~29쪽을 따른다. 검수 메뉴 없음·매핑 미검수·자유 입력 검수 대기는 선택·저장 불가다. 부모 확정 가구 공통 채소 1개를 A1에서 읽고 맛봄은 아이별 기록으로 분리한다. 당일 쉬기는 부모가 새 계획 시작 시 선택하는 안이며 저장된 2주 설정을 덮어쓰지 않는다. 쉬는 계획은 실제 challenge_vegetable이 없어 B 맛봄 질문을 만들지 않는다. 위는 기획 계약이며 새 요청 필드·저장 구조·그래프 밖 선택 상태·권한·버전·멱등성 스키마는 R2·R3·R6 합의 후 명세에 반영한다. 기존 동작이 이미 구현됐다는 뜻이 아니다.

### #220 R2 리뷰: 도전 상태와 저녁 작업 상태 구분

A1 dinner_conditions는 keep일 때만 저장 채소를 도전 조건에 반영한다. current_invalid·allergy_unconfirmed·no_current·invalid_start 등 keep 이외에는 도전만 멈추고 이번 저녁은 도전 없이 계속 진행하며 challenge_status를 choose_menu 화면으로 전달한다. 부모에게 재선택·확인을 안내하고 invalid_start는 저장값 복구 대상으로 둔다. 이 상태만으로 저녁 작업을 held로 종료하지 않는다. 별도 후보 0개·알레르기·미확인 성분 검증에 따른 보류·최종 승인 차단은 유지한다. 근거: #198 menu_choice.py dinner_conditions, #220 R2 리뷰.

### 당일 도전 쉬기 연결 (2026-12-03, R2·R6·R5 합의 #125, R6 #233)

- **요청(R6):** 저녁 계획 시작 본문의 선택 필드 `skip_challenge_today`(boolean). `true`는 해당 가구 부모만(일반 구성원 `403 FORBIDDEN`), 생략·`false`는 기본 요청이며 저장·요청 지문에서 뺀다. 같은 키에서 쉬기 값만 바꾸면 `409 IDEMPOTENCY_CONFLICT`, 쉬기로 새 계획을 시작할 때는 새 키를 쓴다.
- **전달(R6):** Worker가 작업의 `request_payload`에서 읽어 `load_menu_context` 최상위에 `preferences: {"skip_challenge_today": true}`로 넘긴다. A1과 A9 재조회 모두 같은 작업 값이다.
- **그래프 A(R2):** `dinner_conditions`는 `preferences.skip_challenge_today`가 정확히 `true`일 때만 쉬기로 본다. 저장 채소를 조건에 넣지 않고(`suggest_next_challenge`도 부르지 않음), `conditions.preferences.skip_challenge_today: true`로 R3에 넘기며, `challenge_status: {"status": "skipped"}`를 `choose_menu`에 싣는다. 후보는 한 번 계산하고, A9 승인 결과의 `challenge_vegetable`은 `null`이다. 가구의 2주 채소·시작일·이력은 바꾸지 않는다.
- **그래프 B:** 승인 결과에 `challenge_vegetable`이 없으므로 `confirm_taste`를 만들지 않고, 먹은 끼니는 `tasted_knowingly: null`로 기록한다. 쉬기를 고른 저녁 작업의 계획은 아래 #452 다시 읽기에서도 도전 채소를 채우지 않는다.
- **A9 대기 중 가구 채소 변경(R2 결정, #233 R6 리뷰 후속):** A9는 최신 가구 설정을 다시 읽되, 도전 채소가 A1에서 메뉴를 고를 때의 채소와 다르면(교체·새로 설정) 이번 저녁은 도전 없이 승인한다. 메뉴가 새 채소 기준으로 골라진 것이 아니므로 `challenge_unavailable` 보류로 저녁을 막지 않는다(`current_invalid`와 같은 처리). 같으면 그대로 유지하고, 알레르기·성분 재검사는 이와 무관하게 최신 조건으로 한다. 새 채소로 메뉴를 다시 고르지는 않는다. 다만 최종 승인된 메뉴 재료에 새 채소가 있으면 그날 식후 기록(그래프 B)에서 맛봄을 묻는다(아래 #452, R5 결정 2026-12-18).
- 회귀 테스트: `backend/tests/graphs/meal_record/test_a_to_b_skip_challenge.py`(메모리 원장 A→B), `backend/tests/graphs/dinner_plan/test_graph_a_recheck.py`의 `test_a9_keeps_only_the_vegetable_the_menu_was_chosen_for`.

### 계획 뒤에 시작한 도전의 맛봄 (2026-12-18, R2, #452)

- **문제:** B 작업은 A9 승인 때 계획과 함께 만들어진다. 승인 뒤에 가구가 도전을 시작하면 계획의 `challenge_vegetable`이 `null`이라 B가 맛봄을 묻지 않았고, 달력에는 '맛봄 미확인'으로 남았다.
- **그래프 B(R2):** B1에서 `ate: true`를 받은 직후, 계획의 `challenge_vegetable`이 비어 있을 때만 Tool `load_current_challenge(meal_date)`를 한 번 부른다. 돌려받은 채소의 `ingredient_id`가 승인된 계획의 `ingredients`에 있으면 그래프 상태의 `plan.challenge_vegetable`에 채운다. 이후 `confirm_taste`, 기록의 `vegetable`, B2·B5 기한 종료 기록이 모두 이 값을 쓴다.
- **적용 조건(R5 결정 2026-12-18, #458):** 승인 뒤에 도전을 시작한 경우와, 메뉴를 고른 뒤 승인 전에 도전 채소를 바꾼 경우 모두 같다. 최종 승인된 메뉴 재료에 지금 도전 채소가 있으면 그날 식후에 맛봄을 묻는다. 메뉴에 없거나 '오늘은 도전 쉬기'를 고른 날은 묻지 않는다.
- **바꾸지 않는 것:** 계획에 이미 있는 채소는 바꾸지 않는다. 메뉴의 도전 옵션 재료를 뒤늦게 더하지 않으므로, 아이가 받지 않은 채소는 묻지 않는다. `food_groups`도 그대로다. 재료에 없거나, 도전이 없거나, Tool이 실패하면 지금처럼 묻지 않고 기록한다.
- **Tool(R6 영역, Worker `MealRecordTools`):** 가구의 현재 도전을 읽어 시작일이 `meal_date` 이후면 `null`을 준다(늦은 정정 B가 이전 날짜에 새 도전을 붙이지 않게). 계획을 만든 저녁 작업 요청에 `skip_challenge_today: true`가 있으면 `null`을 준다. 채소 이름은 카탈로그 도전 재료의 `ingredient_id`로 바꾼다.
- **달력 규칙(#454와 맞춤):** 맛봄을 물은 날은 기록의 `vegetable`이 채워지고, 묻지 않은 날은 `null`이다.
- 회귀 테스트: `backend/tests/graphs/meal_record/test_graph_b.py`(계획 후 도전 시작), `test_a_to_b_skip_challenge.py`의 `test_vegetable_changed_before_approval_is_asked_only_if_the_menu_serves_it`, `test_graph_b_deadline.py`의 `test_taste_deadline_keeps_a_late_challenge_vegetable`, `backend/tests/worker/test_tools_factory.py`.

## #125 PM 메뉴 검수 정책 개정 (2026-12-03)

기획서 30~31쪽·[메뉴 검수 정책](../planning-review/menu-review-policy.md)을 따른다. 모든 메뉴 실제 조리 완료를 추천 전제에서 제외하고 팀 데이터 검수 통과와 유효한 부모 가족별 최종 확인을 추천 조건으로 한다. 대표 메뉴 1~2개 조리는 별도 기록한다. 데이터 검수·실제 조리·가족별 확인은 독립 상태이며 부모 확인이 팀 검수·A9 승인을 대체하지 않는다. A2~A3·A7·A8~A9에 동일 허용 기준과 메뉴 버전을 적용한다. 알레르기·제외 조건 변경은 서버가 관련 확인을 재확인 필요로 전환하고 실제 함유 위반은 계속 제외한다. 도전 연결은 실제 채소 포함·아이에게 알리는 방법 검토가 필요하다. 변형은 별도 메뉴 ID·버전으로 검수하며 원본 차단은 유지한다. 미검수 후보 추가 노출은 제외, 후보 최대 3개 유지.

이 절은 이전 verified/실제 조리 검수 필수 표현을 목표 정책에서 개정한다. 현 코드의 enum·필드·저장·허용 필터·평가 실행기는 이 문서 수정만으로 변경되지 않으며 R2·R3·R4·R6 계약과 회귀 검증 후 전환한다. 기존 평가 수치를 새 정책 검증 실적으로 취급하지 않는다. 실제 조리·데이터 검수·앱 시험을 이번 작업에서 수행하지 않았다.

### #239 R2 리뷰 후 계약 방향 확정

가족별 사전 확인은 R6 일반 API+R3 검사 Tool로 처리하고 그래프 대기를 만들지 않는다. 첫 일반 추천 전에 확인 화면을 안내하며 유효 확인 메뉴 0개와 일반 조건 후보 0개를 구분한다. A9 대기 중 조건 변경은 최신 검사·변경 내용 고지·현재 메뉴/버전의 부모 명시 재확인 후 최종 승인하며, 실제 함유·미해결 승인 차단은 유지한다. 확인 상태만으로 자동 승인하지 않는다. 기획서 30~32쪽과 menu-review-policy.md의 #239 절이 이전 A8~A9 확인 유효성 표현을 이 범위에서 구체화한다. 필드·응답 코드·저장·멱등성·원자성은 담당 계약에서 확정한다.

## #247 점수 정렬·부모 새로고침 PM 결정 (2026-12-03)

기획서 13·33·34쪽 및 recommendation-policy.md를 적용한다. 기존 순차 정렬은 안전·자격 필터 후 식품군/조리법 다양성·단골·최근 기록·추가 확인 필요의 가중 합산으로 개정한다. 점수는 가설이며 칼로리·섭취량·염분/지방 측정으로 표현하지 않는다. 미확정 6군 매핑·연령 권장 횟수는 검증 전 미적용이다. 후보 최대 3개 유지. 시스템 자동 반복은 금지하고 A4에서 부모가 명시 새로고침하면 본 ID를 누적 제외해 요청당 1회 A2 계산을 허용한다. PM 확정: 숫자 상한 없이 도전 채소에 맞는 안전·자격 통과 미노출 후보가 소진될 때까지 부모가 새로고침한다. 당일 쉬기·미설정은 일반 추천 후보에 적용한다. 소진 시 안내·명시 복원하며 복원은 최초 목록 최신 자격 재검사 후 표시하고 Tool 재호출·이력/횟수 초기화·새로고침 재활성화를 하지 않는다. API 필드는 후속 계약으로 명세한다. 가족별 사전 확인 목록은 별도 화면·API이고 미확인 메뉴를 일반 추천에 섞지 않는다. 알레르기·미검수·미확인 승인 차단은 유지한다. 기존 문서의 작업 전체 Tool 1회·동일 입력 재추천 없음은 이 범위에서 개정하며 코드/평가 실행기·새 가중치 효과는 이번 작업에서 구현·측정하지 않았다.

A4 재고 변경 갱신: 성공한 부모 재고 변경을 앱이 감지하면 메뉴 선택 전 같은 작업의 `choose_menu` 응답 `refresh: stock`으로 A1~A3을 다시 실행한다. 부모 당겨 새로고침은 `refresh: next`로 이전에 표시한 후보를 제외한다. 재고 변경 시 표시 이력을 최신 재고 기준으로 다시 시작하며, 소진 뒤 `refresh: restore`는 최초 목록을 최신 조건·재고로 재검사한다. 마지막 목록이 전부 무효라도 적격 후보가 이미 표시된 이력이 있으면 A4 대기와 복원 기회를 유지한다. 최초 목록이 모두 무효이면 이전 표시 이력의 적격 후보를 순서대로 재검사하고, 저장 목록에서 복원할 수 없으면 부모에게 새 조건으로 다시 추천하는 경로를 제공한다. A5 이후에는 추천 갱신을 허용하지 않는다.
