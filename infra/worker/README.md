# Celery Worker 초기 구성

## 범위·담당·계약

R6 인프라 연결용 `infra.ping` 작업만 제공한다. 공개 API·LangGraph 업무 태스크·DB 변경은 없다.
`backend/app/worker/celery_app.py`의 Celery 앱을 R2가 이후 업무 태스크 연결 시 사용한다.
`infra.ping`의 입력은 없음, 출력은 `{"status":"ok"}`이다. 큐는 `fridge-infra`(인프라 점검)와 `oneeat-jobs`(저녁 작업)를 소비한다.
저녁 작업 태스크 `oneeat.run_job`은 `ONEEAT_DINNER_TOOLS_FACTORY`가 설정된 경우에만 등록된다. 값은 `worker.env`의 `ONEEAT_DINNER_TOOLS_FACTORY`로 넣으면 Compose가 컨테이너에 전달한다(Tool 팩토리는 R2·R3 제공 예정). 설정 전에는 `oneeat-jobs` 메시지가 미등록 태스크로 로그에 남고 버려지며 작업은 `queued`로 남는다.
저녁 계획 시작 API는 새 작업을, 재개 API는 수락된 확인 응답을 MySQL에 커밋한 뒤 작업 ID를 발행한다. 같은 요청을 재전송하면 기존 결과를 반환한다. 발행 실패로 남은 작업은 수동 발행으로 복구한다. 아직 선점되지 않은 저녁 계획(`dinner_plan`)의 `queued`·`resuming`과 식후 기록(`meal_record`)의 `resuming` 작업은 `python -m app.jobs.dispatch`로 수동 발행할 수 있다. 주기 실행 스케줄러는 아직 없다. 한 번 실행에 `updated_at`이 오래된 순으로 최대 50개를 발행한다. 발행은 작업 상태를 바꾸지 않으므로, 바로 다시 실행하면 아직 선점되지 않은 같은 50개가 다시 발행되어 뒤의 작업이 계속 밀릴 수 있다. 출력이 `Published 50 …`이면 Worker가 선점할 시간(예: 1분)을 둔 뒤, 아래처럼 남은 `queued`·`resuming` 수가 줄었는지 확인하고 남아 있을 때만 다시 실행한다(아래 명령은 백엔드 서버 `infra`에서 실행). 수가 줄지 않으면 재실행 대신 Worker 로그(미등록 태스크·DB 연결 오류)를 먼저 확인한다. 중복 발행된 작업도 Worker의 상태·버전 조건 선점으로 한 번만 실행된다.


### 그래프 A·C Tool 어댑터

- 격리된 통합 환경에서 `ONEEAT_DINNER_TOOLS_FACTORY=app.worker.tools_factory:tools_for_job`로 지정한다. 팩토리는 Worker가 선점한 작업의 그래프와 가구를 사용한다.
- 그래프 A는 검수 카탈로그와 동의가 반영된 가족 조건을 사용한다. 가구별 급식 출처·아이·저녁 기록·제품 근거·제휴 후보 조회와 냉장고 Vision은 연결 전이다. 검수 후보가 없으면 `held(no_candidate)`로 종료한다.
- 그래프 C의 NEIS 분기는 같은 가구의 확인된 급식 대체 조회와 부모 확인 후 저장을 사용한다. 저장 건수는 그대로 그래프에 전달한다. 식단표 사진 경로는 C4 검사·C5 판독 뒤 부모의 칸별 확인을 받은 다음 저장한다.
- 운영 활성화 전 #95의 실제 Worker 시연과 #102의 재시작·복구를 검증한다.

- 가족 프로필에 등록된 어른·아이 수를 분량 계산에 전달한다. 아이만 등록한 경우 어른은 기본 2명으로 계산하고 등록된 아이 수를 유지한다. 등록 인원이 없으면 기본 2명·1명을 사용한다.
- NEIS 연동에는 권한 0600인 `worker.env` 또는 시연용 `demo-worker.env`에 `ONEEAT_NEIS_API_KEY`를 설정한다. 설정 검증은 키가 출력되지 않도록 `docker compose config --quiet`로 한다.

### 냉장고 Vision 설정

R1 개발 사진과 격리 환경에서 먼저 검증한다. 운영에서 사진을 전송하기 전에 부모에게 외부 AI 전송을 안내하고, 그 문구 버전으로 받은 서비스 이용 동의가 있어야 한다. 해당 버전을 Worker의 `ONEEAT_FRIDGE_VISION_POLICY_VERSION`에 지정한다. 직전 동의의 버전이 다르거나 동의가 철회됐으면 전송을 막는다.

문구 버전을 변경하는 릴리스에서는 API의 `ONEEAT_CONSENT_POLICY_VERSION`과 Worker의 `ONEEAT_FRIDGE_VISION_POLICY_VERSION`을 함께 갱신한다. 두 설정에 외부 AI 전송을 안내한 동일한 버전을 사용하고, 해당 버전의 서비스 이용 동의가 저장된 테스트 가구에서 사진 전송을 점검한다.

