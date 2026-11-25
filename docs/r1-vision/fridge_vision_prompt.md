# 냉장고 Vision 프롬프트와 평가 예시

R1 평가 작업본이다. 연동에는 [팀 냉장고 Vision 계약](../contracts/fridge_vision.md)을 참조한다. 아래 JSON은 R1 작업본의 형식이며, 두 문서의 차이는 [R1 작업 현황](README.md)에 정리했다.

## 선택 메뉴 냉장고 입출력 계약

입력은 사진 한 장, `menu_id`, 고유한 `ingredient_id`와 이름이 있는 `required_ingredients` 4~6개다.

### Vision 프롬프트

사진 품질을 먼저 판정한다. 요청 목록은 확인할 대상이며 사진 근거로 사용하지 않는다. `readable` 또는 `partial`이면 요청 ID마다 결과를 한 건씩 반환한다. 사진에서 재료를 식별할 수 있으면 `confirmed`, 대상일 가능성을 뒷받침하는 단서가 있지만 구별하기 어려우면 `uncertain`, 연결할 근거가 없으면 `not_seen`이다. 사진 자체가 `unreadable`이면 `ingredient_results: []`로 반환한다.

각 재료의 `reason`은 코드 하나다. 아래 표에서 같은 상태의 코드가 여러 개 해당하면 앞쪽 코드를 택한다. `evidence`에는 사진에서 보이는 모양·색·글자만 짧게 적는다. 신선도, 부패, 소비기한, 섭취 안전을 추정하거나 서술하지 않는다. `not_seen`의 `evidence`는 `null`이다. 결과는 JSON 객체 하나로 반환한다.

| 상태 | reason 우선순위 | 판정 근거 |
|---|---|---|
| `confirmed` | `label_readable > appearance_distinct` | 읽을 수 있는 품목명 또는 구별되는 외형 |
| `uncertain` | `partially_occluded > region_unclear > label_unreadable > ambiguous_item` | 일부 가림, 국소 흐림·어두움·반사, 읽을 수 없는 라벨, 유사 품목 간 모호함 순서 |
| `not_seen` | `no_visible_evidence` | 요청 재료에 연결할 사진 근거 없음 |

각 재료별 reason 코드는 표에 적힌 상태 하나에만 속한다. 다른 상태에 같은 코드를 사용하면 계약 위반이다. 예를 들어 region_unclear는 uncertain 전용이다. 사진 수준 reason_code는 별도이며 R3의 presence_reason에는 재료별 reason만 보존한다.

| presence_reason | 확인 경로 |
|---|---|
| `partially_occluded`, `region_unclear`, `label_unreadable` | 재촬영 후보. 가림 제거, 국소 화질 개선, 라벨이 보이는 구도로 해결할 수 있는지 확인한다. |
| `ambiguous_item`, `no_visible_evidence` | 부모 질문 후보. 품목 또는 유무를 확인한다. |
| `label_readable`, `appearance_distinct` | confirmed 전용이다. 미확인 재료의 presence_reason으로 전달하지 않는다. |

R3는 presence_reason 코드만으로 확인 경로를 구분할 수 있다. R2가 사진 이슈, 재촬영 가능 여부와 부모의 답변 가능 여부를 보고 최종 동작을 선택한다. 재촬영 후보라도 촬영으로 해결하기 어렵거나 부모가 바로 답할 수 있으면 질문으로 처리할 수 있다.


### JSON 필드와 영역

- `photo_quality`는 `readable / partial / unreadable` 중 하나다. 선명한 빈 냉장고는 `readable`이다. 일부 내부가 판독되면 `partial`, 전체 판독이 불가하거나 대상 외 사진이면 `unreadable`이다.
- `ingredient_results[]`의 필드는 `ingredient_id`, `status`, `reason`, `evidence`, `retake_hint`다. 식별이 모호한 재료의 위치를 사진 근거로 특정할 수 있으면 힌트를 기록한다. `confirmed`와 `not_seen`의 재료 힌트는 `null`이다.
- `image_issues[]`의 필드는 `reason_code`, `retake_hint`, `blur_type`이다. 사유 코드는 `blur / dark / glare / cropped / occluded / not_target`이다. `readable`이면 빈 배열, `partial`·`unreadable`이면 한 건 이상 반환한다. 대상 외 입력은 `not_target` 한 건이며 `retake_hint`와 `blur_type`은 `null`이다. `blur_type`은 구분할 수 있는 흐림에 한해 `motion / out_of_focus`를 사용하고 그 외에는 `null`이다.
- `retake_hint`는 `null` 또는 두 필드를 모두 가진 객체다. 한쪽만 알면 다른 쪽은 `null`이다. 둘 다 모르면 객체 대신 `null`을 반환한다.

