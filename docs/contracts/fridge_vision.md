# 냉장고 Vision 출력 계약 — R1·R2·R3·R6 합의안 (2026-11-24)

> 기준: 2026-11-24 기획서 표 2·그래프 A, [04_서비스설계](../04_서비스설계.md) 2절·6-3절. 합의 참여: R1(출력·평가), R2(분기), R3(presence 수신), R6(검증·저장).
> 표기: **확정**(팀 합의) / **제안**(구현 시 세부값 확인).
> 그래프 A의 A6(품질 검사·인식) 출력과 그 뒤 대기(`submit_fridge_image`·`confirm_ingredients`)는 [작업 상태 계약](state.md) 6절을 함께 따른다.

## 1. 확정 사항

1. 재료별 상태는 `confirmed / uncertain / not_seen` 3개다. 기존 `ambiguous`는 `uncertain`, `unverified`는 `not_seen`으로 바꾼다.
2. `not_seen`은 "사진에서 근거를 못 찾음"이며 "없음"이 아니다. 실제 유무는 부모가 있어요/없어요 한 탭으로 확인한다.
3. 사진 전체 판독 불가면 `photo_quality: "unreadable"`, `ingredient_results: []`. 재료 판정을 내지 않는다.
4. Vision은 문제와 영역만 반환한다. 재촬영·질문 여부는 R2(감독)가 정한다.
5. `retake_hint`는 `fridge_zone`과 `frame_region` 두 필드다. 재료 위치 근거가 없으면 둘 다 `null`이다. 잘린 위치는 `photo_issues`에만 기록한다(F03: 오른쪽 아래 잘림 → 두부 `not_seen`, 힌트 `null`).
6. `reason`은 1개만 반환한다. 코드마다 속하는 상태는 하나다.
7. `evidence`는 보이는 모양·색·글자만 쓴다. 신선도·상태 표현은 금지한다. 채점에 쓰지 않는다.
8. R3 전달: `confirmed → presence: true`, `uncertain·not_seen → presence: null`, `presence_reason = reason`.
9. 평가: 정답이 unreadable인 사진은 재료 F1에서 빼고 별도 집계한다. reason 일치율은 오류 분석용 보조 지표다.
10. 용어는 "부모"로 통일한다.

## 2. 코드표 (확정)

| status | reason (우선순위 순) |
| --- | --- |
| confirmed | `label_readable`, `appearance_distinct` |
| uncertain | `partially_occluded` > `region_unclear` > `label_unreadable` > `ambiguous_item` |
| not_seen | `no_visible_evidence` |

| 필드 | 허용값 |
| --- | --- |
| `fridge_zone` | `upper_shelf`, `middle_shelf`, `lower_shelf`, `produce_drawer`, `door_shelf`, `freezer`, `null` |
| `frame_region` | `upper_left`, `upper_right`, `lower_left`, `lower_right`, `full_frame`, `null` |
| `photo_quality` | `ok`, `unreadable` (`ok` 이름은 제안) |
| `photo_issues[].type` | `cropped`, `blur`, `dark`, `occluded` (기획서 표 2 재촬영 조건 기준, 이름은 제안) |

## 3. 출력 예시

```json
{
  "photo_id": "img_123",
  "photo_quality": "ok",
  "photo_issues": [
    {"type": "cropped", "fridge_zone": null, "frame_region": "lower_right"}
  ],
  "ingredient_results": [
    {"ingredient_id": "tofu", "status": "not_seen", "reason": "no_visible_evidence",
     "evidence": "요청 재료로 볼 만한 물체가 보이지 않음",
     "retake_hint": {"fridge_zone": null, "frame_region": null}},
    {"ingredient_id": "broccoli", "status": "uncertain", "reason": "partially_occluded",
     "evidence": "초록색 채소 일부가 우유팩 뒤에 가려짐",
     "retake_hint": {"fridge_zone": "produce_drawer", "frame_region": null}},
    {"ingredient_id": "egg", "status": "confirmed", "reason": "appearance_distinct",
     "evidence": "도어 칸에 흰 달걀 여러 개",
     "retake_hint": {"fridge_zone": null, "frame_region": null}}
  ]
}
```

## 4. R6 검증 규칙 (제안)

- `status`, `reason`, `fridge_zone`, `frame_region`, `photo_quality`는 위 enum만 허용한다.
- `reason`이 `status`의 코드표에 없으면 거부한다.
- `unreadable`이면 `ingredient_results`는 빈 배열이어야 한다.
- `ok`이면 요청한 재료 ID가 각각 정확히 1번 있어야 한다. 누락·중복·요청 외 ID는 거부한다.
- `not_seen`이면 `retake_hint`의 두 필드는 모두 `null`이어야 한다.
- `confirmed`는 힌트 둘 다 `null`을 권장한다(재촬영 대상 아님).
- `evidence`는 문자열·길이 제한(예: 80자). 신선도 금지어는 거부 대신 경고 로그(제안).
- 스키마 실패 시 Vision 1회 재호출 후에도 실패하면 오류로 기록하고 R2가 재촬영·질문으로 처리한다(제안). 이 재호출은 부모 재촬영 횟수에 넣지 않는다.

## 5. R2 분기 규칙 (제안)

- `unreadable` → `full_frame` 재촬영 요청.
- `photo_issues`가 있고 해당 재료가 `uncertain`/`not_seen`이면 재촬영 우선, 없으면 한 탭 질문.
- `uncertain` + 힌트 있음 → 해당 칸 재촬영. `not_seen` + 사진 이슈 없음 → 한 탭 질문.
- 재촬영·질문 합산 최대 2회. 이후 남은 항목은 한 탭 확인을 유지하며 "없음"으로 확정하지 않는다. A8은 모든 재료의 presence가 true/false일 때만 시작한다.

## 6. 담당

| 담당 | 할 일 |
| --- | --- |
| R1 | 프롬프트·JSON 예시 갱신, 정답표 `reason` 열 추가, F02·F03 기대값 정리 |
| R6 | Pydantic 스키마·enum 검증, DB 저장 필드, 재호출 1회 처리 |
| R2 | state.md 6절 반영, 분기 규칙 구현, R3 presence 변환 |
| R4 | 칸·영역별 재촬영 문구(예: `produce_drawer` → "야채칸을 다시 찍어 주세요") |
