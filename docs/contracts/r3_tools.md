# R3 Tool 계약 (그래프 A: 조합 검색·대안·준비표·검증)

> **상태: 초안 — R3 제안.** R2(그래프 호출부)·R6(승인 시 서버 재검사·DB 적재)·R4(문구) 검토 후 확정한다.
> 구현: `backend/app/r3/`. R2 `DinnerPlanTools`(`backend/app/graphs/dinner_plan.py`)의 R3 담당 메서드 5개를 구현한다. 사진 메서드(`load_context`, `check_photo_quality`, `recognize_fridge`)는 R1·R6 담당이다.
> 표기: **구현됨**(코드·테스트 있음), **제안**(합의 필요), **확인 필요**(결정 전).

## 1. 원칙 — 구현됨

- LLM 호출 없음. 준비표 단계 문장은 검수 조합 원문을 그대로 쓰고, `validate_plan`이 원문과 다르면 반려한다(`step_not_reviewed`).
- 검색 대상은 `status`가 허용 목록에 있는 조합의 최신 버전 1개. 운영 기본값은 `("verified",)`이다. 현재 시드 10개는 모두 `candidate`라 운영 설정에서는 검색 결과가 0건이다.
- `candidate` 조합으로 만든 계획은 `combination_not_verified`로 승인 차단(`needs_confirmation`).
- 알레르기·필수 제외는 검색 단계 필터와 검증 단계 재검사를 모두 한다. 대안 제시와 조건 변경에서 절대 바꾸지 않는다.
- 수량은 값·단위·확인 여부로 다루고 단위 변환을 하지 않는다. 미확인 수량은 0이 아니라 `quantity_unknown`.

## 2. `conditions` 입력 — 제안

R2 `load_context`가 채운다. 없는 키는 아래 기본값으로 처리한다.

| 키 | 형식 | 기본값 | 비고 |
| --- | --- | --- | --- |
| `allergies` | 알레르기 코드 또는 한글 표기 목록 | `[]` | 22개 코드(`app/r3/allergens.py`). `난류`·`소고기` 등 별칭 허용 |
| `required_exclusions` | 알레르기 코드 또는 `ingredient_id` 목록 | `[]` | |
| `allergy_unknown` | bool | `false` | 가족 중 '모름'이 있으면 `true` → 알레르기 유발 재료 포함 시 확인 필요 |
| `preferences` | `{allow_shopping, skip_challenge_today}` | `{}` | 대안 선택으로만 바뀐다 |
| `servings` | `{adults, children}` | `{2, 1}` | |
| `appliances` | `stove`·`oven`·`air_fryer`·`microwave`·`rice_cooker` | 없음(필터 안 함) | |
| `challenge` | `{vegetable: "브로콜리"}` 또는 `null` | `null` | 2주 도전 채소(한글 이름) |
| `school_meal` | `{status, items[{main_category, cooking_type}]}` | 없음 | `status`: `ok`·`cached`·`none`·`mapping_failed` (R6 급식 조회 결과) |
| `product_labels` | `{ingredient_id: {status, allergens}}` | `{}` | 가구가 확인한 제품 성분표. `status: confirmed`만 인정 |

`inventory` 항목: `{ingredient_id 또는 name, value, unit, confirmed, stored_days?}` (R2 테스트·08 명세와 같은 형식).

## 3. 메서드 — 구현됨

| 메서드 | 반환 |
| --- | --- |
| `search_allowed_combinations(conditions, inventory)` | 후보 요약 목록: `id`, `version`, `name`, `status`, `main_category`, `cooking_type`, `challenge_vegetable`, `omitted_optional`, `to_buy`, `long_stored_used`. 정렬: 살 재료 수 → 오래 보관한 재료 사용 수 → id |
| `suggest_condition_changes(conditions, inventory)` | 실제로 조합이 생기는 선호 조건만: `{id, condition_type: "preference", description, change, combination_count}`. id: `allow_shopping`(최대 2개 구매), `skip_challenge_today`, 둘 다 안 될 때만 `allow_shopping_and_skip_challenge` |
| `apply_condition_change(conditions, option)` | `preferences`만 바꾼 새 conditions. 선호가 아닌 옵션은 `ValueError` |
| `compose_plan(combinations, conditions, inventory, feedback)` | 준비표(`schema: r3.plan.v1`). 직전 검증에서 반려된 조합은 건너뛴다 |
| `validate_plan(plan, conditions)` | `{ok, issues, needs_confirmation}` — R2 그래프 형식 그대로 |

