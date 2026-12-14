# 냉장고 Vision 출력 계약 — R1·R2·R3·R6 합의안 (2026-11-24)

> 기준: 2026-11-26 기획서 표 2·그래프 A, [04_서비스설계](../04_서비스설계.md) 2절·6-3절. 합의 참여: R1(출력·평가), R2(분기), R3(presence 수신), R6(검증·저장).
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
- **포장 치즈 과확정 방어(#322·#97):** 치즈·슬라이스치즈의 존재는 부모 답변으로 확인한다. 모델이 이 대상에 반환한 `confirmed`는 Worker가 `uncertain / ambiguous_item`으로 낮추고 대상별 `retake_hint`를 비운다. 모델이 이미 `uncertain` 또는 `not_seen`이면 상태와 사유를 유지한다. 사진 전체 품질에 따른 재촬영 규칙과 최종 성분표·알레르기 검사는 계속 적용한다.
- 스키마 실패 시 Vision 1회 재호출 후에도 실패하면 오류로 기록하고 R2가 재촬영·질문으로 처리한다(제안). 이 재호출은 부모 재촬영 횟수에 넣지 않는다.
- **보완(제안, PR #40 리뷰 반영, R6 확인 필요):** `photo_issues[].type`과 `photo_issues[]`의 `fridge_zone`·`frame_region`도 2절 enum만 허용한다.
- **보완(제안, PR #40 R6 리뷰 반영, R1·R4 확인 필요):** `evidence`는 부모 화면에 노출하지 않는다(평가·오류 분석 전용). 신선도 금지어가 화면에 그대로 나가는 경로를 막기 위해서이며, 부모 화면 문구는 `status`·`reason`·`retake_hint`로 R4가 만든다.

## 5. R2 분기 규칙 (제안)

- `unreadable` → `full_frame` 재촬영 요청.
- `photo_issues`가 있고 해당 재료가 `uncertain`/`not_seen`이면 재촬영 우선, 없으면 한 탭 질문.
- `uncertain` + 힌트 있음 → 해당 칸 재촬영. `not_seen` + 사진 이슈 없음 → 한 탭 질문.
- 재촬영·질문 합산 최대 2회. 이후 남은 항목은 한 탭 확인을 유지하며 "없음"으로 확정하지 않는다. A8은 모든 재료의 presence가 true/false일 때만 시작한다.

**R2 보완 (제안, PR #40 리뷰 반영 — R1·R3·R6 확인 필요)**

위 규칙 중 같은 재료에 두 규칙이 겹치거나 비어 있는 경우를 아래처럼 정한다.

1. **우선순위:** 위에서부터 처음 맞는 규칙 하나만 적용한다.

   | 순서 | 조건 | 처리 |
   | --- | --- | --- |
   | 0 | Tool이 `vision_unavailable`(미설정·동의 불일치·조회 실패·공급자 장애·형식 오류 2회), 또는 합산 횟수(재촬영+상한 이전 사진 질문)를 한 번이라도 쓴 뒤의 `photo_unavailable` | 재촬영 없이 최종 한 탭 질문(합산 미포함, `reason` 표시, #244 R2 결정). 합산 2회를 이미 쓴 뒤에 나와도 `reason`을 싣는다 |
   | 1 | `photo_quality: "unreadable"` | `full_frame` 재촬영 |
   | 2 | `uncertain` + `retake_hint` 있음 | 힌트의 칸·영역 재촬영 |
   | 3 | `photo_issues`가 있고 해당 재료가 `uncertain`·`not_seen` | 이슈 영역 재촬영 |
   | 4 | 그 밖의 `uncertain`·`not_seen`(힌트·이슈 모두 없음 포함) | 한 탭 질문 (기본값) |

   재료 위치 근거(힌트)가 있으면 그 칸을 먼저 안내한다(2026-11-24 R6 리뷰 제안 채택). 한 사진에서 재촬영 대상과 질문 대상이 함께 나오면 재촬영을 먼저 하고, 다시 받은 결과로 분기한다.
2. **상한 이후 한 탭 확인은 합산에서 제외한다.** 합산 2회는 재촬영과 상한 이전의 질문만 센다. 상한에 도달하면 남은 재료를 한 번의 `confirm_ingredients`로 묻고, 이 확인은 횟수에 넣지 않는다. 안 보이는 재료를 한 탭 확인 없이 '없음'으로 확정할 수 없기 때문이다(02 도메인규칙 1절 2번).
3. **남은 재료의 범위:** 상한 이후 한 탭 확인 대상은 `presence`가 `true`/`false`로 정해지지 않은 **모든 요청 재료**다. 마지막 사진이 `unreadable`이라 `ingredient_results`가 비어 있으면 요청 재료 전체가 대상이다.
4. **'모르겠어요'와 "이 재료 없이 추천받기"(R3 답, 제안):** 한 탭은 있어요/없어요만 받는다. '모르겠어요'는 현재 사진의 `retake_hint`로 확인 위치를 안내하는 버튼이며, 부모가 보고 고른 답으로 `presence`를 확정한다. 바로 확인하기 어려우면 "이 재료 없이 추천받기"로 A7에서 그 재료 없는 메뉴를 찾고, 그 재료는 장보기에 넣지 않는다. 상세는 [작업 상태 계약](state.md) 6절.

## 6. 담당

| 담당 | 할 일 |
| --- | --- |
| R1 | 프롬프트·JSON 예시 갱신, 정답표 `reason` 열 추가, F02·F03 기대값 정리 |
| R6 | Pydantic 스키마·enum 검증, DB 저장 필드, 재호출 1회 처리 |
| R2 | state.md 6절 반영, 분기 규칙 구현, R3 presence 변환 |
| R4 | 칸·영역별 재촬영 문구(예: `produce_drawer` → "야채칸을 다시 찍어 주세요") |
