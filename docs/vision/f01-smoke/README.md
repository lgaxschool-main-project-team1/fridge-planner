# F01 냉장고 Vision 첫 실습

이슈 #97의 테스트 환경에서 같은 냉장고 사진과 서로 다른 재료 목록으로 F01-A·B를 각 한 번 실행한다.

1. `f01_smoke_inputs.json`의 사진·프롬프트 경로는 이 폴더 기준이다. 입력의 SHA-256과 실제 파일을 대조한다. 프롬프트는 줄바꿈을 LF로 통일한 바이트의 해시다.
2. 사진과 각 요청의 `input`을 모델에 전달한다. 지침은 [냉장고 프롬프트](../fridge_vision_prompt.md)의 `### Vision 프롬프트` 제목부터 `### R2·R3 연동과 평가` 제목 직전까지 사용한다. 이 범위에는 JSON 필드와 영역 규칙이 포함된다. 모델 ID, 실제 전달한 지침과 검증 전 원본 응답 JSON을 기록한다.
3. 채점용 JSONL에 요청별로 한 줄씩 작성한다. 각 줄은 `request_id`와 파싱한 Vision 출력 객체인 `response`를 담는다. 사진 ID는 두 요청 모두 `F01`이다.
4. 이 폴더에서 다음 명령으로 사람 판정 초안과 비교한다.

```sh
python score_fridge_models.py f01_responses.jsonl --smoke-draft F01-A --smoke-draft F01-B
```

사람 판정 초안은 9건이다. 우유 1건은 라벨 근거로 확정, 토마토 2건은 가림으로 판단 보류, 나머지 6건은 사진 근거 미확인이다. `draft_smoke` 결과는 실습용이다. [12/3의 F01-A·B 호출](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/97)은 문서 해시 `066e5bbce013d9727a4bc69d27d77869400d0ec8b07c7bed7264192e23cd575e`에 해당하는 이전 지침으로 실행했다. 현재 매니페스트 해시는 재실행에 사용할 지침을 가리킨다.

F01-B 두부의 현재 판정은 `not_seen / no_visible_evidence` 초안이다. 아래쪽 선반의 흰 비닐 포장 물체가 두부 후보로 볼 만한지 R5와 원본 사진을 다시 대조하고, `uncertain / ambiguous_item` 적용 여부를 정한 뒤 판정을 확정한다.

사진은 Cosoleto가 공개한 퍼블릭 도메인 원본이다. [Wikimedia Commons 원본과 이용 조건](https://commons.wikimedia.org/wiki/File:Inside_domestic_refrigerator.JPG)
