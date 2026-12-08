# 냉장고 Vision 프롬프트와 평가 예시

팀 냉장고 Vision 계약과 현재 그래프 A 구현에 맞춘 R1 연동 초안이다. [팀 계약](../contracts/fridge_vision.md)의 제안 항목은 R2·R6 최종 확인 대상이다.

## 선택 메뉴 냉장고 입출력 계약

입력은 사진 한 장, 서버가 전달한 `photo_id`, `menu_id`, 고유한 `ingredient_id`와 이름이 있는 `required_ingredients` 4~6개다.

### Vision 프롬프트

사진 품질을 먼저 판정한다. 요청 목록은 확인할 대상이며 사진 근거로 사용하지 않는다. `ok`이면 요청 ID마다 결과를 한 건씩 반환한다. 사진에서 재료를 식별할 수 있으면 `confirmed`, 대상일 가능성을 뒷받침하는 단서가 있지만 구별하기 어려우면 `uncertain`, 연결할 근거가 없으면 `not_seen`이다. 사진 자체가 `unreadable`이면 `ingredient_results: []`로 반환한다.

각 재료의 `reason`은 코드 하나다. 아래 표에서 같은 상태의 코드가 여러 개 해당하면 앞쪽 코드를 택한다. `evidence`에는 사진에서 보이는 모양·색·글자만 짧게 적는다. 신선도, 부패, 소비기한, 섭취 안전을 추정하거나 서술하지 않는다. `not_seen`의 `evidence`는 빈 문자열로 둔다. 사진 식별자는 서버 입력값을 그대로 반환한다. 결과는 JSON 객체 하나로 반환한다.

| 상태 | reason 우선순위 | 판정 근거 |
|---|---|---|
| `confirmed` | `label_readable > appearance_distinct` | 읽을 수 있는 품목명 또는 구별되는 외형 |
| `uncertain` | `partially_occluded > region_unclear > label_unreadable > ambiguous_item` | 일부 가림, 국소 흐림·어두움·반사, 읽을 수 없는 라벨, 유사 품목 간 모호함 순서 |
| `not_seen` | `no_visible_evidence` | 요청 재료에 연결할 사진 근거 없음 |

각 재료별 reason은 표에 적힌 상태 하나에만 속한다.

포장 식품은 읽을 수 있는 품목명이나 포장 너머로 보이는 식품 자체의 뚜렷한 식별 근거가 있을 때만 `confirmed`로 둔다. 포장 색·모양이나 여러 식품에 흔한 색·형태로는 품목을 확정하지 않는다. 대상과 연결할 시각 단서가 있을 때만 `uncertain`으로 두고 표의 사유 우선순위를 따른다. 대상 식품이 가려지면 `partially_occluded`, 사진의 일부가 흐려 식품을 구별하기 어려우면 `region_unclear`, 식품과 포장은 보이지만 라벨 글자만 읽을 수 없으면 `label_unreadable`이다. 예를 들어 연노란 직사각형 내용물이 보이더라도 라벨 글자만 읽을 수 없으면 치즈로 확정하지 않는다. 대상과 연결할 단서가 없으면 `not_seen`으로 둔다. 포장 없이 보이는 당근처럼 식품 자체의 외형이 분명하면 라벨 없이도 `confirmed / appearance_distinct`로 둘 수 있다.

### JSON 필드와 영역

- `photo_id`는 서버가 전달한 사진 ID다.
- `photo_quality`는 `ok / unreadable`이다. 선명한 빈 냉장고와 일부 판독 가능한 사진은 `ok`이며, 관찰된 부분 문제는 `photo_issues`에 남긴다.
- `ingredient_results[]`는 `ingredient_id`, `status`, `reason`, `evidence`, `retake_hint`를 담는다. `ok`일 때 요청 ID당 한 건이고 `unreadable`에서는 빈 배열이다.
- `photo_issues[]`의 필드는 `type`, `fridge_zone`, `frame_region`이다. `type`은 팀 계약 표의 `cropped / blur / dark / occluded`를 사용한다. 해당 코드가 없는 대상 외 사진은 이 연동 초안에서 `unreadable`과 빈 이슈 배열로 표현한다. 대상 외 입력과 반사의 전용 코드 추가는 팀 확인 항목이다.
- `retake_hint`는 두 필드를 모두 가진 객체다. 위치 근거가 없으면 두 값을 각각 `null`로 둔다.

| 힌트 필드 | 허용값 |
|---|---|
| `fridge_zone` | `upper_shelf`, `middle_shelf`, `lower_shelf`, `produce_drawer`, `door_shelf`, `freezer`, `null` |
| `frame_region` | `upper_left`, `upper_right`, `lower_left`, `lower_right`, `full_frame`, `null` |

