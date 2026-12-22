# 08. 원잇 API 명세

기준은 2026-11-26 팀 기획서(`docs/planning-review/프로젝트_기획서_1호선_원잇.pdf`)와 [서비스 설계](04_서비스설계.md)다. 아래 업무 API는 `backend/app/api/`에 구현되어 `https://oneeat.duckdns.org/api`(앞에 `/v1`)로 배포되어 있다(2026-12-22 코드 기준). 실행 중인 서버의 정확한 요청·응답 형식은 FastAPI가 만드는 OpenAPI 문서를 따르고, 이 문서는 규칙과 이유를 적는다. 작업 원장·재개 규칙은 [작업 상태 계약](contracts/state.md)을 따른다.

- 표의 경로는 `/v1`을 생략해 적는다. 예: `GET /me` → `GET /v1/me`.
- LG ThinQ 팀 Mock(`backend/app/api/thinq_mock.py`)의 `POST /devices/{device_id}/control`·`GET /devices/{device_id}/state`는 앱이 부르는 경로가 아니다. 원잇 API가 오븐 Tool에서 HTTP로 부르며, 서버 내부 토큰이 없으면 없는 경로와 같은 `404`를 돌려준다. 실제 LG 기기를 제어하지 않는다.

## 공통 규칙

- Flutter 기본 URL은 `https://oneeat.duckdns.org/api`(`ONEEAT_API_BASE`로 바꿀 수 있음)이고, 앱이 경로 앞에 `/v1`을 붙인다(`frontend/lib/app/session.dart`). Nginx가 외부 `/api/` 접두사를 제거하므로 예를 들어 FastAPI에는 `/v1/households/{hid}/jobs`로 도달한다. 기존 상태 확인 경로는 `/api/health`다.
- 경로의 `{hid}`는 가구 ID다. 모든 가구 경로에서 서버가 인증된 사용자와 가구 소속·역할을 검증한다. 인증 공급자·토큰 발급 흐름은 별도 합의하며, 업무 요청은 Bearer 토큰을 전제로 한다.
- 로그인 유지(기기별 갱신 토큰): `POST /auth/kakao`는 액세스 토큰(`expires_in` 900초)과 함께 이 기기의 `refresh_token`을 반환한다. 앱은 갱신 토큰을 보안 저장소에만 두고, 업무 요청이 `401`이면 `POST /auth/refresh`에 `{"refresh_token": "..."}`를 보내 새 `access_token`·`refresh_token`을 받은 뒤 같은 요청(같은 `Idempotency-Key`)을 한 번 다시 보낸다. 갱신 토큰은 한 번 쓰면 바뀌며, 60일 동안 쓰지 않으면 만료된다. 쓸 때마다 만료가 60일 뒤로 밀리므로 쓰는 기기에서는 로그인이 계속 유지된다. 응답이 유실돼 60초 안에 같은 토큰을 다시 보내면 같은 새 토큰을 돌려준다. 60초가 지난 뒤 이미 쓴 토큰이 다시 오면 탈취로 보고 그 기기의 세션을 끝낸다. 이미 쓴 토큰의 해시는 24시간 보관하므로, 그보다 오래된 토큰은 세션을 끝내지 않고 거부만 한다. 앱은 저장된 만료 시각이 지났으면 요청 전에 먼저 갱신한다. 거부는 `401 REFRESH_REJECTED`이며 앱은 다시 로그인하게 한다. 네트워크 오류·`429`·`5xx`는 세션을 유지한다. 로그아웃은 `POST /auth/logout`에 같은 본문을 보내 그 기기 세션만 끝내며, 액세스 토큰 없이도 동작하고 없는 토큰도 `204`다. 세 경로 모두 `Cache-Control: no-store`이고 형식 오류는 입력값을 되돌려주지 않는 `422`, 저장소 장애는 `503 AUTH_UNAVAILABLE`이다. 서버는 갱신 토큰의 SHA-256 해시만 저장하며 기기 식별자는 수집하지 않는다(마이그레이션 035). 가구 소속·역할은 지금처럼 요청마다 DB에서 확인한다.
- ID는 문자열, 버전은 증가하는 정수, 시각은 RFC 3339 UTC, 가구 기준 날짜는 `YYYY-MM-DD`로 표현한다. 초기 가구 시간대 제안은 `Asia/Seoul`이다. 분량은 값과 단위를 함께 보내고 미확인은 `null`로 둔다.
- 독립적인 이력 목록(저녁 계획·작업)은 `limit`, `cursor`로 조회하며 `items`, `next_cursor`를 반환한다. 가구 상세의 구성원, 프로필의 구성원·알레르기, `/me`의 소속 가구, 계획 상세의 식후 기록 작업은 각 응답에 포함된 배열이다. 비동기 시작·재개는 `202`를 반환한다. 저녁 계획 시작은 작업 ID와 `queued` 상태를, 재개는 작업 스냅샷을 반환한다. 생성은 `201`이다. 삭제 결과 본문이 없으면 `204`를 반환한다. 사진 삭제처럼 상태 본문을 반환하는 경로는 각 절의 계약을 따른다.
- 동의 변경·프로필 수정·급식 출처 설정·작업 재개는 `expected_version`으로 동시 수정을 검사하고 버전이 다르면 `409 VERSION_CONFLICT`를 반환한다. 생성·재개·기록 관련 요청에는 `Idempotency-Key`를 사용한다. 동일 사용자·가구·작업 경로에서 동일 키와 동일 입력은 원래 결과를 반환하고, 입력이 다르면 `409`를 반환한다. 현재는 요청 키 기록을 자동 만료하지 않는다. 만료 후 동일 요청이 다시 반영되지 않도록 정리 정책과 재실행 방지 기준을 #102에서 추적한다.
- 오류 본문 형식은 `{"error":{"code":"VERSION_CONFLICT","message":"최신 상태를 다시 조회해 주세요.","request_id":"req_123"}}`이다. 미인증 `401`, 가구 내 권한 부족 `403`, 가구 밖 객체 또는 없는 객체 `404`, 버전·상태·키 충돌 `409`(재개 응답 기한 초과는 `DEADLINE_PASSED`), 파일 용량 초과 `413`, 형식 미지원 `415`, 입력 검증 실패 `422`를 반환한다.
- 등록되지 않은 경로의 `404 NOT_FOUND`와 허용되지 않은 메서드의 `405 METHOD_NOT_ALLOWED` 응답에는 `Cache-Control: no-store`를 설정한다. `405`에는 허용 메서드를 알리는 `Allow` 헤더도 포함한다.
- 입력 형식이 유효하지 않으면 인증 정보가 없는 요청에서도 `422 VALIDATION_ERROR`가 먼저 반환될 수 있다. 유효한 요청의 미인증 응답은 `401 UNAUTHENTICATED`다.
- `422 VALIDATION_ERROR`의 `error.fields`는 선택 필드이며 검증 오류 중 앞에서부터 최대 50개를 반환한다. 각 항목에는 요청 안에서의 위치 `loc`(필드명과 배열 인덱스)와 유형 `type`만 들어간다. 입력값과 내부 검증 정보는 반환하지 않으며, 스키마에 없는 필드의 이름 대신 그 상위 위치를 반환한다. Flutter는 위치를 표시할 수 없거나 `fields`가 생략되면 공통 오류 메시지를 표시한다. FastAPI `/openapi.json`의 업무 경로 422는 이 오류 모델을 사용한다.
- 사용자 입력을 키로 받는 매핑 모델을 추가할 때는 검증 오류의 `loc`에서 그 키를 숨기고, 입력 키가 응답에 노출되지 않는지 테스트한다.
- API 도메인 오류에는 `api_error`로 상태와 오류 코드를 지정한다. 프레임워크의 라우팅 오류는 공통 예외 처리기가 변환한다.
- 저녁 계획 시작과 작업 재개는 MySQL 작업 저장소가 비활성화됐거나 일시적으로 연결할 수 없으면 동일하게 `503 JOB_STORE_UNAVAILABLE`을 반환한다. 앱은 같은 재시도 안내를 사용한다. DB 연결 실패는 서버 로그의 `request_id`로 추적한다.
- 업무 API의 성공 응답 및 처리하는 오류 상태는 `/openapi.json`에서 확인할 수 있다. 인증이 필요한 가구·사진 등 경로의 `401`에는 `WWW-Authenticate: Bearer`가 포함된다. 사진 콘텐츠 `307`의 `Location`에는 만료되는 URL이 들어가고 `Cache-Control: no-store`와 `Referrer-Policy: no-referrer`를 함께 반환한다. 프록시가 직접 반환한 오류는 공통 JSON 본문이나 요청 ID가 없을 수 있다. 예를 들어 인증·학교 검색 경로의 요청 제한은 `429`이고, 사진 업로드의 전체 요청 본문이 11MiB를 넘으면 Nginx가 `413`을 반환할 수 있다. API의 사진 파일 한도는 10MiB다. 앱은 HTTP 상태부터 확인해 JSON 본문이나 요청 ID가 없는 `413`에도 용량 초과 안내를 표시한다.
- LG 연계 응답에는 `source`(`thinq_virtual` · `team_mock`)를, 제휴 응답에는 `is_partner: true`를 넣어 화면에서 구분 표시한다.

## 가구·동의·사진·공통 작업

아래 경로는 기본 URL 뒤에 붙인다. 역할은 `parent`(부모)와 `member`(조부모 등 가족 공간 구성원)를 제안한다. **승인·알레르기 수정은 `parent` 전용**이며 아이 계정은 없다. `member`의 조회·맛봄 확인 허용 범위는 화면 흐름과 함께 확정한다.

| 메서드 · 경로 | 기능 | 주요 입력 → 응답 |
| --- | --- | --- |
| GET /me | 사용자와 소속 가구 | 인증 → 사용자 ID, 가구 목록·역할 |
| POST /households | 가구 개설 | 표시명 → 가구, 부모 멤버십 |
| GET /households/{hid} | 가구·구성원 조회 | 가구 ID → 표시명, 구성원 별칭·역할 |
| POST /households/{hid}/invitations | 가족 구성원 초대 · 부모 | 부여할 역할(`member`) → 만료 시각, 초대 정보 |
| POST /invitations/accept | 초대 수락 | 인증과 초대 토큰 → 멤버십 |
| DELETE /households/{hid}/members/{member_id} | 구성원 접근 철회 · 활성 부모 | 같은 가구의 `member` ID → `204`. 이미 철회된 경우에도 `204` |
| GET /households/{hid}/consents | 동의 상태 조회 · 활성 구성원 | 가구 ID → 현재 동의 상태와 버전 |
| PUT /households/{hid}/consents | 동의·철회 · 활성 부모 | 동의 항목 네 개와 `expected_version` → 갱신된 동의 상태와 버전 |
| GET /households/{hid}/profile | 가족 조건 조회 · 활성 부모 | 가구 ID → 구성·인원, 아이 별칭·나이·소속, 구성원별 알레르기(`present`/`absent`/`unknown`)와 재료, 어른 목표, 버전 |
| PATCH /households/{hid}/profile | 가족 조건 수정 · 활성 부모 | `expected_version`과 바꿀 필드 → 갱신된 프로필. 민감정보 동의 없이 알레르기 필드를 보내면 `403 ALLERGY_CONSENT_REQUIRED` |
| POST /households/{hid}/images | 냉장고·접시·식단표 사진 업로드 | multipart 파일·유형 → 이미지 ID·처리 상태 |
| GET /households/{hid}/images/{image_id} | 사진 상태 조회 · 활성 구성원 | 이미지 ID → 유형·상태 |
| GET /households/{hid}/images/{image_id}/content | 허용된 사진 조회 · 활성 구성원 | 이미지 ID → 60초 S3 서명 URL로 307 이동 |
| DELETE /households/{hid}/images/{image_id} | 사진 삭제 · 부모 | 이미지 ID → 삭제 상태 |
| GET /households/{hid}/jobs | 작업 이력 | 그래프·상태·커서 → 요약 목록과 다음 커서 |
| GET /households/{hid}/jobs/{job_id} | 작업 상태·결과 | 작업 ID → 작업 스냅샷 |
| POST /households/{hid}/jobs/{job_id}/responses | 확인 후 작업 재개 | 기대 버전·확인 종류·입력 → 작업 스냅샷 |

가구 개설 `POST /households`는 `Idempotency-Key` UUID와 `display_name`을 받는다. 이름 앞뒤 공백을 제거해 `201`로 `household_id`, `display_name`, `role: parent`를 반환한다. 같은 키에 다른 이름은 `409 IDEMPOTENCY_CONFLICT`다. 미인증은 `401`, 잘못된 이름이나 키는 `422`, DB 장애는 `503 HOUSEHOLD_STORE_UNAVAILABLE`이다.

초대 수락 `POST /invitations/accept`는 `Idempotency-Key` UUID와 `token`을 요구한다. 유효한 초대는 `201`로 가구 ID와 멤버십을 반환한다. 미인증은 `401`, 유효하지 않거나 만료된 초대는 `404`, 이미 가입·철회된 멤버십·요청 키 충돌은 각각 `409 ALREADY_MEMBER`, `409 MEMBERSHIP_REVOKED`, `409 IDEMPOTENCY_CONFLICT`다. 형식 오류는 `422`, 저장소 장애는 `503`이다. 가구 응답에는 `Cache-Control: no-store`를 붙인다.

작업 조회 `200`과 재개 `202`는 OpenAPI의 `JobSnapshot` 모델을 공유한다. `pending_input`과 `result`는 그래프·단계에 따라 구조가 달라지며 해당 값이 없으면 `null`이다. 저녁 계획 시작 `202`의 모델은 `DinnerPlanAccepted`다. 작업 조회의 성공과 오류 응답에 `Cache-Control: no-store`를 설정한다.

동의 조회·갱신 성공 응답은 `200`이며 `household_id`, `version`과 네 불리언 필드(`service_use`, `allergy_sensitive_data`, `product_improvement`, `partner_display`)를 반환한다. 미응답 가구는 버전 `0`이며 네 값이 모두 `false`다. `PUT`은 네 값과 `expected_version`을 함께 받는다. 서비스 이용 동의가 `false`인데 다른 동의가 하나라도 `true`이면 `422 SERVICE_CONSENT_REQUIRED`이며 입력값은 반환하지 않는다. 서비스 이용 철회는 네 값을 모두 `false`로 제출한다. 기존 민감정보 동의를 철회하면 동의 이력 저장과 알레르기 삭제가 한 트랜잭션에서 처리된다. 조회·갱신 응답의 `policy_version`은 저장된 문구 버전이며 최초 미응답과 기록 전 이력은 `null`이다. 앱은 문구 버전을 보내지 않는다. 서버는 설정된 현재 문구 버전을 기록하며, 첫 제출이나 선택·문구 버전 변경 시 동의 버전을 1 올린다. 현재 버전에서 선택·문구 버전이 같으면 기존 이력을 유지한다. 버전이 다르면 `409 VERSION_CONFLICT`를 반환한다. 응답을 받지 못한 뒤 같은 버전으로 다시 보냈다가 409가 오면, `GET /households/{hid}/consents`로 현재 값을 조회해 의도한 변경과 비교한다. 값이 다르고 사용자가 계속 변경하려면 조회한 최신 버전으로 다시 제출한다.

