# MySQL 논리 백업·격리 복원 검사

## AWS 백업 운영 — 2026-11-27

AWS 서울 API 서버에서 매일 03:00 KST에 최대 5분 지연을 두고 실행한다. `Persistent=true`이므로 서버가 정지 중 놓친 실행은 시작 이후 보충된다. AWS에서 수동 실행, systemd 서비스·타이머 실행, S3 왕복 체크섬 일치와 Mac 복호화를 사용자 보고로 확인했다.

| 항목 | 현재 AWS 설정 |
| --- | --- |
| 실행 파일 | `/opt/fridge-planner/infra/scripts/scheduled_backup.py` |
| 덤프·복원 도구 | 같은 디렉터리의 `mysql_backup.py` 및 현재 배포의 `data.env`, 데이터 Compose 두 파일 |
| 공개키 | `/opt/fridge-planner/infra/secrets/backup_age_recipient.txt`, 0600. Mac에 복호화 개인키 보관 |
| 원격 보관 | `oneeat-backups-146415808960-ap-northeast-2-an`의 `mysql/`, 서울 리전, API EC2 역할 |
| 상태 파일 | `/var/backups/fridge-planner/last-attempt.json`, `last-success.json` |

**서버 적용.** 검토한 커밋의 `scheduled_backup.py`와 `mysql_backup.py`를 API 서버의 `/opt/fridge-planner/infra/scripts/`에 배치한다. 두 스크립트와 systemd 유닛은 API 자동 배포에 포함되지 않는다. 기존 공개키는 같은 위치에 유지한다.

`/etc/oneeat/mysql-backup.env`에 아래 값을 설정한다. 서비스는 두 값을 `--bucket`과 `--region`으로 함께 전달한다. AWS 경로는 API EC2 IAM 역할로 S3에 접근한다.

```ini
ONEEAT_BACKUP_BUCKET=oneeat-backups-146415808960-ap-northeast-2-an
ONEEAT_BACKUP_REGION=ap-northeast-2
```

기존 타이머가 설치된 서버라면 타이머를 일시 중지하고 백업 서비스가 실행 중이면 종료를 기다린다. 기존 서비스 유닛을 백업해 둔 뒤 이 저장소의 `fridge-mysql-backup.service`와 `fridge-mysql-backup.timer`를 `/etc/systemd/system/`에 배치한다. 새 서비스 수동 실행이 통과한 뒤 타이머를 활성화한다. 수동 실행에 성공하면 S3 백업이 한 건 추가된다. 전환 실패 시 기존 유닛을 복원해 쓰도록 `scheduled_backup_aws.py`는 전환 검증 중 보관한다.

```bash
sudo systemctl daemon-reload
sudo systemctl start fridge-mysql-backup.service
sudo systemctl show fridge-mysql-backup.service -p Result -p ExecMainStatus
sudo systemctl enable --now fridge-mysql-backup.timer
systemctl list-timers --all fridge-mysql-backup.timer
systemctl show fridge-mysql-backup.timer -p LastTriggerUSec
sudo journalctl -u fridge-mysql-backup.service -n 20 --no-pager
```

외부 복구 검증은 `last-success.json`의 버킷·객체 키·SHA-256으로 S3 파일을 내려받아 비교하고, Mac에서 개인키로 복호화해 SQL gzip과 JSON 명세를 확인했다. 업무 데이터의 외부 복원과 서버 손실 복구는 확인이 필요하다.

## 범위와 상태

R6 운영 도구다. `fridge_planner` 스키마·데이터·트리거·루틴·이벤트를 SQL gzip으로 저장한다.
운영 DB는 최초 조회한 컨테이너 ID로 엔진 검사와 mysqldump를 고정한다. 중간에 컨테이너가 제거되면 새 서비스로 전환하지 않고 실패한다. 운영 DB는 읽기만 하며, 복원은 새 UUID 이름의 컨테이너·볼륨에만 수행한다.
가구 권한·확인 이력 등 업무 테이블이 추가되면 이 백업에 포함되지만 현재 업무 스키마 구현을 의미하지 않는다.
2026-11-19 사용자 실행·결과 보고 기준, 서버에서 논리 백업 생성과 새 임시 DB의 격리 복원 검사가 성공했다. 확인한 백업은 `/var/backups/fridge-planner/fridge_planner-20261119T050311Z-ef15b584.sql.gz`다. 운영 DB 덮어쓰기 복원·업무 데이터 정합성·외부 보관·자동 스케줄·서버 손실 복구는 당시 검증 범위에서 제외됐다. 보존 기간은 미확정이다.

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
삭제 오류·시간 초과가 나도 컨테이너와 볼륨 정리를 각각 시도한다. `Cleanup incomplete`가 나오면 출력된 임시 컨테이너·볼륨을 점검한다. 강제 프로세스 종료·서버 중단 때도 임시 자원이 남을 수 있다.
이미지 정리 전에 복원에 필요한 MySQL 이미지 digest·버전을 보존한다. 외부 서버로 옮기면 명세의 로컬 이미지 ID가 없을 수 있으므로 이미지 확보·전송도 복구 계획에 포함한다.

