# 08. 원잇 API 명세 초안

R2·R4·R6 검토용 제안이다. 현재 외부에서 검증한 경로는 `GET https://oneat.duckdns.org/api/health`다. 업무 API는 아래 계약을 합의한 후 구현한다. 서비스 흐름과 업무 규칙은 [서비스 설계](04_서비스설계.md)를 따른다.

## 공통 규칙

- Flutter 기본 URL 제안은 `https://oneat.duckdns.org/api/v1`이다. Nginx가 외부 `/api/` 접두사를 제거하므로 예를 들어 FastAPI에는 `/v1/jobs`로 도달한다. 기존 상태 확인 경로는 `/api/health`다.
- 경로의 `{hid}`는 가구 ID다. 모든 가구 경로에서 서버가 인증된 사용자와 가구 소속·역할을 검증한다. 인증 공급자·토큰 발급 흐름은 별도 합의하며, 업무 요청은 Bearer 토큰을 전제로 한다.
- ID는 문자열, 버전은 증가하는 정수, 시각은 RFC 3339 UTC, 가구 기준 날짜는 `YYYY-MM-DD`로 표현한다. 초기 가구 시간대 제안은 `Asia/Seoul`이다. 수량은 값과 단위를 함께 보내고 미확인은 `null`로 둔다.
- 목록은 `limit`, `cursor`로 조회하며 `items`, `next_cursor`를 반환한다. 비동기 시작·재개는 `202`와 작업 스냅샷을 반환한다. 생성은 `201`, 삭제 응답은 `204`다. 비동기 삭제 요청은 `202`와 삭제 상태를 반환한다.
- 상태 변경 요청은 `expected_version`으로 동시 수정을 검사한다. 생성·재개·지급 관련 요청에는 `Idempotency-Key`를 사용한다. 동일 사용자·가구·작업 경로에서 동일 키와 동일 입력은 원래 결과를 반환하고, 입력이 다르면 `409`를 반환한다. 키 보존 기간은 합의 대상이다.
- 오류 본문 형식은 `{"error":{"code":"VERSION_CONFLICT","message":"최신 상태를 다시 조회해 주세요.","request_id":"req_123"}}`이다. 미인증 `401`, 가구 내 권한 부족 `403`, 가구 밖 객체 또는 없는 객체 `404`, 버전·상태·키 충돌 `409`, 파일 용량 초과 `413`, 형식 미지원 `415`, 입력 검증 실패 `422`를 제안한다.

## 가구·사진·공통 작업

아래 경로는 기본 URL 뒤에 붙인다. 표의 권한은 제안이며 보호자 전용 승인·알레르기 수정 기준은 서비스 설계를 따른다.

| 메서드 · 경로 | 기능 | 주요 입력 → 응답 |
| --- | --- | --- |
| GET /me | 사용자와 소속 가구 | 인증 → 사용자 ID, 가구 목록·역할 |
| POST /households | 가구 개설 | 표시명 → 가구, 보호자 멤버십 |
| GET /households/{hid} | 가구·구성원 조회 | 가구 ID → 표시명, 구성원 별칭·역할 |
| POST /households/{hid}/invitations | 돌봄자 초대 · 보호자 | 부여할 역할 → 만료 시각, 초대 정보 |
| POST /invitations/accept | 초대 수락 | 인증과 초대 토큰 → 멤버십 |
| DELETE /households/{hid}/members/{member_id} | 돌봄자 접근 철회 · 보호자 | 멤버 ID → 삭제 응답 |
| GET /households/{hid}/preferences | 식사·알레르기 조건 조회 | 가구 ID → 조건과 버전 |
| PATCH /households/{hid}/preferences | 식사·알레르기 조건 수정 · 보호자 | 조건·기대 버전 → 갱신 결과 |
| POST /households/{hid}/images | 냉장고·접시·식단표 사진 업로드 | multipart 파일·유형 → 이미지 ID·처리 상태 |
| GET /households/{hid}/images/{image_id} | 사진 상태 조회 | 이미지 ID → 상태·재촬영 사유 |
| GET /households/{hid}/images/{image_id}/content | 허용된 사진 조회 | 이미지 ID → 인증된 이미지 응답 |
| DELETE /households/{hid}/images/{image_id} | 사진 삭제 · 보호자 | 이미지 ID → 삭제 상태 |
| GET /households/{hid}/jobs | 작업 이력 | 유형·상태·페이지 → 작업 목록 |
| GET /households/{hid}/jobs/{job_id} | 작업 상태·결과 | 작업 ID → 작업 스냅샷 |
| POST /households/{hid}/jobs/{job_id}/responses | 확인 후 작업 재개 | 기대 버전·확인 종류·입력 → 작업 스냅샷 |

