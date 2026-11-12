# Fridge Planner

냉장고 식재료·한 끼 추천 서비스의 초기 백엔드와 CI 구성입니다.
배포 대상은 네이버 클라우드이며, 현재 CD는 연결하지 않았습니다.

## 로컬 실행

Docker와 Docker Compose가 설치된 환경에서 저장소 루트에서 실행합니다.

```sh
docker compose up --build --wait
```

- 상태 확인: http://localhost:8000/health
- API 문서: http://localhost:8000/docs
- 종료: `docker compose down`

현재 `/health`는 API 프로세스의 생존 여부만 확인합니다.
AI·DB·Redis·Worker·인증은 아직 구현되지 않았습니다.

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

PR 생성·수정, main 브랜치 push, 수동 실행 시 GitHub Actions가 실행됩니다.

1. Backend checks: 코드 검사, 포맷 검사, 테스트
2. Docker build and smoke test: Compose 검증, 이미지 빌드, 컨테이너 정상 상태 대기, HTTP 확인

실제 AI API 호출이나 클라우드 인증정보는 필요하지 않습니다.
이미지 업로드·서버 배포는 수행하지 않습니다.
프론트엔드가 추가되면 해당 기술에 맞는 CI job을 추가합니다.
의존성은 초기 호환 범위로 지정했으며 재현 가능한 배포 전 잠금 파일을 도입해야 합니다.

## 협업

기능별 브랜치에서 작업하고 PR로 main에 병합합니다.
첫 CI 실행 후 저장소 Settings에서 main 보호 규칙을 설정하고 위 두 검사를 필수로 지정합니다.
조직 요금제와 저장소 공개 범위에 따라 보호 규칙 사용 가능 여부를 확인합니다.
`.env`, 인증키, API 키를 커밋하지 않습니다.

## 공식 참고

- https://docs.github.com/en/actions/tutorials/build-and-test-code/python
- https://docs.docker.com/build/ci/github-actions/

## 문서 위치

- `AGENTS.md`: AI 협업 지침
- `docs/03_프로젝트현황.md`: 팀 결정·범위·역할
- `docs/02_도메인규칙.md`: 도메인·아키텍처 규칙
- `docs/references/`: 공식 안내·선택 과제 원문

로컬 폴더 이름은 GitHub 저장소 이름과 달라도 됩니다. 이 폴더를 저장소 루트로 사용합니다.
