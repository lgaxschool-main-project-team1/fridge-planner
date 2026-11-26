# R3 Tool 계약 (그래프 A: 조합 검색·대안·준비표·검증)

11월 24일 메뉴 우선 흐름의 A·B·D 연동은 [8절](#8-메뉴-우선-흐름-a-b-d--구현됨)을 사용한다. 1~7절은 기존 그래프와 레시피 가져오기 계약이다.

> **상태: 초안 — R3 제안.** R2(그래프 호출부)·R6(승인 시 서버 재검사·DB 적재)·R4(문구) 검토 후 확정한다.
> 구현: `backend/app/r3/`. R2 `DinnerPlanTools`(`backend/app/graphs/dinner_plan.py`)의 R3 담당 메서드 5개를 구현한다. 사진 메서드(`load_context`, `check_photo_quality`, `recognize_fridge`)는 R1·R6 담당이다.
> 표기: **구현됨**(코드·테스트 있음), **제안**(합의 필요), **확인 필요**(결정 전).

## 1. 원칙 — 구현됨

- LLM 호출 없음. 준비표는 검수 조합 원문과 최신 조건으로 만든 **정본(canonical)** 하나뿐이다. `validate_plan`은 제출된 준비표를 믿지 않고 정본을 다시 만들어 비교하며, 단계·재료·분량·도전 옵션·인원 중 하나라도 다르면 `plan_mismatch`로 반려한다. 모든 안전 규칙은 정본에 적용한다.
- 조합마다 가장 높은 버전 하나만 유효하다. 그 버전의 `status`가 허용 목록에 있을 때만 검색된다(운영 기본값 `("verified",)`). 새 버전이 `retired`·`candidate`이면 이전 `verified` 버전도 숨겨진다. 현재 시드 10개는 모두 `candidate`라 운영 설정에서는 검색 결과가 0건이다.
- `verified` 조합은 조리 증빙(조리 여부·검수자 ID 배열·조리 날짜·사진 키·체크리스트 4항목·실측 시간)이 없으면 카탈로그 적재가 실패한다(`CatalogError`). 도전 채소 체크리스트는 `challenge_awareness_ok`로 확인한다. 모든 조합은 도전 옵션마다 같은 이름의 도전 재료 행이 정확히 하나 있어야 적재된다(알레르기 검사가 도전 채소를 놓치지 않도록).
- 선택 재료(“김치가 있으면 올린다”)는 빼지 않는다. 단계 원문에 남기 때문이다. 선택 재료가 알레르기·제외에 걸리면 조합 전체를 제외한다. 재고에 없으면 `optional_missing`으로 표시만 한다.
- `candidate` 조합으로 만든 계획은 `combination_not_verified`로 승인 차단(`needs_confirmation`).
- 알레르기·필수 제외는 검색 단계 필터와 검증 단계 재검사를 모두 한다. 대안 제시와 조건 변경에서 절대 바꾸지 않는다.
- 수량은 값·단위·확인 여부로 다루고 단위 변환을 하지 않는다. 미확인 수량은 0이 아니라 `quantity_unknown`.

## 2. `conditions` 입력 — 제안

R2 `load_context`가 채운다. 없는 키는 아래 기본값으로 처리한다. 형식이 틀린 값(예: `allergies: false`, 목록 안의 객체, 문자열 인원)은 기본값으로 바꾸지 않고 `conditions_invalid`로 보류한다.

| 키 | 형식 | 기본값 | 비고 |
| --- | --- | --- | --- |
| `allergies` | 알레르기 코드 또는 한글 표기 목록 | `[]` | 22개 코드(`app/r3/allergens.py`). `난류`·`소고기` 등 별칭 허용. 해석 못 한 값은 `allergy_unresolved`로 보류 |
| `allergy_status` | `known` · `unknown` | **없음 → 보류** | 가족 알레르기 등록 상태. 없으면 `allergy_status_missing`, `unknown`이면 알레르기 유발 재료마다 `allergy_unknown` |
| `required_exclusions` | 알레르기 코드·별칭, `ingredient_id`, 재료 마스터의 한글 이름 | `[]` | 해석 못 한 값은 `exclusion_unresolved`로 보류(무시하지 않음) |
| `preferences` | `{allow_shopping, skip_challenge_today}` | `{}` | 대안 선택으로만 바뀐다 |
| `servings` | `{adults, children}` | `{2, 1}` | |
| `appliances` | `stove`·`oven`·`air_fryer`·`microwave`·`rice_cooker` | 없음(필터 안 함) | |
| `challenge` | `{vegetable: "브로콜리"}` 또는 `null` | `null` | 2주 도전 채소(한글 이름) |
| `school_meal` | `{status, items[{main_category, cooking_type}]}` | 없음 | `status`: `ok`·`cached`·`none`·`mapping_failed` (R6 급식 조회 결과) |
| `product_labels` | `{ingredient_id: {status, product_id, allergens}}` | `{}` | 가구가 확인한 제품 성분표. `status: confirmed` + `product_id` + `allergens` 목록(빈 목록 가능)이 모두 있어야 인정. 제품이 바뀌면 R6가 해당 항목을 지운다(**제안**) |

`inventory` 항목: `{ingredient_id 또는 name, value, unit, confirmed, stored_days?}` (R2 테스트·08 명세와 같은 형식). 확인된 수량은 `(ingredient_id, unit)`별로 합산하고, 단위가 다르거나 미확인이면 `quantity_unknown`. 같은 물건을 두 번 찍은 중복 제거는 재고 확인 단계(R1·R6) 책임이다.

## 3. 메서드 — 구현됨

| 메서드 | 반환 |
| --- | --- |
| `search_allowed_combinations(conditions, inventory)` | 후보 요약 목록: `id`, `version`, `name`, `status`, `main_category`, `cooking_type`, `challenge_vegetable`, `to_buy`, `long_stored_used`, `needs_confirmation`(코드 목록). 정렬: 확인 필요 없는 조합 먼저 → 살 재료 수 → 오래 보관한 재료 사용 수 → id |
| `suggest_condition_changes(conditions, inventory)` | 실제로 조합이 생기는 선호 조건만: `{id, condition_type: "preference", description, change, combination_count}`. id: `allow_shopping`(최대 2개 구매), `skip_challenge_today`, 둘 다 안 될 때만 `allow_shopping_and_skip_challenge` |
| `apply_condition_change(conditions, option)` | `preferences`만 바꾼 새 conditions. 선호가 아닌 옵션은 `ValueError` |
| `compose_plan(combinations, conditions, inventory, feedback)` | 정본 준비표(`schema: r3.plan.v1`). 이 작업에서 이미 시도한 조합(`tried`)은 건너뛰어 A→B→A 반복을 막는다. 모두 시도했으면 마지막 조합을 다시 내고, 그래프의 재시도 상한(2회)이 작업을 끝낸다 |
| `validate_plan(plan, conditions, inventory)` | `{ok, issues, needs_confirmation, tried}` — R2 그래프 형식에 `tried`만 추가(그래프는 무시해도 됨). 최신 재고를 전달해야 승인 가능. 재고 인수 생략 시 `inventory_missing`으로 보류. 잘못된 조합은 `unknown_combination` |

검색 제외 조건(검증의 `issues`와 같은 함수): 사용할 재료(필수·선택·선택된 도전 채소)의 알레르기·제외, 가전 미충족, 급식 겹침, 도전 채소 옵션 없음, 아이에게 알릴 방법이 없는 섞은 형태, 인원 범위 밖, 살 재료가 허용 수 초과(기본 0, `allow_shopping`이면 2, 재료 ID 기준). `needs_confirmation`만 있는 조합은 검색에 남고 승인 단계에서 보류된다.

### 준비표 `r3.plan.v1`

```json
{
  "schema": "r3.plan.v1",
  "combination_id": "C001", "combination_version": 1, "review_status": "verified",
  "servings": {"adults": 2, "children": 1},
  "steps": [
    {"step_id": "common-1", "phase": "common", "text": "(검수 원문)", "minutes": 7, "appliance": null},
    {"step_id": "split", "phase": "split", "text": "(검수 원문)", "after_step": 3},
    {"step_id": "adult-1", "phase": "adult_finish", "text": "…"},
    {"step_id": "child-1", "phase": "child_finish", "text": "…"}
  ],
  "challenge": {"vegetable": "브로콜리", "form": "…", "portion_g": {"min": 10, "max": 20}, "placement": "separate_on_plate", "prep": "…"},
  "ingredients": [{"ingredient_id": "chicken_thigh", "unit": "g", "min": 290, "max": 370, "roles": ["common"]}],
  "tried": ["C001"],
  "shortage": {"items": [{"ingredient_id": "onion", "status": "short", "need_min": 100, "have": 50, "short_by": 50}], "to_buy": ["onion"]}
}
```

수량: 1인 기준 범위는 인원수만큼 곱하고, `fixed`(조리 1회분)는 그대로 쓴다. 부족량 = `max(0, need_min − 확인 재고)`. 상태: `enough`·`short`·`missing`·`quantity_unknown`·`pantry_assumed`(소금·간장 등 사진으로 추적하지 않는 양념)·`optional_missing`(선택 재료, 구매 목록에 넣지 않음).

### 검증 결과 코드

| 구분 | code | 규칙 |
| --- | --- | --- |
| issues (재계획 가능) | `allergen_hit` | 알레르기·필수 제외 재료 포함 |
| | `shopping_limit_exceeded` | 최신 재고 기준 구매 재료 수가 허용 범위를 초과 |
| | `portion_out_of_range` | 조리 1회분 재료가 있는 조합에서 인원이 검수 기준 ±1 밖 |
| | `challenge_awareness_missing` | 도전 채소가 섞이거나 다져져 안 보이는데 아이에게 알리는 방법(`awareness`)이 없음 |
| | `challenge_unavailable` | 도전 채소의 검수 옵션이 없는 조합 |
| | `appliance_unavailable` | 필요한 가전 없음 |
| | `meal_overlap` | 오늘 급식과 주재료·조리 유형 겹침 |
| | `plan_mismatch` | 제출된 준비표가 정본과 다름(`target.fields`에 다른 항목) |
| | `unknown_combination` · `combination_outdated` · `combination_retired` | 없는 조합, 최신 버전 아님, 폐기됨 |
| needs_confirmation (재시도로 해결 안 됨) | `label_unconfirmed` | 가공품 성분표 미확인(또는 product_id·allergens 누락) |
| | `allergy_unknown` | 알레르기 '모름' 가족 + 알레르기 유발 재료 |
| | `allergy_status_missing` · `allergy_status_unknown` · `allergy_unresolved` · `exclusion_unresolved` | 상태 미등록, 재료 코드가 없는 경우에도 가족 알레르기 상태 '모름', 해석 못 한 알레르기·제외 값 |
| | `inventory_missing` | 검증 호출에 최신 재고가 전달되지 않음 |
| | `inventory_quantity_unknown` | 필수 재료 수량 또는 비교할 단위 확인 필요 |
| | `inventory_changed` | 제출된 부족량이 최신 재고 계산과 달라 준비표 재생성·재확인 필요 |
| | `conditions_invalid` | 형식이 잘못된 조건(`target.fields`) |
| | `meal_mapping_failed` | 급식 메뉴 분류 실패 |
| | `combination_not_verified` | 조리 검수 전 후보 |

각 항목: `{code, rule, target{combination_id, combination_version, …}, message}`. `message`는 개발용이며 화면 문구는 R4가 code로 정한다.

## 4. R6 승인 재검사 — 제안

승인 요청 시 서버는 저장된 `plan`과 **그 시점의** 가족 조건·제품 성분표·급식·재고로 `validate_plan(plan, conditions, inventory)`을 다시 실행하고, `ok`일 때만 저장한다(04 서비스설계 2절, 08 A절). 같은 함수를 쓰므로 그래프와 서버 판정이 갈리지 않는다. 저장·화면 표시는 제출된 사본이 아니라 `rebuild_plan(plan, conditions, inventory)`가 최신 조건·재고로 다시 만든 정본을 쓴다(부족량도 최신 재고 기준). 재생성 자체는 승인 판정이 아니며 반환된 준비표도 최신 재고를 전달해 검증해야 한다. 구매 허용 범위 초과·수량 미확인은 승인을 보류하고, 부족량이 변경되면 바뀐 준비표를 사용자에게 다시 보여 준다.

현재 R3 브랜치의 그래프는 보호자가 승인하면 가구 조건·재고를 다시 읽고, 표시한 준비표를 재검증한다. 재고가 오래됐거나 준비표가 현재 조건과 맞지 않으면 보류한다. 이 작업에서 직접 확인한 재고는 서버에 반영되기 전까지 기존 서버 재고가 그대로인 경우에 사용한다. 최종 승인 저장 시 재고·조건 버전 확인과 저장을 같은 트랜잭션에서 처리하는 것은 R6 연동 시 확정한다.

## 5. 확인 필요

1. 급식 겹침 기준: `rules.MEAL_OVERLAP_RULE` 현재 `main_and_type`(주재료와 조리 유형이 모두 같을 때). 기획서 표 4·표 5가 달라 팀 결정 필요.
2. 성분 미확인: 현재 그래프는 `held`로 종료(state.md 9절 #2). `resolve_ingredients` 대기 후 재검증으로 바꾸면 R3는 `product_labels`가 갱신된 conditions로 `validate_plan`만 다시 부르면 된다.
3. 검수 조합 DB: 지금은 `app/r3/data/*.json`. R6가 MySQL에 적재하면 `Catalog` 로더만 교체한다.
4. 선택 재료를 빼야 하는 가족(예: 새우 알레르기와 젓갈 김치)을 위해서는, 그 재료와 지시를 뺀 변형을 별도 버전으로 조리 검수해야 한다. 지금은 조합 전체를 제외한다.
5. 그래프 B(노출 기록·스티커·약속 판정) Tool은 다음 작업. API 명세(08 B절)의 "확인된 맛봄에만 스티커" 기준을 따른다.

## 6. 공공 레시피 가져오기 — 구현됨

팀 결정(2026-11-21): 레시피는 공공 API만 사용한다. 출처는 식약처 식품안전나라 '조리식품의 레시피 DB'(`COOKRCP01`)이며, 2026-11-21 기준 전체 1,156건이다.

- 구현: `backend/app/r3/importers/foodsafety.py`. 결과는 **등록 초안**(`status: draft`)이며 검수 조합이 아니다. 검색·추천에는 쓰이지 않는다.
- 초안에 담는 것: 출처(서비스, `RCP_SEQ`, 가져온 날짜), 재료(이름·양·단위·괄호 메모·묶음·재료 마스터 ID), 정리된 조리 단계, 1인분 영양값, 알레르기 **제안**, 다지기·갈기·섞기가 있는 단계(`steps_mixing_or_mincing`), 마스터에 없는 재료.
- 사람이 채울 것(`review.todo`): 주재료 분류, 공통 준비와 분리 지점, 어른·아이 마무리와 인원별 분량, 도전 채소 옵션, 가전 조건, 알레르기·가공품 확인, R3·R5 조리 검수.
- 저녁 메뉴만 가져온다(`반찬`·`일품`·`국&찌개`·`밥`). `--all-categories`로 후식까지 포함할 수 있다.
- 실행: `FOODSAFETY_API_KEY=… python -m app.r3.importers.foodsafety --start 1 --end 1156 --out app/r3/data/imports/foodsafety_drafts.json` (backend 디렉터리 기준).
- 키는 환경 변수로만 받는다. 저장·출력하지 않고, 오류 메시지에도 넣지 않는다. 운영 서버에서는 R6가 비밀 저장소로 관리한다(**제안**).
- 확인 필요: 식품안전나라 이용 조건과 출처 표시 방법. 공개 `sample` 키는 앞의 5건만 돌려주므로 실제 키 발급이 필요하다.

## 7. 도전 한 입을 세는 기준 — 팀 결정(2026-11-21)

**자르는 크기나 모양이 아니라, 아이가 그 채소인 줄 알고 먹었는지로 센다.** (팀원 제안, 수용)

- 다지기·갈기·섞기도 허용한다. 그럴 때는 검수 조합의 도전 옵션에 `placement: "mixed_in"`과 `awareness`를 둔다.
  - `awareness.method`: `show_before_cooking`(요리 전에 보여 주고 이름 알려 주기) · `cook_together`(같이 손질하거나 넣기) · `tell_at_table`(식탁에서 알려 주기)
  - `awareness.how`: 화면에 보여 줄 한 문장(R4 표시)
- 모양이 보이게 따로 놓는 옵션에 `recognizable: true`를 검수 기록으로 남기면 `awareness`를 생략할 수 있다. `serve`는 해당 도전 채소가 선택된 날에만 안내한다.
- 섞은 형태인데 `awareness`가 없으면 `challenge_awareness_missing`으로 검색·검증에서 막는다.
- 그래프 B 영향(**제안**, R1·R2·R4 합의 필요): 섞은 형태는 식후 사진으로 맛봄을 판정할 수 없다. 이 경우 사진 판정 대신 보호자·돌봄자의 "아이가 ○○인 줄 알고 먹었어요" 한 번 탭으로 노출·맛봄을 확정한다. 식전 사진(접시 달력)은 그대로 찍는다.
- 기획서 v4의 "다져서 숨긴 경우는 세지 않는다" 문장은 이 기준으로 고쳐야 한다(R5).

## 8. 메뉴 우선 흐름 A·B·D — 구현됨

### A 메뉴 선택과 검증

| 호출 지점 | R3 직접 호출 | 반환과 다음 분기 |
| --- | --- | --- |
| A1 급식 연결 | `build_school_meal(schedules, source_id=…, meal_date=…, allergies=…)` | Graph C에서 부모가 확인한 식단표 또는 서버가 확인한 NEIS 행을 받는다. 기관·반/연령·식단 유형을 식별하는 `source_id`, 날짜, `lunch`가 일치해야 한다. 결과를 `conditions.school_meal`에 넣는다. |
| A2~A3 후보·사전 검증 | `R3MenuTools.rank_menus(conditions, favorite_menu_ids=…, recent_menu_ids=…, food_group_counts=…, tried_menu_ids=…)` | 최신 `verified` 메뉴만 대상으로 알려진 알레르기·제외·급식 겹침 등을 거른다. 최근 반복 횟수·확인 필요 여부·기록된 식품군 빈도를 반영한다. 가능한 경우 단골/경험 메뉴와 새 메뉴를 섞어 최대 3개를 돌려준다. 후보에는 아이 몫 팁, `photo_targets`(최대 6개), `manual_ingredients`가 있다. 각 재료 항목은 `ingredient_id`, `name`, `pantry`(기본 양념이면 `true`)를 갖는다. `manual_ingredients`에는 기본 양념(`pantry: true`)과 사진 6개 한도를 넘은 일반 재료(`pantry: false`)가 함께 들어간다. 확정(2026-11-26 기획서 수정본 13쪽): `rank_menus`가 반려를 이미 걸러 주므로 한 번만 호출하고(동일 입력 재추천 없음), 후보 0개면 `held(no_candidate)`, 1개면 그 1개를 보여 준다. `manual_ingredients`도 `required_ingredients`에 넣어 `presence`를 받아야 A8로 갈 수 있다. 사진 없이 한 탭으로 묻는 방식은 R2·R3 합의, R2 구현 완료(#49, [state](state.md) 6절 A2~A4 메모). |
| A6·A7 재료 확인 | `pending_presence(menu_id, version, conditions, presence)` | 선택 메뉴의 재료 중 `present`가 `null`이거나 아직 응답이 없는 재료만 돌려준다. A7에서 기존에 확인한 재료는 다시 묻지 않는다. 메뉴가 최신 `verified` 버전이 아니면(작업 도중 카탈로그 변경) `None`을 돌려주며, 이때는 후보를 다시 조회한다. |
| A7 대안 | `suggest_alternatives(menu_id, version, conditions, presence, excluded_ingredient_ids=…, without_ingredient_ids=…, tried_menu_ids=…, confirmation_budget_exhausted=…)` | 현재 상품 성분을 확인했고 알레르기 모름이 없는 대체 메뉴만 반환한다. 이미 시도한 메뉴와 `없어요` 또는 `without` 재료를 쓰는 메뉴는 제외한다. 원래 메뉴의 보유 여부가 모두 확정되고 선택한 `without` 재료가 없으면 장보기 가능 여부를 판단한다. 선택 가능한 대안이 없으면 `held_reason: no_safe_menu`다. 원래 메뉴가 최신 `verified` 버전이 아니면 오류 대신 `menu_unavailable: true`를 돌려주고, 대체 메뉴는 그대로 제시하되 바뀌기 전 레시피의 장보기(`shopping_ingredients`)는 주지 않는다. |
| A8 재검사 | `recheck_plan(menu_id, version, conditions, presence, excluded_ingredient_ids=…, recheck_count=…)` | 모든 재료의 `present`가 `true`/`false`일 때 호출한다. `null`이 남은 채 호출하면 `presence_not_ready`로 차단한다. 대체 메뉴의 재료 확인이 끝나면 A8로 진행한다. |
| A8 확인 응답 | `apply_ingredient_resolutions(conditions, recheck, resolutions, current_product_ids=…, label_proofs=…)` | `recheck_count`가 `0`일 때만 받으며, 적용 결과는 `1`이다. 실제 답변과 관계없이 제출하지 않은 확인 항목도 `unresolved_ingredient_ids`에 들어간다. 제외는 해당 작업에만 반영하고, 현재 메뉴에 필요한 재료라면 A7 대안을 조회한다. 미해결 응답이 남으면 `held(needs_confirmation)`로 종료한다. |
| A9 승인 직전 | `recheck_plan(…)` | 서버가 최신 가족 조건·상품·검수 메뉴 버전으로 다시 실행하고 `ok`가 `true`일 때만 승인한다. 이 확인은 성분 응답 후의 1회 상한과 별개다. R2/R6가 작업 상태·상품 교체·가구 권한을 관리한다. |

A8 결과는 `ok`, `menu_id`, `version`, `basis_servings`, `ingredients`, `issues`, `needs_confirmation`, `recheck_count`를 돌려준다. `basis_servings`는 `{"adult": 2, "child": 1}` 형식이다. 재료 항목은 `ingredient_id`, `name`, `presence`, `presence_reason`, `unit`, `need_min`, `need_max`, `to_buy`를 갖는다. `presence: false`면 `to_buy: true`다. 표시량은 검수된 필요량 범위 그대로이며 `약간`·`적당량`은 두 숫자 모두 `null`이다.

- R2는 [Vision 계약 PR #40](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/40)의 `presence`를 R3 입력에서 `present`로 전달하고, Vision의 `reason`을 `presence_reason`에 그대로 담는다. `confirmed`는 `true`와 `label_readable`·`appearance_distinct` 중 하나다. `uncertain`은 `null`과 `partially_occluded`·`region_unclear`·`label_unreadable`·`ambiguous_item` 중 하나이며, `not_seen`은 `null`과 `no_visible_evidence`다. 부모의 직접 응답은 `parent_yes`·`parent_no`로 기록할 수 있다. 이전 R3 호출의 `not_seen`·`uncertain` 사유값도 `null`에서 허용한다.
- **부모 확인과 대체 선택(#40 제안).** ‘모르겠어요’는 현재 사진의 위치 힌트를 보여주는 화면 동작이다. 부모가 `without: true`를 선택하면 R2가 해당 ID를 `without_ingredient_ids`에 누적해 A7에 전달한다. 기존 `present: null`과 Vision `presence_reason`은 보존한다. 같은 재료를 장보기 후보에 넣지 않는다. R2는 선택된 메뉴의 재료만 확인·재검사하며, 대체 메뉴의 새 재료는 남은 확인 기회에 묻는다. 마지막 묶음 확인을 포함해 확인 기회가 모두 끝난 뒤 `confirmation_budget_exhausted=True`를 넘기면 보유가 확인된 재료만 쓰는 대체 메뉴를 돌려준다. A7을 다시 호출할 경우 앞서 시도한 메뉴 ID를 `tried_menu_ids`로 넘긴다.

- `needs_confirmation`은 `type`, `ingredient_id`, `allowed`를 제공한다. `allergy_unknown`에는 `allergen` 코드도 있다. R6가 확인한 별칭을 `conditions.unknown_allergy_members: {"egg": ["아이1"]}`처럼 전달하면 해당 코드의 항목에 `member_alias`를 표시한다. 별칭 정보가 없으면 생략한다.
- `label_unchecked`의 `label_checked_ok`는 성분표를 확인한 현재 제품에만 적용한다. `basis: product_label`, `product_id`, `proof_id`를 서버가 검증해 Tool에 넘긴다. `label_proofs`의 키는 증빙 ID이며, 값에는 `ingredient_id`, `product_id`, `status: confirmed`, `allergens`가 필요하다. 성분표 저장 시 확인자와 확인 시각은 R6가 기록한다. `current_product_ids`는 현재 제품 전체 스냅샷이며 제품 ID가 빠졌거나 변경되면 이전 성분표 승인을 다시 이용할 수 없다.
- `allergy_unknown`은 `exclude`·`unresolved`만 허용한다. 이미 등록된 알레르기와 필수 제외 조건은 응답으로 바뀌지 않는다.
- 급식 행의 `items`는 `menu`와 구조화한 `allergy_numbers`를 받는다. 예시 `쇠고기양팟국(송파) ⑤⑥⑯` 또는 `쇠고기양팟국5.6.16.`을 `쇠고기/국`으로 매핑한다. 번호 미입력은 `null`이다. 일부만 매핑되면 `partial`로 알려진 메뉴의 겹침을 적용한다. 매핑된 메뉴가 하나도 없으면 `mapping_failed`로 확인이 필요하고, 조회할 자료가 없으면 `none`으로 진행한다.

### B 기록 및 D 리포트

- **같은 기록 키 정책(R6 리뷰 반영, 2026-11-25):** 기록 키는 가구·아이·날짜·저녁이며 `plan_id`를 넣지 않는다. 같은 저녁에 계획이 바뀌면 두 번째 저녁이 아니라 그날 기록의 **정정**이다. 저장소는 키당 1행만 두고(고유 제약), 정정할 때마다 `revision`을 1씩 올려 덮어쓴다(`build_meal_record(…, revision=n)`, 기본 1). 집계 입력에 같은 키가 여러 번 오면 `revision`이 가장 큰 행을 쓰고, 똑같은 재전송은 1회로 센다. 가장 큰 `revision`에서도 내용이 다르면 그날만 집계에서 빼고 `conflicts.dinner`(급식은 `conflicts.school_lunch`)에 날짜를 돌려준다. 달력에는 `meal_status: "conflict"`로 표시한다. 예외로 기간 집계 전체를 멈추지 않는다.
- **급식 저장값 충돌(R6 리뷰 반영):** 같은 학교·날짜·점심의 확정 행끼리 메뉴가 다르면 어느 쪽도 믿지 않고 `status: "none"`, `reason: "conflicting_records"`를 돌려준다. 기획서 그래프 C 원칙대로 '급식 정보 없음'으로 계속하며, 화면은 `reason`으로 "저장된 급식이 서로 달라 이번엔 반영하지 않았어요"처럼 안내할 수 있다. 확정 행의 형식 오류(빈 `items`, 메뉴 이름 없음)는 입력 단계에서 거절한다.
- `build_meal_record(…)`는 가구·아이·날짜·저녁 기준의 기록 키를 생성한다. `ate: null`은 미확인이다. 승인된 저녁의 도전 채소와 부모가 확인한 `tasted_knowingly: true`를 함께 받은 경우에만 한 입에 반영한다. R6는 이 키에 대응하는 고유 제약과 가구·계획 권한을 적용한다.
- `weekly_balance(…)`는 기간 내 **학교·기관이 제공한 점심**과 **먹었다고 확인된 저녁**을 구분하며 접시 달력과 채소별 맛봄 횟수를 반환한다. `monthly_report(…)`는 월 전체와 달력 주별 요약을 반환한다. 누락일·미확인 기록은 섭취 횟수에 들어가지 않는다.
- `suggest_next_month_menus(conditions, report["summary"], …)`는 기록에 나타난 식품군과 메뉴 반복을 참고한 뒤 최신 알레르기·상품 조건으로 검증한다. `suggest_next_challenge(…)`는 14일이 지난 뒤 이전에 제안한 채소와 검증을 통과하지 못한 항목을 제외하고 다음 채소를 반환한다.

이 호출 계약은 테스트에서 검수 자료를 갖춘 예시 카탈로그로 검증했다. 실제 시드의 메뉴 승격은 R3·R5가 조리와 사진·시간 기록을 남겨 진행한다. LangGraph 노드 연결·대기와 MySQL 기록 저장은 R2·R6 연동을 거친다.
