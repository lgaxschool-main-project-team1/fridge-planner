# R1 비전 AI 실행 체크리스트

완료한 항목에 체크합니다. 실습과 검수 결과는 아래 표에 기록합니다. [R1 로드맵](roadmap.md)

## 1. 사진 없이 시작하기

- [x] **F02 예상 답을 적습니다.** 라벨이 흐린 두부·치즈 후보 각각을 판단 어려움(`uncertain`)으로 기록하고, 라벨을 읽기 어렵다는 근거를 적습니다.
- [x] **F03 예상 답을 적습니다.** 당근은 사진에서 보이면 `confirmed`, 두부는 보이는 근거가 없으면 `not_seen`으로 기록합니다. 아래 첫 실습표에 적고 촬영 전 초안으로 표시합니다. [F02·F03 상세 예시](fridge_vision_prompt.md)
- [x] **R5와 식단표 원본 한 장을 먼저 대조합니다.** 기존 전사 초안 5종·259행에서 원본을 확인할 수 있는 한 장을 골라 날짜, 끼니, 메뉴 원문, 알레르기 표기, 병합된 칸을 확인합니다. 확인한 행 수와 수정 내용을 아래 검수표에 적습니다.
- [x] M2~M5 원본을 R1에서 사전 대조했습니다. M2 40행을 포함해 총 217행입니다.
- [x] M2~M5 217행의 교차 검수 결과를 기록했습니다. 일치 216행, 수정 1행, 판독 보류 0행입니다. [이슈 #197 검수 결과](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/197#issuecomment-7338165551)

## 2. 냉장고 사진으로 첫 모델 실습하기

- [x] F02-A와 F03-A 개발용 사진의 출처와 이용 조건을 확인하고 등록했습니다.
- [x] F02-A와 F03-A 사진을 보고 재료별 정답과 근거를 확정했습니다.
- [x] F01-A·B 개발용 실제 호출 2건을 확인했습니다. 두 응답 모두 출력 계약을 통과했습니다. [개발 호출 기록 #244](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/244)
- [ ] F02-A·F03-A의 실제 모델 호출을 진행하고, 사람이 정한 답과 모델 답의 차이를 실습표에 기록합니다. [호출 연동 #97](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/97)
- [x] F01-A·B 원본 응답 위치를 R6와 확인했습니다. 모델은 `gpt-6-luna`, 추론은 `medium`입니다. R6 로컬 실행 폴더 `oneeat-f01-results-y83v780y/`에 `F01-A.raw.json`, `F01-B.raw.json`, `run.json`이 있습니다. R1 한국어 프롬프트를 사용했으며 전달본 해시는 공유 대기입니다. [R6 보관 기록](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/171#issuecomment-7398276137) · [실행 기록 #97](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/97)
- [ ] F02-A·F03-A 실제 호출 후 원본 응답 JSON 위치와 모델·프롬프트 버전을 기록합니다.

## 3. 접시·식단표 정답 만들기

- [x] 도전 채소 접시 사례 P01-C04를 등록했습니다. 잎채소의 처음 제공 상태, 식후 판정과 달력용 영역을 기록했습니다. [사진 출처](https://www.mdpi.com/2076-3417/16/11/5465)
- [x] 접시 상태 네 가지를 예비 사례로 확인했습니다. `unchanged`, `reduced`, `almost_none`, `indeterminate`를 대조하고, 대상 접시를 특정할 수 없을 때 자르기 영역이 `null`인 규칙을 확인했습니다. [접시 판정 예시](plate_vision.md)
- [x] M2~M5 217행을 개발용 정답 `M2-M5-dev-v1`로 확정했습니다. [검수 결과 #197](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/197#issuecomment-7338165551)
- [x] T-M02 JPEG 실제 응답을 확정 정답표 `T-M02-test-v1`과 비교했습니다. 두 입력 모두 날짜·끼니는 78/78입니다. 메뉴명·순서는 밝기 0.9배 JPEG 53/78(67.95%), 무조정 JPEG 재호출 성공 응답 52/78(66.67%)입니다. [무조정 채점 #97](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/97#issuecomment-7372538612) [R1 채점 결과 #97](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/97#issuecomment-7370881704)
- [ ] 모델 호출 후 접시 상태·자르기와 식단표 날짜·칸 판독 결과를 정답과 비교합니다.

## 4. 최종 평가 남기기

- [x] R5와 자료를 프롬프트 수정에 쓸 연습용과 최종 시험용으로 나눕니다. 최종 시험용 사진은 프롬프트를 고치는 데 사용하지 않습니다.
- [ ] 모델·프롬프트 버전을 고정하고, R5의 정답 또는 채점에 맞춰 판독 결과를 비교합니다. R6와 자동 집계 항목을 확인합니다.
- [ ] 기능별 시험 표본 수, 지표, 대표 실패 사례를 정리합니다. 냉장고는 재료 판정과 재촬영 지표, 접시는 상태 정확도, 식단표는 날짜·칸 정확도를 남깁니다. 진행 업데이트에는 검수 사진·행 수, 실제 모델 호출 건수, 평가 결과 링크를 적습니다. [평가 계획](roadmap.md#사진을-확보한-뒤)

## 기록 양식

**냉장고 첫 실습**

| 사진 ID / 재료 | 기대 답과 근거 | 실제 모델 답 | 차이 또는 다음 수정 |
| --- | --- | --- | --- |
| F01-A·B / 재료 9건 | 원본 대조 및 모의 채점 완료. F01-B 두부는 R5 확인 후 `not_seen`, 토마토는 사람 초안에서 `uncertain`. | `gpt-6-luna` 실제 개발 호출 2건, 출력 계약 모두 통과. F01-B 토마토는 `not_seen`. | 토마토 판정은 `uncertain`에서 `not_seen`으로 달랐고, 두 판정 모두 부모 확인으로 이어집니다. [#244 검증 기록](https://github.com/lgaxschool-main-project-team1/fridge-planner/pull/244) |
| F02-C01 / 두부 후보 | 외형 모호 · ambiguous_item 초안 | 호출 전 | 출처·이용 범위 확인 |
| F02-A / 재료 4건 | 개발용 사진·정답 확정. 치즈 label_unreadable 사례 | 호출 전 | 실제 모델 호출 |
| F03-A / 재료 4건 | 개발용 사진·정답 확정 | 호출 전 | 실제 모델 호출 |

모델·프롬프트 버전과 원본 JSON 위치를 표와 함께 보관합니다.

**식단표 원본 검수**

| 양식 ID / 원본 페이지 | 확인한 행 수 | 발견한 차이와 수정 내용 | R5 확인 여부 |
| --- | --- | --- | --- |
| M1 / 원본 1장 | 42 | 개발용 정답 40행 확정, 판독 보류 2행 | R5 요청 대리 검수 기록 |
| M2~M5 / 원본 4장 | 217 | R1 원본 대조 완료. M4 d19-lunch 원문 표기 1행 정정. | 교차 검수 완료. 개발용 정답 M2-M5-dev-v1 확정. |
