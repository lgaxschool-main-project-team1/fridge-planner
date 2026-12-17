# 원잇 프로토타입 V30 → Flutter 대응표

확인 시점: 2026-12-02 17:50 KST, 재확인 2026-12-03 09:23 KST(#210·#214 본문 갱신, #227·#230 반영). 기준: 기획서(2026-11-26, 29쪽 통합판) > 안내 문서 > 팀 결정 문서 > 계약 초안(`docs/08_API명세.md`, `docs/contracts/state.md`) > 운영 OpenAPI(`https://oneeat.duckdns.org/api/openapi.json`, #223 배포).
HTML V30은 **디자인·화면 흐름 기준**이며, 서비스 범위·안전 원칙은 기획서를 따릅니다.

- 상태: **확정**(기획서·계약·명시 결정 근거) / **제안**(의견·대안) / **확인 필요**(근거 불명확·충돌)
- 연동: **실제 API**(운영 OpenAPI에 있음) / **Mock**(시연용 예시 데이터, 화면에 표시) / **준비 중**(서버 API 없음, 화면에 표시)

| HTML 화면·기능 | 이슈·근거 | 연결 API | 상태 | 구현·연동 | 필요한 조정 |
| --- | --- | --- | --- | --- | --- |
| 하단 탭 5개·상태 표시·안전 영역 | HTML | - | 확정 | 구현 | 상태바는 OS 것을 쓰고 HTML의 가짜 시각은 제거 |
| 로그인(HTML 없음) | #215, #130 | `POST /v1/auth/kakao/challenge`·`/v1/auth/kakao`·`GET /v1/me` | 확정 | 실제 API (카카오 앱 키 필요) | 키는 `--dart-define`, 토큰은 보안 저장소, 401 재로그인 |
| 시연 모드(시나리오 버튼) | HTML 시나리오 패널 | - | 제안 | Mock | 앱 첫 화면에서 '시연 모드' 진입, 상단에 Mock 표시 |
| 처음 설정: 아이 정보·피해야 할 재료 | #214, #206, #202, #207 | `POST /v1/households`, `GET/PATCH profile` | 확정 | 실제 API | 알레르기 **있음/없음/모름** 3상태 유지(#207 PM: 모름 삭제 미포함), 별칭만 입력 |
| 처음 설정: 동의(전체·필수·민감정보 별도) | #214 | `GET/PUT consents` | 확정 | 실제 API | HTML의 2필수+1선택을 서버 4항목(`service_use`·`allergy_sensitive_data`·`product_improvement`·`partner_display`)에 대응 |
| 홈: 오늘 점심 급식 캐러셀 | 기획 C, #199 R3 확인 필요(아이별 급식 검사) | 없음(`GET school-meals` 미구현) | 확정(기능)·확인 필요(아이별) | Mock | '시연용' 표시 |
| 홈: 오늘의 후보 히어로·TOP 3 | 그래프 A4, state §6 `choose_menu` | `POST dinner-plans` → `GET jobs/{id}` | 확정 | 실제 API | 후보는 서버 `options`(최대 3, 1개면 1개), 0개면 `held(no_candidate)` 안내. 메뉴 이름·`child_tip`은 서버 값(#199-9). 효능 문구 대신 식품군(#199-6) |
| 홈: 인원 스테퍼 | #181 | `GET profile`(인원은 구성원 기준) | 확정 | 실제 API(조회) | 실연동에서 인원은 가족 프로필 기준, '인원 변경'은 내 가족으로 이동 |
| 홈: 요리 못 해요(HTML 없음) | A4 `cannot_cook_option` | `POST jobs/{id}/responses` | 확정 | 실제 API | 서버 A4a 결과(`substitute`·`held`)만 표시 |
| 로딩 레이어 | HTML | `GET jobs/{id}` 조회 | 확정 | 실제 API | SSE 전 조회로 진행 확인(#109) |
| 재료 확인: 사진 확인 | #209, A5 `submit_fridge_image` | `POST images`(fridge) → 응답 | 확정 | 실제 API | 거절 사유(422/413/415)를 재촬영 안내로, 재촬영·질문 합산 2회는 서버가 셈 |
| 재료 확인: 있어요/없어요/모름 | #199-1·3, state §6 | `confirm_ingredients` | 확정(계약)·확인 필요(#199 R4 답변) | 실제 API | '모름'은 답이 아닌 위치 안내(`retake_hint`), 빈칸이면 확정 비활성, `pantry: true`만 '모두 있어요' 묶음, '이 재료 없이 추천받기' |
| 재료 확인: 수량·소비기한 표시 | #199-5 | 없음 | 확정(제외 범위) | 제거 | 소비기한·신선도 미표시. '확인된 재료 n/m개'만 표시 |
| 재료 확인: 양념 성분 확인 | A8 `resolve_ingredients`, #186, #210 | 응답 `label_checked_ok`·`exclude`·`unresolved` | 확정 | 실제 API | `product_id`·`label_hash`(#230) 그대로 전송, `null`이면 확인함 버튼 없음, 알레르기 재료는 해제 불가 |
| 대체 메뉴·장보기 선택(HTML ask 시트) | A7 `choose_alternative` | 응답 `option_id` | 확정 | 실제 API | 거절은 `option_id: null` |
| 확정 화면 | A9 `approve_plan`, #211 | 응답 `approved` → `GET dinner-plans/{plan_id}` | 확정 | 실제 API | 부모 승인 단계 추가, `servings_changed` 재승인 안내, `held(needs_confirmation)` 안내, 수량 `null`은 '적당량' |
| 확정 화면: 조리 단계 | 없음 | 없음 | 확인 필요 | Mock 표시 | 서버 계획에 조리 단계 없음 |
| 확정 화면: 가족에게 공유 | #199-7 | Kakao 공유 미구현 | 확정(버튼 눌렀을 때만) | 준비 중 | 자동 공유 문구 제거 |
| 오븐 예열(홈·확정) | 08 A `oven-preheat`·`appliances/oven` | 구현(오븐은 팀 Mock) | 확정(기능) | 실제 API + 팀 Mock 오븐 | 오븐 메뉴·부모·오늘 계획에서만 표시, 실제·팀 Mock 구분 표시 |
| 장보기(퀵메뉴) | 08 A `shopping-list` | 미구현(#112) | 확정(기능) | 준비 중 | 계획 `to_buy`만 표시 |
| 저녁 후: 맛봤나요? | #212, 그래프 B | `GET dinner-plans/{id}` → `meal_record_jobs` → 응답 `confirm_meal`·`submit_plate_image`·`confirm_taste` | 확정 | 실제 API | 아이별 응답, 맛봄은 부모만·알고 자발적, `plate_state` 참고 표시, 기한 지나면 미확인 |
| 냉장고 탭 | #199-5 | 없음 | 확정(재고 관리는 확장안) | 화면만 | '지금 냉장고 재료' 목록은 확장 예시(Mock) 표시, 소비기한 제거 |
| 급식 화면(아이 선택·월 달력) | 그래프 C | 미구현(`GET school-meals`) | 확정(기능) | Mock | NEIS 부모 확인 흐름은 C API 후 연결 |
| 도전 달력: 채소 고르기·검색·더보기·상세 | #213, #218, 기획서 28~29쪽 | 미구현(`PUT/GET challenge`) | 확정 | Mock | 가구 공통 1개(#199-4), `selectable: false` 사유 표시, 직접 추가는 '확인 후 추가돼요' |
| 도전 달력: 진행률 '8회 목표' | #199-4 | - | 제안(도장판) | Mock | '%·목표' 대신 '한 입 도장 n/8칸', 못 먹은 날 표시 없음 |
| 도전 달력: 접시 달력·그날 기록 시트 | #212, 08 B `plate-calendar` | 미구현 | 확정 | Mock | 접시 사진은 선택, 얼굴 안내, 맛봄은 부모 확인 |
| 식단 분석 | #199-8, 그래프 D | 미구현(`weekly-balance`·`monthly-reports`) | 확정(5개 식품군) | Mock | 식품군 5개(곡류·단백질·채소·과일·유제품), 식사 방식·가공도 탭은 근거 없음(확인 필요)으로 '준비 중', '기록된 끼니 기준' 표시 |
| 내 가족: 구성원 카드·정보 수정 | #214, #206 | `GET/PATCH profile` | 확정 | 실제 API | 알레르기 수정은 부모만, 422 `fields` 위치 표시 |
| 내 가족: 가족 등록·초대 | #208 | `GET household`, `POST invitations`, `POST invitations/accept`, `DELETE members/{id}` | 확정 | 실제 API | `Idempotency-Key` 재사용, 409 종류별 문구 |
| 내 가족: ThinQ·급식 연결·식단표·단골 메뉴 | 08 A·C | 미구현 | 확정(기능) | 준비 중 | 실제·Mock 구분 표시 |
| 약관·정책 문서 | HTML | - | 확인 필요 | 정적 화면 | 처리방침의 수탁자(Supabase·Firebase)가 실제 구성(AWS)과 달라 '초안' 표시 — 문서 갱신 필요 |
| 민감정보 동의·철회 | #214, #227 | `PUT consents` | 확정 | 실제 API | 철회 시 알레르기 삭제·'모름' 처리 안내, 서비스 이용 철회는 네 값 false, `policy_version`은 표시만(보내지 않음) |
| 지난 저녁 기록(HTML 없음) | #211 | `GET dinner-plans`(limit·cursor) → `GET dinner-plans/{id}` | 확정 | 실제 API | 내 가족 › 지난 저녁 기록, 20개씩 더 보기, 상세에 승인 시각·재료 확인 결과 |
| 어제 저녁 식후 기록(HTML 없음) | #212 | 어제 계획의 `meal_record_jobs` | 확정 | 실제 API | 기한(다음날 12시 KST)까지 오전에 홈에 표시 |
| 회원 탈퇴 | - | 미구현 | 확인 필요 | 준비 중 | 서버 API 없음 |

## 남은 서버 작업(앱은 화면·연결 상태 표시)

도전 채소 저장·조회, 접시 달력, 주간 균형, 급식 조회·등록, 월간 리포트, 장보기, 단골 메뉴, 회원 탈퇴, 작업 목록(`GET jobs`).