## 일관성·민감정보·운영 제약

- InnoDB 테이블만 지원하며 비트랜잭션 테이블이 있으면 중단한다. 백업 중 CREATE/ALTER/DROP/TRUNCATE 등 DDL을 실행하지 않는다. 일반 InnoDB 쓰기는 single-transaction 스냅샷 기준이다.
- 초기는 컨테이너 내부 소켓과 root 비밀번호 파일을 사용한다. 외부 root 접속을 허용하지 않는다. 향후 백업 전용 권한 계정을 검토한다.
- 백업 디렉터리는 0700, SQL·압축 파일·명세는 0600이다. 비밀번호·행 데이터·SQL 오류 원문을 출력하지 않는다.
- 현재 파일은 암호화되지 않은 DB 내용이다. gzip·체크섬은 암호화나 진위 인증이 아니다. 신뢰할 수 있는 본인 백업만 복원 검사에 사용한다.
- 백업 생성과 복원 중에는 임시 비압축 SQL도 사용하므로 여유 디스크 공간과 추가 MySQL 실행 메모리가 필요하다. 명령별 제한 시간은 300초, 기동 대기는 약 180초다. 대규모 DB용 도구는 아니다.
- SQL 가져오기·테이블 검사 성공은 모든 업무 데이터의 정합성 검증을 대신하지 않는다. 업무 테이블 추가 후 가족 조건·승인 이력·식후·맛봄 기록 등의 핵심 값과 건수 대조를 추가한다.
- 동일 서버의 백업만으로 서버·디스크 손실을 대비할 수 없다. 별도 비공개 저장소에 암호화해 반출·접근 제한하고 복원 검증해야 운영 백업이 완성된다.
- 외부 반출·자동 삭제·스케줄은 이번 도구에 없다. 보존 기간·실행 주기·실패 알림은 팀 합의 후 추가한다. 앱 롤백과 DB 복원은 별도 절차다.

## 검증

단위 검사: 완전한 파일만 발행, 실패한 dump 정리, 권한, 체크섬 변조·이미지 명세 거부, 복원 실패 시 격리 자원만 정리.
CI는 일회성 MySQL의 테스트 행을 포함한 DB를 백업하고 별도 컨테이너에 실제 복원한다. 실제 서버 검증과 구분한다.

