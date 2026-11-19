# DB・Redis 초기 구성

## 범위와 연결 계약

DB는 사용자 요청에 따라 MySQL로 선택했다. 업무 스키마와 세부 권한은 이후 합의한다.
이번 변경은 `fridge-data` Compose 프로젝트에 DB·Broker만 추가하며 API CD는 변경하지 않는다.
2026-11-16 사용자 보고 기준 서버 설치·내부 및 Agent 인증 연결을 확인했다. API/Worker 업무 연결·실제 데이터 복구는 아직 미검증이다.

| 항목 | 초기 연결 계약 |
| --- | --- |
| MySQL | backend 사설 IP `10.20.2.6:3306`, DB `fridge_planner` |
| 계정 | `root`@`localhost`: 컨테이너 내부 소켓 관리용. `fridge_app`: `fridge_planner` DB 범위 권한으로 초기 생성 |
| Redis | backend 사설 IP `10.20.2.6:6379`, 비밀번호 인증 |
| Redis DB 번호 | 제안: Celery Broker 0, 결과 backend가 필요하면 1. 논리 번호는 권한 격리가 아님 |
| 영향받는 파트 | R2 Worker·재개 로직, R6 API·영속 저장. 업무 API·이벤트 계약 변경 없음 |

API·Worker에는 이후 서버 비밀 설정으로 연결 정보를 전달한다. 초기 `fridge_app`은 DB 내 DDL도 가능하므로 API 연결 전에 런타임·마이그레이션 계정을 분리하고 필요한 권한만 부여한다. root는 앱에 사용하지 않는다. `MYSQL_ROOT_HOST: localhost`를 명시하여 최초 초기화 시 원격 root 계정이 생성되지 않도록 한다.
현재 API Compose와 데이터 Compose는 별도 네트워크이다. API 연결 단계에서 사설 IP 경유 또는 공유 네트워크를 명시적으로 구성한다.
데이터 접속은 사설 IP에만 바인딩한다. ACG 3306·6379는 Agent ACG만 허용하고 Front·외부 접근은 차단한다.
2026-11-16 사용자 보고로 `compose.data.tls.yaml` overlay 적용 후 백엔드·Agent Redis TLS 인증과 Worker 큐 처리를 확인했다. 현재 Redis는 TLS 전용 구성이며 이후 관리에도 overlay를 함께 지정한다. MySQL TLS는 별도 미구성이다.

## 최초 서버 적용 — 사용자가 실행

저장소의 `infra/compose.data.yaml`, `infra/compose.data.tls.yaml`, `infra/data/data.env.example`, `infra/scripts/init_data_secrets.py`, `infra/scripts/init_redis_tls.py`를 먼저 백엔드 서버로 복사한다.
아래 명령은 파일이 배치된 백엔드 서버에서 root로 실행한다. 기존 `.env`(API CD)는 수정하지 않는다.

```bash
cd /opt/fridge-planner/infra
cp data/data.env.example data.env
chmod 600 data.env
python3 scripts/init_data_secrets.py --directory /opt/fridge-planner/infra/secrets
python3 scripts/init_redis_tls.py --directory /opt/fridge-planner/infra/redis-tls --server-ip 10.20.2.6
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
