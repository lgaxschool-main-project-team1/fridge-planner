# R6 백엔드 안전·기록·재개 평가

#119의 백엔드 회귀 평가입니다. Backend checks와 Docker build and smoke test의 실행 요약에 JSON을 남깁니다.

| 지표 | 검증 대상 |
| --- | --- |
| 알레르기·성분 미확인 승인 위반 | R3 합성 검수 카탈로그의 등록 알레르기, 미확인 성분, 제품 근거 불일치 |
| 기록 중복·변경 | 기존 작업 재시도, 정정 작업 재시도, 접시 사진 정리 요청 중복 |
| 재개 수락 성공률 | 식사 확인, 접시 사진, 성분표 확인, 승인 요청의 MySQL 수락 |
| 재개 거절·재전송 | 같은 키 재사용, 같은 키에 다른 입력, 버전 충돌, 기한 초과 |
| Worker 재개 성공률 | B1에서 사진 대기, 사진 건너뛰기에서 맛봄 대기, 맛봄 저장, 미섭취 저장 |

저장소 루트에서 백엔드 가상환경을 활성화한 뒤 안전 평가를 실행합니다.

```sh
python tools/r6-backend-eval/run_eval.py safety
```

안전 지표는 R3 평가 도구의 기존 개발셋·시험셋 구분을 재사용합니다. 카탈로그 지문이 같은 실행끼리 비교합니다. 정식 Vision 고정 시험셋이나 실가구 결과는 #97과 #125에서 확인합니다.

MySQL 평가에는 마이그레이션 및 LangGraph 체크포인터 준비를 마친 **임시 MySQL**을 사용합니다. 아래 코드는 시험 데이터를 씁니다. Worker's Celery 태스크는 프로세스 안에서 호출하고 S3는 모의합니다.

```sh
export PYTHONPATH="$PWD/backend"
python infra/tests/mysql_smoke/job_resume.py > /tmp/oneeat-job-resume.log
python infra/tests/mysql_smoke/dinner_approval.py > /tmp/oneeat-dinner.log
python tools/r6-backend-eval/run_eval.py mysql \
  --resume-log /tmp/oneeat-job-resume.log --dinner-log /tmp/oneeat-dinner.log
```

평가 프로세스는 위반 또는 결과 누락 시 종료 코드 1을 반환합니다. CI 요약의 MySQL 평가는 `job_resume.py`와 `dinner_approval.py`를 집계합니다. 스모크가 검사 실패로 중간 종료해 결과 줄을 출력하지 못하면 해당 스모크는 `missing`으로 표시되며, 그 스모크의 부분 성공률은 계산할 수 없습니다. 앞선 MySQL 초기화, `jobs.py`, `running_recovery.py` 단계가 실패하면 이 집계 단계에 도달하지 않습니다.

CI는 스모크별 종료 코드와 결과 상태(정상 출력·누락·형식 오류)를 실행 요약에 남긴 뒤 실패 종료 코드를 반환합니다. 재개 성공률의 분모는 정상 응답으로 지정한 회귀 사례입니다. 고정된 거절 사례와 운영 작업의 성공률은 별도 지표입니다. AWS의 첫 추천 Tool 호출 횟수와 발표 양식 확정은 #119 후속 항목입니다.

## 발표용 표 내보내기

기존 명령의 모드 뒤에 `--format markdown`을 붙인다.
안전 평가 표에는 합성 카탈로그 해시와 개발·고정 시험셋의 분모를 넣는다.
MySQL 표는 격리 환경의 재개와 기록 검증을 구분한다. 0건인 지표의 위반 수와 누락된 실행은 미측정으로 표시한다. 기록 재전송은 실제 DB 행 수가 아닌 검사 사례 수로 표시한다.
실제 고객 환경과 Vision 평가 수치는 이 도구에서 산출하지 않는다.

```bash
python tools/r6-backend-eval/run_eval.py safety --format markdown
python tools/r6-backend-eval/run_eval.py mysql --resume-log /tmp/oneeat-job-resume.log --dinner-log /tmp/oneeat-dinner.log --format markdown
```