| 힌트 필드 | 허용값 |
|---|---|
| `fridge_zone` | `upper_shelf`, `middle_shelf`, `lower_shelf`, `produce_drawer`, `door_shelf`, `freezer`, `null` |
| `frame_region` | `upper_left`, `upper_right`, `lower_left`, `lower_right`, `full_frame`, `null` |

선반과 사진 영역은 독립적으로 기록한다. 가운데 선반이 사진 왼쪽 위에 보이면 각각 `middle_shelf`, `upper_left`다. 사진 사분면을 특정할 수 없는 경우 해당 필드는 `null`이다. 오른쪽 아래가 잘려도 두부가 거기에 있다는 근거가 없으면 두부는 `not_seen`이고 재료 힌트는 `null`이다. 잘린 위치는 사진 이슈에 기록한다.

### R2·R3 연동과 평가

Vision은 문제와 영역을 반환하고 R2가 재촬영 여부를 결정한다. R2는 전체 판독 불가를 `full_frame` 재촬영으로 처리한다. R3 전달값은 `confirmed → presence: true`, `uncertain / not_seen → presence: null`이다. 미확인 시 Vision의 `reason`을 `presence_reason`에 보존한다. 전체 판독 불가에서는 재료별 판정과 R3 재료 전달값을 만들지 않는다. 재고 유무 확인이 필요하면 부모에게 묻는다.

평가에서 정답이 `unreadable`인 사진은 재료 F1에서 제외하고 별도 집계한다. 판독 가능한 정답 사진을 모델이 `unreadable`로 반환한 경우 평가 대상에서 자동 제외하지 않는다. `reason`은 정답표와 동일한 코드로 기록하며 일치율은 오류 분석용 보조 지표다. `evidence`는 채점에 사용하지 않는다.

### JSON 예시

**F02-A · 라벨을 읽기 어려운 식품**

```json
{
  "photo_quality": "readable",
  "ingredient_results": [
    {
      "ingredient_id": "tofu",
      "status": "uncertain",
      "reason": "label_unreadable",
      "evidence": "투명 포장 안에 흰색 직사각형 식품",
      "retake_hint": null
    },
    {
      "ingredient_id": "cheese",
      "status": "uncertain",
      "reason": "label_unreadable",
      "evidence": "투명 포장 안에 흰색 직사각형 식품",
      "retake_hint": null
    },
    {
      "ingredient_id": "onion",
      "status": "not_seen",
      "reason": "no_visible_evidence",
      "evidence": null,
      "retake_hint": null
    },
    {
      "ingredient_id": "egg",
      "status": "not_seen",
      "reason": "no_visible_evidence",
      "evidence": null,
      "retake_hint": null
    }
  ],
  "image_issues": []
}
```

**F03-A · 오른쪽 아래 잘림**

```json
{
  "photo_quality": "partial",
  "ingredient_results": [
    {
      "ingredient_id": "carrot",
      "status": "confirmed",
      "reason": "appearance_distinct",
      "evidence": "주황색의 길고 끝이 가는 몸통",
      "retake_hint": null
    },
    {
      "ingredient_id": "tofu",
      "status": "not_seen",
      "reason": "no_visible_evidence",
      "evidence": null,
      "retake_hint": null
    },
    {
      "ingredient_id": "onion",
      "status": "not_seen",
      "reason": "no_visible_evidence",
      "evidence": null,
      "retake_hint": null
    },
    {
      "ingredient_id": "egg",
      "status": "not_seen",
      "reason": "no_visible_evidence",
      "evidence": null,
      "retake_hint": null
    }
  ],
  "image_issues": [
    {
      "reason_code": "cropped",
      "retake_hint": {
        "fridge_zone": null,
        "frame_region": "lower_right"
      },
      "blur_type": null
    }
  ]
}
```

**전체 판독 불가 · 어두움**

```json
{
  "photo_quality": "unreadable",
  "ingredient_results": [],
  "image_issues": [
    {
      "reason_code": "dark",
      "retake_hint": {
        "fridge_zone": null,
        "frame_region": "full_frame"
      },
      "blur_type": null
    }
  ]
}
```

**F04-A · 대상 외 사진**

```json
{
  "photo_quality": "unreadable",
  "ingredient_results": [],
  "image_issues": [
    {
      "reason_code": "not_target",
      "retake_hint": null,
      "blur_type": null
    }
  ]
}
```
