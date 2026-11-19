# 팀 GitHub 도우미

Windows: `start-windows.cmd` 실행. macOS: `start-mac.command` 실행.
Git과 Python 3.10 이상이 필요합니다. 실행기와 `github_helper.py`를 같은 폴더에 두세요.

매일: 새 브랜치(2) → 개발 → 선택 커밋(3) → push(4) → develop PR 창(5).
기능 PR은 Squash, develop → main 릴리스 PR은 Merge commit입니다.
브랜치는 종류·파트 선택 후 영문 작업명만, 커밋은 종류 선택 후 한국어 변경 설명만 입력하면 규칙대로 생성됩니다.
실제 PR 생성·병합은 GitHub에서 직접 확인합니다. main/develop 직접 push는 메뉴에서 막습니다.

전체 사용법: 이 ZIP의 `사용법.md`, 또는 저장소 `docs/07_GitHub협업가이드.md`.
Windows·macOS 실행기는 일반 스크립트이며 서명된 설치 프로그램이나 exe가 아닙니다.

저장소 안의 실행기를 실행하면 프로젝트 경로를 자동으로 찾습니다. 별도 ZIP 실행은 현재 폴더도 확인하고, 팀 저장소를 찾지 못한 경우에만 경로를 묻습니다. 다른 저장소는 자동 선택하지 않습니다.

수정 후에도 2번으로 브랜치를 만들 수 있습니다. 현재 커밋이 최신 origin/develop과 같으면 확인 후 변경·stage를 유지합니다. 기준 커밋이 다르면 안전하게 중단하며 자동 stash·reset하지 않습니다.