가구 내 역할은 보호자와 돌봄자(조부모·돌봄 선생님)를 구분한다. 돌봄자에게 허용하는 사진·이력 범위는 화면 흐름과 함께 확정한다. 아이 모드는 보호자 기기 화면이며 별도 서버 권한을 부여하지 않는다.

이미지 유형 제안은 `fridge`, `plate_after`, `meal_schedule`, `plate_before`(선택)다. 오류·재촬영에는 코드와 사용자 안내를 포함한다. 얼굴이 감지된 접시 사진은 영속 저장과 외부 Vision 호출 전에 차단한다. 확인한 식단표는 메뉴 저장 후 원본 삭제를 추적한다. 객체 저장 키와 영구 공개 URL은 응답에서 제공하지 않는다. 허용 파일 형식·크기와 사진 보존 기간은 합의 대상이다.

작업 사례

```json
{
  "job_id": "job_123",
  "graph": "dinner_plan",
  "status": "needs_input",
  "stage": "inventory_review",
  "version": 3,
  "pending_input": {"type": "confirm_inventory"},
  "result": null
}
```

상태는 `queued`, `running`, `needs_input`, `completed`, `failed`, `expired`다(원장 상태와의 대응은 [작업 상태 계약](contracts/state.md) 5절, 2026-11-21 합의). 만료된 작업은 재개할 수 없으며 새 작업으로 다시 시작한다. `stage`는 화면 안내 단계이며 `pending_input.type`은 허용되는 응답 종류다. 예를 들어 확인 요청은 `{"expected_version":3,"type":"confirm_inventory","data":{"items":[{"ingredient_id":"ing_1","quantity":2,"unit":"piece"}]}}`이다. 응답 처리와 작업 재개 요청을 MySQL 트랜잭션에 저장한다. 초기 진행 화면은 조회 API로 연결하고 필요 시 SSE를 추가한다. 재접속하면 작업 조회로 최신 상태를 복원한다.

## A. 저녁 계획·재고·장보기

| 메서드 · 경로 | 기능 | 주요 입력 → 응답 |
| --- | --- | --- |
| GET /households/{hid}/inventory | 확인 재고 조회 | 페이지 → 품목, 수량·단위·확인 여부, 최초 인식일, 버전 |
| PATCH /households/{hid}/inventory/{item_id} | 수동 재고 수정 · 보호자 | 수량·단위·기대 버전 → 갱신 품목 |
| POST /households/{hid}/dinner-plans | 저녁 계획 작업 시작 | 식사일·인원·선택 입력(어른 점심)·사진 ID(선택) → 작업 |
| GET /households/{hid}/dinner-plans | 준비표 이력 | 날짜 범위·페이지 → 준비표 목록 |
| GET /households/{hid}/dinner-plans/{plan_id} | 준비표 상세 | 계획 ID → 공통 준비·분리 지점·가족별 마무리·대안·부족 재료·검증 상태 |
| GET /households/{hid}/shopping-list | 장보기 조회 | 페이지 → 부족 재료에서 생성한 항목·수량·상태 |
| PATCH /households/{hid}/shopping-list/{item_id} | 구매 상태 변경 · 보호자 | 구매 여부·기대 버전 → 갱신 항목 |

