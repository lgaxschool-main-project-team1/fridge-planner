# DB・Redis 초기 구성

## 범위와 연결 계약

DB는 사용자 요청에 따라 MySQL로 선택했다. 업무 스키마와 세부 권한은 이후 합의한다.
이번 변경은 `fridge-data` Compose 프로젝트에 DB·Broker만 추가하며 API CD는 변경하지 않는다.
2026-11-16 사용자 보고 기준 서버 설치·내부 및 Agent 인증 연결을 확인했다. API/Worker 업무 연결·실제 데이터 복구는 아직 미검증이다.

| 항목 | 초기 연결 계약 |
| --- | --- |
| MySQL | backend 사설 IP `10.20.2.6:3306`, DB `fridge_planner` |
| 계정 | `root`@`localhost`: 컨테이너 내부 소켓 관리용. `fridge_app`: 마이그레이션 계정(`fridge_planner` DB 범위, DDL 포함). `fridge_runtime`: API·Worker 런타임 계정(`SELECT·INSERT·UPDATE·DELETE`만, `REQUIRE SSL`) |
| Redis | backend 사설 IP `10.20.2.6:6379`, 비밀번호 인증 |
| Redis DB 번호 | 제안: Celery Broker 0, 결과 backend가 필요하면 1. 논리 번호는 권한 격리가 아님 |
| 영향받는 파트 | R2 Worker·재개 로직, R6 API·영속 저장. 업무 API·이벤트 계약 변경 없음 |

API·Worker는 `fridge_runtime`으로 접속하고, SQL 마이그레이션과 LangGraph 체크포인트 테이블 생성은 `fridge_app`으로만 실행한다. root는 앱에 사용하지 않는다. `MYSQL_ROOT_HOST: localhost`를 명시하여 최초 초기화 시 원격 root 계정이 생성되지 않도록 한다.
현재 API Compose와 데이터 Compose는 별도 네트워크이다. API 연결 단계에서 사설 IP 경유 또는 공유 네트워크를 명시적으로 구성한다.
데이터 접속은 사설 IP에만 바인딩한다. ACG 3306·6379는 Agent ACG만 허용하고 Front·외부 접근은 차단한다.
2026-11-16 사용자 보고로 `compose.data.tls.yaml` overlay 적용 후 백엔드·Agent Redis TLS 인증과 Worker 큐 처리를 확인했다. 현재 Redis는 TLS 전용 구성이며 이후 관리에도 overlay를 함께 지정한다. MySQL도 같은 overlay에서 같은 개인 CA로 발급한 서버 인증서(`mysql.crt`, SAN `mysql`·`127.0.0.1`·backend 사설 IP)로 TLS를 켠다. 원격 접속 계정 `fridge_runtime`은 TLS를 강제하고, 컨테이너 내부 관리 접속(소켓·127.0.0.1)은 그대로다.

## 최초 서버 적용 — 사용자가 실행

저장소의 `infra/compose.data.yaml`, `infra/compose.data.tls.yaml`, `infra/data/data.env.example`, `infra/scripts/init_data_secrets.py`, `infra/scripts/init_redis_tls.py`를 먼저 백엔드 서버로 복사한다.
아래 명령은 파일이 배치된 백엔드 서버에서 root로 실행한다. 기존 `.env`(API CD)는 수정하지 않는다.

```bash
cd /opt/fridge-planner/infra
cp data/data.env.example data.env
chmod 600 data.env
python3 scripts/init_data_secrets.py --directory /opt/fridge-planner/infra/secrets
python3 scripts/init_redis_tls.py --directory /opt/fridge-planner/infra/redis-tls --server-ip 10.20.2.6
python3 scripts/init_mysql_tls.py --directory /opt/fridge-planner/infra/redis-tls --server-ip 10.20.2.6
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml config --quiet
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml up -d --wait --wait-timeout 180
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml ps
```

비밀번호는 서버에서 생성하며 출력하지 않는다. `secrets/`는 호스트에서 0700이고 그 안의 파일은 컨테이너 UID가 읽도록 0644이다.
이 디렉터리를 Git·공유 채팅에 올리지 않는다. 초기화 스크립트는 빈 디렉터리에서만 실행하며 기존 파일을 덮어쓰지 않는다.
사용자 보고 기준 API ACG 수신·Agent ACG 송신의 DB 포트를 3306으로 변경하고 기존 DB 포트 규칙을 제거했다. 실제 인증 연결·접근 차단은 별도 검증한다.
`MYSQL_PASSWORD_FILE`·`MYSQL_ROOT_PASSWORD_FILE`은 빈 DB 볼륨 초기화 때 적용된다. 파일 변경만으로 기존 DB 비밀번호가 변경되지 않는다.
`MYSQL_ROOT_HOST`도 최초 초기화에만 적용된다. 기존 볼륨이 있다면 설정 변경만으로 원격 root가 삭제되지 않으므로, 내부 소켓의 root 세션에서 `mysql.user`의 root Host 목록을 확인하고 불필요한 원격 계정을 개별 제거한다. 데이터 볼륨은 삭제하지 않는다.
API CD는 `--no-deps api`만 교체하므로 데이터 서비스를 시작·업데이트하지 않는다.

## MySQL 런타임 계정·TLS 적용 — 기존 서버, 사용자가 실행