Agent에 키 파일(예: `/opt/fridge-planner/infra/secrets/openai_api_key`)을 만들고 Worker UID/GID `10001:10001` 소유와 권한 `0600`을 적용한다. 권한 0600인 서버 `worker.env`에는 키 내용 없이 `OPENAI_API_KEY_HOST_FILE`에 절대 경로만 지정한다. Compose는 파일을 컨테이너의 `/run/secrets/openai_api_key`에 읽기 전용으로 연결한다. 이 경로 설정을 비워 두면 빈 secret을 연결해 Worker는 기동하고 Vision은 비활성화된다.

같은 `worker.env`에 `ONEEAT_FRIDGE_VISION_MODEL`, `ONEEAT_PHOTO_BUCKET`, `AWS_DEFAULT_REGION`을 설정한다. API는 같은 사진 버킷을 사용하고 Agent 역할에는 해당 버킷 `images/*`의 `s3:GetObject`만 허용한다. Compose 검증은 `config --quiet`로 한다. 모델·키·버킷·동의 버전 중 하나라도 비어 있으면 사진은 Vision에 전송하지 않는다. 모델은 Responses API에서 이미지 입력, 구조화 출력, `medium` 추론을 지원해야 한다.

A6 감독 AI(#328)는 기본값이 꺼져 있다. 켜려면 같은 `worker.env`에 `ONEEAT_SUPERVISOR_AI=on`과 `ONEEAT_SUPERVISOR_AI_MODEL`(Vision과 별도 설정)을 넣는다. 키는 냉장고 Vision의 읽기 전용 OpenAI 키 파일을 함께 쓴다. 모델·키 중 하나라도 없으면 규칙 분기만 쓴다. 모델은 Responses API의 구조화 출력과 `low` 추론을 지원해야 한다. 호출 결과는 Worker 로그의 `Fridge supervisor choice=… rule=… same=… elapsed_ms=…`와 `schema=fridge_supervisor_choice` 사용량 줄로 확인한다.

A3 계획 AI(#328)도 기본값이 꺼져 있다. 켜려면 `ONEEAT_PLANNER_AI=on`과 `ONEEAT_PLANNER_AI_MODEL`을 넣는다. 키 파일은 같고, 로그는 `Menu planner order same=…`와 `schema=menu_planner_order` 줄이다.

A7 조율 AI(#328)도 기본값이 꺼져 있고 A3와 따로 켠다. 켜려면 `ONEEAT_A7_AI=on`과 `ONEEAT_A7_AI_MODEL`을 넣는다. 키 파일은 같다. 단계마다 `A7 agent=… step=… source=… choice=… elapsed_ms=…` 줄이 남고, 규칙 복귀는 `A7 coordination fallback error=…` 줄이다. 요청 schema 이름은 `a7_supervisor_route`, `a7_planner_pick`, `a7_shopping_opinion`, `a7_supervisor_review`, `a7_supervisor_integrate`다.

작업 하나의 판단 흐름(`agent_messages`, A3~A9)은 Worker 호스트에서 `python -m app.jobs.agent_timeline <job_id> --demo`로 시간순으로 본다. 체크포인트는 읽기만 한다. `--demo`는 리허설용 화면으로, 내부 ID를 빼고 한국어 라벨과 메뉴 이름만 보여 준다. 이유 문구는 80자로 자르고, 신선도·칼로리 같은 표현이 있으면 숨긴다. `--demo` 없이 실행하면 모든 필드를 보여 준다. `--file <json>`으로 내보낸 기록 파일도 읽는다.

Worker는 작업 가구의 저장된 냉장고 사진만 읽고 OpenCV 품질과 YuNet 얼굴 검사를 거친 JPEG만 전송한다. 전송 직전에 사진 상태와 최신 동의를 다시 확인한다. F01 실습에서 사용한 R1 한국어 프롬프트를 이미지에 포함하며 응답 필드와 상태 코드는 냉장고 Vision 계약을 따른다. 응답 검증 실패는 한 번 재호출하고 그래프가 재촬영 또는 수동 확인을 결정한다.

### 접시 Vision 설정

접시 사진의 외부 AI 전송을 고지한 동의 문구가 준비되면 Agent의 `ONEEAT_PLATE_VISION_POLICY_VERSION`을 API의 `ONEEAT_CONSENT_POLICY_VERSION`과 같은 값으로 설정한다. 비워 두면 외부 접시 판독은 꺼지고, 버킷이 연결된 경우 사진 검사와 부모 확인·원본 정리는 진행한다. 모델, 키 파일, 버킷은 냉장고 설정과 공유한다. 전송 직전과 형식 오류 재호출 전에 사진 상태와 최신 서비스 이용 동의를 다시 확인한다.

접시 처리에서 Agent는 사진을 읽는다. B3에서 품질·얼굴 검사를 통과한 JPEG만 전송한다. 거절된 사진은 정리 요청과 조회 차단(`deleting`)을 한 트랜잭션에서 반영하고, 요청 저장에 실패하면 체크포인트에 보관했다가 B6 또는 기한 종료에서 예약과 원본 조회 차단을 함께 반영한다. B6는 식후 기록과 정리 요청을 같은 MySQL 트랜잭션으로 저장한다. API 서버의 타이머가 달력용 자르기와 원본 삭제를 처리하므로 기록이 먼저 화면에 표시될 수 있다. 현재 앱에서 처음 제공량을 받지 않으므로 B4 남은 상태는 `indeterminate`이고, 맛봄 여부는 부모가 직접 확인한다.

- Compose를 실행할 셸에서 `[ "${ONEEAT_NEIS_API_KEY+x}" = x ] && echo '셸의 NEIS 변수가 파일보다 우선합니다'`로 확인한다. 이 문구가 출력되면 값이 비어 있어도 파일의 설정을 덮어쓴다. 파일 설정을 사용하려면 같은 셸에서 `unset ONEEAT_NEIS_API_KEY`를 실행한 뒤 Compose 명령을 실행한다.

### 식단표 Vision 설정

Agent의 `ONEEAT_SCHEDULE_VISION_MODEL`과 `ONEEAT_SCHEDULE_VISION_POLICY_VERSION`을 설정한다. 정책 버전은 식단표 사진 외부 AI 전송을 고지하는 API의 `ONEEAT_CONSENT_POLICY_VERSION`과 맞춘다. 비어 있으면 외부 판독을 막는다. 사진 버킷과 읽기 전용 OpenAI 키 파일은 냉장고 설정과 공유한다.

Worker는 작업 가구의 저장 완료 식단표에 문서형 밝기·선명도·얼굴 검사를 적용하고, 호출과 형식 오류 재호출 직전에 동의·사진 상태를 재확인한다. T-M02 개발 실측을 기준으로 공급자 연결·읽기 제한을 180초로 두고 결과를 1MiB까지 읽는다. 실제 급식 아카이브에는 부모 확인을 마친 행만 저장한다.

Agent 역할은 식단표 원본을 읽는다. 급식과 사진 정리 요청을 한 트랜잭션으로 저장한다. 재촬영 후에도 판독 불가로 끝나면 사진 정리만 예약한다. `cleanup_pending_image_ids`는 종료 시점의 정리 대상 ID다. API 서버의 타이머가 실제 삭제와 재시도를 처리한다.

#### #125 첫 시연용 C001 카탈로그

저장소 루트에서 `python infra/worker/demo/prepare_c001.py`를 실행한다. 현재 C001만 담은 테스트 카탈로그를 만들고 합성 검수 증빙으로 스키마 조건을 채운다. 생성 파일은 Git에 포함되지 않는다. 이 증빙은 시연용이다.

격리된 시연 환경의 API와 Worker가 같은 시연용 Redis·MySQL을 사용하게 준비한다. `infra/demo-worker.env`에는 Worker 이미지와 **시연 전용** 데이터 서비스 주소·비밀 파일 디렉터리를 지정한다. 시연 이미지와 마이그레이션에는 #175·#177·#178의 변경이 포함돼야 한다. 다음 명령은 Worker 컨테이너에 테스트 카탈로그를 읽기 전용으로 연결한다.

```bash
cd infra
docker compose -p fridge-agent-demo --env-file demo-worker.env -f compose.worker.yaml -f compose.worker.demo.yaml config --quiet
docker compose -p fridge-agent-demo --env-file demo-worker.env -f compose.worker.yaml -f compose.worker.demo.yaml up -d worker
```

활성 부모와 알레르기 조건이 확인된 테스트 가구에서 저녁 계획을 생성한다. 응답의 `job_id`로 작업을 조회해 `needs_input`, `pending_input.type: choose_menu`, 후보 `C001`을 확인한다. Worker 로그에서 같은 작업 ID의 인수를 확인한다. 서버 실행 결과는 [#125 체크리스트](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/125#issuecomment-7298531387)에 남긴다.

##### 승인까지 시연할 때 (Mock 성분표)

`compose.worker.demo.yaml`은 시연 전용 팩토리 `app.worker.demo_tools_factory:tools_for_job`를 마운트해 지정한다. 진간장·고추장·식용유의 **가상 제품(Mock)** 확인 증빙을 넣는 팩토리이며 실제 성분표 확인이 아니다. 식용유는 카놀라유로 가정한다. 기본 팩토리는 증빙이 없어 `resolve_ingredients`에서 보류되는 것이 정상이다. 시연 팩토리는 같은 Mock 원본에서 제품 정보와 증빙 해시를 생성한다.

`resolve_ingredients` 대기 화면의 각 항목에서 `checks[].product_id`(시연 팩토리에서는 `mock:<재료ID>`)와 같은 확인 항목의 `label_hash`를 읽어 응답에 그대로 넣는다. 화면을 띄운 뒤 Mock 원본이 바뀌면 이전 해시로 확인할 수 없다. 화면에 없는 `proof_id`에는 `mock-proof:<재료ID>`를 쓴다. 화면의 `items`에 있는 재료를 모두 한 번씩 담는다. `expected_version`의 `3`은 예시이며, 요청 직전에 작업 조회 응답의 최신 `version` 숫자로 바꾼다. 기본 팩토리에서는 `product_id`가 `null`이고 `label_checked_ok`가 선택지에 없으므로, 해당 응답을 보내면 `422`가 반환된다.

```json
{
  "expected_version": 3,
  "type": "resolve_ingredients",
  "data": {
    "items": [
      {"ingredient_id": "soy_sauce", "resolution": "label_checked_ok", "basis": "product_label", "product_id": "mock:soy_sauce", "proof_id": "mock-proof:soy_sauce", "label_hash": "<화면의 soy_sauce label_hash>"},
      {"ingredient_id": "oil", "resolution": "label_checked_ok", "basis": "product_label", "product_id": "mock:oil", "proof_id": "mock-proof:oil", "label_hash": "<화면의 oil label_hash>"},
      {"ingredient_id": "gochujang", "resolution": "label_checked_ok", "basis": "product_label", "product_id": "mock:gochujang", "proof_id": "mock-proof:gochujang", "label_hash": "<화면의 gochujang label_hash>"}
    ]
  }
}
```

시연 결과에는 "시험 카탈로그(C001 합성 검수)·Mock 성분표"라고 표시한다.

```bash
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml exec -T mysql sh -ec 'MYSQL_PWD="$(cat /run/secrets/mysql_password)" mysql --protocol=TCP -h 127.0.0.1 -u fridge_app -D fridge_planner -Nse "SELECT graph, status, COUNT(*) FROM agent_job WHERE (graph = \"dinner_plan\" AND status IN (\"queued\", \"resuming\")) OR (graph = \"meal_record\" AND status = \"resuming\") GROUP BY graph, status"'
```

재전송·복구 규칙은 `docs/contracts/state.md` 5절을 따른다. 아래에 중단된 Worker 작업의 수동 회수 절차를 적었다.
TLS 인증서 검증을 적용한 Broker는 Redis DB 0, 임시 테스트 결과는 DB 1에 300초 보관하며 CLI 검증 후 삭제한다.
이는 초기 인프라 계약이며 업무 큐·DB 번호·재시도·멱등성·실행 시간은 R2와 합의 후 갱신한다.
승인·결과·재개 정보 원장은 MySQL이다. Redis 결과 backend를 고객 이력 저장소로 사용하지 않는다.
JSON만 수락하며 비밀번호는 마운트한 파일에서 읽는다. Worker는 MySQL에 DML 전용 `fridge_runtime` 계정으로 TLS(인증서 체인·호스트 검증) 접속한다. CA는 Redis와 같은 `redis-ca.crt`를 쓴다. `fridge_app`·root 비밀번호는 Worker에 전달하지 않는다.
API 이미지와 동일 Dockerfile을 사용하지만 Worker 명령과 healthcheck는 별도이며 공개 포트는 없다.
현재 API `/health`는 Worker 준비 상태를 보장하지 않는다. 업무 요청·진행 이벤트·승인 후 재개는 미구현이다.

## 선행 단계: Redis 서버 TLS 전환

사설 IP·ACG는 암호화를 대체하지 않는다. Worker는 평문 연결로 우회하지 않고 rediss를 사용한다.
서버 검증은 개인 CA의 신뢰 체인과 접속 IP/호스트명 모두 검사한다. 클라이언트 인증은 기존 Redis 비밀번호이며 mTLS는 사용하지 않는다.
TLS 서버 인증서 SAN에는 `redis`, `127.0.0.1`, backend 사설 IP가 포함된다.

1. 백엔드에 `compose.data.tls.yaml`과 `scripts/init_redis_tls.py`를 복사한다.
2. 백엔드 root에서 최초 한 번 인증서를 생성한다. 기존 비밀번호와 데이터 볼륨은 유지한다.

```bash
cd /opt/fridge-planner/infra
python3 scripts/init_redis_tls.py --directory /opt/fridge-planner/infra/redis-tls --server-ip 10.20.2.6
```

3. 서버 `data.env`에 `REDIS_TLS_DIR=/opt/fridge-planner/infra/redis-tls`를 추가한다.
4. 아래 명령으로 Redis만 교체한다. 6379가 평문에서 TLS로 바뀌므로 기존 평문 클라이언트는 중단된다. 이번 단계에서는 아직 업무 클라이언트가 없으며, 추후에는 연결된 클라이언트의 동시 전환 계획이 필요하다.

```bash
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml config --quiet
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml up -d --no-deps --wait redis
docker compose --env-file data.env -f compose.data.yaml -f compose.data.tls.yaml exec -T redis sh -ec 'REDISCLI_AUTH="$(cat /run/secrets/redis_password)" redis-cli --tls --cacert /run/secrets/redis_ca ping'
```

5. 백엔드의 `redis-tls/ca.crt`만 Agent의 `/opt/fridge-planner/infra/secrets/redis-ca.crt`로 SSH 경유 복사한다. CA 인증서는 비밀키가 아니지만 위조되지 않도록 신뢰된 SSH 경로를 사용한다. **ca.key와 redis.key는 Agent에 전달하지 않는다.**
6. 아래 Worker 배포 후 smoke와 `python -m app.worker.check reject-untrusted`를 실행한다. 전자는 정상 TLS 큐 처리, 후자는 신뢰하지 않는 CA 거부를 확인한다.

CA 키는 백엔드 0700 디렉터리 안 0600 파일이다. 서버 키는 컨테이너 UID 읽기를 위해 0644이며 부모 디렉터리 0700으로 호스트 접근을 제한한다.
서버 인증서는 90일, CA는 365일 유효하다. 만료 전에 새 디렉터리에 인증서를 발급해 새 CA를 Agent와 서버에 배포하고 REDIS_TLS_DIR을 갱신한 뒤 Redis·Worker를 재생성·검증한다. 생성기는 기존 인증서를 덮어쓰지 않는다.
CA 교체에는 클라이언트 신뢰 전환과 중단 조율이 필요하며 자동 갱신은 미구현이다. CA 키·서버 키·암호 파일은 Git에 추가하지 않는다.
TLS 설정을 포함한 두 Compose를 이후 Redis 관리 명령에도 함께 지정한다. 기본 Compose만으로 up을 실행하면 평문 구성으로 되돌아갈 수 있다.

## Agent 자동 배포용 API 이미지 조회

Agent는 API 배포 job의 digest와 API 서버에서 실행 중인 컨테이너의 digest가 일치할 때 Worker를 교체한다. 서로 다르면 이전 실행으로 판단해 건너뛴다. SSH 실패·컨테이너 미기동·잘못된 응답은 Worker를 유지한 채 배포 실패로 처리한다.

- AWS API 보안 그룹의 TCP 22 소스에 Agent 보안 그룹을 추가한다. 기존 Front 경유 관리 규칙도 유지한다.
- API 서버에 전용 `oneeat-digest` 계정을 만들고 Docker 그룹은 부여하지 않는다. `infra/scripts/read_backend_image.sh`를 root 소유·0755로 `/usr/local/sbin/oneeat-read-backend-image`에 설치한다. sudoers에는 `oneeat-digest ALL=(root) NOPASSWD: /usr/local/sbin/oneeat-read-backend-image ""`만 허용하고 `visudo -c`로 검사한다.
- Agent의 `gh-runner` 계정에서 전용 SSH 키를 `~/.ssh/oneeat-api-digest`로 생성한다. 공개키만 API의 전용 계정 `authorized_keys`에 등록하고 `from="10.20.2.7",restrict,command="/usr/bin/sudo -n /usr/local/sbin/oneeat-read-backend-image"` 접두사를 붙인다. 개인키 권한은 0600으로 유지한다.
- 기존 관리 SSH 연결로 확인한 API 서버 호스트 공개키를 Agent의 `~/.ssh/oneeat-api-known-hosts`에 고정한다. `gh-runner`로 접속했을 때 API digest 한 줄이 반환되는지 확인한 뒤 릴리스한다.

## Agent 서버 수동 적용 — CI 확인 및 이미지 발행 후

main CD는 API 배포 성공 후 같은 ECR digest로 Agent를 배포한다. 실서버에서의 첫 Agent 자동 배포 검증은 확인 필요다. develop PR은 이미지를 발행하지 않는다. 아래 수동 절차는 초기 설치와 복구에 사용한다.
검증한 변경을 main에 릴리스해 ECR 이미지 digest를 확보한 후 Agent에 별도로 적용한다.
이전 API 전용 이미지에는 Celery가 없으므로 기존 digest를 그대로 사용하지 않는다.
배포할 파일: `infra/compose.worker.yaml`, `infra/worker/worker.env.example`.
Agent에서 아래 경로를 준비하고 예시를 `worker.env`로 복사한다.

```bash
cd /opt/fridge-planner/infra
cp worker/worker.env.example worker.env
chmod 600 worker.env
```

`worker.env`의 WORKER_IMAGE를 검증한 이미지 digest로 교체한다. REDIS_HOST·MYSQL_HOST는 backend 사설 IP이다.
기동 전에 자리표시자가 남지 않았는지 따로 확인한다. `config --quiet`는 Compose 문법만 검사하고 계정 ID·digest 교체 여부는 확인하지 않는다. 아래 명령이 줄을 출력하면 실패한 것이므로, 해당 값을 실제 값으로 바꾼 뒤 다음 단계로 진행한다.

```bash
! grep -n 'REPLACE_WITH_' worker.env
```
`secrets/mysql_runtime_password`는 백엔드에서 SSH 경유로 받는다(`../data/README.md`의 MySQL 런타임 계정·TLS 적용 6단계). 이 파일이 없으면 Compose가 기동하지 않는다.
현재 Agent 비밀번호 파일은 root:0600이므로 UID 10001로 실행하는 컨테이너가 읽을 수 없다.
서버 root에서 아래 권한을 적용한다. 부모 디렉터리 0700으로 호스트 접근을 제한하고, 파일은 컨테이너에서 읽도록 0644로 설정한다.
비밀번호를 로그·채팅에 출력하지 않는다. MySQL은 런타임 계정 비밀번호만 마운트한다.

```bash
chmod 700 /opt/fridge-planner/infra/secrets
chmod 644 /opt/fridge-planner/infra/secrets/redis_password /opt/fridge-planner/infra/secrets/redis-ca.crt /opt/fridge-planner/infra/secrets/mysql_runtime_password
docker compose --env-file worker.env -f compose.worker.yaml config --quiet
docker compose --env-file worker.env -f compose.worker.yaml up -d --wait --wait-timeout 120
docker compose --env-file worker.env -f compose.worker.yaml exec -T worker python -m app.worker.check smoke
docker compose --env-file worker.env -f compose.worker.yaml exec -T worker python -m app.db.connection check
```

`mysql_connection check`의 정상 결과는 `MySQL connection ok (TLS: yes).`이다.

저녁 작업 배포 순서: 백엔드의 MySQL 런타임 계정·TLS 적용과 체크포인트 테이블 생성을 먼저 마치고, 위 `mysql_connection check`가 통과해야 한다. 저녁 작업 생성(`ONEEAT_JOB_READER=mysql`)을 켜기 전에 `worker.env`의 `ONEEAT_DINNER_TOOLS_FACTORY`를 설정하고 위 `up` 명령으로 Worker를 다시 띄운다. 팩토리 없이 받은 `oneeat-jobs` 메시지는 버려지지만 DB 작업은 `queued`로 남는다. 그런 작업이 있으면 팩토리 설정 후 backend에서 `python -m app.jobs.dispatch`를 다시 실행해 재발행한다(자동 재발행 정책은 미확정).

Agent는 EC2 IAM 역할로 서울 ECR에 Docker 로그인한 뒤 digest를 pull한다. AWS CLI가 설치된 서버에서 Docker를 sudo로 실행할 경우 로그인과 pull에도 동일한 Docker 설정을 사용한다. 키는 Git·문서·채팅에 넣지 않는다.
기동 확인 시 해당 Worker의 Celery ping을 검사하며 smoke는 큐에 작업을 발행하고 실행 결과를 실제로 조회한다.
Worker 시작 시 Broker 연결 재시도는 제한하며, 기동 실패 시 로그와 health를 확인한다. restart 정책은 프로세스 종료 후 재기동하므로 서비스 전체 재시도 횟수 상한은 아니다.
종료 시 TERM으로 진행 작업 종료를 기다리며 60초 후 강제 종료될 수 있다. 현재 20/30초 제한은 ping에만 적용한다.
업무 태스크 추가 전에 종료·시간 제한·중복 처리와 사용자 확인 대기 시 Worker 종료 정책을 R2와 설계한다.

### Vision 호출량과 토큰 사용

Worker INFO 로그의 `Vision usage`로 모델·스키마별 응답 횟수, 입력·캐시 입력·출력 토큰 수와 요청 시간을 집계한다.
응답이 중간에 끝나도 공급자가 사용량을 보내면 기록한다. 수치가 없는 경우 `None`이며 0으로 계산하지 않는다.
HTTP 오류는 별도 상태 코드로 남는다. 사진, 요청·응답 본문, 키, 가구 ID는 이 로그에 넣지 않는다.
실제 청구 금액은 해당 프로젝트의 사용량·청구서에서 대조한다.

## 검증과 한계

- 단위 검사: 비밀번호 URL 인코딩·JSON 전용·빈 비밀번호 거부·다른 Worker 응답 거부·실패 시 결과 정리.
- CI: 일회성 Redis·동일 API 이미지의 Worker를 실행하고 큐 처리·결과 조회. CI 전용 네트워크 overlay는 서버에 적용하지 않는다.
- 2026-11-16 사용자 보고로 서버 Redis TLS·Worker healthy·smoke·reject-untrusted의 예상 결과를 확인했다. 아래 설치 명령은 최초 설치용이며 완료한 서버에서 인증서 생성 명령을 재실행하지 않는다.
- 2026-11-27 AWS Agent에서 MySQL 연결·smoke·미신뢰 Redis 인증서 거부 및 재부팅 후 Worker 자동 기동과 smoke를 사용자 보고로 확인했다. Broker 단절 복구와 API에서의 업무 작업 발행은 확인이 필요하다.
- 새 이미지 배포 실패 시 이전 Worker digest로 worker.env를 복원하고 동일 up 명령으로 교체한다. 데이터 볼륨을 삭제하지 않는다.

공식 근거: [Celery Redis 구성](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html), [Worker 실행·종료](https://docs.celeryq.dev/en/stable/userguide/workers.html).


### 식후 미응답 만료 작업 (API 서버)

마이그레이션 013·014와 새 API 이미지를 적용한 뒤 API 서버의 `/opt/fridge-planner/infra`에서 실행한다.

```bash
sudo docker compose --env-file .env -f compose.backend.yaml exec -T api python -m app.jobs.expire_meals
```

기본 한 번에 최대 50건을 종료한다. 실행 시작 시각까지 기한이 지난 작업을 페이지로 조회한다. 실패한 작업을 건너뛰고 다음 페이지를 확인하며, 실패한 작업은 다음 실행에서 다시 시도한다. 마감 전이거나 응답이 먼저 선점된 작업은 유지한다. 자동 실행이 필요한 환경에서는 이 디렉터리의 `worker/fridge-meal-expiry.service`와 `worker/fridge-meal-expiry.timer`를 API 서버의 `/etc/systemd/system/`에 설치한다. `sudo systemctl daemon-reload`와 `sudo systemctl enable --now fridge-meal-expiry.timer`를 실행한다. 실행 기록은 `sudo journalctl -u fridge-meal-expiry.service`로 확인한다.

B5 체크포인트에 같은 가구의 정리 대상 접시 사진이 있으면, 종료·기록과 같은 트랜잭션에서 내부 `meal_photo_cleanup` 목록에 정리 요청을 남긴다. 실제 객체 정리는 아래 작업에서 처리한다.


### 접시·식단표 사진 정리 작업 (API 서버)

마이그레이션 014·016·020·030와 새 API 이미지를 적용하고, 운영 사진 버킷 설정 및 API 역할의 사진 객체 읽기·쓰기·삭제 권한을 확인한 뒤 실행한다. 020은 작업 하나의 거절 사진과 최종 사진을 각각 예약할 수 있도록 정리 키를 `(job_id, image_id)`로 바꾼다. 030는 기존 정리 요청을 접시 사진으로 유지하고 식단표 요청 유형을 추가한다. 030 적용 → API 교체와 타이머 확인 → Worker 교체 순으로 배포한다.

```bash
sudo docker compose --env-file .env -f compose.backend.yaml exec -T api python -m app.jobs.cleanup_meal_photos
```

기본 실행 한 번에 최대 50건을 시도하며 실패도 포함한다. 오류와 미완료 요청은 10분 뒤부터 재시도할 수 있다. 시도 가능한 요청은 예약 시각이 오래된 순으로 처리하므로 앞 요청이 실패해도 뒤 요청이 다음 실행에서 처리된다. 판독 불가 식단표에서 DB 예약 재시도까지 실패한 결과(`cleanup_status: deferred`)는 API 컨테이너에서 `python -m app.jobs.cleanup_meal_photos --retry-schedule-job JOB_ID`로 해당 작업의 예약을 다시 넣는다. 예약과 작업 결과의 `queued` 변경을 한 트랜잭션에서 처리한다. 완료된 B 작업 상세 조회 시 해당 작업의 달력용 자르기와 원본 삭제를 즉시 시도한다. 미조회·실패한 요청과 그 외 정리 요청은 다음 타이머 실행에서 처리한다. 즉시 처리는 별도 스레드와 별도 DB 연결에서 짧은 S3 시간 제한(연결 2초·읽기 5초·재시도 없음)으로 돌고, 완료 조회 응답은 최대 8초만 기다린다. 더 걸리면 응답을 먼저 보내고 처리는 이어서 끝낸다. 타이머와 즉시 처리는 요청마다 처리 전에 10분 선점(`next_attempt_at`)을 걸고, 선점에 실패한 요청은 건너뛴다. 처리 도중 멈추면 선점이 끝난 뒤 다시 처리된다. 잘못된 자르기 좌표는 값 없이 경고하고 달력용 사진을 만들지 않는다. 사용자가 삭제 중인 사진의 달력용 객체 삭제는 일반 사진 삭제 복구 경로에서 처리한다(#102).

자동 실행이 필요한 경우 `worker/fridge-meal-photo-cleanup.service`와 `worker/fridge-meal-photo-cleanup.timer`를 API 서버의 `/etc/systemd/system/`에 설치한다. `sudo systemctl daemon-reload` 후 `sudo systemctl enable --now fridge-meal-photo-cleanup.timer`를 실행한다. 기본 주기는 이전 실행 종료 후 5분이고 서비스 실행 제한은 120초다. `sudo journalctl -u fridge-meal-photo-cleanup.service`에서 `completed`와 `pending`을 확인한다.

### 작업 알림 자동 재발행 (API 서버)

마이그레이션 017을 먼저 적용한 뒤 API·Worker를 배포한다. 재개 API도 017의 컬럼을 사용한다. Worker가 업무 Tool 팩토리를 사용하고 Redis에서 `oneeat.run_job`을 받을 수 있는 환경에서만 사용한다. API 서버에서 Worker 연결을 확인한 뒤 다음 명령을 실행한다.

```bash
cd /opt/fridge-planner/infra
sudo docker compose --env-file .env -f compose.backend.yaml exec -T api \
  python -m app.jobs.dispatch --auto
```

이 모드는 마지막 작업 전이 후 2분이 지난 A·B·C의 `queued`·`resuming` 작업을 한 번에 최대 50건 조회한다. 발행 전에 조건부 UPDATE로 5분의 재발행 간격을 예약한다. 발행이 실패하거나 프로세스가 종료돼도 간격이 지나면 다시 대상이 된다. 개별 발행 오류는 기록하고 나머지를 처리한 뒤 실패로 종료한다. 브로커 연결 오류는 배치를 중단한다. 새 재개 응답을 수락하면 이전 예약을 비운다. Redis에 이미 같은 알림이 있으면 Worker의 조건부 선점이 중복 실행을 막는다. 수동 `dispatch`는 기존 대상과 동작을 유지한다.

자동 실행은 배포 커밋의 `fridge-job-auto-dispatch.service`와 `fridge-job-auto-dispatch.timer`를 API 서버의 `/etc/systemd/system/`에 설치한 뒤 `sudo systemctl daemon-reload`, `sudo systemctl enable --now fridge-job-auto-dispatch.timer`로 설정한다. 실행 결과는 `sudo journalctl -u fridge-job-auto-dispatch.service`에서 확인한다. 위 사전 조건이 충족될 때까지 운영 타이머는 비활성화 상태로 둔다.

### 격리 시연의 도전 채소 설정

#233의 API·Worker 이미지와 마이그레이션 015가 적용된 격리 환경을 사용한다. 활성 부모와 아이가 있는 시연 가구를 만들고, 서비스 이용·민감정보 동의 및 가구원의 알레르기 상태를 입력한다. 위 절차로 C001 합성 카탈로그를 생성하고 마운트한다.

Agent 호스트에서 격리 MySQL 컨테이너를 확인한다. 아래 예시는 데이터 Compose 프로젝트가 `fridge-data-demo`인 경우다. 다른 격리 프로젝트를 사용 중이면 해당 이름으로 바꾼다. Docker에서 읽은 격리 DB UUID가 Worker의 실제 연결과 일치해야 저장된다.

```bash
cd infra
demo_data_project=fridge-data-demo
demo_mysql_container=$(docker ps -q \
  --filter "label=com.docker.compose.project=$demo_data_project" \
  --filter "label=com.docker.compose.service=mysql")
test -n "$demo_mysql_container" &&
demo_mysql_uuid=$(docker exec "$demo_mysql_container" cat /var/lib/mysql/auto.cnf |
  awk -F= '$1 == "server-uuid" {print $2}') &&
test -n "$demo_mysql_uuid" &&
docker compose -p fridge-agent-demo --env-file demo-worker.env \
  -f compose.worker.yaml -f compose.worker.demo.yaml exec -T worker \
  python - --household-id '<시연 가구 UUID>' --parent-id '<활성 부모 UUID>' \
  --vegetable '브로콜리' --demo-mysql-server-uuid "$demo_mysql_uuid" \
  < worker/demo/seed_challenge.py
```

C001 기준으로 R3 검사를 통과한 브로콜리 또는 당근을 최초 도전으로 저장한다. 시작일은 KST 오늘이다. 같은 날 동일 명령을 다시 실행하면 첫 저장 결과를 반환한다. 이미 다른 도전이 설정된 가구는 변경하지 않는다. 출력에는 **합성 검수 시연 데이터**를 표시한다.

KST 당일 저녁 계획을 시작해 A의 `challenge_status: keep`, 승인 결과의 도전 채소, 아이별 B의 맛봄 질문을 확인한다. #235가 적용된 이미지에서는 새 키로 당일 쉬기 계획을 시작하고 A의 `challenge_status: skipped`, 승인 결과의 `challenge_vegetable: null`, B의 맛봄 질문 생략을 확인한다. 실행 결과는 [#125](https://github.com/lgaxschool-main-project-team1/fridge-planner/issues/125)에 합성 데이터임을 표시해 남긴다.

### 중단된 Worker의 running 작업 수동 회수

먼저 019를 적용한 새 Worker에서 실행을 선점한 작업에만 사용한다. Agent 서버의 현재 Worker 컨테이너에서 아래 명령으로 읽기 전용 선점 정보를 확인한다.

```bash
sudo docker exec fridge-agent-worker-1 python -m app.jobs.recover_running '<job UUID>'
```

`claimed_by`·`claimed_at`·`claimed_task_id`를 대조해 당시 Worker 프로세스의 종료를 호스트 로그나 실행 기록에서 확인한다. 같은 이름의 Worker가 선점 이후 재시작했다는 기록도 근거가 된다. 프로세스 종료 확인은 필수다. Celery active 조회는 응답한 Worker의 실행 목록만 보여 주므로, 다른 Worker만 응답하면 원래 실행이 끝났는지는 알 수 없다. 종료를 확인한 태스크 ID를 아래 명령에 지정한다. active 조회에 태스크가 보이거나 응답한 Worker가 없으면 명령이 중단된다.

```bash
sudo docker exec fridge-agent-worker-1 python -m app.jobs.recover_running '<job UUID>' \
  --confirmed-stopped-task '<확인한 태스크 ID>'
```

`queued`·`resuming`은 원장 상태·버전·선점 정보가 그대로일 때만 회수한다. 재개 데이터는 유지한다. `updated: true`로 회수되면 2분 뒤부터 [자동 재발행](#작업-알림-자동-재발행-api-서버) 대상이 된다. 타이머가 꺼져 있다면 업무 Tool 팩토리와 큐 소비가 준비된 환경에서, 회수 후 2분이 지난 뒤 API 서버의 다음 명령으로 재발행한다. 급식 그래프 C도 이 배치의 대상이다. 배치 한도에 걸리면 작업 상태를 확인하고 필요할 때 다시 실행한다.

```bash
cd /opt/fridge-planner/infra
sudo docker compose --env-file .env -f compose.backend.yaml exec -T api \
  python -m app.jobs.dispatch --auto
```

`manual`은 원장과 체크포인트를 유지한다. 종료가 확인된 `manual` 작업을 끝내기로 결정한 경우에만 같은 회수 명령에 `--fail`을 추가해 `WORKER_LOST`로 종료한다. 다시 중단된 재개 작업은 보존한 수락 버전과 판정 조건이 달라질 수 있으므로 `manual` 판정을 따른다.

### 오래된 사진 저장 작업 회수

마이그레이션 027을 적용한 뒤 운영자가 지정한 시간보다 오래된 항목을 미리 볼 수 있다.
예를 들어 API 서비스 컨테이너에서 다음을 실행한다.

```bash
python -m app.jobs.recover_images --older-than-hours 24
```

미리보기는 상태별 개수를 출력한다. 다음 묶음이 있으면 `next_cursor`도 출력한다. 실패한 행이 있어도 동일한 실행 옵션에 `--after "<next_cursor>"`를 덧붙여 다음 묶음을 처리할 수 있다. 새 회수 작업을 시작할 때는 커서를 생략한다. 적용할 때만 `--apply-to-bucket <설정된 사진 버킷>`을 덧붙인다.
삭제 중이거나 업로드에 실패한 사진을 정리하고, 달력 키가 기록된 마무리 중 사진은 원본을 지우고 달력 키를 보존한다.
이미 정리 큐에 있는 사진은 큐에 맡긴다. 진행 중인 업로드 또는 달력 키가 기록되지 않은 사진은 개별 확인이 필요하다.
