# R2 A6 감독 AI 비교

#328에서 PM이 요청한 비교 도구입니다. 같은 Vision 응답을 **규칙만 쓰는 A6**와 **감독 AI A6**에 넣고, 실제 A5~A6 노드(`add_fridge_check_nodes`)를 끝까지 돌려 결과를 비교합니다.

| 지표 | 뜻 |
| --- | --- |
| 재촬영 횟수 | 첫 사진 뒤 다시 찍은 횟수 |
| 부모 질문 수·질문한 재료 수 | `confirm_ingredients` 횟수와 물어본 재료 수 |
| AI 호출·규칙과 다른 선택 | 선택지가 있었던 판단 지점 수와 AI가 규칙과 다르게 고른 수 |
| 규칙으로 돌아간 횟수 | 타임아웃·429·형식 오류·목록 밖 답 등으로 규칙 판단을 쓴 수와 사유 |
| 지연 | AI 호출의 중앙값·최대(ms) |
| 규칙 위반 | 재촬영 상한 초과, 부모 답 없이 '없음' 확정, 미종료. 1건이라도 있으면 종료 코드 1 |

부모는 모든 질문에 사례의 `parent_present` 값(기본값 있음)으로 답합니다.

## 실행

저장소 루트에서 백엔드 가상환경으로 실행합니다.

```sh
# 네트워크 없이 흐름 점검: 항상 질문 / 항상 재촬영을 고르는 가상 감독
python tools/r2-supervisor-eval/run_eval.py --ai stub-ask --format markdown
python tools/r2-supervisor-eval/run_eval.py --ai stub-retake --format markdown

# 실제 호출: Agent Worker처럼 스위치·모델·키 파일이 있는 곳에서
ONEEAT_SUPERVISOR_AI=on ONEEAT_SUPERVISOR_AI_MODEL=gpt-6-luna \
ONEEAT_FRIDGE_VISION_KEY_FILE=/run/secrets/openai_api_key \
python tools/r2-supervisor-eval/run_eval.py --ai live --format markdown
```

`--ai live`는 스위치·모델·키가 하나라도 없으면 종료 코드 2로 멈춥니다. 키는 출력하지 않습니다. AI에는 재료 이름·상태·사유·위치 힌트·사진 이슈 종류·남은 횟수만 보냅니다.

## 사례

- `cases.jsonl`은 **합성 개발 사례**(dev) 8개입니다. 고정 시험셋이 아니므로 발표 수치로 쓸 때는 그렇게 표시합니다.
- 한 줄에 한 사례이고, `photos`는 사진마다의 `quality`(선택)와 `vision`(냉장고 Vision 출력 계약 형식) 목록입니다. 마지막 항목이 반복됩니다.
- 실제 Vision 응답으로 만든 사례는 `--cases 파일.jsonl`로 넣습니다. 사진·가구 ID는 넣지 않습니다.

# R2 A7 감독 조율 비교 (`run_eval_a7.py`)