이미 데이터 서비스가 떠 있는 백엔드 서버에 적용하는 순서다. `infra/scripts/init_mysql_tls.py`, `infra/scripts/init_mysql_runtime_user.py`, 갱신된 `init_data_secrets.py`·`compose.data.tls.yaml`을 먼저 복사한다. 3단계에서 MySQL 컨테이너가 재생성되어 잠시 접속이 끊긴다. 볼륨은 유지된다.

```bash
cd /opt/fridge-planner/infra
# 1) 런타임 비밀번호만 추가(기존 파일은 덮어쓰지 않음)
python3 scripts/init_data_secrets.py --directory /opt/fridge-planner/infra/secrets --add-mysql-runtime-password
# 2) 기존 CA로 MySQL 서버 인증서 발급(Agent는 이미 ca.crt를 신뢰)
python3 scripts/init_mysql_tls.py --directory /opt/fridge-planner/infra/redis-tls --server-ip 10.20.2.6
# 3) MySQL을 TLS 설정으로 재생성
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml config --quiet
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml up -d --no-deps --wait mysql
# 4) 런타임 계정 생성·갱신(DML만, REQUIRE SSL). 비밀번호는 stdin으로만 전달
python3 scripts/init_mysql_runtime_user.py \
  --container "$(docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml ps -q mysql)" \
  --password-file /opt/fridge-planner/infra/secrets/mysql_runtime_password
```

5) 마이그레이션(`backend/migrations/*.sql`)을 순서대로 `fridge_app`으로 적용하고, LangGraph 체크포인트 테이블을 `fridge_app`으로 한 번 만든다. 이미지에 들어 있는 `python -m app.mysql_checkpointer`를 아래처럼 실행한다(`WORKER_IMAGE`는 검증한 backend 이미지 digest).

```bash
docker run --rm --network fridge-data_default \
  -v /opt/fridge-planner/infra/secrets/mysql_password:/run/secrets/mysql_password:ro \
  -v /opt/fridge-planner/infra/redis-tls/ca.crt:/run/secrets/mysql_ca:ro \
  -e ONEEAT_MYSQL_HOST=mysql -e ONEEAT_MYSQL_USER=fridge_app -e ONEEAT_MYSQL_DATABASE=fridge_planner \
  -e ONEEAT_MYSQL_PASSWORD_FILE=/run/secrets/mysql_password -e ONEEAT_MYSQL_CA_FILE=/run/secrets/mysql_ca \
  "$WORKER_IMAGE" python -m app.mysql_checkpointer
```

6) `secrets/mysql_runtime_password`만 Agent의 `/opt/fridge-planner/infra/secrets/mysql_runtime_password`로 SSH 경유 복사한다(0644, 부모 0700). `mysql_password`·`mysql_root_password`는 Agent에 복사하지 않는다. 이후 Agent 절차는 `../worker/README.md`를 따른다.

MySQL 인증서도 90일 유효하다. Redis 인증서와 같은 시점에 새 디렉터리로 재발급하고 `REDIS_TLS_DIR`을 바꾼 뒤 Redis·MySQL·Worker를 함께 재생성·검증한다.

## 확인과 운영

```bash
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml exec mysql sh -ec 'MYSQL_PWD="$(cat /run/secrets/mysql_password)" mysql --protocol=TCP -h 127.0.0.1 -u fridge_app -D fridge_planner -e "SELECT 1;"'
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml exec redis sh -ec 'REDISCLI_AUTH="$(cat /run/secrets/redis_password)" redis-cli --tls --cacert /run/secrets/redis_ca ping'
```

정상 결과는 SQL `1`, Redis `PONG`이다. 별도로 Agent에서 인증 연결, Front에서 접근 차단을 검증한다.
MySQL healthcheck는 `fridge_app` 계정의 TCP 인증·DB 선택·`SELECT 1` 성공을 검사한다. 문자셋은 `utf8mb4`를 사용한다.
볼륨은 `fridge-data_mysql_data`, `fridge-data_redis_data`이다. 프로젝트명을 변경하거나 `down --volumes`를 실행하지 않는다.
컨테이너 재시작으로 데이터가 유지되어도 서버·디스크 손실에 대비한 백업을 대체하지 않는다.
DB 스키마 추가 전 별도 저장소 백업·복원 절차를 준비한다. MySQL 메이저 버전은 데이터 이관 검증 없이 변경하지 않는다.
Redis는 AOF everysec를 사용한다. 장애 시 최근 쓰기 손실 가능성이 있으므로 작업·승인·결과 원장은 DB에 저장하고 Broker 복구 정책을 R2와 합의한다.
초기 메이저/마이너 계열 태그를 사용한다. 서버 적용 시 이미지 digest를 기록하고 이후 이미지 갱신은 백업·복구 검증 후 수동 수행한다.
CI는 일회성 볼륨으로 기동·MySQL 인증 및 재시작 후 행 유지·Redis 무인증 거부·인증 쓰기·재시작 후 읽기를 검사한다. 실제 서버 검증 결과와 구분한다.

## 공식 근거

- [MySQL 공식 이미지: 초기화·비밀번호 파일·볼륨](https://hub.docker.com/_/mysql)
- [Redis 영속화: AOF와 복구 한계](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)
- [Redis 네트워크·인증 보안](https://redis.io/docs/latest/operate/oss_and_stack/management/security/)

기존 설치에서는 비밀번호 초기화를 재실행하지 않는다. Redis TLS 전환·CA 배포·갱신 절차는 `../worker/README.md`를 따른다.

백업·격리 복원 도구와 제한은 `../backup/README.md`를 참조한다. 실제 서버 검증 완료와 구분한다.
