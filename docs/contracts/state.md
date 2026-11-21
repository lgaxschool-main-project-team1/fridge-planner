# 작업 상태 계약 (agent_job · 체크포인트 · 멱등성)

> **상태: 초안 — 9절 결정 사항(2026-11-21 R6 제안 → R2 수용) 외에는 R2 제안.** R2·R6 둘 다 승인해야 변경한다. 승인 강제(CODEOWNERS·브랜치 보호)는 아직 설정하지 않았다.
> 업무 흐름은 [04_서비스설계](../04_서비스설계.md) 6절, 외부 API 형식은 [08_API명세](../08_API명세.md)를 따른다. 이 문서는 그 사이의 작업 원장·재개·중복 방지 규칙을 정한다.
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
| `plan.version` | 준비표 내용 버전 | 준비표 내용이 바뀔 때 |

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
| `graph` | `dinner_plan` · `meal_record` · `school_meal` |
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
| `deadline_at` | 응답 기한(B의 다음 날 아침 등). 없으면 `null` |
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
resuming ──(schema_version 변경)──> expired
resuming ──(일정 시간 초과)──> waiting 또는 재등록   # 복구 규칙
```

- 모든 상태 저장은 조건부 UPDATE(`WHERE id=? AND status=? AND version=?`)로 한다. Worker의 완료·대기 저장이 0행이면 다른 전이(만료 등)가 먼저 일어난 것이므로 결과를 버리고 덮어쓰지 않는다.

- 작업 생성 시 원장 상태는 `queued`이며, Worker가 작업을 인수하면 `running`으로 바꾼다(`WHERE status='queued' AND version=?`).
- **R2 추가 제안(R6 확인 필요):** 원장 저장 후 Celery 등록이 실패하면 `queued`에도 멈출 수 있다. 일정 시간이 지난 `queued`는 `resuming`과 같은 복구 규칙(재등록)으로 처리한다.
- 종료 상태는 `done`·`failed`·`expired`다. 승인·거절·보류는 상태가 아니라 `result_status`로 구분한다.
- `expired` 작업은 재개할 수 없다(응답은 `409`). R4 화면은 새 작업으로 다시 시작하도록 안내한다.
- **재개 규칙**
  1. 응답 형식·역할은 선점 전에 검사한다. 잘못된 응답은 `422`이며 같은 대기 버전으로 다시 보낼 수 있다.
  2. 조건부 UPDATE: `UPDATE agent_job SET status='resuming', version=version+1, accepted_input=?, accepted_version=? WHERE id=? AND household_id=? AND status='waiting' AND version=?` — `pending_type`·`pending_payload`는 Worker가 다음 상태를 저장할 때까지 유지한다.
  3. 1행 성공했을 때만 Celery에 재개 작업(작업 ID만 전달)을 넣는다. 0행이면 `409 VERSION_CONFLICT`. Worker는 원장의 `accepted_input`을 읽어 재개한다.
  4. UPDATE 후 Celery 등록이 실패하면 `resuming`에 멈출 수 있다. 일정 시간이 지난 `resuming`은 둘 중 하나로 처리한다. 시간 기준·방식(outbox 등)은 **확인 필요**.
     - 재등록: `accepted_input`을 그대로 두고 작업 ID를 다시 넣는다.
     - 되돌리기: `SET status='waiting', version=version+1, accepted_input=NULL, accepted_version=NULL WHERE id=? AND status='resuming' AND version=? AND accepted_version=? AND pending_type=?`. 조건 값은 되돌리기 직전에 읽은 행의 값이며 `version = accepted_version + 1`이어야 한다. 이는 선점 이후 다른 저장이 없었다는 뜻이고, `pending_type`·`pending_payload`는 Worker만 바꾸므로 원래 확인 지점 그대로다. 남아 있는 `pending_type`·`pending_payload`로 같은 확인 화면을 다시 보여준다.
- Worker는 대기 지점에서 상태를 `waiting`으로 저장하고 태스크를 종료한다.

### 08 API 상태와의 대응 — R6 제안 → R2 수용(2026-11-21)

| 원장 `status` | API `status` |
| --- | --- |
| `queued` | `queued` |
| `running` · `resuming` | `running` |
| `waiting` | `needs_input` |
| `done` | `completed` (`result_status`와 함께 반환) |
| `failed` | `failed` |
| `expired` | `expired` |

## 6. 확인 종류 (A 저녁 계획) — 제안

이름은 08 초안의 `pending_input.type`을 따른다. 역할은 제안값이며 서버가 다시 검사한다(R6).

| `pending_type` | 그래프 지점 | 응답 `data` | 응답 가능 역할 |
| --- | --- | --- | --- |
| `submit_fridge_image` | 사진 요청·재촬영 | `{"image_id"}` | 보호자·돌봄자 |
| `confirm_inventory` | 재고 후보 확인·직접 입력 | `{"items": [...]}` | 보호자·돌봄자 |
| `choose_alternative` | 조건 충돌 시 대안 선택 | `{"option_id": "<선택지 id>"}`, 거절은 `{"option_id": null}` | 보호자 |
| `resolve_ingredients` | 성분 미확인 보완 (아래 규칙) | `{"resolutions": [{"id", "outcome": "resolved" \| "unresolved", "data"?}]}` | 보호자 |
| `approve_plan` | 최종 승인 | `{"approved": bool}` | 보호자 |

- `choose_alternative`의 선택지에는 변경 가능한 선호 조건만 넣는다. 알레르기·필수 제외 조건은 넣지 않는다.
- **`resolve_ingredients` — R6 제안 → R2 수용(2026-11-21)**
  - 검증 결과의 확인 항목(`needs_confirmation`)이 모두 보호자가 제품 표시나 실제 재료로 확인할 수 있는 경우(`resolvable: true`)에만 `waiting`으로 둔다. `pending_payload`는 `{"items": [{"id", "code", "question"?}]}`다.
  - 응답은 대기 항목마다 한 번씩 `resolved` 또는 `unresolved`로 답한다. `data`의 세부 필드는 R3 검증 Tool과 정한다(**확인 필요**).
  - **R2 추가 제안(R6 확인 필요):** `04_서비스설계.md` 3절 "사용자 확인값은 확인자·시각·근거와 함께 저장"에 따라 `resolved` 항목은 `basis`(`product_label` | `actual_ingredient`)가 필수다. 서버가 응답에 `confirmed_by`(역할·사용자 ID)·`confirmed_at`(UTC)을 붙이며, 클라이언트가 이 키를 보내면 `422`다. 확인 기록은 결과의 `ingredient_confirmations`에 남는다.
  - 구성원 알레르기 자체를 모르는 경우는 제품 표시로 해결할 수 없으므로 `resolvable: false`(보류)다. 알레르기 등록은 보호자의 조건 수정으로 처리한다.
  - 모두 `resolved`이면 확인한 정보를 반영해 **같은 준비표를 재검증**한다. 보완 기회는 1회다.
  - 확인할 수 없는 항목이 있거나, `unresolved`가 있거나, 보완 후에도 불명확하면 `done` / `held`, 사유 `needs_confirmation`으로 종료한다.
  - 등록된 알레르기·필수 제외 조건은 보완으로 바뀌지 않는다(바뀌면 작업 실패). 성분 미확인 상태에서는 승인할 수 없다.
- 수량은 값·단위·확인 여부를 함께 보내며 미확인은 `null`이다.

## 7. 결과 `result_status` — R6 제안 → R2 수용(2026-11-21)

| 값 | 의미 |
| --- | --- |
| `approved` | 보호자 승인 |
| `rejected` | 보호자 거절 |
| `held` | 보류. `result.reason`에 사유 |

`held` 사유: `no_allowed_combination`(조건 변경 후에도 조합 없음), `no_changeable_condition`(바꿀 수 있는 선호 조건 없음), `condition_change_declined`(대안 거절), `validation_failed`(계획 재시도 2회 후에도 검증 실패), `needs_confirmation`(성분·알레르기 미확인).

- `validation_failed`는 별도 대기 지점 없이 종료한다. `result.details`에 실패 사유와 확인할 조건(검증 결과의 `issues`)을 담아 보호자에게 보여준다. 보호자는 조건을 수정한 뒤 **새 작업**을 시작한다.

## 8. 작업 ID와 멱등성 — 제안

- 작업 ID: UUID v4, `agent_job.id = thread_id`.
- **요청 키:** 앱이 버튼을 누를 때 UUID를 만들어 `Idempotency-Key` 헤더로 보낸다. 재전송은 같은 값이다.
- **작업 키:** 서버가 `{job_id}:{동작}:{대상}` 형식으로 만든다(예: `…:stock_apply`).
- `idempotency_record`
  - 키 범위는 사용자·가구·경로로 묶는다(08 공통 규칙). 같은 키·같은 입력은 원래 결과를, 입력이 다르면 `409`를 반환한다.
  - `request_hash`, `result`(JSON), `created_at`을 저장하고 7일 보관한다.
- 재고 반영·노출 기록·스티커 지급은 7일 뒤에도 중복되면 안 된다. 업무 테이블에 `UNIQUE(job_id, 동작)` 같은 영구 제약을 함께 둔다.

## 9. 미결 사항

### 결정됨 (2026-11-21 R6 제안 → R2 수용)

- **작업 상태:** 원장에 `queued` 추가, Worker 인수 시 `running`. API 대응은 5절 표대로 하고 `expired`를 추가한다. 만료 작업은 재개할 수 없다.
- **`resolve_ingredients`:** 보호자가 확인할 수 있을 때만 대기 후 재검증하고, 그 밖에는 `held` / `needs_confirmation`으로 종료한다(6절).
- **계획 재시도 상한 후:** 대기 지점 없이 `held` / `validation_failed`로 종료하고 사유·확인 조건을 보여준다. 보호자는 조건 수정 후 새 작업을 시작한다(7절).

### 남은 항목

1. `queued`·`resuming` 복구 시간 기준과 방식
2. 체크포인트 삭제·보존 기간
3. 역할별 응답 권한, 조건 변경 최대 횟수(현재 2회), 승인 거절 시 종료 여부
4. 승인 강제 설정(CODEOWNERS·브랜치 보호)
5. `resolve_ingredients` 응답 `data`의 세부 필드(R3와 함께)

## 10. 현재 코드와의 차이

`backend/app/graphs/`의 1주차 코드는 이 계약 이전에 작성됐다.

**반영 완료:** `queued`·`resuming`·`expired` 상태, `done` + `result_status` 분리, 상태·버전 조건 저장(`update_if`), 만료(`expire`), `resolve_ingredients` 대기·재검증(근거 필수, 확인자·시각 기록), `validation_failed` 종료.

**남은 차이 (합의 후 맞춘다):**

- 확인 종류 `photo`·`inventory_confirm`·`condition_choice`·`guardian_approval`을 6절 이름으로 변경(`resolve_ingredients`는 이미 6절 이름)
- 응답 형식을 6절에 맞춰 실행기 검사·그래프·테스트를 함께 변경
  - 재고: `{"inventory": [...]}` → `{"items": [...]}` (품목 필드명은 08의 `ingredient_id`·`quantity`·`unit` 기준으로 재정의). 수량은 0 이상 상한 이하의 유한한 숫자 또는 `null`. 상한은 체크포인트 직렬화·MySQL 64비트 범위를 넘지 않도록 현재 `1,000,000`(제안, 단위 무관)
  - 대안 거절: 현재 `{"option_id": <선택지에 없는 값>}`도 거절로 처리 → 6절과 같은 `{"option_id": null}`만 거절로 허용하고, 선택지에 없는 문자열은 `422`로 거부
- 메모리 원장 → MySQL `agent_job`. 원자적 선점(`claim_waiting`)·최초 생성(`create_if_absent`)·상태·버전 조건 저장(`update_if`)·만료(`expire`)는 메모리 원장에 구현돼 있으며 조건부 UPDATE·INSERT로 옮긴다