같은 R3 `suggest_alternatives` 결과(검사를 이미 통과한 대체 메뉴와 장보기안)를 실제 조율 코드(`alternative_coordinator.coordinate`)에 넣습니다. **스위치를 끈 R3 순서**와 **감독이 조율한 순서**를 비교하는 도구입니다. 12/18에 지훈님이 확인하기로 한 항목(#328)은 아래와 같습니다.

| 지표 | 뜻 |
| --- | --- |
| 맨 앞 선택지 변경 | 부모가 처음 보는 선택지가 R3 순서와 달라진 사례 수와, 그중 장보기가 맨 앞에 온 수 |
| 다시 고르기 | 감독이 계획에게 남은 메뉴 중에서 다시 고르게 한 사례 수 |
| R3 순서로 돌아간 횟수 | 실패·시간 초과·목록 밖 답으로 R3 순서를 쓴 횟수와 사유 |
| 지연 | 에이전트 단계별 중앙값·최대(ms) |
| 위반 | 선택지가 더해지거나 빠짐, 실패했는데 순서가 바뀜. 1건이라도 있으면 종료 코드 1 |

부모 선택 후 재개할 때 AI를 다시 부르지 않는지는 그래프 테스트(`test_alternative_coordinator.py`)에서 확인합니다.

```sh
# 네트워크 없이: 장보기 의견을 따르는 감독 / 계획안을 앞에 두는 감독 / 통합 단계 실패
python tools/r2-supervisor-eval/run_eval_a7.py --ai stub-shop --format markdown
python tools/r2-supervisor-eval/run_eval_a7.py --ai stub-menu --format markdown
python tools/r2-supervisor-eval/run_eval_a7.py --ai stub-fail --format markdown

# 실제 호출: Agent Worker처럼 스위치·모델·키 파일이 있는 곳에서
ONEEAT_A7_AI=on ONEEAT_A7_AI_MODEL=gpt-6-luna \
ONEEAT_FRIDGE_VISION_KEY_FILE=/run/secrets/openai_api_key \
python tools/r2-supervisor-eval/run_eval_a7.py --ai live --format markdown
```

- `--ai live`는 스위치·모델·키 중 하나라도 없으면 종료 코드 2로 멈춥니다.
- 표에는 ID 대신 메뉴 이름이 나옵니다.
- `cases_a7.jsonl`은 **합성 개발 사례** 8개입니다(E07·E08은 계획과 감독의 기준이 부딪히는 사례). 고정 시험셋이 아닙니다.

# R2 A3 계획·감독 순서 비교 (`run_eval_a3.py`)

같은 R3 `rank_menus` 결과(사전 검증을 통과한 후보, R3 순서)를 실제 A3 코드(`menu_planner.plan_order`)에 넣습니다. **스위치를 끈 R3 순서**와 **계획 정렬 → 감독 검토 → (필요 시) 1회 다시 정렬한 순서**를 비교합니다. 켤지 여부는 12/19 리허설에서 정하기로 했습니다(#328, 예정).

| 지표 | 뜻 |
| --- | --- |
| 맨 앞 메뉴 변경 | 부모가 처음 보는 메뉴가 R3 순서와 달라진 사례 수와, R3 순서 그대로인 사례 수 |
| 다시 정렬 | 감독이 계획에게 이유를 주고 다시 정렬하게 한 사례 수와, 그런데도 맨 앞 메뉴가 그대로인 사례 수(감독 의견이 반영되지 않음) |
| A3 전체 시간 | 부모가 TOP 3를 보기까지 기다리는 계획·감독 단계 합계의 중앙값·최대(ms), 상한 20초 |
| 맨 앞 확인 필요 | 맨 앞 메뉴가 승인 전 확인이 필요한 사례 수 |
| R3 순서로 돌아간 횟수 | 실패·시간 초과·순열이 아닌 답으로 R3 순서를 쓴 횟수와 사유 |
| 지연 | 에이전트 단계별 중앙값·최대(ms) |
| 위반 | 메뉴가 더해지거나 빠짐·후보 수정, 실패했는데 순서가 바뀜. 1건이라도 있으면 종료 코드 1 |

R3 `_score`도 점심·주간 식품군·채소를 이미 반영하므로 "R3 순서 그대로"가 많아도 정상 결과일 수 있습니다. 부모 선택 후 재개할 때 AI를 다시 부르지 않는지는 그래프 테스트(`test_menu_planner.py`)에서 확인합니다.

```sh
# 네트워크 없이: 가상 계획·감독 / 감독 단계 실패
python tools/r2-supervisor-eval/run_eval_a3.py --ai stub --format markdown
python tools/r2-supervisor-eval/run_eval_a3.py --ai stub-fail --format markdown

# 실제 호출: 스위치·모델·키 파일이 있는 곳에서
ONEEAT_PLANNER_AI=on ONEEAT_PLANNER_AI_MODEL=gpt-6-luna \
ONEEAT_FRIDGE_VISION_KEY_FILE=/run/secrets/openai_api_key \
python tools/r2-supervisor-eval/run_eval_a3.py --ai live --format markdown
```

- `cases_a3.jsonl`은 **합성 개발 사례** 8개입니다. 후보는 R3 후보 형식(`photo_targets`·`manual_ingredients`·`needs_confirmation`, 식품군 곡류·단백질·채소)을 따릅니다. 고정 시험셋이 아닙니다.
