# 원잇 (Fridge Planner)

원잇은 냉장고·접시·식단표 사진과 LangGraph 멀티 에이전트로 만 4\~8세 아이의 저녁 메뉴 결정과 채소 한 입 경험을 돕는 Flutter 모바일 서비스입니다. 핵심 기능은 급식 연계 저녁 추천, 주간 식품군 균형, 채소 한 입·접시 달력입니다. 기준은 [2026-11-26 팀 기획서(그래프 A 수정본)](docs/planning-review/프로젝트_기획서_1호선_원잇.pdf)입니다. 13쪽 그래프 A 수정 실행 흐름과 20쪽 개정 이력·팀 결정 사항, 21·22쪽 알레르기 데이터 적용 기준, 23쪽 NEIS 부모 확인 기준이 포함된 판입니다.
현재 구현 범위는 초기 백엔드·CI, 그래프 A 저녁 계획의 A1\~A9(`backend/app/graphs/graph_a.py`: 조회 → 메뉴 후보 → 부모 메뉴 선택 → 냉장고 사진·한 탭 재료 확인 → 없는 재료의 대체 메뉴/구매 의사 선택 → 분량·부족량·성분 재검사와 성분 확인 → 부모 승인), R3 계획·검증 Tool(`backend/app/planning/`), 작업 상태 조회 API입니다. A10 후속 연결(장보기·오븐)과 A4a 대체 상품, 그래프 B\~D는 미구현입니다. 성분표 증빙 조회(R6 `load_label_context`)와 실제 Tool 팩토리는 아직 연결 전입니다. 기획 범위와 구현 현황은 [프로젝트 현황](docs/03_프로젝트현황.md)을 참고하세요.
AWS 서울 리전에서 API·Agent·Front Nginx 자동 배포를 검증했습니다. Flutter 모바일 앱은 기본 프로젝트를 준비한 단계입니다.

## 로컬 실행

Docker와 Docker Compose가 설치된 환경에서 저장소 루트에서 실행합니다.

```sh
docker compose up --build --wait
```

- 상태 확인: http://localhost:8000/health
- API 문서: http://localhost:8000/docs
- 종료: `docker compose down`