검색 제외 조건: 필수 재료의 알레르기·제외 재료, 가전 미충족, 급식 겹침, 도전 채소 옵션 없음, 살 재료가 허용 수 초과(기본 0, `allow_shopping`이면 2). 알레르기가 있는 **선택** 재료는 빼고 조합을 유지하며 `omitted_optional`에 남긴다.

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
  "omitted": [{"ingredient_id": "kimchi", "name": "배추김치"}],
  "shortage": {"items": [{"ingredient_id": "onion", "status": "short", "need_min": 100, "have": 50, "short_by": 50}], "to_buy": ["onion"]}
}
```

수량: 1인 기준 범위는 인원수만큼 곱하고, `fixed`(조리 1회분)는 그대로 쓴다. 부족량 = `max(0, need_min − 확인 재고)`. 상태: `enough`·`short`·`missing`·`quantity_unknown`·`pantry_assumed`(소금·간장 등 사진으로 추적하지 않는 양념).

### 검증 결과 코드

| 구분 | code | 규칙 |
| --- | --- | --- |
| issues (재계획 가능) | `allergen_hit` | 알레르기·필수 제외 재료 포함 |
| | `portion_out_of_range` | 조리 1회분 재료가 있는 조합에서 인원이 검수 기준 ±1 밖 |
| | `form_hidden` | 도전 채소를 다지기·섞기·덮기 등으로 숨김 |
| | `challenge_not_reviewed` | 도전 옵션이 검수 내용과 다름 |
| | `challenge_without_child` | 아이 없이 도전 포함 |
| | `meal_overlap` | 오늘 급식과 주재료·조리 유형 겹침 |
| | `step_not_reviewed` · `required_ingredient_omitted` · `ingredient_not_in_combination` · `unknown_combination` | 무결성: 검수 원문·재료와 다름 |
| needs_confirmation (재시도로 해결 안 됨) | `label_unconfirmed` | 가공품 성분표 미확인 |
| | `allergy_unknown` | 알레르기 '모름' 가족 + 알레르기 유발 재료 |
| | `meal_mapping_failed` | 급식 메뉴 분류 실패 |
| | `combination_not_verified` | 조리 검수 전 후보 |

각 항목: `{code, rule, target{combination_id, combination_version, …}, message}`. `message`는 개발용이며 화면 문구는 R4가 code로 정한다.

## 4. R6 승인 재검사 — 제안

승인 요청 시 서버는 저장된 `plan`과 **그 시점의** 가족 조건·제품 성분표·급식으로 `validate_plan`을 다시 실행하고, `ok`일 때만 저장한다(04 서비스설계 2절, 08 A절). 같은 함수를 쓰므로 그래프와 서버 판정이 갈리지 않는다.

## 5. 확인 필요

1. 급식 겹침 기준: `rules.MEAL_OVERLAP_RULE` 현재 `main_and_type`(주재료와 조리 유형이 모두 같을 때). 기획서 표 4·표 5가 달라 팀 결정 필요.
2. 성분 미확인: 현재 그래프는 `held`로 종료(state.md 9절 #2). `resolve_ingredients` 대기 후 재검증으로 바꾸면 R3는 `product_labels`가 갱신된 conditions로 `validate_plan`만 다시 부르면 된다.
3. 검수 조합 DB: 지금은 `app/r3/data/*.json`. R6가 MySQL에 적재하면 `Catalog` 로더만 교체한다.
4. 선택 재료를 뺀 경우 단계 원문에 그 재료가 남을 수 있다. 지금은 `omitted`로 화면에 표시하고, 빼는 변형을 따로 조리 검수하는 방안은 후속.
5. 그래프 B(노출 기록·스티커·약속 판정) Tool은 다음 작업. API 명세(08 B절)의 "확인된 맛봄에만 스티커" 기준을 따른다.
