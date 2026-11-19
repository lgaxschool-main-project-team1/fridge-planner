# 팀 Git 사용 가이드 — 처음 시작부터 첫 PR까지

**처음 오셨다면 1단계부터, 이미 준비했다면 4단계부터 따라오세요.** Git 명령을 외우지 않아도 도우미 메뉴에서 작업할 수 있습니다.

## 먼저 알아둘 세 가지

| 용어 | 쉽게 말하면 |
| --- | --- |
| 브랜치 | 내 작업을 따로 진행하는 공간 |
| 커밋 | 선택한 변경을 내 컴퓨터에 저장한 기록 |
| push / PR | push는 GitHub에 올리기, PR은 팀 코드에 합쳐 달라는 요청 |

**팀 흐름: 최신 develop → 내 브랜치 → 커밋 → push → develop PR → 검토 → Squash 병합.**
`main`·`develop`에 직접 push하지 않습니다. 배포는 담당자가 `develop → main` 릴리스 PR로 진행합니다.

## 1단계 · GitHub 초대 수락하기

1. 팀에서 사용할 GitHub 계정으로 로그인합니다.
2. 이메일 또는 GitHub 알림의 조직·저장소 초대를 수락합니다.
3. [팀 저장소 열기](https://github.com/lgaxschool-main-project-team1/fridge-planner)를 눌러 코드가 보이는지 확인합니다.
4. 404·접근 불가 화면이면 R6에게 GitHub 아이디를 알려 접근 권한을 확인합니다. 비밀번호나 토큰은 보내지 않습니다.

## 2단계 · Git과 Python 준비하기 — 처음 한 번

이미 설치돼 있다면 버전 확인만 하면 됩니다. 도우미에는 **Git과 Python 3.10 이상**이 필요합니다. 신규 설치는 지원 중인 최신 안정 버전을 선택하세요. 프로젝트 백엔드 실행 환경과 도우미 실행 환경은 별개입니다.

| Windows | Mac |
| --- | --- |
| [Git for Windows 설치](https://git-scm.com/install/windows) | 터미널에서 `git --version`. 미설치면 `xcode-select --install` 후 설치 안내 진행 |
| [Python 설치](https://www.python.org/downloads/) | [Python 설치](https://www.python.org/downloads/) |
| 시작 메뉴 → PowerShell 열기 | 응용 프로그램 → 유틸리티 → 터미널 열기 |

설치 후 **터미널을 새로 열어** 아래 명령을 확인합니다.

Windows:

```powershell
git --version
py -3 --version
```

`py`를 찾지 못하면 `python --version` 또는 `python3 --version`도 확인합니다. 모두 찾지 못하면 설치·PATH 설정을 확인합니다.

Mac:

```bash
git --version
python3 --version
```

Git과 Python 버전이 표시되면 준비 완료입니다. 도우미만 쓰기 위해 Docker·pip 패키지·가상환경을 설치할 필요는 없습니다.

## 3단계 · 팀 프로젝트를 내 컴퓨터로 받기 — 처음 한 번

**프로젝트는 `git clone`으로 받습니다. GitHub의 Download ZIP으로 받은 프로젝트 폴더는 Git 저장소가 아닙니다.** 이미 clone했다면 다시 받지 않습니다.

### Windows

PowerShell에서 실행합니다. 홈 폴더 아래 `Projects`에 프로젝트가 생성됩니다.

```powershell
New-Item -ItemType Directory -Force "$HOME\Projects" | Out-Null
Set-Location "$HOME\Projects"
git clone https://github.com/lgaxschool-main-project-team1/fridge-planner.git
Set-Location fridge-planner
git status
```

### Mac

터미널에서 실행합니다.

```bash
mkdir -p ~/Projects
cd ~/Projects
git clone https://github.com/lgaxschool-main-project-team1/fridge-planner.git
cd fridge-planner
git status
```

인증 창이 뜨면 팀 저장소 권한을 가진 GitHub 계정으로 로그인합니다. 인증 오류가 나면 아래 ‘문제 해결’을 확인하세요.
`git status`에 브랜치 정보가 나오면 프로젝트 받기가 완료된 것입니다.

## 4단계 · 도우미 실행·작성자 설정하기

도우미는 저장소의 `tools/github-helper/`에 있습니다. 아직 도우미 PR이 `develop`에 병합되기 전이라면 아래 ZIP을 사용하세요. 이 문서에 첨부된 **도우미 ZIP**을 별도로 받아 압축 해제해도 됩니다. 이것은 프로젝트 ZIP과 다른, 실행 도구 묶음입니다.

| 운영체제 | 실행할 파일 |
| --- | --- |
| Windows | `start-windows.cmd` 더블클릭 |
| Mac | `start-mac.command` 실행 |

실행기·`github-helper.ps1`·`github_helper.py`는 **같은 폴더에 유지**합니다. 창을 켜는 것만으로 커밋·push가 실행되지는 않습니다.

**저장소 안의 실행기를 실행하면 프로젝트를 자동으로 찾아 경로 입력을 생략합니다.** 따로 압축 해제한 실행기라면 현재 터미널 폴더도 확인합니다. 둘 다 팀 저장소가 아닐 때만 경로를 묻습니다.

도우미가 **프로젝트 폴더 경로**를 물으면 3단계에서 받은 `fridge-planner` 폴더의 전체 경로를 입력합니다. 파일 탐색기·Finder에서 해당 경로를 확인할 수 있습니다. 이미 프로젝트 폴더에서 실행했다면 Enter로 현재 폴더를 선택해도 됩니다.

최초 한 번 **9번 ‘작성자 설정’**에서 이름·GitHub 등록 이메일 또는 noreply 이메일을 입력합니다. 이 설정은 해당 저장소에만 적용되며 GitHub 비밀번호를 저장하지 않습니다.

메뉴가 열리면 준비 완료입니다. 각 기능은 Git 상태를 확인하고 실행하므로 오류가 나면 그대로 중단하고 안내를 읽습니다.

## 5단계 · 새 작업 브랜치 만들기 — 작업마다

**도우미 2번**을 선택합니다. 브랜치 전체 이름을 외우지 않아도 됩니다.

| 순서 | 화면에서 입력할 것 | 예시 |
| --- | --- | --- |
| 1 | 작업 종류 선택 | Enter = 기능 추가 / 2 = 오류 수정 / 3 = 문서 |
| 2 | 담당 파트 | `6` 또는 `R6` — 다음에는 Enter로 재사용 |
| 3 | 짧은 영문 작업명만 입력 | `household auth` |
| 4 | 자동 생성 이름 확인 후 `y` | `feat/r6-household-auth` |

띄어쓰기·밑줄은 자동으로 하이픈이 되고 영문은 소문자로 바뀝니다. 예: `Camera_Upload` → `camera-upload`. 한글 작업명을 자동 번역하지는 않습니다. 짧은 영문 이름을 입력하세요.
최신 `origin/develop`을 받은 뒤 새 브랜치가 만들어집니다. 담당 파트는 이 저장소의 로컬 Git 설정에만 기억합니다. 입력 화면에서 다른 파트로 바꿀 수 있습니다.

| 파트 | 예시 작업명 | 자동 생성 예시(기능 추가) |
| --- | --- | --- |
| R1 Vision | `inventory candidates` | `feat/r1-inventory-candidates` |
| R2 감독·통합 | `approval resume` | `feat/r2-approval-resume` |
| R3 조합·계산 | `allowed combinations` | `feat/r3-allowed-combinations` |
| R4 Flutter | `preparation board` | `feat/r4-preparation-board` |
| R5 PM·평가 | `evaluation cases` | `docs/r5-evaluation-cases` — 종류는 문서 선택 |
| R6 백엔드·인프라 | `household auth` | `feat/r6-household-auth` |

## 6단계 · 개발·수정하고 커밋하기

새 브랜치에서 본인 담당 파일을 수정합니다. API·DB·이벤트 계약을 바꿀 때는 영향받는 담당자와 문서도 함께 갱신합니다.

작업을 저장할 때 **도우미 3번**을 선택합니다.

1. 변경 파일 목록을 확인합니다.
2. **이번 작업 파일의 번호만** 입력합니다. 예: `1,3`. 관련 없는 파일은 선택하지 않습니다.
3. 변경 내용을 확인합니다. 실제 diff 표시 여부에 `y`를 입력하면 자세히 볼 수 있습니다.
4. 커밋 종류를 선택합니다. **Enter면 현재 브랜치의 종류**를 사용합니다.
5. **변경 설명만 한국어로 입력**합니다. 예: `가구 권한 검사 추가`.
6. 자동 생성 메시지 `feat: 가구 권한 검사 추가`를 확인하고 `y`를 누릅니다.

커밋은 내 컴퓨터의 기록입니다. **아직 GitHub에 올라간 것이 아닙니다.** 다음 단계에서 push해야 합니다.
취소했을 때 파일이 stage 상태로 남을 수 있습니다. 이 경우 아래 문제 해결의 ‘이미 stage된 파일’을 확인하세요.

### 작업 종류는 언제 고르나요?

| 번호 | 종류 | 예 |
| --- | --- | --- |
| 1 | feat | 기능 추가 |
| 2 | fix | 오류 수정 |
| 3 | docs | 문서 작성·수정 |
| 4 | chore | 설정·정리 |
| 5 | refactor | 동작을 유지하는 구조 개선 |
| 6 | test | 테스트 추가·수정 |
| 7 | ci | CI 설정 |

## 7단계 · GitHub에 올리기(push)

**도우미 4번**을 선택하고 표시된 브랜치가 내 작업 브랜치인지 확인한 뒤 `y`를 입력합니다.
브랜치명·push 명령은 직접 입력하지 않습니다. **현재 브랜치를 origin의 같은 이름 브랜치로** 올리고, 첫 push의 추적 설정도 처리합니다.
아직 커밋하지 않은 변경은 올라가지 않습니다. 3번 커밋을 먼저 완료하세요.

## 8단계 · develop으로 PR 만들기

**도우미 5번**을 선택합니다.

1. 최근 커밋 메시지가 PR 제목으로 표시됩니다. **Enter면 그대로 사용**합니다.
2. 제목을 바꾸려면 변경 설명만 입력합니다. 접두사는 자동으로 붙습니다.
3. 브라우저가 열리면 **base = develop / compare = 내 작업 브랜치**를 확인합니다.
4. 본문의 `@coderabbitai summary`는 그대로 두면 CodeRabbit이 PR 생성 후 요약합니다. 실제 검증 결과·주의사항이 있으면 추가합니다.
5. **Create pull request**를 눌러야 실제 PR이 생성됩니다.

이미 PR을 만들었다면 추가 수정 후 **3번 커밋 → 4번 push**만 하면 기존 PR이 갱신됩니다. 같은 작업으로 PR을 중복 생성하지 않습니다.

## 9단계 · 검사·리뷰 확인 후 병합하기

- CI의 코드·테스트·Docker 검사가 모두 통과했는지 확인합니다.
- CodeRabbit 지적을 처리하거나 미반영 이유를 적습니다. 체크 성공과 모든 지적 해결은 다릅니다.
- **작성자 외 팀원 1명의 검토·승인**을 확인합니다. 자동 요청 대상은 HJin-00·parksh4622-cell 중 한 명이며 작성자 자신은 제외됩니다.
- 기능 PR은 **Squash and merge**로 병합합니다. PR 제목이 최종 커밋 제목이 되므로 확인합니다.
- GitHub에서 **해당 작업 브랜치만** 삭제할 수 있습니다. `develop`·`main`은 삭제하지 않습니다.

현재 요금제에서는 필수 승인·검사를 GitHub 설정으로 강제하지 못하므로 팀 규칙으로 준수합니다. 도우미도 GitHub 보호 규칙을 대신하지 않습니다.

## 10단계 · 병합 후 다음 작업 시작하기

1. **7번**으로 develop에 복귀하고 최신 코드를 받습니다.
2. **2번**으로 다음 작업의 새 브랜치를 만듭니다.
3. 병합한 작업 브랜치는 재사용하지 않습니다. 로컬 이전 브랜치는 자동 삭제하지 않습니다.

**매일 사용하는 순서: 2 → 개발 → 3 → 4 → 5 → 검토·병합 → 7.**

## 배포 담당자만 · develop → main 릴리스

도우미 **8번**은 `base main / compare develop` 릴리스 PR 창을 엽니다. **Create a merge commit**으로 병합합니다. 기능 PR의 Squash와 구분하세요.
main 병합 후 검사·NCR 이미지 발행이 성공하면 **백엔드 API 자동 배포**가 실행됩니다. Flutter 앱 배포·Agent 자동 배포는 별도입니다.

## 문제가 생겼을 때

| 상황 | 이렇게 하세요 |
| --- | --- |
| 저장소 404·clone 권한 오류 | 팀 초대 수락·GitHub 로그인·저장소 접근 권한 확인 |
| `git`·`python` 명령을 찾을 수 없음 | 설치 후 터미널을 새로 열기. Windows는 `py -3`도 확인 |
| 프로젝트 폴더가 Git 저장소가 아님 | Download ZIP 폴더가 아닌 clone한 `fridge-planner` 경로 선택 |
| 수정 후 새 브랜치를 만들고 싶음 | 2번 사용. 현재 커밋이 최신 origin/develop과 같으면 확인 후 수정·새 파일·stage를 유지해 생성. 다르면 변경 보존과 기존 커밋을 확인하도록 중단하며 자동 stash·reset은 하지 않음 |
| 이미 stage된 파일이 있음 | 터미널에서 `git diff --cached`로 확인. 직접 커밋하거나 `git restore --staged -- 파일경로` 후 3번 재실행. 수정 내용은 유지됨 |
| PR 충돌·이력이 갈라짐 | main 직접 push·force push 금지. R6에게 `git status`와 오류 공유 |
| 내 브랜치에 팀 변경을 반영하고 싶음 | 작업을 커밋한 후 도우미 6번. 충돌 시 `git status` → 파일 수정 → `git add` → `git merge --continue` |
| Mac 실행 권한 오류 | 도우미 폴더에서 `chmod +x start-mac.command` 후 다시 실행 |

### 실행기를 못 쓰는 경우: 프로젝트 루트에서 직접 실행

Windows:

```powershell
py -3 tools/github-helper/github_helper.py --path .
```

Mac:

```bash
python3 tools/github-helper/github_helper.py --path .
```

Windows 실행기는 현재 PowerShell 프로세스에만 ExecutionPolicy Bypass를 사용합니다. 관리자 권한·전역 정책 변경은 필요 없습니다. 조직 정책을 임의로 해제하지 않습니다.
GitHub CLI는 선택이며 설치·로그인되어 있으면 병합한 브랜치 재사용을 추가 검사합니다. 없으면 PR 상태를 직접 확인합니다.

## 도우미가 자동으로 하지 않는 일

main/develop 직접 push, 강제 push, 자동 reset·stash, 충돌 덮어쓰기, 자동 PR 생성·병합·브랜치 삭제는 하지 않습니다.
`.env`·비밀번호 파일·TLS 개인키·앱 서명키는 경로 기준으로 추가를 차단합니다. **파일 안의 비밀정보를 모두 탐지하는 도구는 아니므로 커밋 전 diff를 확인**합니다.

## 검증·기준

임시 로컬 Git 저장소에서 메뉴 핵심 동작을 검사했습니다. Windows PowerShell·CMD와 Mac Finder 더블클릭은 실제 사용자 환경에서 별도 확인이 필요합니다.
기준 문서: README의 협업·브랜치 규칙, `.github/workflows/assign-reviewers.yml`, `.github/workflows/ci.yml`, `.github/pull_request_template.md`, `.coderabbit.yaml`.
범용 메뉴 스크립트의 흐름을 참고해 팀 전용으로 구현했습니다. 원본 다운로드 파일은 변경하지 않았습니다.

공식 참고: [Git Windows 설치](https://git-scm.com/install/windows), [Git Mac 설치](https://git-scm.com/install/mac), [Python 설치](https://www.python.org/downloads/), [clone](https://docs.github.com/en/repositories/creating-and-managing-repositories/cloning-a-repository), [ff-only](https://git-scm.com/docs/git-pull).
