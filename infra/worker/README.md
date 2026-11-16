# Celery Worker 초기 구성

## 범위·담당·계약

R6 인프라 연결용 `infra.ping` 작업만 제공한다. 공개 API·LangGraph 업무 태스크·DB 변경은 없다.
`backend/app/worker.py`의 Celery 앱을 R2가 이후 업무 태스크 연결 시 사용한다.
현재 작업 입력은 없음, 출력은 `{"status":"ok"}`이다. 큐는 `fridge-infra`만 소비한다.
Broker는 Redis DB 0, 임시 테스트 결과는 DB 1에 300초 보관하며 CLI 검증 후 삭제한다.
이는 초기 인프라 계약이며 업무 큐·DB 번호·재시도·멱등성·실행 시간은 R2와 합의 후 갱신한다.
승인·결과·재개 정보 원장은 MySQL이다. Redis 결과 backend를 고객 이력 저장소로 사용하지 않는다.
JSON만 수락하며 비밀번호는 마운트한 파일에서 읽는다. Worker에는 MySQL root 비밀번호를 전달하지 않는다.
API 이미지와 동일 Dockerfile을 사용하지만 Worker 명령과 healthcheck는 별도이며 공개 포트는 없다.
현재 API `/health`는 Worker 준비 상태를 보장하지 않는다. 업무 요청·진행 이벤트·승인 후 재개는 미구현이다.

## Agent 서버 수동 적용 — CI 확인 및 이미지 발행 후

현재 main CD는 API만 배포한다. develop PR은 이미지를 발행하지 않는다.
검증한 변경을 main에 릴리스해 NCR 이미지 digest를 확보한 후 Agent에 별도로 적용한다.
이전 API 전용 이미지에는 Celery가 없으므로 기존 digest를 그대로 사용하지 않는다.
배포할 파일: `infra/compose.worker.yaml`, `infra/worker/worker.env.example`.
Agent에서 아래 경로를 준비하고 예시를 `worker.env`로 복사한다.

```bash
cd /opt/fridge-planner/infra
cp worker/worker.env.example worker.env
chmod 600 worker.env
```

`worker.env`의 WORKER_IMAGE를 검증한 이미지 digest로 교체한다. REDIS_HOST는 backend 사설 IP이다.
현재 Agent 비밀번호 파일은 root:0600이므로 UID 10001로 실행하는 컨테이너가 읽을 수 없다.
서버 root에서 아래 권한을 적용한다. 부모 디렉터리 0700으로 호스트 접근을 제한하고, 파일은 컨테이너에서 읽도록 0644로 설정한다.
비밀번호를 로그·채팅에 출력하지 않는다. MySQL 비밀번호는 이 Worker에서 마운트하지 않는다.

```bash
chmod 700 /opt/fridge-planner/infra/secrets
chmod 644 /opt/fridge-planner/infra/secrets/redis_password
docker compose --env-file worker.env -f compose.worker.yaml config --quiet
docker compose --env-file worker.env -f compose.worker.yaml up -d --wait --wait-timeout 120
docker compose --env-file worker.env -f compose.worker.yaml exec -T worker python -m app.worker_check smoke
```

사설 NCR 이미지 다운로드에는 Agent의 별도 Docker 로그인이 필요하다. 키는 Git·문서·채팅에 넣지 않는다.
기동 확인 시 해당 Worker의 Celery ping을 검사하며 smoke는 큐에 작업을 발행하고 실행 결과를 실제로 조회한다.
Worker 시작 시 Broker 연결 재시도는 제한하며, 기동 실패 시 로그와 health를 확인한다. restart 정책은 프로세스 종료 후 재기동하므로 서비스 전체 재시도 횟수 상한은 아니다.
종료 시 TERM으로 진행 작업 종료를 기다리며 60초 후 강제 종료될 수 있다. 현재 20/30초 제한은 ping에만 적용한다.
업무 태스크 추가 전에 종료·시간 제한·중복 처리와 사용자 확인 대기 시 Worker 종료 정책을 R2와 설계한다.

## 검증과 한계

- 단위 검사: 비밀번호 URL 인코딩·JSON 전용·빈 비밀번호 거부·다른 Worker 응답 거부·실패 시 결과 정리.
- CI: 일회성 Redis·동일 API 이미지의 Worker를 실행하고 큐 처리·결과 조회. CI 전용 네트워크 overlay는 서버에 적용하지 않는다.
- 서버 기동·Worker 재시작·Broker 단절 후 복구·API에서 발행은 아직 미검증이다.
- 새 이미지 배포 실패 시 이전 Worker digest로 worker.env를 복원하고 동일 up 명령으로 교체한다. 데이터 볼륨을 삭제하지 않는다.

공식 근거: [Celery Redis 구성](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html), [Worker 실행·종료](https://docs.celeryq.dev/en/stable/userguide/workers.html).
