# R3 Tool 계약 (그래프 A·B·C·D: 메뉴 후보·대안·재검사·급식 변환·기록)

메뉴 우선 흐름의 호출 계약은 [8절](#8-메뉴-우선-흐름-abd--구현됨)이다. 1\~5절은 공통 원칙과 입력, 6\~7절은 레시피 가져오기와 도전 한 입 기준이다.

> **상태: R3 구현, R2·R6 연동 중.** 구현: `backend/app/planning/` (`menu_tools.py`의 `R3MenuTools`, `meal_records.py`, `school_meal.py`, 공통 규칙 `rules.py`).
> 표기: **구현됨**(코드·테스트 있음), **제안**(합의 필요), **확인 필요**(결정 전).
> **삭제(2026-11-26):** 11-24 이전 흐름(재고 목록·허용 조합 검색·통합 준비표)의 `R3DinnerTools`(`search_allowed_combinations`·`suggest_condition_changes`·`apply_condition_change`·`compose_plan`·`validate_plan`), 준비표 `r3.plan.v1`, 재고 기반 구매 상한(`shopping_limit_exceeded` 등)은 코드와 함께 지웠다. 기획서 수정본에서 통합 준비표·재고 관리는 확장안이다. 필요하면 git 이력에서 되살린다.

## 1. 원칙 — 구현됨

- LLM 호출 없음. 모든 판단은 검수 메뉴 원문과 최신 조건으로 Tool이 한다.
- 메뉴마다 가장 높은 버전 하나만 유효하다. 그 버전이 `verified`일 때만 후보가 된다. 새 버전이 `retired`·`candidate`이면 이전 `verified` 버전도 숨겨지고, 진행 중인 작업은 `menu_unavailable`(A7·A8)로 처리한다. 현재 시드 10개는 모두 `candidate`라 운영 후보는 0건이다.
- `verified` 메뉴는 조리 증빙(조리 여부·검수자 ID 배열·조리 날짜·사진 키·체크리스트 4항목·실측 시간)이 없으면 카탈로그 적재가 실패한다(`CatalogError`). 도전 옵션마다 같은 이름의 도전 재료 행이 정확히 하나 있어야 적재된다(알레르기 검사가 도전 채소를 놓치지 않도록).
- **분리 없는 메뉴(2026-12-02, R3):** 처음부터 끝까지 함께 먹는 메뉴는 `split: null`로 둔다. 이때 `finishes`의 `adult`·`child`는 비워야 하고, 아이 몫 팁 한 줄을 최상위 `child_tip`(빈 문자열 불가)에 적어야 적재된다(`CatalogError`). 후보·A8 결과의 `child_tip`은 분리 메뉴면 `split.instruction`, 분리 없는 메뉴면 `child_tip`이다(아이 분량 0이면 `null`, 기존과 같음). `verified` 증빙 체크리스트에서 `split_point_works`는 분리 메뉴에만 필요하다. 레시피 초안을 조합으로 만들 때 분리가 필요 없으면 이 형식을 쓴다.
- **아이 몫 분리 상태(2026-12-08, R3, #309 PM 2차 결정):** `child_split.child_split_status(combo)`가 `together`·`split`·`pending`을 돌려준다. `split`이 있으면 `split`, 아이 몫(공통·아이 마무리 행과 단계)에 매운 양념 후보(`reviews/ingredient_heat.json`)가 있고 일치한 분리 검수가 없으면 `pending`, 그 밖은 `together`다. 아이 분량이 있는 가구에서 `rank_menus`는 `pending` 메뉴를 `rejected[].issues`의 `child_split_pending`으로 빼고, `recheck_plan`도 같은 이슈로 `ok: false`를 돌려주며(승인 직전 조건 변경 포함), `pending` 메뉴의 `child_tip`은 `null`이다. 분리 검수 기록(`reviews/child_split.json`, AI 교차 검수, 사람 검수 필드 금지)은 `load_catalog(include_imported=True)`에서 붙고, `split` 판정은 새 메뉴 버전을 추가한다. 기준·기록 형식: `docs/planning-review/child-heat-criteria.md`.
- **사람 확인 아이 몫 문구(2026-12-10, R3, #341 PM 결정):** 목 막힘 손질(`choking`, 1B)과 간하기 전 덜기(`salt_before`, 2C)는 `reviews/child_notes.json`의 `status: confirmed` 기록만 `child_tip`을 바꾼다. 확인 기록은 `reviewed_by`(R1~R6), `cross_checked_by`(R2·R5, 작성자와 다름), `reviewed_on`이 있어야 하고, 메뉴 원문 해시가 맞아야 붙는다(분리 버전에도 이어짐, 그래서 문구는 분리 안내까지 한 줄로 쓴다). `status: candidate`는 사람 이름 필드가 없는 초안이며 아무것도 바꾸지 않는다. `pending` 메뉴는 여전히 `null`이다. AI 표시(`choking_ids`·`alcohol_ids`)는 검토 목록일 뿐 응답에 나오지 않는다. `confirmed`에는 확인 당시의 분리 상태 `split_seen: {status, instruction_sha256}`(분리 안내가 없었으면 `null` 해시)도 남긴다. 지금 메뉴의 분리 상태가 이와 다르면(분리 안내가 새로 붙거나 바뀌면) 문구를 쓰지 않고 기존 규칙대로 분리 안내를 보여 주며, 새 분리 안내까지 다시 대조해야 문구가 적용된다(#347 R6·R5 리뷰).
- 선택 재료("김치가 있으면 올린다")는 빼지 않는다. 단계 원문에 남기 때문이다. 선택 재료가 알레르기·제외에 걸리면 메뉴 전체를 제외한다.
- 알레르기·필수 제외는 후보(A2\~A3)·대안(A7)·재검사(A8 `recheck_plan`) 모두에서 같은 함수(`rules.check_combo`)로 검사한다. 대안 제시나 부모 응답으로 바꾸지 않는다.
- 수량은 값·단위로 다루고 단위 변환을 하지 않는다. 사진으로 양을 판단하지 않는다(A8은 검수된 필요량 범위를 그대로 보여 준다).

## 2. `conditions` 입력 — 구현됨(형식은 제안)

R2가 A1에서 채운다. 없는 키는 아래 기본값으로 처리한다. 형식이 틀린 값(예: `allergies: false`, 목록 안의 객체, 문자열 인원)은 기본값으로 바꾸지 않고 `conditions_invalid`로 보류한다.

| 키 | 형식 | 기본값 | 비고 |
| --- | --- | --- | --- |
| `allergies` | 알레르기 코드 또는 한글 표기 목록 | `[]` | 22개 코드(`app/planning/allergens.py`). `난류`·`소고기` 등 별칭 허용. 해석 못 한 값은 `allergy_unresolved`로 보류 |
| `allergy_status` | `known` · `unknown` | **없음 → 보류** | 가족 알레르기 등록 상태. 없으면 `allergy_status_missing`, `unknown`이면 알레르기 유발 재료마다 `allergy_unknown` |
| `required_exclusions` | 알레르기 코드·별칭, `ingredient_id`, 재료 마스터의 한글 이름 | `[]` | 해석 못 한 값은 `exclusion_unresolved`로 보류(무시하지 않음). 국내 표시 대상 외 알레르기(들깨·키위 등) 처리는 5절 확인 필요 |
| `preferences` | `{skip_challenge_today}` | `{}` | 오늘 도전 한 입을 쉬는지. 예전 `allow_shopping`은 형식(불리언)만 검사하고 판단에 쓰지 않는다 |
| `servings` | `{adults, children}` | `{2, 1}` | |
| `appliances` | `stove`·`oven`·`air_fryer`·`microwave`·`rice_cooker` | 없음(필터 안 함) | |
| `challenge` | `{vegetable: "브로콜리"}` 또는 `null` | `null` | 2주 도전 채소(한글 이름) |
| `school_meal` | `build_school_meal` 결과 | 없음 | 8절 A1 |
| `product_labels` | `{ingredient_id: {status, product_id, allergens, label_hash?}}` | `{}` | 가구가 확인한 제품 성분표. `status: confirmed` + `product_id` + `allergens` 목록(빈 목록 가능)이 모두 있어야 인정. `current_product_ids`의 현재 제품과 같아야 하고, 같은 재료의 `product_facts`에 `label_hash`가 있으면 그 값과도 같아야 인정(내용이 바뀌면 다시 확인). 확인 응답의 증빙에 `label_hash`가 있으면 그대로 저장(8절 A8 확인 응답) |
| `product_facts` | `{ingredient_id: {product_id, label_hash?, allergy_numbers, flagged_allergens, unknown_components, …}}` | `{}` | R6 `load_label_context`의 제품 원본 값(#52, 기획서 14:38판 21쪽). 아래 "제품 원본 값" 참고 |

### 제품 원본 값 `product_facts` — 구현됨(형식은 #52 R6 제안)

R6가 파싱만 하고 판단 없이 넘기며, R3가 판정한다. `current_product_ids`의 현재 제품과 `product_id`가 같은 값만 쓴다.

| 필드 | 형식 | R3 처리 |
| --- | --- | --- |
| `product_id` | `sfic:{source_record_id}` · `foodqr:{ELB_MNG_NO}` 등 | 현재 제품과 다르면 무시 |
| `label_hash` | 원본이 있는 제품의 `sha256:…` | 부모 확인 성분표(`product_labels`)와 같아야 그 확인을 인정. 원본의 해시가 비어 있으면 재확인 보류 |
| `allergy_numbers` | 표준 번호(1~19) 정수 목록, 빈 값·파싱 실패는 `null` | `null`이면 `allergy_numbers_missing`. 1~19 밖이면 `allergy_number_unmapped` |
| `flagged_allergens` | 알레르기 코드 목록(출처 cdNNYn) | 해석 못 한 코드는 `flag_unmapped` |
| `unknown_components` | 출처를 붙인 미매핑 코드(`sfic:cd20` 등) | 있으면 `unknown_components`(의미를 추측하지 않음) |
| `cross_contact` | 혼입 우려 알레르기 코드 목록(선택, 기본 `[]`) | 실제 함유(`known`)와 따로 둔다. 해석 못 한 코드는 `cross_contact_unmapped`. 지금은 A4a 대체 상품 검사에서만 판정에 쓴다(#112) |
| `allergy_text`·`ingredients_text`·`cross_contact_status`·`source_id`·`source_record_id`·`retrieved_on` | 원문·출처 | R3 판정에 쓰지 않고 R6·R4가 부모 확인 화면에 보여 준다 |

- **번호와 플래그의 합집합**에 등록 알레르기·제외가 있으면 부모 확인 전에도 `allergen_hit`(`issues`)이다. 부모 확인으로 풀지 않는다.
- 번호로 읽은 코드와 플래그 코드가 다르면 `numbers_flags_disagree`다.
- 원본 값만으로 승인하지 않는다(21쪽 "확인 전 자동 승인 금지"). 부모 확인 성분표가 없으면 `label_unconfirmed`이고, A8 확인 항목(`label_unchecked`)에 `product_id`와 위 사유 목록 `facts_doubts`를 싣는다(빈 목록이면 원본은 깨끗하지만 포장 확인이 남았다는 뜻).
- 제품에 따라 들어 있을 수 있는 알레르기(재료 사전 `label_check_allergens`, 예: 국간장→밀, 카레 가루→밀·우유·대두)는 `label_unchecked`에 `check_allergens`(한글 이름 목록)로 싣는다. 성분표에서 찾아볼 항목을 알려 주는 안내일 뿐이며, 계획 필터는 바꾸지 않는다(#257: 부모 성분표 확인으로 판단). 혼입 우려가 아니라 원재료로 들어 있을 수 있다는 뜻이다. 소스·육수·햄·시즈닝처럼 여러 재료를 섞은 제품(`catalog.MIXED_PRODUCT`)은 원재료를 다 알 수 없으므로 가족이 등록한 알레르기도 함께 싣는다(예: 쇠고기 알레르기 가족의 육수→쇠고기). 해당 없는 재료에는 필드를 넣지 않는다.
- 형식이 틀린 값(목록 아닌 번호, 문자열 번호, 빈 `product_id` 등)은 `conditions_invalid`로 보류한다.
- **확인 인정 조건 — 요구사항(확정, [state](state.md) 6절):** 부모 확인은 현재 제품의 `product_id`와 `label_hash`가 모두 같을 때만 인정한다. 서버(R6) 승인 API도 같은 조건을 적용한다.
- **현재 R3 동작과 예외(구현됨):**
  - 같은 재료의 `product_facts`에 `label_hash`가 있으면 저장된 확인의 해시와 비교하고, 다르면 확인을 인정하지 않는다.
  - 원본(`product_facts`)은 있지만 해시가 누락되거나 비어 있으면 해당 제품의 저장된 확인을 인정하지 않는다. 결과는 `label_unchecked`(`facts_doubts`에 `facts_label_hash_missing` 포함)이며 새 확인 응답도 거절한다. 원본 자료가 없는 제품은 기존 포장 확인 증빙 정책을 따른다.
  - `product_facts`가 현재 제품과 다른 제품을 가리키면 그 원본 값도, 그 재료의 저장된 확인도 쓰지 않는다. 결과는 `label_unchecked`(`facts_doubts: ["facts_product_mismatch"]`, `product_id`는 현재 제품)이며 승인되지 않는다(CodeRabbit #72).
  - 확인 응답에 부모가 화면에서 본 `label_hash`가 실려 오면 증빙의 `label_hash`와 같아야 받는다. 다르면 `ValueError`("label changed after the parent checked it")로 그 응답을 거절한다. **현재 원본에 `label_hash`가 있는 제품은 응답에 부모가 본 `label_hash`가 반드시 있어야 한다.** 없으면 `ValueError`("the label hash the parent saw is required")이고, 그래프 A는 이를 `held(needs_confirmation)`로 처리한다(CodeRabbit #72). 원본 자료가 없는 제품은 지금처럼 부모의 포장 확인 증빙으로 진행한다. 그래프 A는 응답의 `label_hash`가 비어 있지 않은 문자열인지 검사한 뒤 R3로 전달한다(#74). R6 운영 증빙 발급과 연결은 별도 검증이 필요하다.
- **R6·R2 입력 조건(2026-11-27 R6 #67 확인, CodeRabbit #72 반영):**
  - `product_facts`와 `current_product_ids`는 항상 같은 현재 제품으로 보낸다.
  - **재검사 전마다 갱신 — 그래프 구현됨(#73):** 다음 `recheck_plan`을 부르기 전에, 현재 제품 기준 `product_facts`를 R6 `load_label_context`에서 다시 받아 `conditions.product_facts`에 넣는다. 그래프 A는 A8·A9 재검사와 성분표 응답 처리 때 이렇게 한다(#73). 이전 제품의 원본이 남으면 방금 한 확인도 `facts_product_mismatch`로 다시 보류되고 `held(needs_confirmation)`로 끝나므로(안전하지만 진행 불가), R6 `load_label_context`도 현재 제품 기준 원본을 돌려줘야 한다. 최초 보류 → 제품 변경·새 증빙 → `ok` 전체 경로의 Mock 검증은 #74에서 추적한다.
  - 원본이 있는 제품은 SFIC·푸드QR 모두 `label_hash`를 반드시 채운다.
  - **증빙 해시 = 부모가 본 해시:** `label_proofs`의 `label_hash`는 클라이언트가 보낸 값이 아니라, **부모가 확인 화면에서 본 원본의 해시**여야 한다. 화면을 띄운 뒤 응답 전에 원본이 바뀌어(H1 → H2) 두 해시가 다르면 그 응답을 H2의 확인으로 인정하지 않는다. 다시 묻는 방식은 R6가 정한다. 확인 화면 응답에 본 해시(`label_hash`)를 함께 실으면 R3도 위처럼 거절한다.
  - R6는 위 조건을 `load_label_context` Mock 테스트로 고정한다.
- **확인 필요(R5·R6):** 원본 자료가 아예 없는 제품(SFIC·푸드QR에 없음)은 해시를 비교할 근거가 없어 부모의 포장 확인 증빙만으로 인정된다. 이 경우 승인을 막을지, 지금처럼 부모 확인으로 진행할지는 팀 결정이다. 막으면 DB에 없는 제품을 쓰는 가정은 승인할 수 없다.
- **확인 필요:** 재료(A2~A9)의 혼입 우려 처리(대체 상품은 `cross_contact`로 구현, #112)와 법정 표시 밖 알레르기(들깨·키위)의 `ingredients_text` 대조는 R5 결정 후 구현한다.

## 3. 공통 규칙 결과 코드 — 구현됨

`rules.check_combo(combo, conditions, catalog)`가 돌려준다. 각 항목: `{code, rule, target, message}`. `message`는 개발용이며 화면 문구는 R4가 code로 정한다. A8 `recheck_plan`의 분기는 8절과 [state](state.md) 6절을 따른다.

| 구분 | code | 규칙 |
| --- | --- | --- |
| 규칙 위반 | `allergen_hit` | 알레르기·필수 제외 재료 포함(선택 재료·선택된 도전 채소 포함) |
| | `appliance_unavailable` | 필요한 가전 없음 |
| | `meal_overlap` | 오늘 급식과 주재료·조리 유형 겹침 |
| | `portion_out_of_range` | 조리 1회분 재료가 있는 메뉴에서 인원이 검수 기준 ±1 밖 |
| | `challenge_unavailable` | 도전 채소의 검수 옵션이 없는 메뉴 |
| | `challenge_awareness_missing` | 도전 채소가 섞이거나 다져져 안 보이는데 아이에게 알리는 방법(`awareness`)이 없음 |
| 부모 확인 필요 | `label_unconfirmed` | 가공품 성분표 미확인(또는 `product_id`·`allergens` 누락). 알레르기 `known`이고 피할 알레르기·제외 재료가 없는 가족에게는 묻지 않는다(피할 성분이 없어 읽을 대상이 없음). `unknown`·미등록은 그대로 묻는다 |
| | `allergy_unknown` | 알레르기 '모름' 가족 + 알레르기 유발 재료 |
| | `allergy_status_missing` · `allergy_status_unknown` · `allergy_unresolved` · `exclusion_unresolved` | 상태 미등록, 재료 코드가 없어도 가족 알레르기 상태 '모름', 해석 못 한 알레르기·제외 값 |
| | `conditions_invalid` | 형식이 잘못된 조건(`target.fields`) |

`recheck_plan`은 `label_unconfirmed`·`allergy_unknown`만 부모 응답 항목(`needs_confirmation`)으로 돌려주고, 나머지 확인 코드는 `issues`에 넣는다(응답으로 풀 수 없는 조건 문제). `menu_unavailable`·`presence_not_ready`는 `recheck_plan`에서만 나온다.

## 4. 승인 직전 재검사 — 그래프 구현됨(#64), 서버 연결 예정

부모가 A9에서 승인하면 그래프 A가 최신 가족 조건·제품 ID(R6 `load_label_context`)로 `recheck_plan`을 다시 실행하고 `ok`일 때만 `approved`를 돌려준다(#64, `graph_a.approve_plan`). **요구사항:** 서버(R6) 승인 API도 같은 `recheck_plan`을 써야 그래프와 판정이 갈리지 않는다. 승인 API 연결은 R6 작업으로 추적한다(제안).

## 5. 확인 필요

1. 급식 겹침 기준: `rules.MEAL_OVERLAP_RULE` 현재 `main_and_type`(주재료와 조리 유형이 모두 같을 때). 기획서 수정본 "급식 주재료·조리 유형 겹침"이 AND인지 OR인지 팀 확인 필요.
2. 검수 메뉴 DB: 지금은 `app/planning/data/*.json`. R6가 MySQL에 적재하면 `Catalog` 로더만 교체한다.
3. 선택 재료를 빼야 하는 가족(예: 새우 알레르기와 젓갈 김치)을 위해서는, 그 재료와 지시를 뺀 변형을 별도 버전으로 조리 검수해야 한다. 지금은 메뉴 전체를 제외한다.
4. 국내 표시 대상 외 알레르기(기획서 개발 내용 4 "들깨·키위 등 직접 추가"): 지금은 22개 코드와 재료 마스터 이름만 해석하고, 그 밖의 값은 모든 메뉴에서 `exclusion_unresolved`로 보류된다. 추가 알레르기 목록·재료 표시와 가공품 확인 방식은 R3·R5 결정 후 구현한다.
5. 기획서 14:38판 21쪽 알레르기 데이터 기준: 2절 `product_facts`로 구현했다(형식은 #52 R6 제안). 남은 것은 혼입 우려 처리, 법정 표시 밖 알레르기의 원재료명 대조, 가구의 제품 선택 단계(#52 질문 3, R5 결정)다.
6. 팀 데이터 검수 기록(#125·#239, **R3 초안·계약 전**): 메뉴 버전마다 `data_review` {`reviewed_by`, `cross_checked_by`(R2·R5, 작성자와 다름), `reviewed_on`, `checklist`}를 `status`·`verification`(조리 확인)과 따로 둔다. `catalog.data_review_problems`·`is_data_reviewed`로 판정하고, 기록이 있으면 모두 채워야 적재된다. 체크 항목: `source_terms_ok`·`ingredients_mapped`·`allergens_mapped`·`steps_amounts_ok`·`challenge_awareness_ok`(도전 옵션이 없으면 생략). 재료 마스터에 있다는 사실만으로 매핑 검수를 통과시키지 않는다.
   - **AI 검수(#254 1번 요청, PM 확인 전):** `method: "ai_dual_review"` 기록은 `requested_by`(실행한 역할 ID), `reviewed_on`, `passes` 2개, `invariants_ok: true`를 둔다. `passes`는 `source_to_converted`·`converted_to_source` 방향이 하나씩이고, 각각 `model`(모델 이름, 역할 ID 불가)과 위 체크 항목 전체를 가진다. AI 기록에 `reviewed_by`·`cross_checked_by`가 있으면 거절한다(사람 검수로 읽히지 않게). 알 수 없는 `method`도 거절한다. AI 검수는 `status`를 `verified`로 올리지 않는다.
   - **AI 검수 기록 파일(#254):** `data/reviews/ai_review.json`의 `{combo_id, version, content_sha256, recipe_servings, data_review}`를 `load_catalog(include_imported=True)`가 붙인다. 메뉴 내용의 해시(`catalog.content_hash`)가 같을 때만 붙고, 내용이 바뀌면 다시 검수해야 한다. 각 pass에는 `recipe_servings`(원문이 몇 인분인지 추정)를 두고 두 값이 같아야 기록한다.
   - **AI 보정·재료 알레르기 표(#254, #262 후속, 2026-12-05):** 변환기(`importers/foodsafety_catalog.py`)는 `data/imports/foodsafety_corrections.json`(메뉴별 재료 목록을 원문 재료 줄·단계 인용 `source_quote`로 다시 만든 것, `fixable: true`만 반영)과 `data/imports/foodsafety_ingredient_review.json`(재료 이름별 알레르기 코드, Claude·Codex 판정의 합집합, `models` 2개)을 읽는다. 인용에 단위·수치가 없는 분량은 `적당량`이다. 표의 재료는 `allergens_source: "ai_dual_review"`를 두지만 `allergens_reviewed: false`·`processed: true`(승인 전 부모 성분표 확인)를 유지한다. 국간장·된장·쌀국수가 이름에 든 재료는 표에 넣지 않는다(#257). 2차 검수 결과와 '저녁 메뉴' 항목 제외는 `docs/planning-review/ai-review-batch-02.md`.
   - **인분 계산:** `recipe_servings`(N)가 있는 메뉴의 `fixed` 분량은 `분량 × (어른 + 아이 × 0.5) ÷ N`으로 가족 인원에 맞춘다(`quantities.CHILD_PORTION`, PM 동의 #261: 초기 조리 분량 추정 기준). 이런 메뉴는 `portion_out_of_range`로 막지 않는다. 다른 메뉴는 그대로다. 이렇게 계산한 분량 행에는 `amount_basis: "household_estimate"`가 붙고, 화면은 **"가족 인원 기준 예상 분량"**으로 표시한다(PM, #261). 영양 권장량이나 실제 섭취량이 아니다. 기록의 `servings_source`는 원문에 적힌 인분(`source`)과 AI 추정(`ai_estimate`)을 구분하고, 각 pass에 `servings_basis`(근거)가 있어야 한다. 근거가 없거나 두 추정이 다르면 보류한다.
   - **표시 분량(`display_amount`, `measures.household_reading`):** 메뉴 상세에서 g 분량 옆에 보여 줄 문구만 만든다. `amount`(min·max)·`unit`·부족량 계산은 바꾸지 않는다.
     - 양념·기름·액체(이름 끝이 유·기름·간장·소금·설탕·식초·가루·청 등, 다진 마늘·생강·파)는 숟가락으로 읽는다. 기준은 식품안전나라 원문이 g과 숟가락을 함께 적은 112줄의 대다수 표기인 1큰술 = 15g, 1작은술 = 5g이다. 식품마다 밀도가 달라 항상 "약"을 붙이고 ½ 단위로 반올림한다(0.5는 올림, 1.25g은 약 ½작은술). 괄호의 g은 원 분량 그대로(소수 둘째 자리까지) 보여 준다. 15g 이상은 큰술, 미만은 작은술, ¼작은술(1.25g) 미만은 소금·후추·설탕·가루 양념이면 "한 꼬집", 나머지는 "약간"이다. 한 꼬집은 공식 g 기준이 없어 괄호의 g을 함께 보여 준다. 4큰술(60g)을 넘으면 g 그대로 둔다.
     - 물·육수는 ml(1g = 1ml), 4큰술을 넘는 우유·두유는 "약 N ml"로 보여 준다.
     - 양파·달걀·통마늘처럼 개수로 사는 재료는 개당 무게 근거가 없어 g 그대로 둔다. `적당량`은 바꾸지 않는다.
   - **표시 보정(#386):** 변환 메뉴의 깨진 이름, 조리문 줄바꿈, 같은 레시피의 중복은 `display_fixes.py`가 로드할 때 바로잡는다. 원본 데이터와 검수 해시는 그대로 둔다. 숨긴 중복은 목록·추천에 나오지 않지만 `get`으로는 찾을 수 있어 저장된 계획과 대기 중인 작업은 이어진다. 조리 단계의 재료 이름·단계 번호가 같은 레시피 안의 다른 곳과 어긋나면 `STEP_FIXES`로 고치고, 쓰이지 않는 재료, 재료표에 빠진 물·식용유, 원문에 단위만 빠진 양(g), 덜 익는 단계는 근거와 함께 `reviews/recipe_repairs.json`에 적어 고친다. 근거는 같은 레시피, 다른 공공 레시피, 식약처·FoodSafety.gov 익힘 기준만 쓴다. 근거가 없어 고칠 수 없거나 날생선을 그대로 내는 메뉴 66개는 이유와 함께 `HELD`로 숨긴다(2026-12-18 전체 점검). 없는 단계·재료·양은 지어내지 않는다. 띄어쓰기만 다른 같은 재료는 알레르기 코드를 합집합으로 쓴다.
   - **운영 필터:** 추천(`rank_menus`)은 여전히 `verified`만 쓴다. 후보 목록(`menu_list`)은 검수 기록이 완전한 메뉴만 보여 준다. 필드 이름과 허용 상태 집합은 R2·R3·R6 계약에서 확정한다. 실제 메뉴에 검수 기록을 넣은 것은 아직 없다.

## 6. 공공 레시피 가져오기 — 구현됨

팀 결정(2026-11-21): 레시피는 공공 API만 사용한다. 출처는 식약처 식품안전나라 '조리식품의 레시피 DB'(`COOKRCP01`)이며, 2026-11-21 기준 전체 1,156건이다.

- 구현: `backend/app/planning/importers/foodsafety.py`. 결과는 **등록 초안**(`status: draft`)이며 검수 조합이 아니다. 검색·추천에는 쓰이지 않는다.
- 초안에 담는 것: 출처(서비스, `RCP_SEQ`, 가져온 날짜), 재료(이름·양·단위·괄호 메모·묶음·재료 마스터 ID), 정리된 조리 단계, 1인분 영양값, 알레르기 **제안**, 다지기·갈기·섞기가 있는 단계(`steps_mixing_or_mincing`), 마스터에 없는 재료.
- 사람이 채울 것(`review.todo`): 주재료 분류, 공통 준비와 분리 지점(필요 없으면 `split: null` + `child_tip`), 어른·아이 마무리와 인원별 분량, 도전 채소 옵션, 가전 조건, 알레르기·가공품 확인, R3·R5 조리 검수.
- 저녁 메뉴만 가져온다(`반찬`·`일품`·`국&찌개`·`밥`). `--all-categories`로 후식까지 포함할 수 있다.
- 실행: `FOODSAFETY_API_KEY=… python -m app.planning.importers.foodsafety --start 1 --end 1156 --out app/planning/data/imports/foodsafety_drafts.json` (backend 디렉터리 기준).
- 키는 환경 변수로만 받는다. 저장·출력하지 않고, 오류 메시지에도 넣지 않는다. 운영 서버에서는 R6가 비밀 저장소로 관리한다(**제안**).
- 이용 조건(2026-12-02 확인, [공공데이터포털 15060073](https://www.data.go.kr/data/15060073/openapi.do)): **이용허락범위 제한 없음**, 비용 무료, 심의유형 **개발단계 자동승인 / 운영단계 심의승인**. 그래서 개발·시연은 지금 키로 되지만, 실제 서비스(운영)로 쓰려면 운영 활용 심의승인을 받아야 한다(확인 필요: 신청 주체 R6·R5). 출처 표시 의무는 명시돼 있지 않지만 초안의 `source`(식품안전나라·`COOKRCP01`·`RCP_SEQ`)를 그대로 두고, 화면에 레시피를 보여 줄 때 "출처: 식품의약품안전처 식품안전나라"를 표시한다(제안). 공개 `sample` 키는 앞의 5건만 돌려주므로 실제 키가 필요하다.
- **가져온 초안(2026-12-02, R3):** 1,156건 중 저녁 분류 **977건**(반찬 574·일품 181·밥 119·국&찌개 103)을 `backend/app/planning/data/imports/foodsafety_drafts.json`에 둔다. (아래 "정식 메뉴로 추가"로 바뀜.) 도전 채소(재료 사전 `challenge: true`)가 들어간 초안은 810건(102종 중 76종, 예: 가지 56·시금치 56·브로콜리 39)이고, 재료 행 11,118개 중 4,123개만 재료 사전 ID에 연결됐다(나머지는 사전에 없는 재료). 원본 1인분 영양값이 들어 있지만 서비스 표현에는 쓰지 않는다(식품군 안내 원칙). 확인 필요: 운영단계 심의승인(위 이용 조건) 전 실제 서비스 노출 여부는 R5·R6 확인.
- **정식 메뉴로 추가(2026-12-03, 사용자 결정):** 원본이 이미 검수된 공공 데이터이고, 화면에서 후보 목록과 부모 확인을 거쳐 추천하므로 초안 구분을 두지 않는다. `importers/foodsafety_catalog.py`가 초안을 메뉴로 바꿔 `data/foodsafety_combos.json`(973개, `combo_id` `F` + `RCP_SEQ` 4자리)과 `data/foodsafety_ingredients.json`(재료 사전에 없던 재료 1,601개)에 쓴다. 팀 데이터 검수(#239) 전이라 `load_catalog(include_imported=True)`로만 읽고, 기본 `load_catalog()`(추천·목록·Worker·#125 C001 시연 마운트)는 시드만 읽는다(#249 R2 리뷰). 재료·단계가 비어 변환하지 못한 4건(FS-691·692·831·2980)은 뺐다. 안전 규칙: 사전에 없는 재료는 이름으로 알레르기를 넓게 추정하고 `processed: true`(승인 전 부모 성분 확인), `food_group: 미확인`(점수 0). 원본에 없는 것은 만들지 않는다: 도전 옵션 없음, 분리 없음(`split: null`, 공통 아이 팁 한 줄), 시간은 추정(`measured: false`), 분량이 없으면 `적당량`(부족량 계산 안 함), 인원 기준은 어른 2·아이 1로 가정. 상태는 시드와 같은 `candidate`라 추천 풀은 시드와 함께 바뀐다(가족 확인 메뉴 풀 계약, R2·R3·R6). 테스트의 `seed` 고정값은 시드 10개만 읽는다. 기획서 수정 제안: 레시피 출처·초안 검수 문구(#239 데이터 검수 절)를 "공공 레시피 전체를 메뉴로 싣고 부모 확인으로 거른다"로 바꾼다.
- **기본 집밥 추가(2026-12-18, #417):** 농림수산식품교육문화정보원 레시피 Open API에서 김치찌개·된장찌개·미역국 같은 기본형 51개를 `mafra_combos.json`(ID `M#####`)과 `mafra_ingredients.json`으로 더한다. 식품안전나라 변환 메뉴와 같은 조건에서만 읽는다. 인분은 원문 값이고, AI 이중 검수만 거쳤으며 실제 조리 확인은 없다. 원문 단계가 조리를 마치기 전에 끝나는 메뉴(곱창전골·감자탕·해물파전·참치김치찌개)는 단계를 지어내지 않고 뺐다. 같은 기준으로 국·찌개·탕·전골류 48개를 더했다(원문 78개 중 30개는 단계가 끊기거나 재료·양이 맞지 않거나 두 AI 검수 의견이 달라 뺐다). 자주 먹는 저녁 메뉴도 75개 더했다(후보 113개 중 38개는 단계가 끊기거나 재료·양이 맞지 않거나 두 AI 검수 의견이 달라 뺐다). 양은 원문 값을 쓴다. 개수·묶음 단위는 농촌진흥청 원문에 환산 근거가 있을 때만 g으로 바꾸고, 원문에 양이 없으면 다른 공공 레시피를 인용하거나 `적당량`으로 둔다(근거: `imports/mafra_amount_basis.json`).

## 7. 도전 한 입을 세는 기준 — 팀 결정(2026-11-21)

**자르는 크기나 모양이 아니라, 아이가 그 채소인 줄 알고 먹었는지로 센다.** (팀원 제안, 수용)

- 다지기·갈기·섞기도 허용한다. 그럴 때는 검수 조합의 도전 옵션에 `placement: "mixed_in"`과 `awareness`를 둔다.
  - `awareness.method`: `show_before_cooking`(요리 전에 보여 주고 이름 알려 주기) · `cook_together`(같이 손질하거나 넣기) · `tell_at_table`(식탁에서 알려 주기)
  - `awareness.how`: 화면에 보여 줄 한 문장(R4 표시)
- 모양이 보이게 따로 놓는 옵션에 `recognizable: true`를 검수 기록으로 남기면 `awareness`를 생략할 수 있다. `serve`는 해당 도전 채소가 선택된 날에만 안내한다.
- 섞은 형태인데 `awareness`가 없으면 `challenge_awareness_missing`으로 검색·검증에서 막는다.
- 그래프 B 영향(**제안**, R1·R2·R4 합의 필요): 섞은 형태는 식후 사진으로 맛봄을 판정할 수 없다. 이 경우 사진 판정 대신 보호자·돌봄자의 "아이가 ○○인 줄 알고 먹었어요" 한 번 탭으로 노출·맛봄을 확정한다. 접시 사진은 선택이며 기획서 그래프 B(식후 한 탭 → 선택 접시 사진 → 남은 상태 참고)를 따른다.
- 기획서 반영됨: 수정본 개발 내용 5 "아이가 알고 자발적으로 맛본 경우에만 한 입으로 기록".

## 8. 메뉴 우선 흐름 A·B·D — 구현됨

### A 메뉴 선택과 검증

| 호출 지점 | R3 직접 호출 | 반환과 다음 분기 |
| --- | --- | --- |
| 검색 분류(#456) | `R3MenuTools.menu_list(conditions, category=…)` | 검색 분류(#456)는 전체일 때 `category`와 `course`를 생략하고, 한 끼 요리 `category=one_dish`, 메인 요리 `main`, 국·탕·찌개·전골 `soup`, 반찬 `side`(김치 포함)를 쓴다. 기존 `role`·`course` 등과 같이 주면 교집합이다. 분류는 목록에만 적용하며 메뉴 역할과 추천 자격은 바꾸지 않는다. |
| 사전 확인 목록·단골 검색 (R3 초안, 코드는 R2·R3·R6 계약 전) | `R3MenuTools.menu_list(conditions, query=…, offset=0, limit=20, favorite_menu_ids=…)` | 기획서 30·32쪽의 가족 확인 전 목록과 단골 칩 검색용이다. 그래프 대기 없이 일반 API에서 부른다. 카탈로그의 모든 메뉴 중 `retired`가 아닌 **최신 버전**을 대상으로(팀 데이터 검수 `data_review`가 완전한 메뉴만. #254 1번 요청으로 2026-12-03의 '검수 불필요' 결정을 바꿈: 레시피는 Tool 전에 검수하고 Tool은 가족별 판단만 한다), `rank_menus`와 같은 알레르기·제외 필터를 쓴다. 알레르기 '모름' 가족도 목록은 본다. 메뉴에 알레르기 원재료가 있으면 `allergy_unknown`, 없으면 `allergy_status_unknown` 중 하나가 붙고 승인 전 A8에서 확인한다. 오늘 급식·도전 채소로는 줄이지 않는다. 항목: `menu_id`, `version`, `name`, `main_food_group`, `favorite`, `cooking_confirmed`(직접 조리 확인), `time_measured`, `needs_confirmation`(A8 확인 코드 목록), `child_split`(`together`·`split`·`pending`, #309), `role`·`cuisine`(#316, 미분류면 `null`). `child_split=`·`role=`·`cuisine=` 인자로 그 값만 거른다(없으면 `not_found`, 모르는 값은 `ValueError`, 미분류 메뉴는 `role`·`cuisine` 필터에 걸리지 않는다). **메뉴 분류(#316, R3):** 인자 `course`(`main` | `side`), `cooking_methods`(목록, 안에서는 '또는'), `main_ingredients`(목록, 안에서는 '또는'), `keep`(`True`면 밑반찬만)로 거르고, 서로 다른 인자는 '그리고'다. 모르는 값은 `ValueError`. 항목에 `course`, `role`, `cooking_method`, `main_ingredient`, `keep`, `cuisine`이 붙고 미분류면 `null`이다. 값: `cooking_method`는 `국·탕` | `찌개·전골` | `볶음` | `조림` | `구이·전` | `무침·나물` | `찜` | `기타`, `main_ingredient`는 `고기` | `해산물` | `달걀·두부` | `채소` | `기타`. `course`·`role`·`cooking_method`·`main_ingredient`·`keep`은 `menu_class.classify`가 코드 규칙으로 계산한다(AI 역할 추정은 쓰지 않음): 원본 요리종류 일품·밥, 또는 조리 유형이 `국`이고 이름이 떡국·수제비·칼국수·국밥·만둣국으로 끝나는 주식형 국물 요리 → 메인(`role: one_dish`. 근거: 식약처 식품영양성분 DB 음식 대분류에서 떡국·수제비·칼국수는 면 및 만두류, 국밥은 밥류이고 갈비탕·곰탕·삼계탕·설렁탕은 국 및 탕류. 한국민족문화대백과 '면상'은 밥 대신 국수·떡국·만둣국을 차리고 국을 곁들이지 않으며, '향토음식'은 이들을 주식류로 분류), 밑반찬(장조림·자반·장아찌 등) → 사이드, 김치 → 사이드(`role: kimchi`), 국&찌개 → 사이드(`role: soup`, #339 PM 결정 A안: 어린이급식관리지원센터 식단에서 국은 주찬과 따로 있는 자리), 나머지는 양념·물·육수를 뺀 가장 무거운 재료(`reviews/ingredient_kind.json`의 종류)가 고기·생선·해산물·달걀·두부면 메인, 아니면 사이드. 이때 우유·주스·즙·생크림 같은 조리용 액체는 물처럼 빼고(다른 무게 있는 재료가 없을 때만 셈), 같은 종류의 단백질 재료는 합쳐 비교한다(떡갈비찜 돼지고기 50g + 쇠고기 30g = 육류 80g > 가래떡 60g. 채소는 합치지 않음). 이름에 '샐러드'가 있고 주재료가 통콩(완두콩·병아리콩 등, 두부·유부·콩비지·콩고기 제외)이면 사이드(근거: 학교·구내식당 식단에서 완두콩·병아리콩 샐러드를 별도 주찬 옆 곁들임으로 제공). 밑반찬 판정은 '와 '·'곁들인 ' 뒤의 요리 이름만 본다(매실장아찌와 과메기구이 → 과메기구이). 역할 확인(`reviews/menu_role_checks.json`, 메뉴 버전·원문 해시 일치)을 적용한다(#339 PM 결정). `not_dinner`(간식 전용·이유식형)는 `candidate`(AI 초안)와 `confirmed` 모두 `menu_class.dinner: false`로 저녁 추천에서 임시 보류한다(보류는 추천을 더 엄격하게만 함). `rank_menus`와 `recommend_sides`는 보류 메뉴를 빼고, `menu_list`는 기존 조회 자격대로 보여 준다. `one_bowl`(한 그릇 식사형 탕) → 메인, `side_use`(곁들임 용도) → 사이드는 메뉴를 새로 노출하므로 `confirmed`(작성자 R1~R6 + 다른 교차 확인자 R2·R5 + 날짜)만 적용한다. 사람 대조로 보류 사유가 풀리면 기록을 바꿔 보류를 해제하고, 기존 검수·가족·안전 조건을 다시 거친다. 무게 있는 재료가 없으면 기록의 AI 추정 `main_ingredient_id`를 쓴다(`main_ingredient_basis: ai_estimate`). 근거는 `menu_class.py` 맨 위 설명. `cuisine`은 한식·양식·중식·일식·동남아·퓨전·기타(AI 추정). 상세(`reviewed_menu_detail`)의 재료마다 `vegetable_form`이 `{form: whole·cut·minced·ground, position: separate·on_top·mixed·main, step}`(채소가 들어가는 형태, 사실만) 또는 육수로만 쓰고 건지는 채소면 `{stock_only: true}`, 분류가 없으면 `null`이다. 기록은 `reviews/menu_class.json`(`method: ai_estimate`, 모델 1개, 사람 검수 필드 금지, `ai_review`와 같은 해시)이며, 다지기·갈기·건지기 표현이 원문에 없으면 코드가 그 형태 판정을 버린다. 추천(`rank_menus`)은 분류 값 가운데 `menu_class.dinner`(보류)만 쓰고, `course`·`role`·`cooking_method`·`main_ingredient`·`keep`·`cuisine`·`vegetable_form`은 정렬·필터에 쓰지 않는다. 정렬은 단골 먼저, 이름순(#240 답변 전 임시). `status`: `ok`·`not_found`(검색 결과 없음)·`no_menu`(검수를 마친 메뉴 0개, "준비 중")·`excluded`(조건으로 모두 제외)·`allergy_status_missing`·`allergy_unresolved`·`conditions_invalid`. 목록에 있다는 것은 가족 확인·승인이 아니며, 추천(`rank_menus`)에서는 `dinner: false` 보류 메뉴만 빠진다. **목록 카탈로그(#261 PM):** `R3MenuTools(catalog, list_catalog=load_catalog(include_imported=True))`로 만들면 `menu_list`만 AI 검수를 통과한 변환 메뉴까지 읽고, 추천·검증 등 다른 Tool은 `catalog`(시드)를 그대로 쓴다. `list_catalog`가 없으면 지금과 같다. 목록 API(R6, #110)가 이렇게 만들어 부르면 된다. 변환 메뉴를 그래프 A에서 '오늘 이걸로 만들기'로 고르는 경로는 아직 연결되지 않았다(그래프 카탈로그 확장은 별도 결정). 싫어하는 재료 제외는 재료 ID로 맞추므로 변환 메뉴의 `fs_` 재료(예: 건새우)는 '새우' 제외에 걸리지 않는다. 알레르기는 코드로 걸러진다. `offset`·`limit`(1~50)이 정수가 아니거나 범위를 벗어나면 `ValueError`. |
| 메뉴 담기 S5 어울리는 사이드 (R3 초안) | `R3MenuTools.recommend_sides(conditions, main_menu_id, basket_menu_ids=…, rejected_menu_ids=…, favorite_menu_ids=…)` | 메인을 바구니에 담을 때 일반 API에서 부른다(그래프 대기 없음). 바구니에 아직 없는 식사 자리마다 사이드 1개, 순서는 `soup`(국, `role: soup`) → `vegetable`(채소 부찬, `role: side`이고 주재료 `채소`) → `kimchi`(`role: kimchi`), 최대 3개. 근거: 어린이급식관리지원센터 식단은 밥·국·주찬·부찬·김치이고 주찬은 단백질, 부찬은 채소 요리(#316). 메인을 포함해 바구니에 이미 있는 자리는 건너뛰므로 국은 최대 1개다(국물 메인이면 국 사이드 없음. 떡국·수제비·칼국수·국밥·만둣국 메인도 '면상'처럼 국 자리를 채운 것으로 본다). 후보는 `menu_list`와 같은 필터에 더해 오늘 확정 급식(`ok`·`cached`·`partial`)과 겹치는 메뉴를 A8·A9와 같은 `meal_overlap` 기준으로 뺀 `course: side` 메뉴 중(겹치는 후보만 있으면 그 자리는 비운다. `mapping_failed`는 거르지 않고 A8에서 부모에게 묻는다) 바구니·부모 검수 제외(`rejected_menu_ids`)가 아니고, 아이가 있는 가구면 `child_split: pending`이 아닌 것. 자리 안에서는 메인과 어울리는 순서로 정렬한다(각 항목의 `match` 코드): ① `challenge_vegetable` 오늘 도전 채소가 들어감(메인에 이미 있으면 안 봄, 기획서 핵심 3) ② `other_main_ingredient` 메인과 주재료 분류가 다름(학교급식법 시행규칙: 다양한 종류의 식품) ③ `other_cooking_method` 메인과 조리법이 다름(교육부 2025 학교급식 기본계획: 다양한 조리방법) → 단골 → 이름순. 항목은 `menu_list` 항목에 `favorite`, `place`, `match`를 더한 것. `sides`는 자리마다 1위, `options`는 자리마다 같은 순서의 상위 5개로, 계획 Agent가 그중 메인에 맞는 것을 고르고 이유를 쓸 수 있다(#328). Agent가 없거나 실패하면 `sides`를 쓴다. 반환: `{status, main_menu_id, sides, options}`. `status`: `ok`·`no_side`·`main_not_found`(분류된 메인이 아님)·`allergy_status_missing`·`allergy_unresolved`·`conditions_invalid`. |
| A1 급식 연결 | `build_school_meal(schedules, source_id=…, meal_date=…, allergies=…)` | Graph C에서 부모가 확인한 식단표 또는 서버가 확인한 NEIS 행을 받는다. 기관·반/연령·식단 유형을 식별하는 `source_id`, 날짜, `lunch`가 일치해야 한다. 결과를 `conditions.school_meal`에 넣는다. |
| A2~A3 후보·사전 검증 | `R3MenuTools.rank_menus(conditions, favorite_menu_ids=…, recent_menu_ids=…, food_group_counts=…, tried_menu_ids=…, shown_menu_ids=…, score_version=…, stock=…)` | 최신 `verified` 메뉴만 대상으로 알려진 알레르기·제외·급식 겹침 등을 먼저 거른다(점수로 완화하지 않음). **정렬 선택(#249 R2 리뷰):** `score_version`을 주지 않으면 현행 시연 계약(#239)의 기존 정렬(최근 횟수 → 확인 질문 → 덜 나온 식품군 → 새 메뉴 → 기본 집밥 메뉴(`M…`))을 쓰고 `score`가 없으며 `scoring: null`이다. `score_version`에 `SCORE_VERSION`을 주면 #247 가중 합산 점수로 정렬하고, 호출자는 이 값을 작업에 저장해 새로고침에도 같은 값을 넘긴다. 다른 값이면 `ValueError`. 점수 정렬은(기획서 13·33쪽, `SCORE_WEIGHTS`, 가중치는 가설). 항목: 단골 +2, 최근 저녁(가까울수록 −4·−3·−2, 그 밖 −1), 승인 전 확인 질문 −1, 이번 주 덜 나온 식품군 0~+2(`food_group_counts`에서 가장 많이 나온 군 대비 비율), 오늘 확정 급식과 같은 주재료 −2, 직전 저녁과 같은 단백질 주재료 −1, 직전 저녁과 같은 조리 계열(국·찌개·조림 / 튀김·전 / 그 밖은 조리법 그대로) −1, 채소 포함 +1(재료 마스터의 `food_group`이 `채소`인 재료가 실제로 들어갈 때. 기본 양념과 선택 고명은 빼고, 고른 도전 채소는 넣는다). 동점은 `menu_id` 순. 자료가 없으면(급식 없음·기록 `{}`·카탈로그에 없는 최근 메뉴·식품군 모르는 메뉴) 그 항목은 0점이며 0회 섭취나 반복으로 추정하지 않는다. `recent_menu_ids`는 **가장 최근 저녁이 앞**이다. 추천일 직전 7일간 현재 등록된 아이 중 한 명이라도 먹었다고 확인한 저녁을 사용한다. 같은 날짜·승인 계획은 아이 여러 명이 확인해도 한 번만 반영한다. 메뉴 ID가 없는 계획은 최근 메뉴에서 제외하고, 같은 메뉴가 여러 날 나오면 날짜별로 남긴다. 가구 추천의 저녁 식품군은 등록 순서상 첫 아이의 확인 기록을 사용한다. 아이 또는 확인된 기록이 없으면 저녁 이력은 비운다. 재료 마스터(`ingredients.json`)의 모든 재료는 `food_group`(곡류·단백질·채소·과일·유제품·양념 중 하나)을 가져야 하며 없으면 카탈로그 로드가 실패한다(R3 초안 분류, 확인 필요: 감자=곡류, 토마토·풋콩·완두콩=채소). 후보마다 `score`(`total`과 항목별 `terms`)를, 결과에 `scoring`(`version`, 실제로 쓴 입력 `inputs`)을 준다. 최근에 먹지 않은 후보를 먼저 고른다. 안전한 새 메뉴가 있으면 최근에 먹지 않은 단골을 최대 2개 앞에 둔다. 최근에 먹은 메뉴는 다른 안전 후보만으로 최대 3개를 채울 수 없을 때 넣는다. 후보에는 아이 몫 팁, `photo_targets`(최대 6개), `manual_ingredients`가 있다. 각 재료 항목은 `ingredient_id`, `name`, `pantry`(기본 양념이면 `true`)를 갖는다. `manual_ingredients`에는 기본 양념(`pantry: true`)과 사진 6개 한도를 넘은 일반 재료(`pantry: false`)가 함께 들어간다. 새로고침(#247, 기획서 34쪽): 시스템이 스스로 다시 부르지 않고, 첫 조회와 A4의 부모 새로고침 요청마다 1회 호출한다. 이미 보여 준 메뉴는 `shown_menu_ids`로 넘겨 제외하며 `rejected`에도 넣지 않는다. 필터를 통과한 메뉴가 있는데 모두 보여 준 상태면 `exhausted: true`, 필터 결과 자체가 0개면 `exhausted: false`다. 같은 조건·본 메뉴·점수 버전이면 같은 결과다. 본 ID 저장·초기화·멱등성은 R2·R6 계약 전이다(새로고침 숫자 상한은 없음, 아래 목표 정책). 후보 0개면 `held(no_candidate)`, 1개면 그 1개를 보여 준다. `manual_ingredients`도 `required_ingredients`에 넣어 `presence`를 받아야 A8로 갈 수 있다. 사진 없이 한 탭으로 묻는 방식은 R2·R3 합의, R2 구현 완료(#49, [state](state.md) 6절 A2~A4 메모). **재고(#348·#351, R5 합의: 기본값 끔, 12/14 시연 제외):** **재고 안의 순서(2026-12-19):** 확인된 재료를 하나라도 쓰는 기본 집밥(`M…`)과 재료가 모두 있는 메뉴를 먼저 두고, 그 안에서 확인 비율이 높은 순으로 둔다. 재고를 맞출 때만 달걀·계란, 소고기·쇠고기, 양파·다진 양파처럼 이름만 다른 같은 재료를 같은 것으로 본다(알레르기·라벨 ID는 그대로). 목록은 `catalog.SAME_FOOD`이며 A5 `load_household_stock`도 같은 목록을 쓴다(그 재료로 직접 등록한 값이 먼저). 기본 양념 `PANTRY`에는 후춧가루·다진마늘·간장처럼 표기만 다른 같은 양념도 들어간다. `stock`은 부모가 확인한 냉장고 재료 `[{ingredient_id, present}]`(`present` true·false·null)이고, 오래된 확인(24시간 초과, #349 `load_household_stock`의 `state`가 `recent`가 아닌 기록)은 **넘기지 않거나 `present: null`로** 넘긴다. 오래된 기록을 `present: false`로 넘기지 않는다. 주면 후보마다 `stock: {have, missing, unknown}`(양념·선택 고명 제외, 도전 채소 포함)과 `stock_ready`(세는 재료가 모두 '있음' = '필요 재료 확인됨', 셀 재료가 없는 메뉴도 true이며 P2에서 비율 1로 본다)를 붙인다. `stock_mode`: `bonus`(기본, P2)는 #459에 따라 가족 확인 완료 → 보유율 내림차순 → 없음 수 오름차순 → 미확인 수 오름차순으로 정렬한다. 단골·새 메뉴·최근 배치와 A3 재정렬은 가족 확인 상태와 재고 단계가 같을 때만 적용한다. 후보에 `stock_tier`(요청 내 재고 조건별 순위, 0부터 작은 값 우선, 가족 확인 여부 제외)와 `stock_summary: {have: 3, total: 5, missing_names: ["두부"], unknown_count: 1}`를 붙인다. 재고 미입력·전부 미확인 시 두 필드를 생략한다. `ready_only`(비교안)는 `stock_ready`인 메뉴만 후보로 내고, 0개면 `almost`에 1~2개만 부족·미확인인 메뉴를 적은 순으로 최대 3개 담는다. 두 모드 모두 필터·단골·새 메뉴 칸·최대 3개는 그대로이고 `exhausted`는 필터 기준이다. 안 주거나 있음·없음으로 확인된 재료가 하나도 없으면 지금과 같다. 미확인 재료는 장보기로 넘기지 않는다. 같은 재료가 두 번 있거나 `present`가 bool·null이 아니거나 모르는 `stock_mode`면 `ValueError`. **가족 확인 구분(#414):** 현재 조건의 확인 항목이 없으면 `family_confirmed: true`(일반 추천), 남아 있으면 `false`(확인 필요 후보)다. 재고 우선 정렬을 쓰지 않을 때는 단골끼리, 새 메뉴끼리 `true`인 후보를 앞에 둔다. 단골 최대 2개 + 새 메뉴 한 칸 배치와, 최근에 먹은 메뉴는 확인했더라도 빈자리만 채우는 규칙은 그대로다(#392 R6 리뷰). 후보를 더하거나 빼지 않는다. A7 대안과 '처음 목록으로' 재확인도 같은 값을 다시 계산한다. **어제 저녁(#464, R5 결정 2026-12-18: 직전 1일):** `yesterday_menu_ids`(선택, 식사일 전날 현재 아이 중 한 명이라도 먹었다고 확인한 저녁의 메뉴 ID. R6 `load_menu_context` 필드(#474)를 R2가 A1에서 넘김(#475))의 메뉴는 재고·단골·새 메뉴와 관계없이 다른 후보로 최대 3개를 채울 수 없을 때만 빈자리에 넣는다. 재고를 주면 그 메뉴의 `stock_tier`는 다른 모든 후보보다 크다. 그래프는 A3 뒤 `(어제 메뉴, not family_confirmed, stock_tier)`로 재정렬해 가족 확인을 마친 어제 메뉴도 맨 뒤에 둔다(#475). 안 주거나 빈 목록이면 지금과 같다. A7 대안·월간 계획에는 넘기지 않는다. |
| A4 '처음 목록으로' 재확인 (#335) | `R3MenuTools.recheck_candidates(conditions, candidates, excluded_ingredient_ids=…, require_resolved_labels=…)` | 후보 Tool을 다시 부르지 않는다(동일 입력 재추천 없음). **입력:** 첫 조회 때 `rank_menus`가 돌려준 후보 항목 그대로(`first_candidates`), 최신 `conditions`(그날 `school_meal` 포함), 그날 `excluded_ingredient_ids`. **반환:** `candidates`(저장 순서 유지, `rank_menus`와 같은 필터를 통과한 것만. `menu_id`·`version`·`name`·`is_new`는 저장값, `child_tip`·`photo_targets`·`manual_ingredients`·`needs_confirmation`은 오늘 조건으로 다시 만듦)와 `dropped[]: {menu_id, reason, issues, needs_confirmation}`. `reason`: `not_eligible`(오늘 조건에서 탈락), `version_changed`(최신 검증 버전이 아님), `invalid_saved_candidate`(저장값에 `menu_id`·`version` 없음), `not_dinner`(첫 조회 뒤 저녁 추천 보류로 바뀜, #339. 알레르기·조건 탈락이 먼저 기록된다). `require_resolved_labels`이고 알레르기 상태가 `known`이 아니면 `rank_menus`(빈 `rejected`)와 달리 모두 `allergy_status_unknown`으로 `dropped`에 넣는다. 본 메뉴 기록(`shown_menu_ids`)은 바꾸지 않는다. |
| A2~A4 **목표 정책·일부 구현** | 위 행의 `shown_menu_ids`·`score_version`(명시 선택)이 이 정책의 R3 쪽 구현이다. 본 ID 저장·복원 검사 함수는 R2·R3·R6 계약 후 명세 | [#247 정책](../planning-review/recommendation-policy.md) 적용: 안전·자격 필터 뒤 식품군·다양성 점수 정렬. 최초/부모 명시 새로고침당 Tool 1회·최대 3개. 숫자 상한 없이 도전 채소 적합 미노출 레시피 소진까지 허용(쉬기·미설정은 일반 후보). 최초 0개는 기존 보류, 새 후보 소진은 별도 안내. 복원은 최신 자격 검사·호출 0회·이력/횟수 보존, 소진 후 재활성화 없음. `score_version`을 주지 않을 때의 기존 순차 정렬은 현행 시연 계약(#239)이며 목표 정책이 아니다. |
| A6·A7 재료 확인 | `pending_presence(menu_id, version, conditions, presence)` | 선택 메뉴의 재료 중 `present`가 `null`이거나 아직 응답이 없는 재료만 돌려준다. A7에서 기존에 확인한 재료는 다시 묻지 않는다. 메뉴가 최신 `verified` 버전이 아니면(작업 도중 카탈로그 변경) `None`을 돌려주며, 이때는 후보를 다시 조회한다. |
| A7 대안 | `suggest_alternatives(menu_id, version, conditions, presence, excluded_ingredient_ids=…, without_ingredient_ids=…, tried_menu_ids=…, confirmation_budget_exhausted=…)` | 현재 상품 성분을 확인했고 알레르기 모름이 없는 대체 메뉴만 반환한다. 이미 시도한 메뉴와 `없어요` 또는 `without` 재료를 쓰는 메뉴는 제외한다. 원래 메뉴의 보유 여부가 모두 확정되고 선택한 `without` 재료가 없으면 장보기 가능 여부를 판단한다. 선택 가능한 대안이 없으면 `held_reason: no_safe_menu`다. 원래 메뉴가 최신 `verified` 버전이 아니면 오류 대신 `menu_unavailable: true`를 돌려주고, 대체 메뉴는 그대로 제시하되 바뀌기 전 레시피의 장보기(`shopping_ingredients`)는 주지 않는다. 오늘만 없는 재료(`present: false`, `without`, 질문 횟수를 다 쓴 뒤 확인 안 된 재료)는 가족 제외 재료와 따로 `rank_menus(unavailable_ingredient_ids=…)`로 넘겨 그 재료를 쓰는 메뉴만 뺀다(`ingredient_unavailable`). 이것만으로는 성분표 확인을 요구하지 않는다. 가족 알레르기·제외·알레르기 모름일 때 성분표가 확인된 메뉴만 대체로 주는 기준은 그대로다(2026-12-18 R2, #448). |
| A8 재검사 | `recheck_plan(menu_id, version, conditions, presence, excluded_ingredient_ids=…, recheck_count=…)` | 모든 재료의 `present`가 `true`/`false`일 때 호출한다. `null`이 남은 채 호출하면 `presence_not_ready`로 차단한다. 대체 메뉴의 재료 확인이 끝나면 A8로 진행한다. 결과에는 그래프 B 시작 입력용 `name`·`challenge_vegetable`·`food_groups`가 있다(#87). `challenge_vegetable`은 조건의 도전 채소가 **이 메뉴의 도전 옵션으로 실제 들어갔을 때만** 채우고, 아니면 `null`이다(받지 않은 채소로 한 입을 기록하지 않음). `food_groups`는 검수된 주재료 식품군에, 들어간 도전 채소가 있으면 `채소`를 더한 목록이며 추측하지 않는다. 최신 검수 메뉴가 아니면 `null`·`null`·`[]`이다. |
| A8 확인 응답 | `apply_ingredient_resolutions(conditions, recheck, resolutions, current_product_ids=…, label_proofs=…)` | `recheck_count`가 `0`일 때만 받으며, 적용 결과는 `1`이다. 실제 답변과 관계없이 제출하지 않은 확인 항목도 `unresolved_ingredient_ids`에 들어간다. 제외는 해당 작업에만 반영하고, 현재 메뉴에 필요한 재료라면 A7 대안을 조회한다. 미해결 응답이 남으면 `held(needs_confirmation)`로 종료한다. |
| A9 승인 직전 (그래프 구현됨 #64, 서버 연결 예정) | `recheck_plan(…)` | 최신 가족 조건·상품·검수 메뉴 버전으로 다시 실행하고 `ok`가 `true`일 때만 승인한다. 서버 승인 API도 같은 함수를 써야 한다. 이 확인은 성분 응답 후의 1회 상한과 별개다. R2/R6가 작업 상태·상품 교체·가구 권한을 관리한다. |
| 도전 채소 맛봄 비율 (전체 가구, #309) **Tool만 구현·앱 미연결** | `meal_records.challenge_success_rates(records)` → `rank_menus(challenge_success=…)` | **집계:** 모든 가구의 현재 저녁 기록(`household_id`·`menu_id`·`vegetable`·`status`·`tasted_knowingly`)을 메뉴·도전 채소별로 센다. `status: confirmed`이고 맛봄 답이 `true`/`false`인 기록만 세고 모름·안 먹음은 뺀다(기록된 끼니 기준). `household_id`·`menu_id`·`vegetable`이 없거나 빈 행도 뺀다. `rate`는 가구마다 낸 비율의 평균이라 한 가구가 여러 번 답해도 한 몫이다(`tasted/recorded`와 다를 수 있음). 답한 가구가 `CHALLENGE_SUCCESS_MIN_HOUSEHOLDS`(5, 가설) 미만인 조합은 내보내지 않는다. **추천:** 넘기면 후보마다 `challenge_success`(`{tasted, recorded, rate}` 또는 `null`)를 붙이고, `score_version`을 준 점수 정렬에서만 `rate`만큼 0~+1을 더한다(감점 없음, 가중치는 가설, `SCORE_VERSION` `2026-12-19.v2`). 도전 채소를 골랐으면 그 채소만, 안 골랐으면 메뉴의 모든 도전 채소를 합산한다(`rate`는 가구 수로 가중 평균). 넘기지 않으면 결과가 지금과 같다. 알레르기 등으로 빠진 메뉴는 다시 넣지 않는다. **연결 전 필요:** 활용 목적·동의 문구·공개 범위·최소 가구 수(R5), 동의한 가구의 기록을 승인 계획의 `menu_id`와 연결하는 조회(R6, 이 함수는 동의를 검사하지 않음), 작업 상태 저장과 `score_version` 전달(R2). |

A8 결과는 `ok`, `menu_id`, `version`, `basis_servings`, `child_tip`, `ingredients`, `issues`, `needs_confirmation`, `recheck_count`를 돌려준다. `basis_servings`는 `{"adult": 2, "child": 1}` 형식이다. `child_tip`은 아이 분량이 있으면 검수 카탈로그의 아이 몫 안내 한 줄, 아이 분량이 0이면 `null`이다. 재료 항목은 `ingredient_id`, `name`, `presence`, `presence_reason`, `unit`, `need_min`, `need_max`, `to_buy`를 갖는다. `presence: false`면 `to_buy: true`다. 표시량은 검수된 필요량 범위 그대로이며 `약간`·`적당량`은 두 숫자 모두 `null`이다.

- R2는 [Vision 계약 PR #40](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/40)의 `presence`를 R3 입력에서 `present`로 전달하고, Vision의 `reason`을 `presence_reason`에 그대로 담는다. `confirmed`는 `true`와 `label_readable`·`appearance_distinct` 중 하나다. `uncertain`은 `null`과 `partially_occluded`·`region_unclear`·`label_unreadable`·`ambiguous_item` 중 하나이며, `not_seen`은 `null`과 `no_visible_evidence`다. 부모의 직접 응답은 `parent_yes`·`parent_no`로 기록할 수 있다. 이전 R3 호출의 `uncertain` 사유값도 `null`에서 허용한다. `not_seen`은 Vision 상태값이라 사유로 받지 않는다(#139).
- **부모 확인과 대체 선택(#40 제안).** ‘모르겠어요’는 현재 사진의 위치 힌트를 보여주는 화면 동작이다. 부모가 `without: true`를 선택하면 R2가 해당 ID를 `without_ingredient_ids`에 누적해 A7에 전달한다. 기존 `present: null`과 Vision `presence_reason`은 보존한다. 같은 재료를 장보기 후보에 넣지 않는다. R2는 선택된 메뉴의 재료만 확인·재검사하며, 대체 메뉴의 새 재료는 남은 확인 기회에 묻는다. 마지막 묶음 확인을 포함해 확인 기회가 모두 끝난 뒤 `confirmation_budget_exhausted=True`를 넘기면 보유가 확인된 재료만 쓰는 대체 메뉴를 돌려준다. A7을 다시 호출할 경우 앞서 시도한 메뉴 ID를 `tried_menu_ids`로 넘긴다.

- `needs_confirmation`은 `type`, `ingredient_id`, `allowed`를 제공한다. `allergy_unknown`에는 `allergen` 코드도 있다. `label_unchecked`에는 확인할 현재 제품 `product_id`(`current_product_ids` 값)가 항상 있다. 현재 제품이 없으면 `product_id: null`이고 `allowed`에서 `label_checked_ok`를 빼 `exclude`·`unresolved`만 준다(제품 선택 단계는 #52 R5 결정 전, #186). 원본 값이 있으면 `facts_doubts`도 함께 준다. 제품에 따라 들어 있을 수 있는 알레르기가 있으면 `check_allergens`도 준다. R6가 확인한 별칭을 `conditions.unknown_allergy_members: {"egg": ["아이1"]}`처럼 전달하면 해당 코드의 항목에 `member_alias`를 표시한다. 별칭 정보가 없으면 생략한다.
- `label_unchecked`의 `label_checked_ok`는 성분표를 확인한 현재 제품에만 적용한다. `basis: product_label`, `product_id`, `proof_id`를 서버가 검증해 Tool에 넘긴다. `label_proofs`의 키는 증빙 ID이며, 값에는 `ingredient_id`, `product_id`, `status: confirmed`, `allergens`가 필요하다. 성분표 저장 시 확인자와 확인 시각은 R6가 기록한다. `current_product_ids`는 현재 제품 전체 스냅샷이며 제품 ID가 빠졌거나 변경되면 이전 성분표 승인을 다시 이용할 수 없다.
- `allergy_unknown`은 `exclude`·`unresolved`만 허용한다. 이미 등록된 알레르기와 필수 제외 조건은 응답으로 바뀌지 않는다.
- 급식 행의 `items`는 `menu`와 구조화한 `allergy_numbers`를 받는다. 예시 `쇠고기양팟국(송파) ⑤⑥⑯` 또는 `쇠고기양팟국5.6.16.`을 `쇠고기/국`으로 매핑한다. 번호 미입력은 `null`이다. 일부만 매핑되면 `partial`로 알려진 메뉴의 겹침을 적용한다. 매핑된 메뉴가 하나도 없으면 `mapping_failed`이며 비교할 메뉴가 없어 겹침으로 제외하지 않는다(#429, 이전에는 모든 메뉴를 보류). 이때 A4 화면이 겹침을 확인하지 못했다고 알린다(`state.md` `lunch_overlap_unchecked`). 조회할 자료가 없으면 `none`으로 진행한다.

### A4a 대체 상품 검사 — 구현됨(형식은 #112 제안)

`check_substitute_product(conditions, product, *, seen_label_hash=None)`는 "오늘은 요리 못 해요" 대체 상품 1개가 제시해도 되는지 본다. A4a-2(후보마다)와 A4a-4(최신 원본으로 재검사)에서 같은 함수를 쓴다.

- 입력 `product`: `{product_id, name, food_groups?, product_facts}`. `product_facts`는 위 "제품 원본 값"과 같은 모양이고 `product_id`가 같아야 한다. 형식이 틀리거나 이름이 비면 `issues`에 `product_invalid`만 담는다.
- 반환: `{ok, issues, needs_confirmation, name, food_groups, challenge_vegetable: null}`. 항목은 3절과 같은 `{code, rule, target, message}`이며 `target.product_id`를 갖는다. **A4a는 `ok: true`인 상품만 제시**하고, A4a 안에서 부모 확인 질문은 만들지 않는다.

| 경우 | 위치 | 코드 |
| --- | --- | --- |
| 원문 번호·플래그 합집합에 등록 알레르기 | `issues` | `allergen_hit` (부모 확인으로 해제 불가) |
| 알레르기 상태 미등록·조건 형식 오류·해석 불가 알레르기/제외 | `issues` | `allergy_status_missing`·`conditions_invalid`·`allergy_unresolved`·`exclusion_unresolved` |
| 알레르기 '모름' 가족 | `needs_confirmation` | `allergy_unknown` |
| 원본 의심(번호 없음·불일치·미매핑·미확인 원재료·해시 없음, 번호가 빈 목록 `[]`) | `needs_confirmation` | `label_unconfirmed` (`target.facts_doubts`, 빈 목록은 `allergy_numbers_empty`) |
| 혼입 우려가 등록 알레르기와 겹침 | `needs_confirmation` | `cross_contact` |
| 재료 제외 조건이 있음(원본은 알레르기만 알려 주므로 확인 불가) | `needs_confirmation` | `exclusion_unverified` |
| `seen_label_hash`(A4a-3에서 부모가 본 해시)와 최신 해시가 다름 | `needs_confirmation` | `label_changed` |

- `food_groups`: 검수된 상품 자료의 값만 쓴다. 목록이 비었거나 5개 식품군(곡류·단백질·채소·과일·유제품) 밖의 값이 하나라도 있으면 `[]`이다. 상품 이름으로 추정하지 않는다(B 식후 기록 집계에 들어감).
- 급식 겹침은 상품에 주재료·조리법 분류가 없어 검사하지 않는다.

### C 급식 등록 변환 — 구현됨(형식은 #65 제안)

`app/planning/school_meal.py`. 그래프 C(R2)가 부른다. 모두 판단이 애매하면 추측하지 않고 `null`·오류로 돌려준다.

| 호출 지점 | 함수 | 동작 |
| --- | --- | --- |
| C2 NEIS | `parse_neis_dishes(ddish_nm)` | NEIS `DDISH_NM`을 `<br/>`로 나누고 메뉴 끝의 괄호 번호 `(5.6.16)`를 분리한다. `#` 등 표시는 이름에서 뺀다. 결과 `[{menu, allergy_numbers, raw}]`. 번호가 없는 메뉴(흰쌀밥 등)는 `null`(미확인, #65 팀 결정 대기). 괄호 없는 숫자는 번호로 보지 않는다. 번호 괄호가 둘 이상이면(`고등어구이 (7)(13)`) 일부만 확정하지 않고 `null`이다. 이름 앞뒤의 `#*★♣●`는 뺀다 |
| C2 → C6 NEIS 초안 | `draft_from_neis(rows)` | R6 `fetch_neis_meals` 행 `{source_id, date, meal, items}` → 사진 초안과 같은 C6 `cells` 형식(PM 결정 #52: NEIS도 부모 확인). NEIS는 표준 번호라 파싱한 번호를 유지한다. 날짜·끼니가 틀리거나 메뉴가 없는 행은 `needs_review`, 급식 없는 날(행 없음)은 칸을 만들지 않는다 |
| C5 사진 변환 | `draft_from_schedule_vision(vision, standard_numbers_confirmed=False)` | R1 출력 → C6 확인 초안. 연·월·일이 모두 있을 때만 `date`, 끼니 라벨은 `meal_from_label`(점심·중식 → `lunch`, 오전·오후간식 → `am_snack`·`pm_snack`, 그 밖은 `null`로 C6 질문). **표준 번호(1~19) 확인 전에는 모든 메뉴의 `allergy_numbers`가 `null`**이고 원문 `allergy_marking_raw`만 보존한다(#52 handling_rules: 기관 자체 번호 체계 가능). `needs_review` 칸과 `image_issues`(잘린 범위 포함)를 그대로 싣는다 |
| 원문 번호 | `parse_allergy_marking(raw)` | `⑤⑥`·`(5.6.16)`·`5.6.16.`만 번호로 읽는다. 동그라미 숫자와 일반 숫자가 섞였거나(`⑤(6)`), 세 자리 이상 숫자(`119`, 아주 긴 숫자열 포함)나 1~19 밖 번호가 있으면 `null`(오류로 중단하지 않음) |
| C7 저장 | `rows_from_confirmation(confirmation, source_id=…)` | 부모가 확인한 C6 응답 → `build_school_meal`이 읽는 저장 행 `{source_id, date, meal, confirmed: true, items: [{menu, allergy_numbers}], confirmed_empty?}`. 날짜·끼니 누락, 같은 날짜·끼니 중복, 이름 없는 메뉴, 1~19 밖 번호, `confirmed_empty` 표시 없는 빈 칸은 `ValueError` |

- 간식(`am_snack`·`pm_snack`)은 저장만 하고 R3 저녁 겹침·주간 균형은 `lunch`만 쓴다(기획서 "간식·미확인 끼니 제외 또는 미기록 표시").
- **확인 필요:** 표준 번호 확인 방법((a) C6에서 부모 질문 / (b) R1 범례 읽기)과 NEIS 번호 없는 메뉴의 의미는 #65에서 R1·R5 결정 대기. 결정 전에는 `null`(미확인)이다.

### B 기록 및 D 리포트

- **같은 기록 키 정책(R6 리뷰 반영, 2026-11-25):** 기록 키는 가구·아이·날짜·저녁이며 `plan_id`를 넣지 않는다. 같은 저녁에 계획이 바뀌면 두 번째 저녁이 아니라 그날 기록의 **정정**이다. 저장소는 키당 1행만 두고(고유 제약), 정정할 때마다 `revision`을 1씩 올려 덮어쓴다(`build_meal_record(…, revision=n)`, 기본 1). 집계 입력에 같은 키가 여러 번 오면 `revision`이 가장 큰 행을 쓰고, 똑같은 재전송은 1회로 센다. 가장 큰 `revision`에서도 내용이 다르면 그날만 집계에서 빼고 `conflicts.dinner`(급식은 `conflicts.school_lunch`)에 날짜를 돌려준다. 달력에는 `meal_status: "conflict"`로 표시한다. 예외로 기간 집계 전체를 멈추지 않는다.
- **급식 저장값 충돌(R6 리뷰 반영):** 같은 학교·날짜·점심의 확정 행끼리 메뉴가 다르면 어느 쪽도 믿지 않고 `status: "none"`, `reason: "conflicting_records"`를 돌려준다. 기획서 그래프 C 원칙대로 '급식 정보 없음'으로 계속하며, 화면은 `reason`으로 "저장된 급식이 서로 달라 이번엔 반영하지 않았어요"처럼 안내할 수 있다. 확정 행의 형식 오류(부모 확인 없는 빈 `items`, 메뉴 이름 없음)는 입력 단계에서 거절한다. 부모가 '급식 없음'으로 확인한 날(`items: []` + `confirmed_empty: true`)은 `status: "none"`, `reason: "confirmed_no_meal"`로 돌려주어 자료 없음과 구분한다(#65).
- `build_meal_record(…)`는 가구·아이·날짜·저녁 기준의 기록 키를 생성한다. `ate: null`은 미확인이다. 승인된 저녁의 도전 채소와 부모가 확인한 `tasted_knowingly: true`를 함께 받은 경우에만 한 입에 반영한다. R6는 이 키에 대응하는 고유 제약과 가구·계획 권한을 적용한다.
- `weekly_balance(…)`는 기간 내 **학교·기관이 제공한 점심**과 **먹었다고 확인된 저녁**을 구분하며 접시 달력과 채소별 맛봄 횟수를 반환한다. `monthly_report(…)`는 월 전체와 달력 주별 요약을 반환한다. 누락일·미확인 기록은 섭취 횟수에 들어가지 않는다. 진행 중인 달은 `as_of`(오늘)를 넘기면 오늘 뒤 날짜를 '기록 없는 날'로 세지 않는다. 결과의 `end_date`는 집계한 마지막 날(화면 "○일까지 기준"), `complete`는 달 전체를 셌을 때만 `true`, 아직 시작 안 한 달이면 `end_date: null`이다. `as_of`를 안 주면 달 전체를 센다(끝난 달용, #89 후속).
- **급식 메뉴 식품군(#79 기본 A, 구현됨·R5 검수 전):** `build_school_meal`의 각 메뉴는 `food_groups`와 `food_group_source`를 갖는다. 검수 사전(`SCHOOL_MENU_TAGS`)에 있으면 `"reviewed"`, 없으면 `food_groups_by_rule(name)`의 이름 규칙 초안으로 `"rule"`, 규칙에도 없으면 `food_groups: null`·`food_group_source: null`(미확인, 추측 안 함). 식품군은 `곡류`·`단백질`·`채소`·`과일`·`유제품`이고 감자·고구마는 곡류다(한국 식품구성 기준). 괄호 안 글자는 무시한다(`요구르트(딸기)` → 유제품). 우유·요구르트·요거트·요플레가 들어간 이름은 맛과 관계없이 유제품만(`딸기우유` → 유제품), 빵에 붙은 과일 이름은 과일로 세지 않는다(`메론빵` → 곡류). `떡갈비`의 "떡"은 곡류가 아니고(`떡갈비구이` → 단백질, `떡갈비덮밥`의 "밥"은 곡류), `콩나물`의 "콩"은 단백질이 아니다. `배`·`감`·`귤`은 메뉴 이름 전체가 같을 때만 과일이다(`감귤주스` → 미확인). **규칙 초안은 식품군 안내에만 쓰고 급식 겹침에는 쓰지 않는다:** `main_category`·`cooking_type`는 검수 사전에서만 오므로 후보 필터와 `status`(`ok`·`partial`·`mapping_failed`)는 바뀌지 않는다. `weekly_balance`의 점심 식품군 집계에는 규칙 초안도 포함된다. 그래서 `school_lunch`에 `estimated_items`(규칙 초안 메뉴 수, 1 이상이면 화면에 "추정")와 `unclassified_items`(식품군을 모르는 메뉴 수, 0이 아니라 "미계산"으로 표시)를 함께 돌려준다(CodeRabbit #80). 메뉴 단위로는 `food_group_source: "rule"`을 보면 된다(R4). 규칙·예외 목록은 R5 검수 후 확정한다.
- `next_month_menu_plan(conditions, report["summary"], …)`(그래프 D2)은 기록에 나타난 식품군과 메뉴 반복을 참고한 뒤 최신 알레르기·상품 조건으로 검증한다. 반환은 `{menus, status, reviewed_menus, held}`이고 `status`는 `ok` / `allergy_unconfirmed`(알레르기 상태가 `known` 아님) / `no_reviewed_menu`(최신 `verified` 메뉴 0개) / `needs_confirmation`(부모 성분표·알레르기 확인만 남은 메뉴가 있음) / `excluded`(모든 메뉴가 알려진 알레르기·조건으로 제외) 순으로 정한다. `held`는 빠진 메뉴 수(`needs_confirmation`·`excluded`)다(#89 후속). 도전 채소(#125 PM 결정: 부모 선택, 가구 공통 1개, 맛봄 기록은 아이별, 제안). **첫 사용**은 `challenge_options(conditions)` → `{status, options: [{vegetable, menu_ids}]}`로 가족 조건을 통과한 검수 도전 채소를 모두 주고 부모가 고른다(자동 확정 없음). **도전 중·종료 후**는 `suggest_next_challenge(conditions, *, start_date, as_of, previous_vegetables)` → `{status, vegetable, menu_id}`이며 지금 채소는 `conditions.challenge.vegetable`(R6 저장값)에서 읽는다. `status`: `keep`(14일 안, 최신 조건에서도 통과 → 저장값 재사용) · `current_invalid`(14일 안인데 조건이 바뀌어 통과 못함 → 도전 보류·부모 확인) · `suggest`(14일 지남, 지금·이전 채소를 뺀 다음 후보 1개 → 부모 확인 뒤 시작) · `no_option`(통과 후보 없음 → 도전 없이 진행) · `allergy_unconfirmed`(알레르기 상태가 `known` 아님) · `no_child` · `no_current`(14일 안인데 저장된 지금 채소 없음 → `challenge_options`로) · `invalid_start`(`start_date`가 `as_of`보다 미래, 저장값 오류). `start_date`는 필수이고 첫 사용을 과거 시작일로 우회하지 않는다. 두 함수 모두 성분표 미확인(`label_unconfirmed`)만 남은 메뉴의 채소는 후보로 둔다(선택은 승인이 아니며 성분표는 A8에서 묻는다). 그 밖의 위반·확인 항목이 있으면 뺀다. **도전 채소 고르기 화면(검색·더 보기, #194·#125, 2026-12-02 R3 초안, R2 의견 반영):** `challenge_vegetables(conditions, *, query=None, offset=0, limit=20)` → `{status, total, items: [{ingredient_id, vegetable, menu_ids, selectable, reason}], next_offset, hidden}`. 대상은 재료 사전(`ingredients.json`)의 `challenge: true` 채소(지금 102종)이고, **가족 알레르기(원재료 코드, 조개류 상·하위 포함)·필수 제외 재료에 걸리는 채소는 목록·검색 어디에도 나오지 않는다.** 걸러낸 뒤 쪽을 나눈다(`total`은 걸러낸 뒤 개수, `limit` 1\~50). **보여 주기와 고를 수 있기를 나눈다:** `selectable: true`는 알레르기 코드가 검수됐고(`allergens_reviewed`가 `false`가 아님) 가구 조건을 통과한 `verified` 메뉴가 1개 이상일 때뿐이다. 아니면 `reason`이 `allergy_unreviewed`(나중에 추가한 채소의 알레르기 코드를 아직 확인하지 않음. 2026-12-02 추가분 94종은 R3 확인 완료) 또는 `menu_pending`(메뉴 준비 중)이고 앱은 선택·확정을 막는다. 정렬은 고를 수 있는 채소 → 메뉴 있는 채소 → 이름 순. `query`는 이름 일부 검색이다. `status`: `ok` · `not_found` · `hidden`(검색에 맞는 채소가 모두 가족 알레르기·제외에 걸림, 이름은 `hidden`) · `allergy_unconfirmed`(알레르기 '모름' 포함, 아무것도 안 보임) · `allergy_unresolved`(읽을 수 없는 알레르기·제외 이름) · `conditions_invalid` · `no_child`. 저장 직전에는 `check_challenge_vegetable(conditions, vegetable)` → `{status, vegetable, menu_ids, reason}`로 다시 검사하며 **`ok`일 때만 저장**한다(`not_ready`·`blocked`·`not_found`·위 차단 상태는 저장 안 함, R6). **목록에 없는 채소(R5 #207 자유 입력 규칙과 같게):** `check_custom_vegetable(conditions, name)` → `{status, vegetable, custom, menu_ids, reason}`. 이름은 공백 정리 후 한글·영문·공백 1\~20자(아니면 `invalid_name`). 사전에 있는 채소면 위 저장 검사 결과(`custom: false`), 사전의 다른 재료(두부 등)는 `not_vegetable`. 사전에 없으면 **자동 판정하지 않고 `pending_review`(검수 대기, `custom: true`, 선택 불가)**로 접수만 하며, R3가 알레르기 코드를 검수해 사전에 넣은 뒤 목록에 나온다. 이름에 가족 알레르기 이름·별칭("콩"은 대두로 봄)이나 제외 재료가 들어 있으면 `blocked`(보수적). 접수 원문·상태 저장은 R6(확인 필요). **#125 PM 결정(2026-12-02)으로 확정:** 메뉴 없는 채소는 준비 중, 선택·저장 불가([PM 결정](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/125#issuecomment-7338624040)). 앞으로 도전 채소를 추가할 때는 알레르기 코드를 추가한 사람 외에 R5 또는 R2가 한 번 더 대조한 기록을 남긴다(2026-12-02 추가 94종은 PR #218에서 R2 대조로 갈음).

이 호출 계약은 테스트에서 검수 자료를 갖춘 예시 카탈로그로 검증했다. 실제 시드의 메뉴 승격은 R3·R5가 조리와 사진·시간 기록을 남겨 진행한다. LangGraph 노드 연결·대기와 MySQL 기록 저장은 R2·R6 연동을 거친다.

- **그래프 A 연결(#198):** R6의 `load_menu_context`는 최상위에 `household_challenge`를 내려준다. 저장값의 형식은 `{vegetable: str, start_date: "YYYY-MM-DD", previous_vegetables: list[str]}`이고 미설정은 `null`이다. A1·A9는 저장된 채소와 시작일이 있으면 식사일을 `as_of`로 사용한다. A1의 `choose_menu.challenge_status`는 위 Tool 결과를 전달하며, 저장값이 없으면 `{status: "no_current"}`, 날짜 형식이 틀리면 `{status: "invalid_start"}`를 전달한다. 설정 저장 규칙은 [상태 계약 6절](state.md#6-확인-종류--제안-2026-11-26-기획서-그래프-ac-반영)을 따른다.

## #125 PM 메뉴 검수 정책 개정 (2026-12-03)

기획서 30~31쪽·[메뉴 검수 정책](../planning-review/menu-review-policy.md)을 따른다. 모든 메뉴 실제 조리 완료를 추천 전제에서 제외하고 팀 데이터 검수 통과와 유효한 부모 가족별 최종 확인을 추천 조건으로 한다. 대표 메뉴 1~2개 조리는 별도 기록한다. 데이터 검수·실제 조리·가족별 확인은 독립 상태이며 부모 확인이 팀 검수·A9 승인을 대체하지 않는다. A2~A3·A7·A8~A9에 동일 허용 기준과 메뉴 버전을 적용한다. 알레르기·제외 조건 변경은 서버가 관련 확인을 재확인 필요로 전환하고 실제 함유 위반은 계속 제외한다. 도전 연결은 실제 채소 포함·아이에게 알리는 방법 검토가 필요하다. 변형은 별도 메뉴 ID·버전으로 검수하며 원본 차단은 유지한다. 미검수 후보 추가 노출은 제외, 후보 최대 3개 유지.

이 절은 이전 verified/실제 조리 검수 필수 표현을 목표 정책에서 개정한다. 현 코드의 enum·필드·저장·허용 필터·평가 실행기는 이 문서 수정만으로 변경되지 않으며 R2·R3·R4·R6 계약과 회귀 검증 후 전환한다. 기존 평가 수치를 새 정책 검증 실적으로 취급하지 않는다. 실제 조리·데이터 검수·앱 시험을 이번 작업에서 수행하지 않았다.

### #239 R2 리뷰 후 계약 방향 확정

가족별 사전 확인은 R6 일반 API+R3 검사 Tool로 처리하고 그래프 대기를 만들지 않는다. 첫 일반 추천 전에 확인 화면을 안내하며 유효 확인 메뉴 0개와 일반 조건 후보 0개를 구분한다. A9 대기 중 조건 변경은 최신 검사·변경 내용 고지·현재 메뉴/버전의 부모 명시 재확인 후 최종 승인하며, 실제 함유·미해결 승인 차단은 유지한다. 확인 상태만으로 자동 승인하지 않는다. 기획서 30~32쪽과 menu-review-policy.md의 #239 절이 이전 A8~A9 확인 유효성 표현을 이 범위에서 구체화한다. 필드·응답 코드·저장·멱등성·원자성은 담당 계약에서 확정한다.

## #247 점수 정렬·부모 새로고침 PM 결정 (2026-12-03)

기획서 13·33·34쪽 및 recommendation-policy.md를 적용한다. 기존 순차 정렬은 안전·자격 필터 후 식품군/조리법 다양성·단골·최근 기록·추가 확인 필요의 가중 합산으로 개정한다. 점수는 가설이며 칼로리·섭취량·염분/지방 측정으로 표현하지 않는다. 미확정 6군 매핑·연령 권장 횟수는 검증 전 미적용이다. 후보 최대 3개 유지. 시스템 자동 반복은 금지하고 A4에서 부모가 명시 새로고침하면 본 ID를 누적 제외해 요청당 1회 A2 계산을 허용한다. PM 확정: 숫자 상한 없이 도전 채소에 맞는 안전·자격 통과 미노출 후보가 소진될 때까지 부모가 새로고침한다. 당일 쉬기·미설정은 일반 추천 후보에 적용한다. 소진 시 안내·명시 복원하며 복원은 최초 목록 최신 자격 재검사 후 표시하고 Tool 재호출·이력/횟수 초기화·새로고침 재활성화를 하지 않는다. API 필드는 후속 계약으로 명세한다. 가족별 사전 확인 목록은 별도 화면·API이고 미확인 메뉴를 일반 추천에 섞지 않는다. 알레르기·미검수·미확인 승인 차단은 유지한다. 기존 문서의 작업 전체 Tool 1회·동일 입력 재추천 없음은 이 범위에서 개정하며 코드/평가 실행기·새 가중치 효과는 이번 작업에서 구현·측정하지 않았다.

### A1 전날 저녁 이력 (#447·#473)

R6 `load_menu_context`는 식사일의 직전 달력 날짜(KST 기준)에 등록된 아이 중 한 명 이상이 먹었다고 확인한 저녁 계획의 메인 메뉴 ID 목록을 `yesterday_menu_ids`로 반환한다. 해당 날짜에 확인된 기록이 없으면 빈 목록이며, 며칠 전의 기록으로 대체하지 않는다. 같은 메뉴 ID는 한 번만 전달한다. 기존 7일 `recent_menu_ids`와 식품군 집계 계약은 유지한다. R2는 이 필드를 A2~A3에 전달하고 R3는 #473의 빈자리 규칙을 적용한다.