가족 프로필은 알레르기 상태를 입력하지 않은 구성원도 `unknown`과 빈 재료 목록으로 반환한다. 그래프 A에서 `known`으로 판단하려면 어른과 아이를 포함한 등록 구성원 모두가 `present` 또는 `absent`여야 한다. 앱은 `unknown`인 구성원을 표시한다. 등록 재료에는 표준 알레르기 코드·별칭 또는 카탈로그 식재료 ID·이름을 쓸 수 있다. 둘 다 인식되지 않은 값은 `422 UNKNOWN_ALLERGY_INGREDIENT`로 반환한다. `error.fields`에 잘못된 항목 각각의 경로(0부터 시작하는 인덱스)와 오류 종류를 담는다. 예를 들어 첫 번째 구성원 항목의 두 번째 재료는 `{"loc":["body","allergies",0,"ingredients",1],"type":"unknown_allergy_ingredient"}`다. 입력 문자열과 구성원 ID는 오류에 포함하지 않는다.

입력이 거절되면 저장된 값과 버전은 그대로다. 기존 값이 ‘없음’이면 앱은 “아직 ‘없음’으로 저장되어 있어요”를 안내하고, 재료를 수정하거나 부모가 ‘아직 몰라요’(`unknown`, 빈 재료 목록)를 직접 저장하도록 한다. `unknown`은 저녁 승인 전 확인 대상이며 도전 채소 선택과 다음 달 메뉴 추천은 `allergy_unconfirmed`로 보류된다.

사진 상태 조회 성공 응답은 `200`이며 `image_id`, `image_type`, `status`를 반환한다. 상태는 `uploading`, `upload_failed`, `stored`, `finalizing`, `finalized`, `deleting`, `deleted`다. 사진이 없거나 해당 가구의 활성 구성원이 아니면 동일하게 `404 IMAGE_NOT_FOUND`를 반환한다. 재촬영 사유는 업로드 실패 응답에서 전달한다. 상태가 `upload_failed`이면 같은 사진과 같은 `Idempotency-Key`로 업로드를 다시 보낸다. 사진 저장소 장애의 응답은 `503 IMAGE_STORE_UNAVAILABLE`이며, 응답의 요청 ID로 로그의 장애 구간(버킷 설정·DB 예약·S3 저장·DB 완료 기록)을 확인할 수 있다.

사진 콘텐츠 조회는 `stored`의 원본 또는 `finalized`의 달력용 이미지를 선택해 `307`과 `Location` 헤더를 반환한다. 그 외 상태, 없는 사진, 다른 가구 또는 철회된 구성원은 `404 IMAGE_NOT_FOUND`다. 앱은 S3로 이동할 때 원잇 Authorization 헤더를 전달하지 않고, 서명 URL을 저장하거나 로그에 남기지 않는다. 발급된 URL은 최대 60초 동안 접근에 사용할 수 있다.

사진 삭제는 활성 부모만 할 수 있다. 가구 밖·철회된 구성원과 없는 사진은 `404 IMAGE_NOT_FOUND`, 활성 비부모는 `403 FORBIDDEN`, 업로드·달력용 사진 생성 중에는 `409 IMAGE_PROCESSING`을 반환한다. 삭제를 시작하면 새 콘텐츠 URL 발급을 차단한다. 원본과 달력용 객체의 삭제가 완료되거나 이미 삭제된 사진을 다시 요청하면 `200`과 `image_id`, `status: deleted`를 반환한다. 저장소 실패 시 `503 IMAGE_STORE_UNAVAILABLE`을 반환하며 같은 삭제 요청을 다시 보낼 수 있다.

이미지 유형은 `fridge`, `plate_after`, `meal_schedule`이다. 오류·재촬영에는 코드와 사용자 안내를 포함한다. 얼굴이 감지된 접시 사진은 영속 저장과 외부 Vision 호출 전에 차단한다(`422 FACE_DETECTED` 제안). 식단표 원본 정리는 확인한 메뉴의 저장이 성공한 뒤 또는 재촬영 후에도 판독 불가로 종료할 때 실행한다. 삭제 실패 시 같은 이미지 ID로 재시도할 수 있으며, 그동안 콘텐츠 URL 발급을 차단한다. 객체 저장 키를 별도 응답 필드로 제공하지 않으며 영구 공개 URL은 발급하지 않는다. 허용 파일 형식·크기와 사진 보존 기간은 합의 대상이다.

식단표(`meal_schedule`)는 흰 배경이어도 글자 대비가 충분하면 업로드할 수 있다. 검사용 회색조 영상의 평균 밝기가 235를 넘으면 `P95 − P01`이 30 이상일 때 선명도 검사를 계속한다. 어두운 사진과 밝지만 대비가 부족한 사진은 `422 IMAGE_LIGHTING`, 초점이 흐린 사진은 `422 IMAGE_BLURRY`다. 얼굴 검사 뒤 밝기 조정 없이 JPEG로 저장한다.

가족 조건 프로필은 첫 수정 전 버전이 `0`이다. `members` 항목은 프로필 내부의 UUID `member_id`, `kind`(`adult` 또는 `child`), `nickname`을 받는다. 아이는 `age`(4~8세)와 `affiliation`(`elementary_school`, `kindergarten`, `daycare`, `none`)을 함께 받는다. 프로필 구성원 ID는 로그인 계정이나 가구 초대의 멤버십 ID와 별개다. `adult_count`·`child_count`는 구성원 목록 기준으로 반환한다.

`PATCH`는 `members`, `adult_goal`, `allergies` 중 전달된 필드를 갱신한다. 목록을 전달하면 해당 목록 전체를 교체한다. `adult_goal: null`은 목표를 지운다. 알레르기 항목에는 `member_id`, `status`, `ingredients`가 필요하다. `present`는 재료를 하나 이상 받으며 `absent`·`unknown`은 빈 배열을 받는다. 미등록·동의 철회 시에는 해당 구성원의 알레르기 상태를 `unknown`으로 반환한다. 철회 시 저장값을 삭제하고 프로필 버전을 올린다. 재동의 후 필요한 정보를 다시 등록한다.

작업 사례

```json
{
  "job_id": "job_123",
  "graph": "dinner_plan",
  "status": "needs_input",
  "version": 3,
  "pending_input": {
    "type": "choose_menu",
    "candidates": [
      {"candidate_id": "c1", "menu_id": "menu_tofu_curry", "name": "두부 채소 카레", "is_new": false, "child_tip": "카레 가루 넣기 전 아이 몫을 덜어 순하게 마무리", "cooking_confirmed": true, "family_confirmed": true}
    ],
    "cannot_cook_option": true
  },
  "result_status": null,
  "result": null
}
```

상태는 `queued`, `running`, `needs_input`, `completed`, `failed`, `expired`를 제안한다(원장 대응은 `contracts/state.md` 5절). 만료된 작업은 재개할 수 없으며 새 작업으로 다시 시작한다. `needs_input`일 때 `pending_input.type`으로 확인 화면과 응답 종류를 결정한다. 예: `{"expected_version":3,"type":"choose_menu","data":{"candidate_id":"c1"}}`. 응답 선점과 멱등성 결과를 MySQL 트랜잭션으로 저장한 뒤 Celery에 작업 ID를 발행한다. 첫 릴리스의 진행 상태 전달은 폴링을 사용한다. `queued`·`running`일 때 처음 30초는 2초 간격, 이후 5초 간격으로 조회한다. `needs_input`과 종료 상태에서는 중단하고, 재접속·응답 제출 직후에는 즉시 작업을 조회한다. 조회·재개 응답은 `confirmed_by`를 숨기고 화면 응답에 쓰는 `product_id`, `label_hash`, `allowed`는 유지한다. 부모의 보류 결과 `details.issues`에는 `code`, `message`, 선택적 `target.ingredient_id`를 반환한다. 일반 구성원은 가전 부족 등 공개 가능한 사유와 고정 안내 문구만 받는다. 알레르기 확인 항목은 `issues`, `needs_confirmation` 및 대기 화면의 확인 목록에서 제외한다. 세부 사유가 없으면 앱은 부모 확인이 필요하다고 안내한다.

작업 이력은 `GET /households/{hid}/jobs`로 조회한다. 활성 가구 구성원만 조회할 수 있고, 가구 밖 요청은 404다. `graph`와 공개 `status`로 필터링하며 `running`에는 원장의 `resuming`도 포함된다. 생성 시각과 ID 내림차순으로 정렬한다. `limit` 기본값은 20, 최댓값은 100이며, 다음 페이지에는 같은 필터와 `next_cursor`를 전달한다. `items`에는 작업 ID·그래프·상태·버전·결과 상태·생성/갱신 UTC 시각이 들어간다. 상세 입력·결과는 단건 조회에서 확인한다. 마지막 페이지의 `next_cursor`는 `null`이고 응답은 `no-store`다.

### 작업 재개 응답

`POST /households/{hid}/jobs/{job_id}/responses`는 Bearer 토큰과 UUID 형식의 `Idempotency-Key`를 받는다. 본문에는 `expected_version`, `type`, `data`를 보낸다. 서버는 현재 활성 멤버십과 저장된 대기 종류·선택지를 기준으로 검사한다. `confirm_meal`과 `submit_plate_image`에는 부모와 구성원이 응답할 수 있다. 해당 확인에 응답할 수 없는 활성 구성원은 `403 FORBIDDEN`, 가구 밖·철회·없는 작업은 `404 JOB_NOT_FOUND`를 받는다.

