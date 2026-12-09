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
