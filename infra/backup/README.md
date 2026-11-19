# MySQL 논리 백업·격리 복원 검사

## 범위와 상태

R6 운영 도구다. `fridge_planner` 스키마·데이터·트리거·루틴·이벤트를 SQL gzip으로 저장한다.
운영 DB는 mysqldump로 읽기만 하며, 복원은 새 UUID 이름의 컨테이너·볼륨에만 수행한다.
가구 권한·확인 이력 등 업무 테이블이 추가되면 이 백업에 포함되지만 현재 업무 스키마 구현을 의미하지 않는다.
서버 적용·실제 데이터 복원·외부 보관·자동 스케줄·보존 기간은 아직 미검증 또는 미설정이다.

포함하지 않는 것: MySQL 계정·권한, 서버 설정·비밀번호·TLS 키, Redis, Object Storage 사진.
사진 복구에는 객체와 이미지 메타데이터의 일관성·별도 백업/보존 정책이 필요하다.

## 백엔드 서버 적용 — root에서 수동 실행

`infra/scripts/mysql_backup.py`를 `/opt/fridge-planner/infra/scripts/`로 복사한다.
기존 data.env와 두 데이터 Compose를 사용하며 비밀번호를 새로 생성하지 않는다.

```bash
cd /opt/fridge-planner/infra
python3 scripts/mysql_backup.py backup
```

성공 시 `/var/backups/fridge-planner/fridge_planner-날짜-식별자.sql.gz`와 같은 이름의 `.json` 명세가 생성된다.
출력된 정확한 경로를 다음 명령에 넣는다. 스키마가 비어 있으면 복원 검사도 빈 DB만 확인한 것이다.

```bash
python3 scripts/mysql_backup.py verify /var/backups/fridge-planner/생성된파일.sql.gz
```

검사기는 SHA-256·gzip을 확인하고, 원본 컨테이너와 같은 로컬 MySQL 이미지 ID로 임시 DB를 만든다.
공개 포트·외부 네트워크·운영 볼륨 연결 없이 임시 DB에 SQL을 읽고 `CHECK TABLE`을 실행하고 상태가 OK인지 확인한다.
성공·실패 모두 해당 임시 컨테이너와 전용 볼륨만 삭제한다. 운영 DB에 복원하는 명령이나 대상 선택 옵션은 제공하지 않는다.
`Cleanup incomplete`가 나오면 출력된 임시 볼륨을 점검한다. 강제 프로세스 종료·서버 중단 때도 임시 자원이 남을 수 있다.
이미지 정리 전에 복원에 필요한 MySQL 이미지 digest·버전을 보존한다. 외부 서버로 옮기면 명세의 로컬 이미지 ID가 없을 수 있으므로 이미지 확보·전송도 복구 계획에 포함한다.

## 일관성·민감정보·운영 제약

- InnoDB 테이블만 지원하며 비트랜잭션 테이블이 있으면 중단한다. 백업 중 CREATE/ALTER/DROP/TRUNCATE 등 DDL을 실행하지 않는다. 일반 InnoDB 쓰기는 single-transaction 스냅샷 기준이다.
- 초기는 컨테이너 내부 소켓과 root 비밀번호 파일을 사용한다. 외부 root 접속을 허용하지 않는다. 향후 백업 전용 권한 계정을 검토한다.
- 백업 디렉터리는 0700, SQL·압축 파일·명세는 0600이다. 비밀번호·행 데이터·SQL 오류 원문을 출력하지 않는다.
- 현재 파일은 암호화되지 않은 DB 내용이다. gzip·체크섬은 암호화나 진위 인증이 아니다. 신뢰할 수 있는 본인 백업만 복원 검사에 사용한다.
- 백업 생성과 복원 중에는 임시 비압축 SQL도 사용하므로 여유 디스크 공간과 추가 MySQL 실행 메모리가 필요하다. 명령별 제한 시간은 300초, 기동 대기는 약 180초다. 대규모 DB용 도구는 아니다.
- SQL 가져오기·테이블 검사 성공은 모든 업무 데이터의 정합성 검증을 대신하지 않는다. 업무 테이블 추가 후 가족 조건·승인 이력·재고 등의 핵심 값과 건수 대조를 추가한다.
- 동일 서버의 백업만으로 서버·디스크 손실을 대비할 수 없다. 별도 비공개 저장소에 암호화해 반출·접근 제한하고 복원 검증해야 운영 백업이 완성된다.
- 외부 반출·자동 삭제·스케줄은 이번 도구에 없다. 보존 기간·실행 주기·실패 알림은 팀 합의 후 추가한다. 앱 롤백과 DB 복원은 별도 절차다.

## 검증

단위 검사: 완전한 파일만 발행, 실패한 dump 정리, 권한, 체크섬 변조·이미지 명세 거부, 복원 실패 시 격리 자원만 정리.
CI는 일회성 MySQL의 테스트 행을 포함한 DB를 백업하고 별도 컨테이너에 실제 복원한다. 실제 서버 검증과 구분한다.

공식 근거: [mysqldump](https://dev.mysql.com/doc/refman/8.4/en/mysqldump.html), [SQL 백업 복원](https://dev.mysql.com/doc/refman/8.4/en/reloading-sql-format-dumps.html).