현재 `/health`는 API 프로세스의 생존 여부만 확인합니다.
위 로컬 Compose는 API만 실행합니다. 클라우드에서는 MySQL·Redis TLS·Celery Worker의 인프라 테스트 작업을 검증했습니다. MySQL 작업 원장의 상태 조회 API(`GET /v1/households/{hid}/jobs/{job_id}`)는 구현했고, 저녁 계획 시작 API(`POST /v1/households/{hid}/dinner-plans`)와 Celery Worker의 작업 실행(MySQL 원장·체크포인트)을 구현했고, Worker는 그래프 이름으로 그래프 A를 실행합니다(`backend/app/graphs/registry.py`). 인증은 카카오 로그인(`POST /auth/kakao/challenge`, `POST /auth/kakao`)과 원잇 액세스 토큰 확인(`GET /me`)까지 구현했습니다. 작업 재개 API(`POST /v1/households/{hid}/jobs/{job_id}/responses`, #175)는 사용자 응답을 접수하고, Worker는 저장된 체크포인트에서 작업을 이어서 실행합니다.

### 로컬 API 요청 로그

가상 환경을 활성화하고 `backend/`에서 다음 명령으로 실행하면 4xx 추적 로그와 요청 ID를 확인할 수 있습니다.

```bash
python -m uvicorn app.api.main:app --log-config logging.json
```

## 백엔드 폴더 구조

| 경로 | 맡는 일 | 담당 |
| --- | --- | --- |
| `backend/app/api/` | FastAPI 앱 조립(`main.py`), 인증(`auth.py`), 작업 조회·저녁 계획 시작(`jobs.py`), 공통 오류(`errors.py`), 요청 ID(`request_context.py`) | R6 |
| `backend/app/api/households/` | 가구·구성원 철회, 동의, 가족 조건 프로필, 초대 발급·수락, 사진 업로드·조회·삭제 라우터 | R6 |
| `backend/app/auth/` | 카카오 ID 토큰 검증, 원잇 액세스 토큰, 로그인 nonce·가구 멤버십 조회 | R6 |
| `backend/app/db/` | MySQL 연결(TLS), LangGraph 체크포인트, `Idempotency-Key` 기록(`idempotency.py`) | R6 |
| `backend/app/db/households/` | 가구·동의·프로필·초대·사진 저장소 | R6 |
| `backend/app/jobs/` | 작업 원장: 생성·멱등성, 발행, Worker 선점·실행·결과 저장, 재개 접수, API 상태 변환 | R6 |
| `backend/app/worker/` | Celery 앱·설정·작업 태스크와 Worker 점검 명령 | R6 |
| `backend/app/graphs/` | 그래프 A~D와 실행기 | R2 |
| `backend/app/planning/` | 계획·검증 규칙과 Tool(메뉴·알레르기·급식·식후 기록 집계) | R3 |
| `backend/app/tools/` | 그래프가 쓰는 Tool 공통 오류(`errors.py`) | R2 |
| `backend/app/tools/images/` | 사진 Tool: 업로드 검사(OpenCV·얼굴), 접시 달력용 자르기, 식단표 원본 삭제 | R6 |
| `backend/migrations/` | 번호순으로 적용하는 MySQL 마이그레이션 | R6 |

테스트는 `backend/tests/`에 있고, 앱과 같은 이름의 폴더 아래에 기능별로 묶습니다. `api/`(`common/` 공통 오류·`households/`·`test_jobs.py`), `auth/`, `db/`, `jobs/`, `worker/`, `graphs/`(`dinner_plan/`·`meal_record/`·`school_meal/`·`monthly_report/`·`runner/`), `planning/`(`menus/`·`school_meals/`·`meal_records/`), `tools/images/`입니다. 여러 테스트가 함께 쓰는 보조 파일은 `graphs/support/`·`planning/support/`(`pyproject.toml`의 `pythonpath`), 공용 픽스처는 `tests/conftest.py`와 `tests/fixtures/`에 있습니다. 실제 MySQL로 확인하는 CI 스모크는 `infra/tests/mysql_smoke/`에 있습니다.

## Flutter 모바일 앱

Android·iOS 앱은 `frontend/`에서 개발합니다. 로컬 준비와 실행은 [Flutter README](frontend/README.md)를 참고하세요.

## 백엔드 검사

Python 3.12 기준입니다.

```sh
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
ruff check .
ruff format --check .
python -m pytest -q
```

## CI

`develop`·`main` 대상 PR 생성·수정, 두 브랜치에 push, 수동 실행 시 GitHub Actions가 실행됩니다.

1. Backend checks: 코드 검사, 포맷 검사, API 테스트, 배포·복구 로직 모의 테스트
2. Docker build and smoke test: CI용·배포용 Compose 검증, Nginx 설정 검사, 이미지 빌드, 컨테이너 정상 상태 대기, HTTP 확인

PR에서는 인증정보 없이 코드·테스트·Docker 실행을 검증합니다.
main에서는 GitHub OIDC 역할로 검증한 백엔드 이미지를 ECR에 업로드합니다.
`main` push의 검사·이미지 업로드 성공 후 `Deploy backend`가 검증된 digest로 백엔드를 자동 배포하도록 구현했습니다. PR·`develop`·수동 CI 실행에서는 배포하지 않습니다. AWS 서버에서 정상 자동 배포를 확인했습니다. 실패 시 복구는 실서버 미검증입니다.
Flutter 모바일 앱의 CI와 배포 절차는 추후 별도로 구성합니다.
의존성은 초기 호환 범위로 지정했으며 재현 가능한 배포 전 잠금 파일을 도입해야 합니다.

## 협업

기능별 브랜치에서 작업하고 `develop` 대상 PR로 병합합니다. 배포할 때는 `develop` → `main` PR을 검토·병합합니다. `main` push에서 검사·ECR 이미지 발행 성공 후 API·Agent 자동 배포와 설정 변경 시 Front Nginx 자동 배포를 실행합니다. 정상 배포는 실서버에서 확인했고, 배포 실패 후 복구는 실서버 검증이 남아 있습니다.
현재 조직의 비공개 저장소는 요금제 제한으로 main 보호 규칙을 적용하지 못했습니다.
팀 규칙으로 두 CI 검사 통과와 팀원 1명 검토 후 병합합니다. 요금제 변경 시 필수 검사로 설정합니다.
`.env`, 인증키, API 키를 커밋하지 않습니다.

## 공식 참고

- https://docs.github.com/en/actions/tutorials/build-and-test-code/python
- https://docs.docker.com/build/ci/github-actions/

## 문서 위치

- `AGENTS.md`: AI 협업 지침
- `docs/planning-review/프로젝트_기획서_1호선_원잇.pdf`: 2026-11-26 팀 기획서, 그래프 A 수정본(최우선 기준, 13쪽 그래프 A·20쪽 개정 이력·21쪽 알레르기 데이터 적용 기준)
- `docs/03_프로젝트현황.md`: 팀 결정·범위·역할·일정
- `docs/02_도메인규칙.md`: 식품·알레르기·외부 데이터·아키텍처·ThinQ 규칙
- [서비스 설계](docs/04_서비스설계.md): 서비스 흐름·Agent 설계·사진 처리
- [평가기준](docs/05_평가기준.md): 검증 가설·시험셋·판정 기준
- [배포 설계](docs/06_배포설계.md): 서버 구성·배포·운영 상태
- [팀 GitHub 협업·도우미 사용법](docs/07_GitHub협업가이드.md): 브랜치·PR·Windows/Mac 실행기
- [원잇 API 명세 초안](docs/08_API명세.md): Flutter·백엔드 기능과 공통 작업 계약
- [작업 상태 계약 초안](docs/contracts/state.md): 작업 원장·확인 종류·재개·멱등성
- `docs/references/`: 공식 안내·선택 과제 원문

로컬 폴더 이름은 GitHub 저장소 이름과 달라도 됩니다. 이 폴더를 저장소 루트로 사용합니다.

## 배포 현황

- AWS 서울 리전에서 Front·API·Agent를 실행합니다. Front의 Nginx가 HTTPS 요청을 API로 전달합니다. [공개 상태 확인](https://oneeat.duckdns.org/api/health)
- main CI의 API·Agent·Front Nginx 자동 배포와 공개 HTTPS를 확인했습니다. MySQL·Redis TLS, Worker 큐 처리, 서버 3대 재부팅 후 자동 기동도 확인했습니다.
- MySQL 암호화 백업의 S3 왕복·자동 실행과 Mac 복호화를 확인했습니다. Flutter 화면 배포, AWS 사진 업무 연동, 실제 배포 실패 후 복구는 확인이 필요합니다.

Agent 자동 배포는 Worker 교체 시 종료 유예 60초를 적용합니다. 업무 Tool 팩토리 활성화 전에 실행 중 작업의 종료 대기 또는 중단 복구 절차를 검증합니다.

상세 구성과 검증 근거는 [배포 설계 §1](docs/06_배포설계.md)을 참고하세요.

## 브랜치와 자동 리뷰어

- 기능 브랜치는 최신 `develop`에서 만들고 `develop` 대상으로 PR을 엽니다.
- 기능 PR은 Squash로 병합합니다. CI·CodeRabbit 검토 및 작성자 외 팀원 승인을 확인합니다.
- 배포할 때 `develop` → `main` PR을 열고 Merge commit으로 병합합니다. 장기 브랜치는 삭제하지 않습니다.
- main 병합 후 검사·ECR 이미지 발행이 성공하면 API를 배포하고, 이어서 Agent와 변경된 Front Nginx 설정을 배포합니다.
- develop push와 develop/main 대상 PR에서 CI를 실행하지만 develop에서는 ECR에 업로드하지 않습니다.
- HJin-00 작성 PR은 parksh4622-cell, parksh4622-cell 작성 PR은 HJin-00에게 자동 리뷰 요청합니다.
- 다른 작성자의 PR에는 PR 번호에 따라 두 사람 중 한 명에게만 요청합니다(처리량을 측정한 부하 분산은 아님). 기존 리뷰 요청은 유지하며 Draft는 Ready 전환 시 요청합니다.
- 자동 지정은 `.github/workflows/assign-reviewers.yml`, AI 리뷰는 `.coderabbit.yaml`에서 관리합니다.
- 자동 지정은 승인 강제가 아닙니다. 두 계정은 저장소 리뷰 요청 권한이 있어야 하며 Actions 쓰기 정책도 허용돼야 합니다.

### 최초 적용

설정 PR은 기존 main으로 검토·병합합니다. 이후 최신 main에서 develop을 생성합니다.
이후부터 기능 PR의 대상을 develop으로 지정합니다. 설정 변경 전에 이미 열린 PR에는 자동 리뷰 요청이 소급되지 않으므로 최초에는 수동 지정합니다.
`pull_request_target` 워크플로는 신뢰된 대상 브랜치 설정으로 실행하고 PR 코드를 checkout하거나 실행하지 않습니다.

배포 설정 CI는 임시 이미지명·로컬 바인딩 IP로 문법을 검사하며 실제 서버에 연결하지 않습니다. Nginx 검사도 임시 컨테이너에서 수행하고, 실제 프론트 화면·HTTPS·운영망 연결은 검증하지 않습니다. 배포 설정 검사를 통과해야 main의 ECR 이미지 발행 단계로 진행합니다.

## 백엔드 자동 배포 — 정상 경로 검증 완료

이 변경이 main에 반영된 후에는 main push CI의 검사·이미지 발행이 성공하면 백엔드 배포 job이 실행됩니다.
develop·PR·수동 CI 실행에서는 서버에 배포하지 않습니다.
runner는 `self-hosted`, `Linux`, `X64`, `aws-backend-deploy` 라벨이 필요합니다.
전용 계정 `gh-runner`가 Docker를 실행하고 `/opt/fridge-planner/infra`의 Compose·`.env`를 갱신할 수 있어야 합니다.
`.env`에는 `BACKEND_IMAGE`가 정확히 한 번, `BACKEND_BIND_IP=10.20.2.6`이 있어야 합니다.
GitHub Variables `AWS_REGION`, `AWS_ECR_PUBLISH_ROLE_ARN`, `ECR_REPOSITORY_URI`를 설정합니다. 발행은 GitHub OIDC 역할을, API 서버의 pull은 EC2 IAM 역할을 사용합니다.

- 빌드·검증한 이미지 digest를 전달하여 pull한 뒤 API만 교체합니다. DB·Redis는 배포하지 않습니다.
- 로컬 `/health` 확인 실패 시 직전 Compose·환경변수를 복원하고 이전 API를 다시 실행합니다.
- 성공 시 `.previous-backend.env`, `.previous-backend.compose.yaml`에 직전 설정을 보관합니다.
- 이미 대기 중인 오래된 main 배포는 최신 main 조회 후 생략합니다. 배포 중인 작업은 취소하지 않습니다.
- 기존 이미지·데이터 볼륨은 삭제하지 않습니다. 배포 실패는 복구에 성공해도 CI 실패로 표시합니다.
- 복구는 일반 명령 실패에 대응합니다. 서버 강제 종료·runner 강제 중단·전체 job timeout은 수동 복구가 필요할 수 있습니다.
- `/health` 검사는 API 생존만 확인하며 외부 프록시·DB·Worker 정상 상태는 별도 검증 대상입니다.
- 워크플로·배포 스크립트 구현, 로컬 모의 테스트 5개, 실서버 정상 자동 배포를 확인했습니다. 실제 서버의 배포 실패 후 복구는 별도 검증이 필요합니다.

배포 runner는 서버 관리자 수준의 Docker 권한을 갖습니다. 저장소를 비공개로 유지하고 신뢰된 관리자만 배포 workflow를 수정합니다.
라벨과 job 조건은 악의적인 workflow 변경을 차단하는 보안 경계가 아닙니다. 신뢰할 수 없는 PR을 이 runner에 배정하지 않습니다.

### 네이버 클라우드 첫 정상 자동 배포 이력

- 확인일: 2026-11-13
- 배포 커밋: `89f5b45010feace6b5813e61de29792823fe63d2`
- [GitHub Actions 실행 기록](https://github.com/lgaxschool-main-project-team1/fridge-planner/actions/runs/43390379232): 검사·NCR 업로드·Deploy backend 성공.
- 백엔드 runner 로그에서 이미지 pull, API 컨테이너 교체, Healthy, 로컬 health 검사 성공을 확인했습니다.
- 배포 이미지: `fridge-dev-registry.kr.ncr.ntruss.com/fridge-backend@sha256:0949b497e4020d73927bb208c1e9a43d2ed26da0845c6f4531d4f9a375a1d36a`
- 외부 `/api/health` 정상 응답은 사용자가 브라우저에서 확인했습니다.
- 검증 범위는 최소 API 정상 배포입니다. 실제 프론트·업무 기능·실패 복구 검증을 뜻하지 않습니다.