A의 확인 종류 제안은 `submit_fridge_image`, `confirm_inventory`, `choose_alternative`, `resolve_ingredients`, `approve_plan`이다. 승인 시 보호자 역할과 계획 버전을 확인하고 최종 알레르기·성분 검증을 다시 적용한다. 검수 조합 ID와 검증된 준비표를 저장하며, 준비표 승인만으로 재고를 차감하지 않는다.

## B. 도전 한 입·식후 기록

| 메서드 · 경로 | 기능 | 주요 입력 → 응답 |
| --- | --- | --- |
| POST /households/{hid}/challenges | 2주 도전 시작 · 보호자 | 채소 ID·시작일·선택형 경험 약속 → 도전 ID·기간 |
| GET /households/{hid}/challenges | 도전과 진행 이력 | 기간·상태 → 도전 목록 |
| POST /households/{hid}/dinner-plans/{plan_id}/complete | 조리 완료·재고 반영 · 보호자 | 실제 사용량·계획 버전 → 반영 결과와 식후 기록 작업 ID |
| GET /households/{hid}/meal-records | 식후 기록과 접시 달력 | 날짜 범위·페이지 → 기록·스티커·허용된 사진 ID |
| GET /households/{hid}/challenges/{challenge_id}/rewards | 꾸미기·약속 진행 조회 | 도전 ID → 지급 목록·약속 진행 |
| POST /households/{hid}/challenges/{challenge_id}/share-card | 공유 카드 준비 · 보호자 | 시작/완성 선택 → 허용된 공유용 데이터 |

B는 공통 작업 응답 경로에서 `submit_plate_image`와 `confirm_taste`를 제안한다. 돌봄자는 가구 내에서 허용된 맛봄을 확인할 수 있다. 사진의 남은 상태 추정, 사람 확인, 사진 미제출은 별도 상태로 저장한다. 형태가 식별되는 도전 채소의 노출과 사람이 확인한 맛봄은 각각 기록한다. 스티커는 확인된 맛봄에만 지급한다. 재고·노출·스티커 지급 결과는 업무 키로 중복 방지한다. 공유 카드는 보호자가 Flutter에서 직접 공유하며 접시 원본·안 먹은 기록·알레르기 정보는 외부 카드에 넣지 않는다.

## C. 급식 등록

| 메서드 · 경로 | 기능 | 주요 입력 → 응답 |
| --- | --- | --- |
| GET /schools | 초등학교 후보 검색 | 검색어·지역 → 학교 ID·표시명·교육청 식별자 |
| PUT /households/{hid}/meal-source | 급식 출처 설정 · 보호자 | 초등학교 ID 또는 유치원·어린이집 유형·기대 버전 → 설정 |
| POST /households/{hid}/school-meals/imports | NEIS 조회 또는 식단표 분석 · 보호자 | 날짜 범위와 학교 참조 또는 식단표 사진 ID → 작업 |
| GET /households/{hid}/school-meals | 날짜별 급식 조회 | 날짜 범위 → 날짜·끼니·메뉴·출처·확인 상태 |

C는 `confirm_schedule_cells`로 날짜·끼니·메뉴 수정과 확인을 받는다. NEIS 조회 실패 시 같은 날짜에 저장된 데이터 사용 여부를 표시하고, 없으면 급식 정보 없음 상태로 저녁 계획을 계속한다. API 키와 외부 응답 원문은 서버에서 관리한다.

## 범위와 합의 순서

1. R2·R6가 공통 작업의 상태·버전·확인 입력과 재개 계약을 정하고 R4가 응답과 화면 흐름을 검토한다.
2. A에서 요청 → 상태 조회 → 확인 → 승인까지 연결한다. 정상 완료, 재접속, 중복 재개, 버전 충돌, 가구 밖 접근, 금지 조건 승인 차단을 검증한다.
3. B·C의 사진과 결과 스키마를 R1·R3·R4와 합의한다. 보상 중복 방지와 식단표 원본 삭제까지 검증한다.
4. ThinQ 문 열림은 재고 재확인의 내부 입력으로 검토한다. 기기 연결·이벤트 수신 외부 경로는 연동 검증 후 확정한다. 앱 기능별 요청·응답 스키마는 계약 확정 후 OpenAPI로 동기화한다.