대기 중에 응답 기한이 지났거나 이미 `expired`로 처리된 작업에는 `409 DEADLINE_PASSED`를 반환한다. 앱은 작업 상태를 다시 조회해 기한이 지났음을 안내하고 같은 응답을 재전송하지 않는다. 그 밖에 대기 상태를 벗어났거나 버전이 다른 작업에는 `409 VERSION_CONFLICT`를 반환한다. 식후 기록(B)처럼 기한 만료 때 부분 기록을 저장하고 `done`이 된 작업도 대기 상태를 벗어난 것이므로, 늦은 응답에는 `DEADLINE_PASSED`가 아니라 `409 VERSION_CONFLICT`를 반환한다. 앱은 재조회한 결과(예: '기한이 지나 먹은 것까지만 기록했어요')를 보여 준다(#328 12/11 격리 확인). 최신 상태를 조회한 뒤 입력 대기 상태일 때만 새 응답을 보낼 수 있다. 같은 키에 다른 입력은 `409 IDEMPOTENCY_CONFLICT`를 반환한다. 대기 종류나 답변이 유효하지 않으면 `422 INVALID_JOB_RESPONSE`를 반환한다. 요청 키가 없거나 UUID가 아니면 `422 INVALID_IDEMPOTENCY_KEY`다.

그래프 A의 새 응답은 현재 가구의 서비스 이용 동의가 있어야 수락한다. 없으면 `403 SERVICE_CONSENT_REQUIRED`를 반환하며 응답 수락과 작업 재발행은 하지 않는다. 이미 수락한 요청은 같은 멱등성 키와 입력으로 재전송하면 기존 응답을 반환한다.

수락된 요청은 `202`와 버전이 증가한 `running` 스냅샷을 반환한다. 같은 키·같은 입력의 재요청은 최초 스냅샷을 반환한다. Celery 발행에 실패해도 이미 저장한 응답은 보존하므로 `202`를 반환한다. 앱은 작업 조회로 다음 상태를 확인한다.

## A. 단골 메뉴·저녁 계획·장보기·가상 오븐

저녁 계획 시작 API는 새 작업과 멱등성 결과를 MySQL에 커밋한 뒤 Celery에 작업 ID를 발행한다. 같은 키·같은 입력의 재요청은 기존 ID를 반환한다. 큐 발행에 실패해도 저장된 작업은 `queued`로 남으며 API는 `202`를 반환한다.

| 메서드 · 경로 | 기능 | 주요 입력 → 응답 |
| --- | --- | --- |
| GET /households/{hid}/menus | 가족별 검수 메뉴 검색 · 부모 (#110 1차) | 검색·식품군·단골 필터·페이지 → 검수 메뉴 목록 |
| GET /households/{hid}/menus/{menu_id} | 메뉴 상세 · 부모 (#110) | 메뉴 버전 생략 시 최신 검수 버전 → 전체 재료·제품별 확인 항목 |
| PUT /households/{hid}/menus/{menu_id}/confirmation | 가족별 메뉴 확인 · 부모 (#110) | 메뉴·프로필·확인 버전, 재료별 제품 답변, 요청 키 → 메뉴 한 건의 확인 기록 |
| GET /households/{hid}/favorite-menus | 단골 메뉴 조회 · 활성 구성원 | 가구 ID → `menu_ids`·`version` |
| PUT /households/{hid}/favorite-menus | 단골 메뉴 설정 · 부모 | `menu_ids` 최대 20개·`expected_version` → 갱신 결과 |
| POST /households/{hid}/dinner-plans | 저녁 계획 작업 시작 | 식사일, 선택 입력(어른 점심·어른 목표) → 202, 작업 ID·queued 상태 |
| GET /households/{hid}/dinner-plans | 저녁 계획 이력 | `start_date`·`end_date`·`limit`·`cursor` → `items`·`next_cursor` |
| GET /households/{hid}/dinner-plans/{plan_id} | 계획 상세 | 계획 ID → 확정 메뉴·아이 몫 팁·재료 확인 결과·부족 재료·검증 상태·승인자. 도전 채소가 있으면 `challenge_guide`(`form`·`prep`·`serve` 중 있는 글자만, 없으면 `null`)로 모양·준비·놓는 법을 함께 준다(#375) |
| GET /households/{hid}/shopping-list | 장보기 조회 | 페이지 → 부족 재료 항목·상태 |
| PATCH /households/{hid}/shopping-list/{item_id} | 구매 상태 변경 · 부모 | 구매 여부·기대 버전 → 갱신 항목 |
| POST /households/{hid}/shopping-list/{item_id}/partner-link | 제휴몰 연결 요청 · 부모 | 항목 ID → 외부 연결 정보(시연은 모의), 이동 기록 |
| GET /households/{hid}/appliances | 연결 가전 조회 | 가구 ID → 가상 오븐 지원 여부·`source` |
| GET /households/{hid}/appliances/oven | 오븐 현재 상태 · 활성 구성원 | 가구 ID → `state`(LG `currentState`)·`source` |
| POST /households/{hid}/dinner-plans/{plan_id}/oven-preheat | 가상 오븐 예열 · 부모 | `Idempotency-Key` 필수, 오븐을 쓰는 `approved` 계획만(아니면 `409`) → 예열 접수·`source`(`thinq_virtual`·`team_mock`) (#113) |

장보기 항목은 직접 조리 승인 때 최종 `to_buy`와 같은 재료의 `need_min`·`need_max`를 저장한다. 저녁 계획 상세의 재료와 장보기 항목은 메뉴 상세와 같은 부엌 표현을 `display_amount`(예: `약 반 개 (80g)`)로 함께 준다. `null`이면 숫자와 단위를 그대로 보여 준다. 목록 API는 활성 구성원이 커서로 조회한다. 구매 여부는 부모만 기대 버전으로 변경할 수 있다. 제휴 링크는 부모가 버튼을 누른 시점에 서비스 이용·제휴 표시 동의를 확인하고, 요청을 기록한 뒤 `is_partner: true`와 `source: partner_mock`을 반환한다. 모의 링크는 예시 페이지이며 그 주소에 가구·재료 정보를 넣지 않는다.

A의 확인 종류 제안은 `choose_menu`, `choose_substitute`, `approve_substitute`, `submit_fridge_image`, `confirm_ingredients`, `choose_alternative`, `resolve_ingredients`, `approve_plan`이다(입력 형식은 `contracts/state.md` 6절). A10 장보기 연결·A11 오븐 예열은 대기 종류가 아니라 승인 후 별도 API다(확정: 2026-11-30 R2 결정·2안, R6 동의 #143).

- A4 메뉴 선택 전 부모는 같은 `choose_menu` 응답에 `data: {"refresh": "stock"|"next"|"restore"}`를 보낼 수 있다. 재고 저장 후 홈 진입 시 `stock`으로 최신 재고·가족 조건을 반영하고, 부모의 당겨 새로고침은 `next`로 이미 보여 준 메뉴를 제외해서 한 번 순위를 계산한다. 미노출 후보가 소진되면 `refresh_exhausted: true`를 반환하고, 마지막 목록이 부적격이어도 최초 목록 복원 안내를 유지한다. `restore`는 최초 후보를 최신 가족 조건과 재고로 재검사하고 최초 목록이 모두 부적격이면 이전에 표시했던 적격 후보를 순서대로 복원한다. 저장 후보가 모두 무효화됐으면 명시적인 새 조건 추천을 안내한다. 성공하지 않은 재고 저장은 자동 호출하지 않는다. 선택 이후·승인된 작업은 변경하지 않으며 기존 작업 버전·멱등성·부모 권한 검사를 유지한다.
- 사전 검증(급식 겹침·알레르기)을 통과한 후보만 `choose_menu`에 담는다. 반려 후보는 내보내지 않는다.
- `choose_menu` 후보와 `choose_alternative`의 메뉴 선택지에는 `cooking_confirmed`가 있다. 메뉴 목록과 같은 기준으로 팀 직접 조리 확인(`verified`)이면 `true`, 데이터 검수만 마친 메뉴(#375 스위치)면 `false`이고 앱은 '조리 확인 전'으로 표시한다.
- 같은 후보·선택지에 `family_confirmed`가 있다(#386 PM 결정, R3 구현, 화면은 R4). 오늘 조건에서 남은 확인 항목(알레르기 모름·미등록, 성분 미확인 등 `needs_confirmation`)이 없으면 `true`(일반 추천)다. 등록된 알레르기 재료가 든 메뉴는 이 값과 관계없이 후보에서 빠진다. `false`이거나 값이 없으면(`null`, 이 필드 전에 시작한 작업) '확인 필요 후보'로 표시하고 A8의 부모 확인·재검사를 거친다. `cooking_confirmed`(팀 조리 확인)와는 다른 값이다. `true`인 후보가 없으면 일반 추천은 0개다.
- **재고 요약(#459, R3 #464 필드, 화면은 R4):** 가구 재고를 쓴 추천이면 `choose_menu` 후보에 `stock_summary: {"have": 3, "total": 5, "missing_names": ["두부"], "unknown_count": 1}`가 있다. 재고가 없거나 모두 미확인이면 필드가 없고, 앱은 재고 표시를 생략한다. 미확인 재료는 장보기 대상이 아니다. 후보 순서는 서버가 가족 확인 → R3 `stock_tier` 순으로 정하며 `stock_tier`는 앱에 보내지 않는다.
- `confirm_ingredients`는 사진에서 미확인인 재료와 사진 없이 확인할 양념·한도 초과 재료의 있어요/없어요 응답이다. 질문 항목은 `source: photo|manual`과 `pantry`를 포함한다. Flutter에서는 있는 재료를 항목별로 체크하고 없거나 이번에 빼고 싶은 재료를 따로 골라 한 요청으로 제출한다. 기본 양념(`pantry: true`)에만 ‘모두 있어요’를 제공한다(기획서 13·20쪽). 일반 재료는 항목별로 보여 주고, ‘남은 재료 모두 있어요 (N개)’로 아직 답하지 않은 재료만 한 번에 있어요로 고를 수 있다. 없어요·모름으로 답한 재료는 바꾸지 않으며 제출은 부모가 따로 누른다(R5 승인 2026-12-14, #399). 서버 응답 형식은 같다.
- A8에서는 제품 ID·라벨 해시가 확정되고 서버가 `label_checked_ok`를 허용한 시연용 성분표만 묶어 보낼 수 있다. 제품이 불명확하거나 해시가 충돌하는 항목과 알레르기 미확인은 따로 처리한다. A8을 제출해도 A9 부모 승인 및 서버 재검사를 거친다.
- **부모 제품 표시 확인(#400, R6):** 운영에는 제품 자료가 없으므로 Worker가 A8·A9 재검사마다 재료별로 이번 작업 전용 제품 ID `family:{job_id}:{ingredient_id}:p{프로필 버전}`을 붙인다. 알레르기가 모두 확인된(‘모름’ 없음) 가구는 `label_unchecked` 항목에서 `label_checked_ok`(화면: ‘표시 확인했어요 · 괜찮아요’)를 고를 수 있다. 앱은 `proof_id: "family-proof:{product_id}"`를 보내고, API는 A8 응답을 받는 같은 트랜잭션에서 부모의 확인을 `dinner_label_declaration`(마이그레이션 037)에 저장한다. 다른 작업·재료의 제품 ID, 다른 `proof_id`, 요청 이후 바뀐 프로필 버전은 `422 INVALID_JOB_RESPONSE`다. Worker는 **현재 프로필 버전과 같은** 확인만 증빙으로 쓰므로, 확인 뒤 알레르기를 바꾸면 A9에서 `held`다. 확인은 그 작업에만 쓰고 다음 저녁에 재사용하지 않는다. 앱은 ‘남은 재료 모두 표시 확인했어요 (N개)’ 묶음 선택을 제공한다(아직 고르지 않은 재료만, 자동 제출 없음, 2026-12-15 팀 결정). 새 API는 없고, 배포 전 마이그레이션 037을 적용한다.
- **살 재료의 표시 확인 차단(#429, R5 결정 2026-12-16):** A8에서 '없어요'로 답해 장보기로 넘어갈 재료는 `allowed`에 `label_checked_ok`가 없고 `checks[]`에 `to_buy: true`가 붙는다. 이 재료에 `label_checked_ok`를 보내면 `422`다. 부모는 빼거나 '모르겠어요'로 보류하고(빼도 대신할 메뉴가 없으면 보류), 산 뒤 새 저녁 계획에서 실제 포장을 확인한다.
  - 작업 조회에서 `pending_input.type: confirm_ingredients`이고 `final: true`일 때, 사진 확인 장애의 안내가 필요한 경우에만 선택 필드 `pending_input.reason`을 보낸다. `vision_unavailable`이면 Vision을 사용할 수 없어 재촬영 없이 최종 질문을 보낸다. `photo_unavailable`은 현재 가구의 저장 완료 사진을 불러올 수 없다는 뜻이며, 재촬영·사진 질문을 아직 사용하지 않았다면 전체 재촬영을 한 번 요청하고, 합산 횟수를 한 번이라도 사용했다면 최종 질문의 사유로 보낸다.
  - 일반 재료 질문이나 위 두 사유 없이 상한에 도달한 최종 질문에는 `reason`이 없다. 이 값은 화면 안내용이며 부모가 재료 유무를 제출하는 요청 본문에는 넣지 않는다(#245, [상태 계약](contracts/state.md) 6절).
- 확정 계획 조회는 활성 가구 구성원에게 허용한다. 가구 밖 사용자와 없는 계획은 동일하게 `404 DINNER_PLAN_NOT_FOUND`를 반환한다. 응답에는 `Cache-Control: no-store`를 설정한다.
- 목록의 날짜 범위는 양 끝을 포함한다. 식사일·계획 ID 내림차순으로 정렬한다. 같은 식사일의 순서는 승인 시각과 무관하다. `limit`의 기본값은 20, 최대 100이다. 다음 페이지에는 같은 날짜 범위와 반환된 `next_cursor`를 사용한다. 마지막 페이지는 `next_cursor: null`이다.
- 상세 조회에는 확정 메뉴, 승인자·UTC 시각, 아이 몫 팁, 재료·구매 목록 및 아이별 식후 기록 작업 ID가 포함된다. 이전에 팁을 저장하지 않은 계획은 `child_tip: null`이다. 대체 상품은 `status: substitute`와 `product`를 반환하며, 재료·구매 목록은 `null`이다. 확인 증빙 ID와 내부 기록은 응답에 포함하지 않는다.
- 목록·상세에서 저장된 계획을 해석하거나 응답 형식을 검증할 수 없으면 `500 DINNER_PLAN_DATA_INVALID`를 반환한다. 목록에 정상 행과 손상된 행이 섞여 있으면 부분 목록 없이 해당 요청 전체에 같은 500을 반환한다. 저장소 연결·조회 장애는 `503 DINNER_PLAN_STORE_UNAVAILABLE`을 반환한다.
- 그래프 A 승인 작업의 결과에는 확정 계획의 `plan_id`·`version`과 `meal_record_jobs: [{child_id, job_id}]`가 들어간다. 승인 저장 시점에 등록된 아이별로 B1 작업을 한 건씩 만들며, 등록 아이가 없으면 빈 목록을 반환한다. 각 B 작업은 해당 `job_id`로 조회·응답한다.
- 부모는 최신 작업 조회의 `version`을 `expected_version`으로 넣어 승인 응답을 제출한다. 제출이 수락되면 `202`를 반환하며, 작업 버전이 다르면 `409 VERSION_CONFLICT`를 반환한다. Worker는 승인 확정 전에 최신 알레르기·성분을 재검사한다. 미확인 성분이나 알레르기 모름으로 확정할 수 없으면 작업 조회에서 `status: completed`, `result_status: held`, `result.reason: needs_confirmation`을 반환한다. 별도의 검증 문제가 있으면 `result.reason: validation_failed`로 보류될 수 있다. 승인 여부는 작업 조회 결과를 기준으로 판단한다.
- 새 저녁 계획은 가구의 서비스 이용 동의가 있어야 시작한다. 미동의·철회 상태에서는 `403 SERVICE_CONSENT_REQUIRED`를 반환한다. 이미 받은 작업 ID는 같은 멱등성 키와 입력으로 재조회할 수 있다. Worker가 실행 전이나 최종 저장에 앞서 철회를 확인하면 `status: completed`, `result_status: held`, `result.reason: service_consent_required`로 끝나며 계획·장보기·식후 기록 작업은 생성하지 않는다. 민감정보 동의 조건과 알레르기 재검사는 별도로 적용한다.
- 장보기 연결은 부모 요청 시 부족 재료 1개부터다. 제휴 표시를 끈 가구에는 제휴 연결·대체 상품을 노출하지 않는다.
- **가상 오븐(#113·#124, 현재 오븐은 팀 Mock):** 앱 → 원잇 API → 오븐 순서로 HTTP 요청을 보낸다. 부모가 버튼을 누른 경우에만 서버가 오븐을 호출한다(그래프 밖 별도 API). **실제 LG 서버·기기는 호출하지 않는다.** 기본 오븐은 API 프로세스 안의 팀 Mock(`/mock/thinq`, OpenAPI 제외, 프로세스 전용 토큰이 없으면 `404`)이며 LG가 공개한 ThinQ API의 경로·헤더·본문 형식을 따른다.
  - **지원 여부:** `GET /appliances`는 활성 구성원에게 `oven.preheat_supported: true`와 `oven.source`(`team_mock`·`thinq_virtual`)를 반환하고 오븐은 호출하지 않는다. `source`는 서버 설정의 호출 주소로 정한다.
  - **예열 요청:** `POST .../oven-preheat`는 같은 가구의 직접 조리 승인 계획이고 오븐을 쓰는 메뉴일 때만 오븐에 `PREHEATING` 명령을 보낸다. 오븐이 받으면 `200`과 `status: requested`, `preheat_id`, `plan_id`, `source`를 반환한다. `requested`는 명령 접수이며 예열 완료가 아니다. 앱 연결 전에 저장된 응답은 같은 키 재요청에서 `status: simulated`로 돌아온다.
  - **상태:** `GET /appliances/oven`은 LG `runState.currentState` 값(`INITIAL`·`PREHEATING`·`PREHEATING_IS_DONE` 등)을 `state`로 반환한다. 앱은 이 값을 읽은 경우에만 '예열 중'·'예열 완료'로 표시한다. 팀 Mock은 요청 뒤 60초 동안 `PREHEATING`이다.
  - **중복·재시도:** 같은 키·같은 계획의 재요청은 오븐을 다시 부르지 않고 처음 결과를 반환한다. 실패한 요청은 저장하지 않으므로 같은 키로 다시 보낼 수 있다. 시간 초과는 명령 전달 여부를 알 수 없어 재시도 때 예열 명령이 한 번 더 갈 수 있다.
  - **오류:** 승인되지 않은 계획 `409 OVEN_PLAN_NOT_APPROVED`, 오븐을 쓰지 않는 메뉴 `409 OVEN_NOT_USED`, 다른 계획에 같은 키 `409 IDEMPOTENCY_CONFLICT`, 원격 제어 꺼짐 `409 OVEN_REMOTE_CONTROL_OFF`, 오븐 상태상 불가 `409 OVEN_STATE_CONFLICT`, 3초 안에 응답 없음 `504 OVEN_TIMEOUT`, 연결·인증 실패 `503 OVEN_UNAVAILABLE`.
  - **화면:** 앱은 계획 상세의 `oven_preheat_supported`가 `true`인 오늘 계획에서 부모에게만 예열 버튼을 보인다. 이 값은 검수 메뉴의 조리 단계에 오븐이 나오거나 선택 가전에 오븐이 있을 때만 `true`다(가전 일반 목록 `required_any_of`는 근거로 쓰지 않는다).
  - **온도:** 예열 명령에 온도를 보내지 않으며, 부모가 레시피를 보고 오븐에서 맞춘다. LG 문서의 예시 오븐 프로필에서 희망 온도는 읽기 전용이지만, [LG 공식 SDK](https://github.com/thinq-connect/pythinqconnect)에는 조리 시작(`START`)과 함께 온도를 보내는 함수가 있어 지원 여부는 기종의 프로필에 따라 다를 수 있다(실제 기기 미확인).
  - **LG 가상 오븐 전환(제안, 미검증):** LG ThinQ Simulator 권한과 사용 허락을 받은 뒤 `ONEEAT_THINQ_BASE_URL`(`https://api-kic.lgthinq.com`), `ONEEAT_THINQ_DEVICE_ID`, `ONEEAT_THINQ_PAT_FILE`, `ONEEAT_THINQ_API_KEY`를 API 컨테이너에 넣으면 코드 변경 없이 호출 주소가 바뀐다. LG 문서는 개인 토큰(PAT)을 개인적·비상업적 용도로 제한하고, 그 밖의 서비스에는 LG의 서면 동의를 요구한다. 토큰은 서버에만 두고 응답·로그에 넣지 않는다.
  - **실패 시연:** API 환경 변수 `ONEEAT_THINQ_MOCK_FAULT`에 `timeout` 또는 ThinQ 오류 코드(예: `2301`)를 넣는다.
  - 근거(2026-12-17 확인): [ThinQ API](https://smartsolution.developer.lge.com/ko/apiManage/thinq_connect), [오븐 프로필](https://smartsolution.developer.lge.com/ko/apiManage/device_profile), [ThinQ Simulator](https://simulator.lgthinq.com/userLogin.do).

### 반찬 담기

- A4 `choose_menu`에 `side_selection: true`가 있을 때만 부모가 `{candidate_id, include_sides: true}`로 반찬 선택을 요청할 수 있다. R3 추천 Tool과 승인 가능한 검수 버전이 있어야 선택지가 나온다. 기존 응답과 대체 상품 경로는 기존대로 진행한다.
- `choose_sides`에는 메인 이름과 `options[]: {menu_id, version, name, place}`가 온다. 부모는 `data: {"menu_ids": [...]}`로 제안된 국·채소 반찬·김치 자리당 하나를 담을 수 있다. 빈 배열은 메인만 선택한다. 중복, 같은 자리 두 개, 제안되지 않은 ID는 422다. 기존 작업 응답의 권한·버전·멱등성 규칙이 적용된다.
- A5는 공통 재료를 한 번 묻고 사진 대상은 최대 6개다. A8·A9는 모든 선택 메뉴의 버전과 조건을 다시 검사한다. 제안할 수 없는 반찬, 단위 충돌이나 미확인 성분은 승인으로 넘기지 않는다. A7에서 메인만 계속할 수 있으며 메인을 대체하면 앞서 담은 반찬을 함께 빼고 그 사실을 화면에 표시한다.
- Worker의 `ONEEAT_SIDE_BASKET` 기본값은 `off`다. 꺼져 있으면 반찬 담기를 제안하지 않고 메뉴 선택 뒤 재료 확인으로 진행한다. 읽기 전용 `+ 반찬 찾기`는 별도다.
- 승인 대기와 승인된 저녁 계획 상세의 선택 필드 `side_dishes[]: {menu_id, version, name, place, child_tip}`에 반찬을 표시한다. 장보기 분량은 같은 단위와 환산 가능한 단위(물 g·ml, 큰술·작은술)를 합친다. 적당량이 섞이면 정확한 차감에서 제외한다. 근거 없는 중량·개수 변환은 보류한다. 도전 채소는 메인 기준을 유지하며, 식품군은 검수된 메인·반찬 값을 한 끼에서 중복 없이 집계한다.

### A.1 메뉴 목록·가족별 확인 (#110 계약 초안)

**정책 확정 범위.** 화면은 오늘 저녁 TOP 3, 가족 확인한 메뉴, 후보 메뉴 순서로 구성한다. TOP 3는 그래프 A의 `choose_menu`에서 읽는다. 아래 두 목록은 팀 데이터 검수를 통과한 최신 메뉴 중 R3가 현재 가구 조건으로 보여 줄 수 있다고 판정한 항목을 읽는다. 가족 확인은 메뉴별로 부모가 제출하고, 서버가 저장 및 유효성 판정을 담당한다. 식품 데이터 AI 교차 검수, 팀 직접 조리, 가족 확인, 저녁 승인은 독립된 상태다. 기획서 30~32쪽과 #254 PM 결정은 [메뉴 검수 정책](planning-review/menu-review-policy.md)을 따른다.

**구현 상태.** #110은 #262의 R3 목록 카탈로그를 부모용 조회·상세·가족 확인 저장에 연결한다. 운영 제품 근거(#74)를 연결하기 전에는 제품 확인이 필요 없는 검수 메뉴만 확인 저장을 허용한다. 가족 확인 여부로 목록을 나누는 필터와 그래프 A의 신규 후보 자격 연결은 후속 제안이다. 12/14 산출물 제출과 12/22 발표(예정)에는 기존 `verified` 필터 및 합성 검수 카탈로그 시연 범위를 유지한다.

#### 메뉴 목록 · 1차 구현

- 검색 분류(#456)는 전체일 때 `category`와 `course`를 생략하고, 한 끼 요리 `category=one_dish`, 메인 요리 `main`, 국·탕·찌개·전골 `soup`, 반찬 `side`(김치 포함)를 쓴다. 기존 `role`·`course` 등과 같이 주면 교집합이다. 분류는 목록에만 적용하며 메뉴 역할과 추천 자격은 바꾸지 않는다.
- `GET /households/{hid}/menus`는 활성 부모가 조회한다. 입력은 `q`(최대 100자, 메뉴 이름과 재료 이름에서 찾되 양념·기름·물·육수 재료는 제외, 띄어쓰기와 계란/달걀·쇠고기/소고기 표기 차이는 무시, #417), `food_group`(곡류·단백질·채소·과일·유제품), `favorite_only`(기본 false), `sort`(`favorites_first` 기본 또는 `name`), `child_split`(`together`·`split`·`pending`, 생략 시 전체, #309), `role`(`one_dish`·`main`·`soup`·`side`·`kimchi`·`unknown`, #316), `cuisine`(한식·양식·중식·일식·동남아·퓨전·기타, #316), `course`(`main`·`side`, 메인/사이드 탭, #316), `cooking_method`(`국·탕` | `찌개·전골` | `볶음` | `조림` | `구이·전` | `무침·나물` | `찜` | `기타`, 여러 번 주면 '또는'), `main_ingredient`(`고기` | `해산물` | `달걀·두부` | `채소` | `기타`, 여러 번 주면 '또는'), `keep`(true면 밑반찬만), `offset`(기본 0), `limit`(1~50, 기본 20)이다. 검수·가구 조건·검색·식품군·단골·아이 몫 분리 필터를 적용한 뒤 정렬·페이지 처리한다. 단골을 먼저 보는 경우에도 각 구역에서 이름과 메뉴 ID로 순서를 고정한다.
- 응답은 `status`, `total`, `next_offset`, `catalog_scope`, `items[]`다. 항목은 `menu_id`, `version`, `name`, `main_food_group`, `favorite`, `cooking_confirmed`, `time_measured`, `child_split`, `needs_confirmation[]`를 제공한다. `child_split`은 `together`(함께 먹기), `split`(매운 양념 전 분리 안내 있음), `pending`(분리 판단 대기, 아이가 있는 가구의 추천에서 보류)이며 맵기 단계가 아니다. `course`·`role`·`cooking_method`·`main_ingredient`·`keep`·`cuisine`은 메뉴 분류(#316)이고 미분류면 `null`이다. `course`·`cooking_method`·`main_ingredient`·`keep`은 `menu_class.py` 규칙으로 계산하고, `cuisine`과 무게 없는 메뉴의 주재료는 AI 추정이다. 서로 다른 필터는 '그리고'로 거른다. 상세의 재료 항목에는 `vegetable_form`(`{form, position, step}` 또는 `{stock_only: true}`, 없으면 `null`)이 붙는다. 각 메뉴의 `confirmation: {status, version, confirmed_menu_version}`도 반환한다. `confirmed`는 확인 버전·최신 조건이 일치할 때, `reconfirm_required`는 저장 이후 버전이 바뀌거나 미확인 항목이 생겼을 때 표시한다. 최초에는 `not_confirmed`이고 확인 버전은 0이다. 가족 확인 여부로 두 구역을 나누는 필터는 후속 계약에서 추가한다.
- 가족의 제외 재료가 있어도 검수 통과 변환 메뉴를 포함한다(`catalog_scope: reviewed`). 목록과 상세에서 실제 사용하는 재료별로 제외한다. 등록한 재료의 표기 변형과 이름이 포함된 재료도 보수적으로 제외한다(예: 양파 → 다진 양파·양파가루). 해석할 수 없는 제외 재료는 계속 보류한다. 제품 확인이 남으면 `needs_confirmation`을 반환한다.
- 미인증은 `401 UNAUTHENTICATED`, 가구 밖 또는 철회된 구성원은 `404 HOUSEHOLD_NOT_FOUND`, 활성 일반 구성원은 `403 FORBIDDEN`이다. 입력 형식 오류는 `422 VALIDATION_ERROR`, 저장소 연결 실패는 `503 MENU_LIST_STORE_UNAVAILABLE`, 저장된 값·카탈로그 오류는 `500 MENU_LIST_DATA_INVALID`를 반환한다. 응답에는 `Cache-Control: no-store`가 적용된다.

#### 메뉴 목록 · 후속 계약

- `GET /households/{hid}/menus`는 인증된 활성 부모가 호출한다. 세 메뉴 경로 모두 성공·오류 응답에 `Cache-Control: no-store`를 적용한다. 일반 구성원은 `403 FORBIDDEN`, 가구 밖 또는 철회된 구성원은 `404 HOUSEHOLD_NOT_FOUND`다.
- 입력은 `q`(이름 검색), `food_group`(곡류·단백질·채소·과일·유제품), `favorite_only`, `section`(`confirmed`·`candidates`, 생략 시 전체), `sort`(`favorites_first` 기본·`name`), `offset`(기본 0), `limit`(1~50, 기본 20)이다. 두 구역의 더보기는 같은 검색·필터·정렬과 각 구역의 `next_offset`을 사용한다. 목록에서는 팀 검수 자격과 가구 조건을 먼저 적용하고, 가족 확인 상태와 화면 필터를 적용한 결과를 정렬·페이지 처리한다. 같은 이름은 메뉴 ID로 순서를 고정한다. `total`은 해당 필터 기준, 마지막 페이지의 `next_offset`은 `null`이다.
- 목록의 `status`는 R3의 `ok`, `no_menu`, `excluded`, `not_found`, `allergy_status_missing`, `allergy_unresolved`, `conditions_invalid`를 전달한다. 검색 조건과 별도로 `confirmed_menu_state`(`available`·`none_confirmed`·`filtered_out`)를 내려 첫 사용과, 저장된 확인은 있지만 최신 조건·버전·제품 기준에 맞는 확인이 없어진 경우를 구분한다.
- `items[]`의 현재 Tool 필드는 `menu_id`, `version`, `name`, `main_food_group`, `favorite`, `cooking_confirmed`, `time_measured`, `child_split`, `course`, `role`, `cooking_method`, `main_ingredient`, `keep`, `cuisine`, `needs_confirmation[]`이다. HTTP 응답은 여기에 `confirmation: {status, version, confirmed_menu_version}`을 붙인다. `status`는 `confirmed`(가족 확인함), `not_confirmed`(가족 확인 전), `reconfirm_required`(재확인 필요)다. `confirmed` 구역은 현재 유효한 확인만, `candidates` 구역은 확인 전·재확인 필요만 담는다. 검색과 정렬은 두 목록에만 적용하며, 가족 확인을 저장해도 이미 표시된 TOP 3는 유지한다.
- R3 목록 후속 필드는 `ingredient_preview[]`, `product_check_count`, `time_minutes`, `applied_checks[]: {code, basis}`를 제안한다. 시간 값이 없으면 `null`, 값이 있고 `time_measured: false`면 예상으로 표시한다. `cooking_confirmed: false`는 팀 직접 조리 확인 전으로 표시한다. 검사가 실제로 적용된 경우에만 `applied_checks`에 넣고, 메뉴 탈락으로부터 가구원의 알레르기 값을 추측할 수 있게 하는 개인별 사유는 목록 응답에 노출하지 않는다.

#### 메뉴 상세와 제품 확인

- `GET /households/{hid}/menus/{menu_id}?version=…`은 목록 카드 버전을 받아 현재 표시 가능한지 다시 검사한다. 반환 항목은 목록 카드 정보와 `profile_version`, `can_confirm`, `ingredients[]: {ingredient_id, name, amount, unit, amount_basis, display_amount, pantry, allergen_ingredients, check_allergens}`, `product_checks[]: {ingredient_id, product_id, label_hash, requested_codes, allowed}`다. `requested_codes`는 부모에게 제품 표시를 묻는 코드 목록이다. 전체 재료와 양념 원재료를 포함한다. 분량 또는 원재료 정보가 미확인이면 `null`로 표현한다. `product_checks`에 포함된 재료는 `allergen_ingredients: null`로 제공하고 “성분표 확인 필요”로 표시한다. 이때 `check_allergens`(예: 국간장 `["밀"]`)가 있으면 “제품에 따라 밀이 들어 있을 수 있어요”처럼 함께 안내한다. 다른 재료는 빈 목록이다. 가족 인원 기준의 추정 분량은 `amount_basis: household_estimate`로 표시한다. 기본 조리 단위는 원문과 재료명·중량이 맞는 경우 원문에 적힌 생활 단위를 우선한다. 인원 조정 후 통달걀과 낱개로 쓰는 새우 등은 올림한 수량을 상세·승인·장보기에서 함께 쓴다. 일반 요리의 통달걀에 개수 근거가 없으면 1개 약 50g으로 추정하고 제과류·달걀물은 중량을 유지한다. `display_amount`는 원문 환산이나 부엌 계량 표현을 담는 선택 문구다(예: `약 2작은술 반 (12g)`, `한 꼬집 (0.3g)`, `약 반 개 (80g)`, `300ml`, `적당량`). 해당 없으면 `null`이고 `amount`·`unit`을 그대로 보여 준다.
- 제품 정보는 서버에서 정한다. 화면에서 읽은 `product_id`와 `label_hash`를 같이 제출하고, 부모는 재료마다 실제 사용 제품 표시에 해당 항목이 있는지를 답한다. 운영 제품 근거(#74)를 연결한 뒤에는 제품과 표시를 특정한 항목에 `declare`(표시 있음·없음 응답)를 제공할 예정이다. 제품·표시를 특정할 수 없을 때는 `exclude`·`unresolved`만 제공하며, 두 선택은 해당 메뉴를 확인 완료로 저장할 수 없는 상태를 뜻한다. 확인할 제품이 없는 메뉴도 부모가 상세에서 명시적으로 확인한다. 포괄 동의나 단골 선택은 제품 표시 확인을 대신하지 않는다.

- 상세의 `steps`는 검수된 최신 레시피 버전의 조리 단계다. `common`, `adult`, `child`는 각각 `{no, text}` 목록이고, 분리 안내가 있으면 `split: {after_step, instruction}`을 준다. 단계가 없는 구간은 빈 목록이다. 공통 단계 뒤의 어른·아이 마무리는 각 대상별로 표시한다. 실제 조리 확인 여부는 기존 `cooking_confirmed`로 구분한다. 상세 조회는 A4 후보·대기를 변경하지 않는다. `steps.guide`는 요리를 처음 하는 사람용 안내이고 없으면 `null`이다. `{tools[], before_start[], steps: {common|adult|child: [{no, title, text, cues[], terms[{word, text}]}]}, tip, rewritten, method, sources[{name, url}]}`이며, 원래 `text`는 바꾸지 않는다. `text`는 원문 단계를 AI가 쉬운 문장으로 다시 쓴 것으로 숫자·불 세기·재료·도구가 원문과 같은지 규칙 검사를 통과한 경우에만 들어가고, 아니면 원문이 들어간다(`rewritten: false`, `title: null`). `cues`(익힘 신호)·`terms`(용어 뜻)·`before_start`(손 씻기 등)는 식약처·정책브리핑·식품안전나라 DB·표준국어대사전 문장만 쓰며 출처는 `sources`에 한 번 적는다. 사람 검수 전이다(`method`). 앱과 단계 음성은 `guide`가 있으면 그 `text`를 쓰고, `title`·`cues`·`terms`·`tip`도 화면에 보여 준다.
- 읽기 전용 상세 조회에서 `version`을 생략하면 같은 가구 조건을 통과하는 최신 검수 버전을 반환한다. 앱은 목록 카드 버전이 바뀐 경우 목록을 갱신하고 해당 메뉴 상세를 최신 버전으로 다시 조회한다. 가족 확인 저장에는 계속 명시적인 버전이 필요하다.

- 단계 음성 `GET /households/{hid}/menus/{menu_id}/steps/{step}/voice?version=…`는 표시 중인 단계 문장 뒤에 같은 단계의 `cues`를 이어서 읽는다. 단계 번호와 아이 몫 분리 순서는 유지한다. 성공 응답은 실제 읽는 문장의 SHA-256을 `X-Recipe-Voice-Sentence-Sha256` 헤더로 제공한다. 앱은 익힘 기준이 있는 단계의 문장 해시를 확인하고, 이전 서버이거나 문장이 다르면 기기 음성으로 읽으며 기존 단계 음성 캐시를 재사용하지 않는다.

#### 가족별 확인 저장

- `PUT /households/{hid}/menus/{menu_id}/confirmation`은 UUID `Idempotency-Key`와 본문 `menu_version`, `expected_profile_version`, `expected_version`, `product_answers[]`를 받는다. `expected_version`은 해당 가구·메뉴 확인 기록 버전이며 최초에는 0이다. `product_answers[]`의 각 항목은 `ingredient_id`, `product_id`, `label_hash`와 상세가 요청한 코드별 `observations[]: {code, declared}`를 받는다. `declared`는 불리언이다. 요청된 코드를 재료별로 정확히 한 번씩 답한다. 제품 확인 항목이 없는 경우 빈 배열을 보낸다. 현재 운영 제품 근거가 연결되기 전에는 제품별 답변을 수락하지 않는다.
- 서버는 가구 권한, 세 버전, 팀 데이터 검수, 최신 가족 조건과 현재 제품 원본을 한 번 더 대조한다. 제품 ID와 해시가 모두 일치할 때만 근거를 사용한다. 실제 함유 또는 미해결 항목이 있으면 완료 상태로 저장하지 않으며, 혼입 우려는 실제 함유와 구분하고 해당 확인 계약이 정의되지 않은 입력은 보류한다. 저장하는 경우 서버가 확인자·UTC 시각·메뉴/프로필 버전·제품 근거를 기록한다. 현재 확인 상태와 버전은 `200`으로 반환하고 내부 증빙 ID나 원본 성분표 파일은 공개 응답에 담지 않는다.
- 현재 목록·상세는 메뉴와 프로필 버전 및 미해결 항목으로 재확인 여부를 판정한다. Worker 연동과 실제 제품 ID·해시 판정은 제품 근거 연결 뒤 같은 규칙을 사용할 예정이다. 최신 가족 조건에서 계속 차단되는 메뉴는 목록 및 추천에서 제외한다. 가족 확인을 마쳐도 실제 추천과 확정에는 현재 적용되는 추천 자격과 A8·A9 검사를 거친다.
- 조회 가능한 메뉴의 버전·프로필·확인 버전이 달라진 경우 `409 VERSION_CONFLICT`로 다시 조회를 안내한다. 같은 범위·키와 같은 입력의 재전송은 최초 저장 결과를, 같은 키의 다른 입력은 `409 IDEMPOTENCY_CONFLICT`를 반환한다. 미해결 답변은 `422 MENU_CONFIRMATION_UNRESOLVED`로 거절하며, 필요한 경우 `error.fields[]`에 위치·고정 코드만 담아 화면이 다시 표시할 항목을 알려 준다. 가구 범위에서 찾을 수 없는 메뉴는 `404 MENU_NOT_FOUND`, 저장소 장애는 `503 MENU_CONFIRMATION_STORE_UNAVAILABLE`이다. 연결에 필요한 마이그레이션은 `022_create_household_menu_confirmation.sql`이다.

#### 단골과 그래프 A 연결

- 활성 구성원의 `GET .../favorite-menus`는 정해 둔 순서의 `menu_ids`와 `version`을 조회한다. 최초 값은 `{"menu_ids":[],"version":0}`이다. 부모의 `PUT`은 `expected_version`과 중복 없는 `menu_ids`(최대 20개)로 목록을 교체한다. 빈 배열은 저장된 목록을 모두 비운다. 화면에서 건너뛰면 저장 요청 없이 진행한다.
- `GET .../favorite-menus?include_names=true`는 현재 저장된 ID의 이름만 `menu_names: {메뉴ID: 이름}`으로 추가한다(#373). 조건 변경·목록 숨김 이후에도 삭제할 단골을 이름으로 구분하기 위한 표시 정보이며, 현재 메뉴 후보·상세·추천 안전 필터는 우회하지 않는다. 카탈로그에서 사라진 ID는 이름 사전에 없을 수 있다. 쿼리를 생략하면 기존 응답을 유지한다. 앱은 이름이 없는 구 서버에서도 저장 항목을 구별할 수 있는 대체 문구와 현재 추천 목록에 없다는 안내를 표시한다.
- `PUT`은 최신 팀 검수 메뉴 ID만 받는다. 검수 메뉴가 아닌 ID는 `422 FAVORITE_MENU_UNAVAILABLE`이다. 목록에서 뺀 메뉴(`display_fixes.HIDDEN`)는 이미 단골이면 유지·삭제할 수 있고, 새로 등록하면 같은 `422`다. 버전 불일치는 `409 VERSION_CONFLICT`다. 현재 버전에서 목록과 순서가 같으면 버전을 유지한다. 조회·저장에 `Cache-Control: no-store`가 적용된다. 단골은 목록에서 표시되며 그래프 A의 기존 선호 입력으로 전달된다. 가족 확인과 최신 추천·알레르기 검사 규칙은 별도로 적용한다.
- `FAVORITE_MENU_UNAVAILABLE`의 `error.fields[]`는 거절한 입력 위치를 `loc: ["body", "menu_ids", 인덱스]`, `type: "favorite_menu_unavailable"`로 제공한다. 앱은 해당 메뉴를 표시하고 제거 전 저장을 막는다. 위치 정보가 없는 구 서버에서는 선택 수정 후 재시도하도록 안내하며 동일 선택의 반복 전송을 막는다. 422 재조회 중 다른 부모가 버전을 바꿨으면 최신 단골로 되돌리고, 자동 재저장은 하지 않는다.
- '추천 메뉴에 담기'는 가족 확인 결과를 다음 추천에 적용하는 흐름이다. '오늘 이걸로 만들기'로 별도 메뉴를 시작하는 경로와 기존 대기 작업의 종료·교체 규칙은 R2 그래프 계약이 필요하다. 현재 `choose_menu`는 그 작업이 제시한 `candidate_id`만 선택한다.
- #247의 `refresh: true`·`restore_initial: true`는 R2의 대기·소진 계약을 연결한 뒤 엔드포인트에 추가한다. 공개 값은 `pending_input.refresh_exhausted`이며 `menu_round`는 원장·체크포인트에서만 쓴다. 새로고침은 기존 요청 버전·멱등성·부모 권한을 따르고, 복원은 최신 자격 검사 뒤 최초 후보를 표시한다. 복원이 구현되기 전에는 앱의 재료 확인 화면 '다른 메뉴 고르기'가 새 작업을 시작해 후보 목록을 다시 받는다. 이전 작업은 대기로 남았다가 기한에 만료된다(R5 승인 2026-12-14, #399).

관련 근거: [#254 PM 결정](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/254#issuecomment-7398775819), [#254 R3 출력 계약](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/254#issuecomment-7396641849), [#254 Flutter 의견](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/254#issuecomment-7399938973), [#247 회차 공개 범위](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/247#issuecomment-7371310065).

## B. 채소 한 입·식후 기록·주간 균형

| 메서드 · 경로 | 기능 | 주요 입력 → 응답 |
| --- | --- | --- |
| PUT /households/{hid}/challenge | 2주 도전 채소 저장 · 부모 | 채소명·기대 버전·멱등 키 → 저장 설정 |
| GET /households/{hid}/challenge | 도전 설정·채소 목록 · 부모 | query·offset·limit → 현재 설정·상태·후보 |
| GET /households/{hid}/plate-calendar | 아이별 접시 달력 | `child_id`·`month`(`YYYY-MM`) → 해당 월의 날짜별 맛봄·대기 상태와 선택 사진 ID |
| GET /households/{hid}/weekly-balance | 아이별 주간 식품군 균형 | `child_id`·`week_start`(`YYYY-MM-DD`) → 7일의 급식 점심·저녁 구분 집계와 한 줄 안내 |
| POST /households/{hid}/challenges/{challenge_id}/share-card | 카카오톡 공유 카드 준비 · 부모 | 공유 선택 → 허용된 공유용 데이터 |

도전 설정 조회는 `current`(미설정 시 `null`), `version`(미설정 시 0), `challenge_status`, `options`를 반환한다. 후보는 `selectable`·`reason`과 목록의 `next_offset`·`hidden`을 제공한다. 부모가 `vegetable`과 `expected_version`을 유효한 `Idempotency-Key`와 함께 PUT하면 서버가 최신 조건으로 선택 가능 여부를 확인한다. 시작일은 서버가 확정 시점의 KST 날짜로 저장한다. 14일 내에는 현재 채소가 유효하지 않을 때 교체할 수 있다. 시작한 날(KST)에는 잘못 고른 채소를 다른 채소로 바로잡을 수 있으며, 이때 시작일은 그대로이고 잘못 고른 채소는 지난 도전 목록(`previous_vegetables`)에 넣지 않는다(R5 승인 2026-12-14, #399). 14일 뒤에는 서버가 제안한 채소만 확정할 수 있다. 저장할 수 없는 선택은 `422 CHALLENGE_UNAVAILABLE`다. 나중에·거절은 PUT을 보내지 않는다.

저녁 계획 시작에 `skip_challenge_today: true`를 보낼 수 있는 사람은 해당 가구 부모다. 생략·`false`인 요청은 기존과 같은 지문을 사용한다. 같은 키에서 쉬기 여부를 바꾸면 `409 IDEMPOTENCY_CONFLICT`를 반환한다. 작업별 쉬기 값은 Worker의 메뉴 컨텍스트로 전달되며 가구의 저장 설정은 유지한다.

B는 저녁 승인과 함께 아이별 작업을 생성하고, 저녁 계획 응답의 `meal_record_jobs`에서 아이와 작업 ID를 연결한다. 공통 작업 응답 경로에서 `confirm_meal`, `submit_plate_image`, `confirm_taste`를 제안한다. 종료된 작업의 늦은 정정은 부모가 `POST /v1/households/{hid}/dinner-plans/{plan_id}/meal-check`로 시작한다.

- 본문은 `{"child_id":"<아이 UUID>"}`이고, UUID `Idempotency-Key`가 필수다. `202`는 `job_id`와 `status: "needs_input"`을 돌려준다. 앱에서 새 작업을 조회한 뒤 기존 `/responses`로 응답한다.
- 원래 아이별 작업이 종료된 뒤에만 같은 계획·아이·식사 날짜의 새 B1을 연다. 정정 요청일(KST)의 다음 날 12시까지 응답할 수 있다. 계획 상세의 `meal_record_jobs`는 새 작업을 가리킨다. 원래 작업은 기록으로 남는다.
- 같은 키·아이의 재전송은 처음 받은 작업 ID를 반환한다. 같은 키에 다른 아이를 지정하면 `409 IDEMPOTENCY_CONFLICT`다. 진행 중인 아이별 작업이 있거나 같은 날의 현재 식사 기록이 다른 계획에 속하면 `409 MEAL_CHECK_CONFLICT`다.
- 정정을 열기만 해서는 식사 기록을 바꾸지 않는다. 새 작업에서 기록을 저장하면 해당 아이·날짜의 기존 행을 `revision + 1`로 교체한다. 정정 B1에 응답하지 않고 만료되면 기존 기록을 보존한다. ‘먹었어요’를 제출한 뒤 B2·B5에서 만료되면 같은 계획의 식사를 확인으로 정정한다. 같은 도전 채소에 대해 부모가 이미 답한 맛봄 값(예·아니요)은 유지하고, 기존 답변이 없으면 맛봄은 미확인으로 남긴다. 부모가 새 맛봄 답변을 제출하여 정정을 완료하면 그 값을 반영한다. 현재 기록이 다른 계획이면 보존한다.

- 식후 한 탭에 응답하지 않은 끼니는 미확인으로 보존하고 섭취로 집계하지 않는다.
- 접시 사진은 선택이다. 사진의 남은 상태 추정, 부모의 맛봄 확인, 사진 미제출은 별도 상태로 저장한다.
- 채소가 포함된 메뉴 기록과 아이가 알고 자발적으로 맛본 한 입 기록을 구분한다. 결과는 업무 키로 중복 방지한다.
- 공유 카드는 부모가 Flutter(Kakao SDK)에서 직접 공유하며 접시 원본·안 먹은 기록·알레르기 정보는 넣지 않는다. 도전 설정 조회·저장의 `challenge_id`로 현재 도전의 공유 카드를 준비한다. 도전이 바뀌면 이전 ID는 `404 CHALLENGE_NOT_FOUND`다. 응답에는 제목, 채소 이름, 현재 가족 프로필에 등록된 아이 중 현재 도전 시작 뒤 한 명 이상이 알고 자발적으로 맛본 날짜 수(`tasted_days`)만 포함한다. 같은 날 형제가 함께 맛본 경우 하루로 센다.

**접시 달력·주간 균형 조회(#114)** — 활성 가구 구성원이 조회한다. `child_id`에는 현재 가족 프로필에 등록된 아이의 UUID(`member_id`)를 보낸다. 가구 밖 요청은 `404 HOUSEHOLD_NOT_FOUND`, 가구에 해당 아이가 없으면 `404 CHILD_NOT_FOUND`다. 두 응답에는 `Cache-Control: no-store`가 적용된다.

- 완료된 B 작업 상세를 조회하면 서버가 해당 가구·작업의 유효한 달력용 사진 정리를 응답 전에 시도한다. 응답은 정리를 최대 8초만 기다린다. 실패 또는 미조회 시 기존 5분 정리 타이머가 후속 처리한다. 식후 기록은 사진 정리 실패와 무관하게 조회된다.
- 접시 달력은 `child_id`, `month`, `days[]`를 반환한다. 한 달 전체를 날짜 오름차순으로 조회하며, 이전·다음 달은 `month`를 변경한다. 각 칸은 `date`, `status`, `meal_status`, `vegetable`, `image_id`를 가진다. 부모가 알고 자발적으로 맛봤다고 확인하면 `tasted`, 맛보지 않았다고 응답하면 `not_tasted`, 진행 중인 작업은 `pending`이다. 식사 확인 기록은 있고 맛봄 응답과 진행 중인 작업이 없으면 `taste_unknown`을 반환하며 화면에는 “식사 확인 · 맛봄 미확인”으로 표시한다. B5 기한 종료가 이 경우에 해당한다. 이외에 맛봄 확인이나 진행 중인 작업이 없는 날은 `unrecorded`다. `meal_status`의 `confirmed`·`not_eaten`·`unconfirmed`·`null`로 식사 기록을 따로 구분한다. `unrecorded`이더라도 `meal_status: unconfirmed`이면 미확인으로 표시할 수 있다. 사진 ID는 현재 식사 기록에 연결된 같은 가구의 정리 완료 달력용 이미지에만 실린다. 기록에 연결한 사진이 없거나 삭제·정리 중이면 `null`이다. 표시할 때는 기존 `GET .../images/{image_id}/content`를 호출한다.
- 주간 균형은 `child_id`, `start_date`, `end_date`, `as_of`, `basis`, `recorded_meals`, `message`, `school_lunch`, `dinner`를 반환한다. 지정한 날짜부터 7일을 조회하고 KST 오늘까지의 자료를 센다. 아직 시작하지 않은 기간은 `as_of: null`이다. 선택한 기관에서 부모가 확인한 점심과 해당 아이가 먹었다고 확인된 저녁을 따로 집계한다. 급식 없음·미확인·먹지 않은 저녁·미래 날짜는 `recorded_meals`에서 제외한다. 급식의 이름 규칙 추정과 미분류 메뉴 수는 `estimated_items`와 `unclassified_items`로 구분한다. 집계는 '기록된 끼니 기준' 식품군 정보이며, 한 끼에서 같은 식품군은 한 번 센다.

### 직접 입력한 도전 채소

부모는 `POST /households/{hid}/challenge/requests`에 목록에 없는 채소 이름을 보낸다. R3 검사가 허용하면 `202`로 검수 대기 상태를 반환하며 `GET`으로 접수 결과를 확인할 수 있다. 검수에서 카탈로그 재료가 연결되어도 기존 도전 선택 API의 알레르기·검수 메뉴 조건을 충족해야 하고, 부모가 선택을 확정한다. `422 CHALLENGE_REQUEST_UNAVAILABLE`은 `error.fields`의 `["body","name"]`에 검수 접수 거절 사유 코드(`invalid_name`, `blocked`, `not_vegetable` 등)를 반환한다. 영문 대소문자만 다른 이름은 같은 접수로 처리한다. `linked`는 카탈로그 연결 완료이며 앱은 “목록에 추가됨”으로 표시할 수 있다. 선택 가능 여부와 “메뉴 준비 중” 표시는 도전 목록의 `selectable`·`reason`을 따른다.

### 등록 재고 조회·관리 (#329)

- `GET /households/{hid}/stock`은 `{stock_status, items}`를 반환한다. `stock_status`는 등록 행이 있으면 `ok`, 없으면 `empty`다. 각 항목은 `ingredient_id`, `name`, `present`, `checked_at`(UTC), `version`, `origin: parent`, `state: recent | stale | estimated`다. 양을 기록하면 `quantity`, `quantity_unit`, `quantity_checked_at`도 제공한다.
- `GET /households/{hid}/stock/ingredients?q=…&limit=20`은 등록할 카탈로그 재료의 `{ingredient_id, name}` 목록을 반환한다. `limit`은 1~50이다.
- `PUT /households/{hid}/stock/{ingredient_id}`는 `{present, expected_version}`을 받고 저장한 항목을 반환한다. 최초 버전은 0이다. 부모가 재확인하면 서버가 확인 시각과 버전을 갱신한다. 이전 버전은 `409 VERSION_CONFLICT`, 카탈로그 밖 ID는 `404 INGREDIENT_NOT_FOUND`다. 세 경로 모두 부모 전용이며 가구 밖은 404, 저장소 장애는 503, 응답은 `no-store`다.
- 서버 UTC 기준 24시간 미만의 부모 확인만 `recent`다. A5용 Worker 어댑터 `load_household_stock(ingredient_ids)`는 요청한 재료의 상태만 반환한다. 가구 재고가 없으면 `empty`, 조회 장애는 `unavailable`이고 항목은 비어 있다. 최근 부모 등록 `present: true`만 질문 생략 후보이며, 최근 등록 '없음'·오래된 기록·미등록은 이번 끼니 기준으로 다시 확인한다. A5 응답은 가구 재고에 자동 저장되지 않는다. Graph A가 이 어댑터를 A5에서 한 번 호출한다. Flutter 냉장고 탭에서 부모가 재료를 검색하고, 목록의 ‘있어요’ 또는 ‘없어요’를 눌러 등록·재확인한다. A5 화면에서 등록 근거를 표시하는 계약은 #331을 따른다.
- 재고 우선 `pending_input.type: confirm_ingredients`의 부모용 대기 데이터에는 선택적 `stock_status: ok | empty | unavailable`, 표시용 `known[]`, 질문 항목의 `items[].stock`, `photo_option`이 추가된다. `stock`에는 `state`, `present`, `checked_at`, `origin`이 있다. 답변은 `items`에 나온 재료만 다룬다. `photo_option: true`인 대기에서만 `data: {"use_photo": true}` 단독 제출을 받아 `submit_fridge_image`로 이어간다. 부모가 아닌 구성원의 작업 조회에는 재고 근거를 담지 않는다.
- 배포 전 마이그레이션 031~033을 적용한다.
- **사진으로 재고 등록(#329, R6 구현):** 부모는 `POST /households/{hid}/images`(`image_type: fridge`)로 냉장고 사진 1장을 올린 뒤 `POST /households/{hid}/stock/scans`에 `{image_id}`와 UUID `Idempotency-Key`를 보낸다. 응답은 `202 {job_id, status: queued}`이고 Worker가 `graph: stock_scan` 작업을 실행한다. 순서는 동의 확인 → OpenCV 품질 → 얼굴 검사 → Vision LLM(`ONEEAT_FRIDGE_VISION_MODEL`, 보이는 재료 이름과 `confirmed | uncertain`만, 양·브랜드·신선도·소비기한 판단 없음) → JSON 검증 → 초기 시드 사전(129개, `fs_*` 제외) 이름과 정규화 후 정확히 일치하는 ID 매핑이다(#352). 여러 ID가 일치하면 자동으로 고르지 않고 `unmatched`(`reason: multiple`)에 모든 후보를 담아 부모가 고른다. **기본값 끔:** 서버 `ONEEAT_STOCK_SCAN=on`이 아니면 `404 NOT_FOUND`이고, 앱 버튼은 `--dart-define=ONEEAT_STOCK_SCAN=true`일 때만 보인다(12/14 제출 시연 제외, #338 38쪽). 결과(`result_status: ok`)는 `{status: ok, basis: photo_suggestion, recognized[{ingredient_id, name, seen_as, status}], unmatched[{name, status, reason: multiple | not_in_dictionary, suggestions[{ingredient_id, name}]}]}`이며 대기 지점이 없다. 사진 문제는 `{status: retake, reason}`(`face_detected`·`image_blurry`·`image_lighting`·`unreadable` 등), Vision 설정·동의·응답 문제는 `{status: unavailable, reason}`이다. **작업은 재고를 바꾸지 않는다.** 앱은 확실한 재료만 미리 고르고, ‘확실하지 않아요’ 재료와 목록에 없는 이름의 제안은 부모가 직접 골라야 하며, 부모가 고른 재료만 아래 `PUT`(`present: true`)으로 저장한다. 부모 전용이며 가구 밖은 404, 저장된 냉장고 사진이 없으면 `404 IMAGE_NOT_FOUND`, 서비스 이용 동의가 없으면 새 작업을 만들지 않고 `403 SERVICE_CONSENT_REQUIRED`(저녁 계획 시작과 같은 확인, Worker도 사진을 읽기 전에 다시 확인), 같은 키에 다른 입력은 `409 IDEMPOTENCY_CONFLICT`, `ONEEAT_JOB_READER=mysql`이 아니거나 저장소 장애면 503이다. 작업 조회도 월간 리포트처럼 부모만 할 수 있다. 사진은 A5 냉장고 사진과 같은 비공개 저장소·`fridge` 유형으로 저장된다. 이 작업 전용 원본 삭제는 아직 없다(삭제 시점 확인 필요).
- **추천에 등록 재고 반영(#329·#351, 기본값 끔):** Worker의 `ONEEAT_STOCK_RANKING=on`이면 A3 `propose_candidates`가 최근(24시간 미만) 부모 확인 재고 `[{ingredient_id, present}]`를 R3 `rank_menus(stock=…)`(P2 `bonus`)에 넘긴다. 같은 통과 후보의 순서만 바뀌고 후보를 더하거나 빼지 않으며 `rank_menus`는 여전히 1회다. 재고가 없거나 조회에 실패하면(그래프에서도 예외를 잡는다) 재고 없이 정렬한다. 출처가 `parent`인 행만 쓴다. 첫날 사진으로 등록한 재고도 24시간이 지나면 `stale`이 되어 정렬에 쓰지 않는다. `ONEEAT_STOCK_NO_EXPIRY=on`이면 이 24시간 제한이 없다. 12/16 베타에서는 추천 반영을 켜고 24시간 제한은 없애기로 했다(PM 결정, 2026-12-15 #125, 운영 반영은 배포 때 확인).
- **냉장고 영상 가져오기(#125 (가), R6 결정 2026-12-15, 기본값 끔):** LG 냉장고 연계 제안(냉장고 카메라가 넣고 꺼낼 때마다 영상을 보냄)을 휴대폰 영상으로 시연한다. API·앱 모두 `ONEEAT_STOCK_VIDEO=on`(앱은 `--dart-define=ONEEAT_STOCK_VIDEO=true`)일 때만 열린다. 꺼져 있으면 두 경로 모두 `404 NOT_FOUND`다.
  - `POST /households/{hid}/stock/videos`(multipart `file`, UUID `Idempotency-Key`, 부모 전용): mp4·mov 1개(50MB 이하)를 비공개 버킷 `stock-videos/{hid}/{video_id}.mp4`에 저장하고 `201 {video_id, status: stored}`를 반환한다. 같은 키는 같은 `video_id`다. 서비스 동의가 없으면 `403 SERVICE_CONSENT_REQUIRED`, 영상이 아니면 `415 UNSUPPORTED_VIDEO`, 50MB 초과는 `413 VIDEO_TOO_LARGE`다. 운영 nginx는 이 경로만 51MB까지 받는다.
  - `POST /households/{hid}/stock/video-scans`(`{video_ids: [1~5개, 중복 없음]}`, UUID `Idempotency-Key`, 부모 전용): 새 요청은 올린 영상이 모두 있으면 `202 {job_id, status: queued}`, 없으면 `404 VIDEO_NOT_FOUND`다. 같은 키와 같은 영상 목록으로 재시도하면 원본 삭제 후에도 기존 작업 ID를 반환하고 다시 발행하지 않는다. 같은 키에 다른 목록이면 `409 IDEMPOTENCY_CONFLICT`다. Worker가 `graph: stock_video`를 대기 없이 실행한다.
  - 영상 업로드는 multipart `video_consent_version`, 판독 시작은 JSON `video_consent_version`에 `video-gemini-v1`을 보내야 한다. 부모는 영상 전송 안내를 보고 매회 동의를 선택한다. 누락·이전 버전은 `403 VIDEO_CONSENT_REQUIRED`이며, 접수된 동의 버전은 작업 원장에 저장한다. Worker는 해당 버전과 가구 서비스 동의를 검사한 뒤에만 판독한다. Gemini에는 영상과 함께 재고에 등록된 재료의 ID·이름·단위를 보내며(영상에 나오지 않은 재료 포함, 최대 200개), 양과 있음·없음은 보내지 않는다. 앱의 동의 화면에도 재료 이름 전송을 안내한다.
  - 순서: 동의 확인 → 영상별(올린 순서) OpenCV 품질 → 얼굴 검사(얼굴 프레임은 보내지 않음) → Gemini 영상 판독 → JSON 검증 → 카탈로그 이름 대응 → 앱에서 부모 확인. Worker는 판독 결과와 관계없이 원본 삭제를 시도한다. 영상 하나가 예상 밖 오류로 끝나도 아직 읽지 않은 나머지 원본까지 삭제를 시도한다. 동의가 없으면 읽지 않고 삭제를 시도한다. 영상 기능을 활성화하기 전에 `stock-videos/` 경로에 업로드 후 1일 만료 S3 수명 주기 규칙을 적용한다. 미판독 영상과 즉시 삭제에 실패한 영상도 만료 대상이며, 실제 삭제 완료 시각은 S3 처리에 따라 달라진다. 버전 관리가 켜져 있다면 이전 버전도 만료 대상으로 설정한다. 실제 영상 외부 전송 전 영상·Google Gemini 처리 안내와 동의 범위를 R5와 확정한다.
  - 결과(`result`): `{status: ok, basis: video_suggestion, videos: [{video_id, status}], items: [{ingredient_id, name, direction: in|out, suggested_present: true|null, counted: {in, out}|null, suggested_quantity: 정수|null, count_check: bool, stock_version: 정수}], review: [{name, reason, video_index}], unmatched: [...]}`. 재료마다 방향은 마지막 움직임을 쓴다. `in`은 ‘있어요’를 미리 고르고, `out`은 남았는지 부모가 고른다(하나 꺼냈다고 없음으로 보지 않음). 방향이 불확실하거나 무엇인지 모르는 장면은 `review`로 제외한다.
  - **개수(#125, R5 승인 2026-12-17):** 에이전트가 `개` 단위로 낱개를 모두 보고 센 움직임(`quantity_source: counted`, `all_units_visible`, 검토 사유는 `large_count`만 허용, 30개 이하)만 영상 전체에서 방향별로 더해 `counted`에 담는다. 한 번이라도 개수를 확실히 세지 못한 재료는 `counted: null`이다. 13~30개(달걀 한 판)는 `count_check: true`로 표시하고 `suggested_quantity`는 비운다. 앱은 센 개수를 참고로만 보여 주고 '저장하기 전에 지금 남은 개수를 직접 세어 주세요'라고 안내한다(R5 #445 리뷰). 모델이 판 크기 30을 답한 적이 있다(12/9 vision5: 30개 2회·정답 25개 1회, 12/17 달걀판 영상 2개: 정답 25개 2회). `suggested_quantity`는 Tool이 계산한 지금 남은 개수다. 부모가 `개`로 저장한 재고(추정값 제외) 또는 재고 없음(0)에 넣은 개수를 더하고 꺼낸 개수를 뺀다. 기준 개수를 모르거나 0 이하가 되면 `null`이다. 앱은 개수 칸을 미리 채우고(이미 목록에 있는 재료로 바꾸면 그 줄의 답·개수를 유지하고 바꾸려던 줄만 뺀다) 부모가 고친 값을 `PUT /stock/{ingredient_id}`의 `quantity: {value, unit: 개}`로 저장한다. 무게(g)·신선도·소비기한은 판단하지 않는다.
  - **판독 뒤 재고가 바뀐 경우(R2 #445 리뷰):** `stock_version`은 제안을 계산할 때 읽은 그 재료의 재고 버전이다(행이 없으면 0, 재고를 읽지 못하면 필드 없음). 확인 화면을 열 때 지금 재고 버전과 다르거나 필드가 없으면, 부모가 그 사이 저장한 것(‘없어요’, 같은 수량 재저장 포함)으로 보고 ‘있어요’와 개수를 미리 채우지 않는다. 센 개수는 참고로만 보여 주고 ‘영상을 읽은 뒤 이 재료를 다시 저장했어요. 지금 상태로 골라 주세요’라고 안내하며, 부모가 직접 고르기 전에는 일괄 저장에 넣지 않는다.
  - **재료 후보(R6 결정 2026-12-17):** 모델에는 가족이 등록한 재고만 목록으로 주고, 목록에 없는 재료는 보이는 이름을 재료 사전(seed 129개)으로 연결한다. 같은 계열(촌두부·연두부·순두부)은 목록의 재료로 읽힐 수 있어, 앱 확인 화면에서 부모가 ‘다른 재료로 바꾸기’로 고치고 ‘빠진 재료 직접 추가’로 더한다. 라벨 품목명으로 구분하는 프롬프트는 두부 영상 5개 중 3개를 다른 재료로 읽어 채택하지 않았다. 읽을 수 있는 영상이 없으면 `retake/unreadable` 또는 `unavailable/vision_unavailable`이다.
  - 재고는 부모가 `PUT /stock/{ingredient_id}`로 저장할 때만 바뀐다. Worker는 Gemini 키 파일 `ONEEAT_VIDEO_KEY_FILE`(OpenAI 키는 거절)과 `ONEEAT_VIDEO_MODEL`(기본 `gemini-3.8-flash`)을 쓴다.
  - 앱: 냉장고 재고 화면의 ‘냉장고 영상 가져오기’(최대 5개, 30초 이내). ‘냉장고 사진으로 등록’은 사진 등록 스위치가 켜져 있으면 재고 유무나 영상 스위치와 관계없이 부모가 선택할 수 있다.
- **재고 확인 기간 없애기(#125 (가), 기본값 끔):** 부모가 확인한 재고를 다음 확인·영상까지 유지하는 옵션이다. 코드 기본값은 24시간 기준이며, 팀은 이 제한을 없애기로 했다(PM 결정, 2026-12-15 #125). 이 변경을 배포한 뒤 운영 스위치를 켜야 적용된다. API와 Worker에 같은 값으로 `ONEEAT_STOCK_NO_EXPIRY=on`을 두면 부모 확인 재고는 24시간이 지나도 `recent`다(다음 확인·영상까지 유지). 재고 화면 표시, A5 질문 생략, 추천 정렬에 함께 적용된다. 조리 차감 추정(`estimated`)은 그대로다. 최근 ‘없어요’ 재고는 지금처럼 A5에서 묻는다.
- 부모는 `PUT /households/{hid}/stock/{ingredient_id}`에서 `present: true`와 함께 `quantity: {value, unit}`을 보낼 수 있다. 단위는 `g`·`개`만 받고 `개`는 정수다. 양 없이 ‘있어요’를 눌러도 기록한 숫자는 보존한다. ‘없어요’는 양을 지운다.
- 조리 차감 뒤 ‘있어요’를 다시 누르면 유무만 최근 부모 확인으로 갱신한다. 기존 추정 잔량은 `quantity_estimated: true`로 표시하며, 수량을 직접 다시 기록하면 이 표시를 지운다.
- 부모가 오늘 승인한 오늘 저녁 계획을 레시피 분량대로 사용했다고 확인하면 `PUT /households/{hid}/stock/recipe-use/{plan_id}`는 `{confirmed: true}`를 받고 승인 저장본의 고정 분량을 추정 차감한다. 두 날짜는 한국 시간 기준이다. `to_buy: true`인 재료와 저장된 수량이 없거나 승인 후 새로 잰 양은 차감하지 않는다. 단위 불일치·범위·차감할 양 부족도 건너뛴다. 양이 0으로 계산되어도 부모의 ‘없음’ 확인으로 바꾸지 않는다. 차감이 없는 확인도 빈 영수증으로 한 번만 기록한다. `GET`은 저장된 영수증 또는 미확인 상태인 `null`을 반환한다.
- 냉장고를 거치지 않고 산 재료를 사용해도 저녁 계획은 기존의 재료 확인과 장보기 경로로 진행한다. 다 썼으면 재고 등록이 필요 없고, 남았다면 부모가 남은 양만 등록할 수 있다.

#### 포장 식품 표시 날짜 기록 (#366)

- 부모 전용 `GET /households/{hid}/stock/product-lookup?barcode=…` 또는 `?report_number=…`은 식품안전나라 C005(유통바코드) 또는 I1250(품목제조보고번호)을 정확 일치로 조회한다. 둘 중 하나만 보낸다. 문자열의 앞 0은 유지한다. 응답은 `{source: "food_safety_korea", items, truncated}`이고 각 항목에 `report_number`, `barcode`(품목번호 경로는 `null`), `product_name`, `manufacturer`, `reference_period_text`가 있다. 미매칭은 빈 배열이다. 제공처가 행을 돌려줘도 값이 정확히 일치하는 행이 없으면 빈 배열이며, 20행을 넘으면 `truncated: true`다. 키 미설정·제공처 장애·응답 형식 오류만 `503 PRODUCT_LOOKUP_UNAVAILABLE`이다.
- `GET /households/{hid}/stock/{ingredient_id}/packages`는 등록 재고에 연결된 포장 목록을 반환한다. `PUT /households/{hid}/stock/{ingredient_id}/packages/{package_id}`는 포장별 UUID와 `{expected_version, barcode?, report_number?, label}`을 받는다. 새 포장의 `expected_version`은 0, 수정할 때는 직전에 받은 버전이다. 직전 저장의 같은 입력을 재시도하면 같은 버전을 반환한다. 충돌은 409, 등록 재고가 없으면 `404 STOCK_INGREDIENT_NOT_FOUND`다.
- 부모가 확인한 `label: {"kind":"use_by","date":"2026-12-30"}` 또는 `sell_by`만 저장한다. 날짜를 확인하지 않았거나 지우려면 `label: null`을 보낸다. 저장 응답은 `{package_id, barcode, report_number, label, version, updated_at}`이다. 동일 식품의 포장마다 새 UUID를 사용한다. 이 API는 날짜 메모를 기록하며 수량에 따라 날짜를 자동 변경하거나 복사하지 않는다. 부모가 재고를 ‘없어요’(`present: false`)로 저장하면 같은 트랜잭션에서 그 재료의 포장을 모두 종료(`ended_at` 기록, 날짜 삭제)한다. 다 쓴 포장의 날짜가 다시 산 재료에 보이지 않게 하기 위해서다. 종료한 포장 UUID는 남겨 두고, 그 UUID로 늦게 도착한 재시도를 포함한 저장은 `409 PACKAGE_ENDED`로 거절한다. 다시 산 포장은 새 UUID로 등록한다. 재고가 ‘없음’이면 목록은 항상 빈 배열이다. 레시피 사용 추정 차감은 ‘없음’ 확인이 아니므로 포장 기록을 지우지 않는다.
- 품목 기준 기간은 조회 참고용 원문이다. API 조회가 실패해도 표시 날짜를 직접 입력할 수 있다. `reference_period_text`는 참고 표시로만 쓰고 개별 포장의 날짜 후보로 쓰지 않는다. 날짜 자동 추정, OCR 후보 자동 저장, 제조일 저장과 섭취 안전 판정은 하지 않는다. 응답은 `no-store`다.
- **OCR 후보 연결(R1 리뷰, #366):** OCR은 표시 문구와 날짜가 연결될 근거가 있을 때만 `use_by`·`sell_by` 후보와 날짜 원문을 앱에 전달한다. 여러 날짜의 대응이 불명확하면 순서나 크기로 고르지 않고 부모 확인·직접 입력으로 넘긴다. 연도가 잘리는 등 판독할 수 없으면 후보를 채우지 않는다. 앱은 부모가 종류와 날짜를 확인한 뒤에만 `label`을 보낸다. `label: null`은 부모가 직접 지울 때만 보내며, 판독 실패만으로 기존 확정 날짜를 지우지 않는다(새 포장은 저장하지 않거나 `label: null`).

#### 추정 재고와 확인 후속안 (#97·#329, 자동 추정 API 미확정)

- 부모가 저장한 유무·확인 시각과 영상·장보기·조리에서 얻은 추정 사건을 따로 기록한다. 장보기 체크와 저녁 승인만으로 반입·사용을 확정하지 않는다. 조리 완료를 확인하고 수량·단위 근거가 일치할 때만 사용 추정을 만든다. 같은 신호를 재전송해도 사건은 한 번만 반영한다.
- 영상에서 품목이나 방향을 구분하지 못한 사건은 불확실로 남긴다. 부모는 한 번에 최대 3건을 확인하고, 모르겠다고 답할 수 있다. 참고 프레임은 품질·얼굴 검사를 통과한 경우에만 비공개로 표시한다. 사진으로 한 번에 확인하기는 변경안을 먼저 보여 주고 부모가 저장할 때 반영한다. 사진에 안 보인 재료는 그대로 둔다.
- A5의 추정 ‘있음’은 부모가 직접 승인한 묶음만 이 작업에서 확인된 것으로 쓴다. 일부가 없다면 개별로 답할 수 있다. 재고에도 저장할 경우 별도 동의를 받는 흐름을 제안한다. 사진 대상 최대 6개, 재촬영·사진 질문 합산 최대 2회와 마지막 묶음 질문 1회는 유지한다.
- ‘주 5회 이하’는 검증 가설이다. 같은 조건에서 주당 질문 수, 추정 있음의 실제 일치율과 놓친 재료, A5 사진 촬영 횟수를 비교한다.

## C. 급식 등록

| 메서드 · 경로 | 기능 | 주요 입력 → 응답 |
| --- | --- | --- |
| GET /schools | 초등학교 후보 검색 · 로그인 | `q`(2~100자)·`office_code`(선택)·`page`(기본 1) → `items[].{school_id,name,office_code,region}`·`next_page`. NEIS 조회 불가 시 `503 SCHOOL_DIRECTORY_UNAVAILABLE`, 프록시 요청 제한 시 `429` |
| GET /households/{hid}/meal-sources | 아이별 급식 출처 조회 · 부모 | 프로필의 아이 순서대로 `items[].{child_id, version, source}` |
| PUT /households/{hid}/meal-sources/{child_id} | 아이 한 명의 급식 출처 설정 · 부모 | 기관 유형·`expected_version` 공통. 초등학교는 `school_id`, 유치원·어린이집은 `institution_name` 필수 → 설정. 가구 아이가 아니면 `404 CHILD_NOT_FOUND`, 학교 없음은 `404 SCHOOL_NOT_FOUND`, NEIS 조회 불가는 `503 SCHOOL_DIRECTORY_UNAVAILABLE` |
| POST /households/{hid}/school-meals/imports | NEIS 또는 식단표 사진 급식 등록 · 부모 | `child_id` 공통. NEIS는 날짜 범위, 사진은 기관명·식단표 사진 ID → `202`, 작업 ID와 `queued` |
| GET /households/{hid}/school-meals | 아이의 날짜별 급식 조회 · 활성 구성원 | `child_id`·`start`·`end`·`meal`(선택) → `{child_id, source_id, items}`. 날짜·끼니·메뉴·알레르기 번호·확인 상태 |

급식 출처는 **아이마다 하나**다(2026-12-08 R4 제안, 형제가 다른 초등학교·유치원·어린이집에 다니는 경우). 급식 행은 기존처럼 가구·출처·날짜·끼니로 저장하므로 같은 기관에 다니는 형제는 같은 급식을 본다. 주간 균형은 그 아이의 출처를 쓴다. 저녁 계획(그래프 A)은 모든 아이의 오늘 확인된 점심을 합쳐 **어느 아이의 점심과도 겹치지 않게** 거르고, A4 점심 식품군 안내도 합친 점심 기준이다. 출처를 정하지 않은 아이의 점심은 자료 없음으로 보므로, '급식 없음' 확인은 모든 아이가 확인했을 때만 가구 전체에 적용된다. 지난 7일 식품군 집계는 기존처럼 첫째 아이와 그 아이의 출처를 쓴다. 그래프 A 문맥 형식은 [state.md](contracts/state.md) 6절 '아이별 급식 출처와 A1 급식 문맥'을 따른다.

C는 NEIS·식단표 사진 모두 `confirm_schedule_cells`로 기관·기간·날짜·끼니·메뉴 수정과 부모 확인을 받은 뒤 확정 저장한다. NEIS 조회 실패 시 **부모 확인 이력이 있고 학교·날짜·끼니가 모두 일치하는 저장 데이터만** 재사용하며, 사용 여부를 표시한다. 확인 이력이 없거나 미확인인 기존 저장값은 재사용하지 않는다. 적합한 값이 없으면 급식 정보 없음 상태로 저녁 계획을 계속한다. 부모 확인 전 초안은 추천·집계에 사용하지 않고, 알레르기 번호 누락은 확인 후에도 미확인(null)으로 유지한다. NEIS 영양값·알레르기 번호 응답 형식은 R6 확인 후 확정한다. API 키와 외부 응답 원문은 서버에서 관리한다.

식단표 원문의 점심·중식은 `lunch`, 저녁·석식은 `dinner`, 시간대가 적혀 있지 않은 간식은 `snack`, 오전·오후 간식은 각각 `am_snack`·`pm_snack`으로 확인·저장한다. 알 수 없는 끼니는 부모 확인 대기에서 미확인으로 남긴다. 저녁 추천에서 참조하는 기관 급식은 확인된 `lunch`다.

NEIS로 시작할 때는 먼저 그 아이에게 초등학교 급식 출처를 설정한다. 같은 등록 경로에 UUID `Idempotency-Key` 헤더와 `{"source_type":"neis","child_id":"<아이 member_id>","start":"2026-12-01","end":"2026-12-31"}`을 보낸다. 날짜는 `YYYY-MM-DD` 형식이고 시작·종료일 포함 1~366일을 허용한다. 작업 생성 시 그 아이에게 선택된 학교 ID를 저장한다. 아이의 초등학교 출처가 없으면 `409 NEIS_MEAL_SOURCE_REQUIRED`, 가구 아이가 아니면 `404 CHILD_NOT_FOUND`다. 날짜 범위를 바꿔 새 작업을 만들려면 새 요청 키를 사용한다. 요청 키는 `child_id`까지 비교하고, 작업 입력에는 `child_id` 없이 출처만 남긴다. 그래서 같은 학교·같은 기간을 형제가 각각 요청하면 진행 중인 작업 하나를 함께 쓴다.

Worker에서 NEIS의 점심을 조회하고 행이 있으면 부모의 `confirm_schedule_cells` 응답을 기다린다. 결과 없음(`no_data`), 조회 불가(`unavailable`), 부모 확인 저장값 대체(`cached`)는 작업 결과의 `lookup_status`에 표시하고 새 급식을 저장하지 않는다. NEIS 메뉴 끝의 `(5.6.16)` 및 `5.6.16.` 표기에서 표준 번호 1~19를 읽는다. 번호가 없거나 모호하면 미확인(`null`)으로 남긴다.

사진으로 시작할 때는 먼저 `POST /v1/households/{hid}/images`에 유형 `meal_schedule`로 업로드한다. 등록 요청에는 별도의 UUID `Idempotency-Key` 헤더와 `{"source_type":"photo","child_id":"<아이 member_id>","institution_name":"우리 유치원","image_id":"<업로드 결과의 image_id>"}`를 보낸다. 아이에게 출처가 있으면 기관명이 그 출처와 같아야 하며 다르면 `409 MEAL_SOURCE_MISMATCH`다. 가구의 활성 부모만 요청할 수 있고, 처음 요청은 같은 가구의 저장 완료 식단표 사진만 사용한다. 사용할 수 없는 사진은 `404 IMAGE_NOT_FOUND`다.

부모는 `GET /v1/households/{hid}/meal-sources`로 아이별 설정을 읽는다. 응답은 가구 ID와 프로필의 아이 순서대로 `items[].{child_id, version, source}`이며, 출처가 없는 아이는 `version: 0, source: null`이다. 프로필에서 빠진 아이의 출처는 목록에 나오지 않는다. 설정은 `PUT /v1/households/{hid}/meal-sources/{child_id}`에 `{"expected_version":0,"kind":"kindergarten","institution_name":"우리 유치원"}`처럼 제출한다. 버전은 아이마다 따로 센다. `kind`는 `kindergarten`·`daycare`·`elementary_school`이며, 초등학교만 `school_id`에 `neis:<교육청코드>:<학교코드>`를 포함한다. 초등학교 공식 기관명은 학교 ID로 서버가 NEIS에서 조회하며, 앱은 기관명을 생략할 수 있다. 목록에서 찾을 수 없는 학교는 `404 SCHOOL_NOT_FOUND`다. 학교 검색 결과가 없으면 빈 목록을 반환하고, NEIS 연결 실패나 서버 인증키 미설정은 `503 SCHOOL_DIRECTORY_UNAVAILABLE`이다. 응답은 가구 ID·`child_id`·버전·`source: {kind, institution_name, source_id}`다. 가구 아이가 아니면 NEIS 조회 전에 `404 CHILD_NOT_FOUND`다. 버전 충돌은 `409 VERSION_CONFLICT`이며 변경 전 다시 조회한다. 초등학교 설정은 NEIS 조회 전에 요청 버전을 확인하고, 저장 트랜잭션 안에서도 다시 확인한다.


아이별 급식 출처 조회·설정과 급식 조회·등록은 저장된 프로필의 구성원 목록을 읽을 수 없거나 아이 ID가 누락됐거나 UUID 형식이 아니면 `500 MEAL_SOURCE_PROFILE_INVALID`를 반환한다. 프로필이 없거나 해당 아이가 등록되어 있지 않으면 기존 빈 목록 또는 `404 CHILD_NOT_FOUND` 규칙을 따른다. 기존 등록 작업을 같은 요청 키로 재조회하는 경우에는 최초 수락 결과를 재사용한다.

급식 조회는 `GET /v1/households/{hid}/school-meals?child_id=<아이 member_id>&start=2026-12-01&end=2026-12-31`로 요청한다. 날짜는 `YYYY-MM-DD` 형식이며 양끝을 포함해 1~366일이다. `meal` 생략 시 모든 끼니를 조회하고 지정 시 위 다섯 종류 중 하나로 제한한다. 가구의 활성 구성원이 그 아이에게 현재 설정된 출처의 부모 확인 기록을 날짜 오름차순으로 읽는다. 같은 날짜의 끼니는 오전간식(`am_snack`) → 점심(`lunch`) → 오후간식(`pm_snack`) → 시간 미지정 간식(`snack`) → 석식(`dinner`) 순이다. 출처 미설정은 `{"child_id":"…","source_id":null,"items":[]}`, 기간에 기록이 없으면 선택된 출처와 빈 `items`를 반환한다. 기록이 없는 날은 목록에 없고, 급식이 없다고 확인한 날은 해당 끼니의 `confirmed_empty: true`와 빈 `items`로 표시한다. 메뉴별 알레르기 번호 누락은 `null`이다. 가구 밖은 `404`, 가구 아이가 아니면 `404 CHILD_NOT_FOUND`, 저장 데이터 오류는 `500 SCHOOL_MEAL_DATA_INVALID`, 저장소 장애는 `503 SCHOOL_MEAL_STORE_UNAVAILABLE`이다.

공개 HTTPS에서 학교 검색은 IP당 분당 20건(버스트 5), 전체 분당 120건(버스트 20)으로 제한한다. `429`에는 공통 JSON 본문이 없을 수 있으므로 앱은 잠시 후 재시도를 안내한다.

사진 등록 요청의 기관명은 NFC와 공백을 정규화한다. 앱은 저장된 기관명을 사진 등록 요청에 사용하며, 새 요청의 기관명이 설정과 다르면 `409 MEAL_SOURCE_MISMATCH`다. 초등학교도 같은 기관명으로 식단표 사진을 등록할 수 있다. 그래프 C는 사진으로 판독하고, 부모가 확인한 급식을 선택된 학교 키(`neis:<교육청코드>:<학교코드>`)로 저장한다. 유치원·어린이집은 선택된 `photo:<기관명>` 키를 사용한다. 출처가 아직 없으면 요청의 기관명으로 `photo:<기관명>`에 등록한다. 그래프 A는 저장된 출처와 날짜에 해당하는 부모 확인 점심만 읽으며, 설정이 없으면 급식 정보 없이 진행한다.

새 작업은 MySQL 커밋 뒤 Worker에 발행한다. 같은 키와 같은 입력을 다시 보낼 때는 출처가 바뀌거나 사진이 이미 정리됐어도 동일한 `202` 작업 ID를 반환한다. 같은 키의 다른 입력은 `409 IDEMPOTENCY_CONFLICT`다. 작업 상태와 재촬영·칸 확인은 기존 작업 조회 및 응답 API를 사용한다.

급식 등록은 새 요청 키로 제출하더라도 같은 가구·출처의 같은 `image_id` 또는 완전히 같은 NEIS 조회 기간의 진행 중인 작업이 있으면 해당 작업 ID를 반환한다. 이후 같은 키로 다시 보내면 당시 수락한 작업 ID를 반환한다. 등록 응답의 `status: queued`는 접수 응답이다. 재사용한 작업의 현재 상태와 대기 질문은 반환된 `job_id`로 작업 조회에서 확인한다.

식단표 사진 정리는 작업 상세의 `result.cleanup_status`에서 확인한다. `queued`는 삭제 예약, `deferred`는 예약 지연, `completed`는 대상 원본 정리 완료다. 완료 시 `cleanup_pending_image_ids`는 빈 배열이다. 정리 상태 갱신은 급식 반영 결과와 작업 버전을 바꾸지 않는다.

## D. 월간 리포트(구독 옵션)

| 메서드 · 경로 | 기능 | 주요 입력 → 응답 |
| --- | --- | --- |
| POST /households/{hid}/monthly-reports | 리포트 생성 작업 시작 · 부모 | 아이 ID, 대상 월, 데이터 출처(`demo_30d`) → `202 {job_id}` |
| GET /households/{hid}/monthly-reports | 리포트 목록 · 부모 | 커서 페이지 → 월·생성 시각·데이터 출처 |
| GET /households/{hid}/monthly-reports/{report_id} | 리포트 상세 · 부모 | 리포트 ID → 식품군 균형·맛봄 추이·다음 달 메뉴, '기록된 끼니 기준' 끼니 수·제외 끼니 수 |

요청의 `child_id`는 가구 프로필에 등록된 아이 ID다. 서버의 한국 날짜를 기준으로 이번 달이면 오늘을 `as_of`로 저장하고, 지난달이면 생략한다. 앱이 보낸 `as_of`는 무시하며 앞으로 올 달은 `422 FUTURE_REPORT_MONTH`다. 동일 가구·아이·월의 요청은 진행 중이거나 완료된 작업 ID를 재사용한다. 기존 작업이 실패한 경우 다음 요청이 새 작업을 생성한다. 이번 달은 새 작업을 만들 때 서버 날짜를 다시 기록한다. 완료된 리포트의 집계 기준일은 유지한다. 전체 월 집계 시연에는 완료된 2026-10을 사용한다. 일반 작업 조회에서 상태를 확인하고 완료 후 같은 ID로 상세를 읽는다. 목록은 완료된 리포트만 최신 월부터 반환한다. 목록과 상세의 `data_source: mock`은 요청 `demo_30d`에 대응한다. 상세의 `report`에 `end_date`, `complete`, 제공된 점심과 확인된 저녁의 끼니 수, 미확인·미기록·먹지 않은 저녁 수, `next_month_note`, `next_month_held`가 포함된다.

월간 자동 발송과 결제는 구현하지 않는다. 구독 여부 확인 경로는 수익 구조가 확정된 뒤 추가한다(팀 결정 필요).

## 범위와 합의 순서

1. R2·R6가 공통 작업의 상태·버전·확인 입력과 재개 계약을 정하고 R4가 응답과 화면 흐름을 검토한다.
2. A에서 단골 설정 → 계획 시작 → 메뉴 선택 → 재료 확인 → 승인까지 연결한다. 정상 완료, 재접속, 중복 재개, 버전 충돌, 가구 밖 접근, 미확인 성분 승인 차단, 부모 외 알레르기 수정 거부를 검증한다.
3. B·C의 사진과 결과 스키마를 R1·R3·R4와 합의한다. 기록 중복 방지, 미확인 끼니 집계 제외, 식단표 원본 삭제까지 검증한다.
4. D는 가상 30일 데이터 형식을 R3·R5와 정하고 집계 범위를 검증한다.
5. 가상 오븐은 R6의 지원·토큰 확인 후 실제 호출 또는 Mock으로 확정한다. 앱 기능별 요청·응답 스키마는 계약 확정 후 OpenAPI로 동기화한다.

## 후속 PM 정책: 레시피 역할과 검색 상세 (2026-12-08, API 미변경)

기획서 35~36쪽 및 [레시피 역할 정책](planning-review/recipe-role-policy.md)은 상단 메인 추천 최대 3개와 하단 이름 검색·상세 팝업의 목표 흐름이다. 기존 A절의 `q` 검색·메뉴 상세·부모 권한·가구/메뉴/프로필 버전·가족별 확인을 재사용하는 방향으로 검토하되 현재 엔드포인트에 새 필드나 동작이 추가된 것은 아니다.

R3·R6는 음식 역할과 메인 추천 자격을 독립 표현할 필드·enum, 미분류·복수 역할, 분류 근거·버전·출처, 조회/추천 적격 집합과 필터 순서를 합의한다. 분류에 관계없는 검색은 현행 검수·가구 조회 자격 안에서만 가능하고, 상단은 적격 주찬·국류를 합쳐 최대 3개다. 미검수 원천 레시피 조회나 알레르기 필터 우회를 허용하지 않는다.

R4 팝업은 목록 결과의 메뉴 ID·버전으로 상세를 다시 조회하며 재료·양념·분량·단계와 확인 상태를 표시한다. 이름 검색/조회/닫기가 그래프 작업을 생성하거나 기존 TOP 3·A4 대기를 변경하지 않도록 한다. 검색 상세에서 조리 시작을 제공할 경우 A절의 #110·#254 후속 작업 종료/새 작업 계약을 먼저 확정하고 A5~A9를 유지한다. 이 문서는 정책 연결이며 DB 마이그레이션·공개 API 계약 확정·구현 완료가 아니다.


### 아이디와 비밀번호로 가입·로그인

- `POST /auth/password/signup` 및 `POST /auth/password/login`은 `username`과 `password`를 받아 카카오 로그인과 같은 세션 응답을 반환한다. 아이디는 영문·숫자·밑줄 4~32자이며 대소문자를 구분하지 않는다. 가입 비밀번호는 8~12자다(로그인은 이전 규칙으로 가입한 계정을 위해 128자까지 받는다).
- 중복 아이디는 `409 USERNAME_TAKEN`, 로그인 실패는 `401 PASSWORD_LOGIN_REJECTED`다. 비밀번호는 솔트를 적용한 scrypt 해시로 저장한다. API 교체 전에 마이그레이션 036을 적용한다.
- `GET /me`의 `kakao_linked`는 현재 계정에 카카오 인증 연결이 등록됐는지 나타낸다. 두 로그인 방식으로 각각 만든 계정은 별개이며, 이 화면에서 계정을 연결하거나 합치지 않는다.
- 비밀번호 처리 슬롯이 모두 사용 중이면 대기 없이 429를 반환한다. 아이디별로 5분 동안 10회까지 로그인 시도를 허용하며 성공하면 시도 횟수를 초기화한다.