공식 근거: [mysqldump](https://dev.mysql.com/doc/refman/8.4/en/mysqldump.html), [SQL 백업 복원](https://dev.mysql.com/doc/refman/8.4/en/reloading-sql-format-dumps.html).

## 외부 저장소 준비

백업은 사진 버킷과 분리한 비공개 백업 전용 버킷으로 반출한다. 수동 암호화·반출·다운로드 후 격리 복원은 아래 최신 사용자 보고 기준 빈 DB에서 성공했다. 2026-11-21 사용자 출력에서 정기 백업 타이머 트리거와 암호화 백업 업로드·재다운로드 검증 성공을 확인했다. 생성 순서와 권한 설계는 [Object Storage 준비](../storage/README.md)를 따른다.


### 백업 자격·암호화 초기 검증 — 2026-11-19 사용자 보고

- 백업 전용 계정·정책·키를 준비하고 backend에 `backup_storage_access_key`, `backup_storage_secret_key`로 분리 저장했다고 보고했다. 테스트 객체 업로드·다운로드·바이트 비교·삭제 요청 성공, 사진 버킷 목록 조회 AccessDenied를 확인했다. 업로드 전용/삭제 방지 권한은 아니다. 삭제 후 부재·비인증 백업 접근·기존 백업 덮어쓰기 차단은 별도 미검증이다.
- Mac age 1.3.2와 서버 age 1.1.1로 임시 문장을 서버에서 암호화한 뒤 Mac에서 복호화·원문 비교에 성공했다고 보고했다. 서버 공개키는 `/opt/fridge-planner/secrets/backup_age_recipient.txt`, Mac 개인키는 `~/.config/fridge-planner/backup/identity.txt`다. 키 원문은 수집·기록하지 않는다.
- 개인키의 별도 복구용 사본 보관은 미완료다. 실제 DB 백업 암호화·외부 업로드·재다운로드·격리 복원은 아직 미검증이다. 임시 문장 복호화 성공을 DB 외부 복구 성공으로 표시하지 않는다.


### 암호화 백업 외부 왕복·격리 복원 성공 — 2026-11-19 사용자 보고

- 대상 덤프: `fridge_planner-20261119T074609Z-bca805c4.sql.gz`와 해당 `.json` 명세. 생성 직후 격리 복원 성공을 보고했다(`objects: 0`).
- 두 파일을 tar로 묶어 backend의 age 공개키로 암호화한 후 비공개 백업 버킷에 업로드했다. 객체 키: `mysql/2026/11/19/e89f21daa8a8415e973b7638ce61136e/fridge_planner-20261119T074609Z-bca805c4.sql.gz.tar.age`.
- 서버에서 업로드 객체를 다시 내려받아 암호문 SHA-256 일치를 확인했다. 외부 객체를 별도로 재다운로드해 Mac으로 전달하고 로컬 개인키로 복호화했다. 예상한 일반 파일 두 개와 명세의 덤프 SHA-256 일치도 확인했다.
- 복호화한 파일은 서버의 `/var/backups/fridge-planner/external-verified-bca805c4/`에 별도로 전달해 격리 복원·테이블 검사를 성공했다고 보고했다(`objects: 0`). 운영 DB에 덮어쓰지 않았다.
- 검증 범위는 **업무 객체가 없는 빈 DB의 암호화 외부 보관·왕복·격리 복원 경로**다. 업무 데이터 정합성·계정/권한·사진 복구·서버 전체 손실 복구 완료를 뜻하지 않는다. 실제 업무 테이블·데이터 추가 후 재검증한다.
- 남은 운영 준비: 개인키 별도 복구용 사본 보관, 백업 삭제·덮어쓰기 방지, 보존 정책·실패 알림, 별도 복구 담당자 자격, 신뢰할 수 있는 원본 해시/이미지 보존, 임시 복호화 파일 정리. 백업 키는 삭제 요청도 가능하므로 불변 백업이라고 표현하지 않는다.
- 서버/Mac 임시 파일과 암호화 이전 로컬 덤프는 자동 정리하지 않았다. 저장소 객체와 검증 원본을 구분해 보존·정리하며, 개인키나 백업 버킷 전체를 삭제하는 명령을 사용하지 않는다.

## 정기 실행 이력 — 네이버 클라우드

아래는 전환 전 운영 기록이다. 현재 저장소의 systemd 서비스 유닛은 위 AWS 환경 파일과 함께 사용한다.

`infra/scripts/scheduled_backup.py`는 다음 순서를 실행한다.

1. 백업 전용 키·age 공개키 파일의 존재·일반 파일 여부·비공개 권한 확인
2. 기존 `mysql_backup.backup`으로 새 덤프·명세 생성
3. 새 임시 MySQL에서 격리 복원·테이블 검사; 실패하면 업로드 중단
4. 덤프와 명세를 tar로 묶어 서버 공개키로 age 암호화
5. 백업 전용 키로 비공개 버킷 업로드 후 재다운로드 SHA-256 비교
6. 실행 상태 기록. 서버에는 개인키가 없으므로 재다운로드 파일의 복호화·DB 복원은 수행하지 않음

수동으로 검증한 외부 복호화·격리 복원 절차를 대체하지 않는다. 업무 객체가 0개면 빈 DB라는 메시지를 남긴다.

### 파일·자격과 실패 처리

- 서버에 `scripts/mysql_backup.py`, `scripts/scheduled_backup.py`를 함께 배치한다. Python 3.12·Docker/Compose·age·AWS CLI가 필요하다.
- 키 경로는 `/opt/fridge-planner/secrets/backup_storage_access_key`, `backup_storage_secret_key`, `backup_age_recipient.txt`다. 비밀 파일은 0600, 디렉터리는 0700으로 유지한다. 사진 키·개인키를 주입하지 않는다.
- 기본 출력은 `/var/backups/fridge-planner`다. 덤프·명세·암호문을 보존하며 **로컬·원격 백업 자동 삭제는 하지 않는다**. 디스크·저장 용량은 운영자가 확인한다.
- 자동 실행과 같은 스크립트의 수동 실행은 `.scheduled-backup.lock`으로 중복을 막는다. 기존 `mysql_backup.py` 단독 실행이나 DDL 작업까지 잠그지는 않으므로 백업 시간에 별도로 실행하지 않는다.
- `last-attempt.json`은 진행 단계·성공/실패·오류 유형을, `last-success.json`은 마지막 성공을 기록한다. 실패는 종료 코드 1이며 기존 성공 기록을 지우지 않는다. 원문 오류·행 데이터·키는 로그에 출력하지 않는다.
- 암호화 실패 시 업로드하지 않는다. 업로드 후 재다운로드 실패·체크섬 불일치면 실패로 남기고 로컬 암호문과 원격 객체를 자동 삭제하지 않는다. 원격 업로드만 끝났어도 복구 검증 성공으로 기록하지 않는다.
- 프로세스 강제 종료·서버 장애 때 `last-attempt.json`이 running 상태로 남을 수 있다. systemd 상태·종료 코드·journal과 함께 판단한다. 임시 MySQL 자원 및 임시 평문 파일이 남았는지 점검한다.
- 기록은 완료 당시 확인 근거이며 이후 변조·삭제를 방지하는 서명이나 불변 보관이 아니다. 개인키 별도 사본 보관·정기 복구 훈련·백업 삭제 방지는 여전히 남은 작업이다.

### 서버 수동 실행을 먼저 검증

이 파일들을 백엔드 서버의 `/opt/fridge-planner/infra/` 아래 동일 경로에 복사한 뒤 수행한다. GitHub API 배포는 이 호스트 스크립트를 자동 설치하지 않는다.

```bash
sudo python3 /opt/fridge-planner/infra/scripts/scheduled_backup.py
sudo cat /var/backups/fridge-planner/last-attempt.json
sudo cat /var/backups/fridge-planner/last-success.json
```

**제안 일정:** 매일 한국 시간 03:00~03:05. 팀 운영 시간과 서버 여유 메모리를 확인한 후 활성화한다. 스크립트의 매회 격리 복원은 추가 MySQL 메모리·CPU·디스크를 사용한다.

```bash
sudo install -m 644 /opt/fridge-planner/infra/backup/fridge-mysql-backup.service /etc/systemd/system/
sudo install -m 644 /opt/fridge-planner/infra/backup/fridge-mysql-backup.timer /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/fridge-mysql-backup.service /etc/systemd/system/fridge-mysql-backup.timer
sudo systemctl daemon-reload
sudo systemctl start fridge-mysql-backup.service
sudo systemctl status fridge-mysql-backup.service --no-pager
sudo journalctl -u fridge-mysql-backup.service -n 30 --no-pager
```

oneshot 정상 종료 후 inactive(dead)는 정상일 수 있다. `Result=success`, `ExecMainStatus=0`과 성공 기록을 함께 확인한다. 실패면 타이머를 켜지 않고 마지막 단계와 도구·권한·디스크·메모리를 확인한다.

```bash
sudo systemctl show fridge-mysql-backup.service -p Result -p ExecMainStatus
# 수동 서비스 실행 성공과 제안 일정 확인 후에만 활성화
sudo systemctl enable --now fridge-mysql-backup.timer
sudo systemctl list-timers --all fridge-mysql-backup.timer
```

`Persistent=true`이므로 꺼져 있던 동안 놓친 실행은 재활성화 시 보충될 수 있다. 매일 실제 실행 결과도 journal과 마지막 성공 시각으로 확인한다. 이 구성은 실패를 **기록**하지만 외부 알림을 보내지 않는다.

중단/복구: `sudo systemctl disable --now fridge-mysql-backup.timer`로 다음 예약 실행을 중단한다. 실행 중 서비스는 별도로 계속될 수 있으므로 상태를 확인한다. 정상 종료를 기다린 뒤 스크립트·unit 수정, daemon-reload, 수동 성공 확인 후 타이머를 다시 활성화한다. DB·버킷·개인키를 삭제하거나 운영 DB를 덮어쓰는 복구는 하지 않는다.

### 검증 상태

로컬 모의 검사: 성공·빈 DB 기록, 격리 복원/암호화 실패 시 업로드 차단, 재다운로드 손상 시 실패, 기존 성공 보존, 키 파일 권한·심볼릭 링크 거부, 환경 자격 혼입 방지, 동시 실행 거부.
백엔드에서 수동 실행과 암호화 파일의 업로드·재다운로드 검증에 성공했다(사용자 보고, 복원 대상 객체 0개). systemd 서비스의 Result=success와 ExecMainStatus=0을 확인했고, 사용자가 타이머 활성화를 보고했다. 2026-11-21 사용자 제공 출력에서 타이머 트리거(09:34:53 KST)와 암호화 백업 업로드·재다운로드 검증 성공 로그(09:35:11)를 확인했다. 타이머 기반 실행 성공은 확인했으며, 이 트리거가 재기동 후 보충 실행이었는지는 확인하지 않았다.

공식 근거: [systemd timer](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html), [age](https://github.com/FiloSottile/age#readme).