선반과 사진 영역은 독립적으로 기록한다. 가운데 선반이 사진 왼쪽 위에 보이면 각각 `middle_shelf`, `upper_left`다. 사진 사분면을 특정할 수 없는 경우 해당 필드는 `null`이다. 오른쪽 아래가 잘려도 두부가 거기에 있다는 근거가 없으면 두부는 `not_seen`이고 재료 힌트의 두 필드는 각각 `null`이다. 잘린 위치는 사진 이슈에 기록한다.

### R2·R3 연동과 평가

Vision은 문제와 영역을 반환한다. 질문·재촬영 분기와 확인 횟수는 [팀 계약 5절](../contracts/fridge_vision.md#5-r2-분기-규칙-제안)에 따라 R2가 결정한다. R3 전달값은 `confirmed → presence: true`, `uncertain / not_seen → presence: null`이다. 미확인 시 Vision의 `reason`을 `presence_reason`에 보존한다. 전체 판독 불가에서는 재료별 판정과 R3 재료 전달값을 만들지 않는다. 재고 유무 확인이 필요하면 부모에게 묻는다.

평가에서 정답이 `unreadable`인 사진은 재료 F1에서 제외하고 별도 집계한다. 판독 가능한 정답 사진을 모델이 `unreadable`로 반환한 경우 평가 대상에서 자동 제외하지 않는다. `reason`은 정답표와 동일한 코드로 기록하며 일치율은 오류 분석용 보조 지표다. `evidence`는 채점에 사용하지 않는다.

### JSON 예시

**F02-A · 라벨을 읽기 어려운 식품**

```json
{
    "photo_id":  "F02",
    "photo_quality":  "ok",
    "photo_issues":  [

                     ],
    "ingredient_results":  [
                               {
                                   "ingredient_id":  "tofu",
                                   "status":  "uncertain",
                                   "reason":  "label_unreadable",
                                   "evidence":  "투명 포장 안에 흰색 직사각형 식품",
                                   "retake_hint":  {
                                                       "fridge_zone":  null,
                                                       "frame_region":  null
                                                   }
                               },
                               {
                                   "ingredient_id":  "cheese",
                                   "status":  "uncertain",
                                   "reason":  "label_unreadable",
                                   "evidence":  "투명 포장 안에 흰색 직사각형 식품",
                                   "retake_hint":  {
                                                       "fridge_zone":  null,
                                                       "frame_region":  null
                                                   }
                               },
                               {
                                   "ingredient_id":  "onion",
                                   "status":  "not_seen",
                                   "reason":  "no_visible_evidence",
                                   "evidence":  "",
                                   "retake_hint":  {
                                                       "fridge_zone":  null,
                                                       "frame_region":  null
                                                   }
                               },
                               {
                                   "ingredient_id":  "egg",
                                   "status":  "not_seen",
                                   "reason":  "no_visible_evidence",
                                   "evidence":  "",
                                   "retake_hint":  {
                                                       "fridge_zone":  null,
                                                       "frame_region":  null
                                                   }
                               }
                           ]
}
```

**F03-A · 오른쪽 아래 잘림**

```json
{
    "photo_id":  "F03",
    "photo_quality":  "ok",
    "photo_issues":  [
                         {
                             "type":  "cropped",
                             "fridge_zone":  null,
                             "frame_region":  "lower_right"
                         }
                     ],
    "ingredient_results":  [
                               {
                                   "ingredient_id":  "carrot",
                                   "status":  "confirmed",
                                   "reason":  "appearance_distinct",
                                   "evidence":  "주황색의 길고 끝이 가는 몸통",
                                   "retake_hint":  {
                                                       "fridge_zone":  null,
                                                       "frame_region":  null
                                                   }
                               },
                               {
                                   "ingredient_id":  "tofu",
                                   "status":  "not_seen",
                                   "reason":  "no_visible_evidence",
                                   "evidence":  "",
                                   "retake_hint":  {
                                                       "fridge_zone":  null,
                                                       "frame_region":  null
                                                   }
                               },
                               {
                                   "ingredient_id":  "onion",
                                   "status":  "not_seen",
                                   "reason":  "no_visible_evidence",
                                   "evidence":  "",
                                   "retake_hint":  {
                                                       "fridge_zone":  null,
                                                       "frame_region":  null
                                                   }
                               },
                               {
                                   "ingredient_id":  "egg",
                                   "status":  "not_seen",
                                   "reason":  "no_visible_evidence",
                                   "evidence":  "",
                                   "retake_hint":  {
                                                       "fridge_zone":  null,
                                                       "frame_region":  null
                                                   }
                               }
                           ]
}
```

**전체 판독 불가 · 어두움**

```json
{
    "photo_id":  "dark_example",
    "photo_quality":  "unreadable",
    "photo_issues":  [
                         {
                             "type":  "dark",
                             "fridge_zone":  null,
                             "frame_region":  "full_frame"
                         }
                     ],
    "ingredient_results":  [

                           ]
}
```

**F04-A · 대상 외 사진**

```json
{
    "photo_id":  "F04",
    "photo_quality":  "unreadable",
    "photo_issues":  [

                     ],
    "ingredient_results":  [

                           ]
}
```
