# R1 Vision 작업 현황

현재 작업 순서와 완료 기준은 [R1 비전 AI 로드맵](roadmap.md)에서 확인한다.

2026-11-25 기준. 기획 범위는 [원잇 프로젝트 기획서](../planning-review/프로젝트_기획서_1호선_원잇.pdf)의 표 2와 그래프 A~C를 따른다.

| 산출물 | 상태 |
| --- | --- |
| [냉장고 프롬프트와 평가 예시](fridge_vision_prompt.md) | 선택 메뉴의 필요 재료 4~6개를 사진에서 판정한다. F02·F03의 JSON과 재료별 기대값은 촬영 전 초안이다. |
| [식후 접시 Vision 초안](plate_vision.md) | 남은 상태, 달력용 자르기 후보, 부모 맛봄 확인 흐름과 합성 예시를 작성했다. 실제 사진 및 라벨 수집이 남아 있다. |
| [기관 식단표 Vision 초안](meal_plan_vision.md) | 연·월, 날짜·끼니·메뉴 및 셀 판독 상태를 정의했다. 개발용 후보 5종의 259행을 전사했고 R5 원본 대조와 정답 확정이 남아 있다. |

## 냉장고 연동 상태

R1 연동 초안과 JSON 예시는 [팀 계약](../contracts/fridge_vision.md) 및 그래프 A의 ok / unreadable, photo_issues, 두 필드 retake_hint 형태에 맞췄다. confirmed는 R3에 presence: true로 전달하고, uncertain과 not_seen은 presence: null과 presence_reason을 사용한다. 전체 판독 불가 응답의 재료 배열은 비운다.

대상 외 사진과 국소 반사의 전용 이슈 코드, evidence 빈 문자열 처리 및 서버 검증 규칙은 R2·R6 확인이 남아 있다.


## 평가 준비

- F02는 두부·치즈 후보에 `uncertain / label_unreadable`을 기대한다.
- F03은 보이는 당근을 `confirmed / appearance_distinct`로, 사진 근거가 없는 두부를 `not_seen / no_visible_evidence`와 힌트 없음으로 기록한다. 오른쪽 아래 잘림은 사진 이슈로 기록한다.
- 냉장고 24개 스모크 슬롯은 수집 계획이다. 공개 원본과 직접 촬영 자료 확보, 정답 교차 검수, 실제 Vision 호출과 독립 시험셋 성능 측정이 남아 있다.
- 식단표 259행은 전사 초안이다. R5와 메뉴명, 날짜·끼니 연결, 알레르기 표기와 병합 영역을 대조한다.
