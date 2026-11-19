#!/usr/bin/env python3
"""Team-specific interactive Git helper. Python 3.10+, Git; no extra packages."""

import argparse
import re
import shutil
import subprocess
import webbrowser
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlencode

REPOSITORY = "lgaxschool-main-project-team1/fridge-planner"
PREFIXES = "feat|fix|docs|chore|refactor|test|ci"
BRANCH_PATTERN = re.compile(rf"(?:{PREFIXES})/[a-z0-9]+(?:[a-z0-9/-]*[a-z0-9])?")
MESSAGE_PATTERN = re.compile(rf"(?:{PREFIXES})(?:\([\w.-]+\))?: .+", re.UNICODE)
PROTECTED = {"main", "develop", "master"}
KINDS = {
    "feat": "기능 추가",
    "fix": "오류 수정",
    "docs": "문서",
    "chore": "설정·정리",
    "refactor": "구조 개선",
    "test": "테스트",
    "ci": "CI 설정",
}


class Stop(RuntimeError):
    pass


def choose_kind(default="feat"):
    kinds = list(KINDS)
    print(
        "  ".join(
            f"{index}. {KINDS[kind]}({kind})" for index, kind in enumerate(kinds, 1)
        )
    )
    answer = input(f"작업 종류 (Enter: {KINDS[default]}): ").strip()
    if not answer:
        return default
    if answer in KINDS:
        return answer
    if answer.isdigit() and 1 <= int(answer) <= len(kinds):
        return kinds[int(answer) - 1]
    raise Stop("작업 종류 번호를 선택하세요.")


def make_branch(kind, role, task):
    if kind not in KINDS or not re.fullmatch(r"r[1-6]", role):
        raise Stop("작업 종류와 담당 파트를 확인하세요.")
    slug = re.sub(r"[\s_]+", "-", task.strip().lower())
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise Stop(
            "작업명은 짧은 영문으로 입력하세요. 예: household auth → household-auth"
        )
    return f"{kind}/{role}-{slug}"


def make_message(kind, description):
    description = description.strip()
    if (
        kind not in KINDS
        or not description
        or "\n" in description
        or "\r" in description
    ):
        raise Stop("한 줄의 변경 설명을 입력하세요. 취소 시 stage 상태는 유지됩니다.")
    # Also tolerate a complete conventional message pasted by an experienced user.
    return (
        description
        if MESSAGE_PATTERN.fullmatch(description)
        else f"{kind}: {description}"
    )


def execute(args, cwd, check=True):
    result = subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="surrogateescape",
    )
    if check and result.returncode:
        # Git's own errors are useful. Credentials must never be embedded in remote URLs.
        raise Stop(
            (result.stderr or result.stdout).strip() or "명령 실행에 실패했습니다."
        )
    return result


def remote_repository(url):
    match = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        r"([\w.-]+/[\w.-]+?)(?:\.git)?/?",
        url,
    )
    return match.group(1).lower() if match else None


def blocked_file(name):
    path = PurePosixPath(name.replace("\\", "/"))
    parts = {part.lower() for part in path.parts}
    leaf = path.name.lower()
    if parts & {
        ".git",
        "secrets",
        "redis-tls",
        ".venv",
        "node_modules",
        "output",
        "tmp",
    }:
        return True
    if leaf in {"data.env", "worker.env", "id_rsa", "id_ed25519", "credentials.json"}:
        return True
    if leaf == ".env" or (leaf.startswith(".env.") and leaf != ".env.example"):
        return True
    return path.suffix.lower() in {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"}


def status_entries(raw):
    fields = raw.split("\0")
    entries = []
    index = 0
    while index < len(fields) and fields[index]:
        entry = fields[index]
        status, name = entry[:2], entry[3:]
        names = [name]
        if "R" in status or "C" in status:
            index += 1
            names.append(fields[index])
        entries.append((status, names))
        index += 1
    return entries


def confirm(message):
    return input(message + " [y/N]: ").strip().lower() == "y"


class Helper:
    def __init__(self, directory):
        result = execute(["git", "rev-parse", "--show-toplevel"], directory)
        self.root = Path(result.stdout.strip())
        self.verify_origin()

    def git(self, *args, check=True):
        return execute(["git", "-c", "core.quotepath=false", *args], self.root, check)

    def verify_origin(self):
        # Never print a URL that could have a token embedded in it.
        remote = self.git("remote", "get-url", "origin").stdout.strip()
        push_urls = self.git(
            "remote", "get-url", "--all", "--push", "origin"
        ).stdout.splitlines()
        if remote_repository(remote) != REPOSITORY.lower() or any(
            remote_repository(url) != REPOSITORY.lower() for url in push_urls
        ):
            raise Stop(
                "origin이 팀 저장소와 다릅니다. 인증값 없는 팀 GitHub HTTPS/SSH 주소를 사용하세요."
            )

    def branch(self):
        branch = self.git("branch", "--show-current").stdout.strip()
        if not branch:
            raise Stop("Detached HEAD입니다. 작업 브랜치로 이동한 뒤 실행하세요.")
        return branch

    def require_idle(self):
        self.verify_origin()
        for marker in (
            "MERGE_HEAD",
            "CHERRY_PICK_HEAD",
            "REVERT_HEAD",
            "rebase-merge",
            "rebase-apply",
        ):
            location = Path(self.git("rev-parse", "--git-path", marker).stdout.strip())
            if not location.is_absolute():
                location = self.root / location
            if location.exists():
                raise Stop(
                    "병합·rebase·충돌 처리가 진행 중입니다. git status로 확인하고 먼저 마무리하세요."
                )
        if self.git("ls-files", "--unmerged").stdout:
            raise Stop("해결하지 않은 충돌이 있습니다.")

    def require_clean(self):
        self.require_idle()
        if self.git("status", "--porcelain=v1", "--untracked-files=all").stdout:
            raise Stop(
                "커밋하지 않은 변경·새 파일이 있습니다. 필요한 파일을 먼저 정리하세요. 자동 stash는 하지 않습니다."
            )

    def require_feature(self):
        self.require_idle()
        branch = self.branch()
        if branch in PROTECTED or not BRANCH_PATTERN.fullmatch(branch):
            raise Stop(
                "기능 브랜치에서만 가능합니다. 예: feat/r6-household-auth, fix/r4-camera"
            )
        self.git("check-ref-format", "--branch", branch)
        return branch

    def prevent_reused_branch(self, branch):
        # When available, gh also catches squash-merged branches whose refs still exist.
        if shutil.which("gh"):
            result = execute(
                [
                    "gh",
                    "pr",
                    "list",
                    "--repo",
                    REPOSITORY,
                    "--head",
                    branch,
                    "--state",
                    "merged",
                    "--json",
                    "number",
                    "--limit",
                    "1",
                ],
                self.root,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip() != "[]":
                raise Stop(
                    "이미 병합한 브랜치입니다. 최신 develop에서 새 이름의 브랜치를 만드세요."
                )
        upstream = self.git("config", "--get", f"branch.{branch}.merge", check=False)
        remote_ref = self.git(
            "show-ref", "--verify", f"refs/remotes/origin/{branch}", check=False
        )
        if upstream.returncode == 0 and remote_ref.returncode != 0:
            raise Stop(
                "기존 원격 브랜치가 삭제됐습니다. 병합한 브랜치를 재사용하지 말고 새 브랜치를 만드세요."
            )

    def status(self):
        print("\n저장소:", self.root, "\n브랜치:", self.branch())
        print(self.git("status", "--short").stdout or "변경 없음")
        print(self.git("log", "-5", "--oneline").stdout)

    def new_branch(self, name=None):
        self.require_idle()
        self.branch()
        if name is None:
            kind = choose_kind()
            stored = self.git(
                "config", "--get", "team-helper.role", check=False
            ).stdout.strip()
            default_role = stored if re.fullmatch(r"r[1-6]", stored) else ""
            answer = (
                input(f"담당 파트 R1~R6 (Enter: {default_role or '최초 선택 필요'}): ")
                .strip()
                .lower()
            )
            role = answer or default_role
            if re.fullmatch(r"[1-6]", role):
                role = "r" + role
            task = input("작업명만 영문으로 입력 (예: household auth): ").strip()
            name = make_branch(kind, role, task)
            print("자동 생성 브랜치:", name)
            if not confirm("이 이름으로 새 작업을 시작할까요?"):
                return
            self.git("config", "--local", "team-helper.role", role)
        if not BRANCH_PATTERN.fullmatch(name):
            raise Stop(
                "이름은 feat|fix|docs|chore|refactor|test|ci/영문-소문자 형태로 입력하세요."
            )
        self.git("check-ref-format", "--branch", name)
        self.git("fetch", "origin", "--prune")
        base_oid = self.git(
            "rev-parse", "--verify", "origin/develop^{commit}"
        ).stdout.strip()
        if self.git("status", "--porcelain=v1", "--untracked-files=all").stdout:
            if self.git("rev-parse", "HEAD").stdout.strip() != base_oid:
                raise Stop(
                    "수정 중인 파일이 있고 현재 커밋이 최신 origin/develop과 다릅니다. "
                    "변경 보존과 기존 커밋 포함 여부를 확인해야 하므로 중단합니다. "
                    "git status로 확인하세요. 자동 stash·reset은 하지 않습니다."
                )
            print(
                "최신 develop과 같은 커밋입니다. 수정·새 파일과 stage 상태를 유지합니다."
            )
            if not confirm("현재 변경을 새 브랜치로 가져갈까요?"):
                return
        self.git("switch", "--no-track", "-c", name, base_oid)
        print("fetch 후 확인한 develop 커밋에서 작업 브랜치를 만들었습니다:", name)

    def commit(self):
        self.require_feature()
        self.git("fetch", "origin", "--prune")
        self.prevent_reused_branch(self.branch())
        if self.git("diff", "--cached", "--name-only").stdout:
            raise Stop(
                "이미 stage된 파일이 있습니다. 내용을 확인하고 직접 커밋하거나 stage 해제 후 다시 실행하세요."
            )
        entries = status_entries(
            self.git("status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
        )
        if not entries:
            print("커밋할 변경이 없습니다.")
            return
        for index, (state, names) in enumerate(entries, 1):
            label = " [추가 차단]" if any(blocked_file(name) for name in names) else ""
            print(f"{index:>3}. {state} {names[0]}{label}")
        selection = input(
            "추가할 파일 번호를 쉼표로 입력 (예: 1,3 / Enter 취소): "
        ).strip()
        if not selection:
            return
        try:
            numbers = sorted({int(value.strip()) for value in selection.split(",")})
            if any(value < 1 or value > len(entries) for value in numbers):
                raise ValueError
        except ValueError:
            raise Stop("표시된 파일 번호만 입력하세요.") from None
        paths = list(
            dict.fromkeys(name for value in numbers for name in entries[value - 1][1])
        )
        if any(blocked_file(path) for path in paths):
            raise Stop("비밀정보·임시 파일로 분류된 경로가 포함돼 추가하지 않았습니다.")
        # Literal pathspec prevents filenames containing glob/pathspec syntax from adding other files.
        self.git("--literal-pathspecs", "add", "--", *paths)
        print(self.git("diff", "--cached", "--stat").stdout)
        print(
            "비밀번호·API 키가 없는지 실제 diff도 확인하세요. 경로 차단은 내용 검사를 대신하지 않습니다."
        )
        if confirm("stage된 실제 변경 내용을 표시할까요?"):
            print(self.git("--no-pager", "diff", "--cached").stdout)
        kind = choose_kind(default=self.branch().split("/", 1)[0])
        description = input("변경 설명만 입력 (예: 가구 권한 검사 추가 / Enter 취소): ")
        message = make_message(kind, description)
        print("자동 생성 커밋 메시지:", message)
        if not confirm("표시한 파일을 커밋할까요? (취소하면 stage 유지)"):
            return
        self.git("commit", "-m", message)
        print("커밋 완료. 4번에서 push하세요.")

    def push(self):
        branch = self.require_feature()
        self.git("fetch", "origin", "--prune")
        self.prevent_reused_branch(branch)
        remote_ref = f"refs/remotes/origin/{branch}"
        if (
            self.git("show-ref", "--verify", remote_ref, check=False).returncode == 0
            and self.git(
                "merge-base", "--is-ancestor", remote_ref, "HEAD", check=False
            ).returncode
        ):
            raise Stop(
                "원격 브랜치와 이력이 갈라졌습니다. 강제 push하지 말고 R6에게 확인하세요."
            )
        if self.git("status", "--porcelain=v1").stdout:
            print(
                "주의: 아직 커밋하지 않은 파일은 push에 포함되지 않습니다. 3번에서 커밋 여부를 확인하세요."
            )
        if confirm(f"현재 브랜치 {branch}를 origin의 같은 브랜치로 push할까요?"):
            print(self.git("push", "-u", "origin", f"HEAD:refs/heads/{branch}").stdout)
            print("push 완료. 5번에서 develop 대상 PR 생성 창을 여세요.")

    def pr(self, release=False):
        self.require_idle()
        if release:
            self.require_clean()
            self.git("fetch", "origin", "--prune")
            head, base = "develop", "main"
            title = input(
                "릴리스 변경 설명만 입력 (예: 가족 저녁 준비 1차 배포): "
            ).strip()
            if not title:
                return
            if not title.startswith("release: "):
                title = "release: " + title
            if not confirm(
                "main 병합 후 API 자동 배포가 실행됩니다. 릴리스 PR 생성 창을 열까요?"
            ):
                return
        else:
            head, base = self.require_feature(), "develop"
            self.git("fetch", "origin", "--prune")
            self.prevent_reused_branch(head)
            remote = self.git("rev-parse", f"refs/remotes/origin/{head}", check=False)
            if (
                remote.returncode
                or remote.stdout.strip() != self.git("rev-parse", "HEAD").stdout.strip()
            ):
                raise Stop("현재 커밋을 먼저 4번으로 push한 뒤 PR을 여세요.")
            latest = make_message(
                head.split("/", 1)[0],
                self.git("log", "-1", "--format=%s").stdout.strip(),
            )
            print("기본 PR 제목:", latest)
            description = input("PR 변경 설명 (Enter: 기본 제목 그대로): ").strip()
            title = (
                make_message(head.split("/", 1)[0], description)
                if description
                else latest
            )
        template = self.root / ".github" / "pull_request_template.md"
        body = (
            template.read_text(encoding="utf-8")
            if template.exists()
            else "## 변경 내용\n@coderabbitai summary\n"
        )
        url = (
            f"https://github.com/{REPOSITORY}/compare/{base}...{quote(head, safe='')}?"
            + urlencode({"expand": "1", "title": title, "body": body})
        )
        print(
            "브라우저에서 base/compare를 확인하고 Create pull request를 눌러야 생성됩니다."
        )
        print(url)
        webbrowser.open(url)

    def update_feature(self):
        self.require_clean()
        self.require_feature()
        self.git("fetch", "origin", "--prune")
        if confirm(
            "origin/develop을 현재 작업 브랜치에 병합할까요? 충돌 시 직접 해결해야 합니다."
        ):
            print(self.git("merge", "--no-edit", "origin/develop").stdout)

    def return_develop(self):
        self.require_clean()
        self.git("fetch", "origin", "--prune")
        exists = (
            self.git(
                "show-ref", "--verify", "refs/heads/develop", check=False
            ).returncode
            == 0
        )
        self.git("switch", "develop") if exists else self.git(
            "switch", "-c", "develop", "--track", "origin/develop"
        )
        self.git("pull", "--ff-only", "origin", "develop")
        print(
            "develop 최신화 완료. 병합한 작업 브랜치는 재사용하지 마세요. 브랜치는 자동 삭제하지 않습니다."
        )

    def identity(self):
        name = input("Git 커밋 이름: ").strip()
        email = input("Git 커밋 이메일 (GitHub 등록 주소 또는 noreply): ").strip()
        if not name or "@" not in email:
            raise Stop("이름과 이메일을 확인하세요.")
        if confirm("이 저장소에만 작성자 정보를 저장할까요?"):
            self.git("config", "--local", "user.name", name)
            self.git("config", "--local", "user.email", email)


def find_project(directories):
    """Use a verified team checkout; never select an unrelated Git repository."""
    for directory in directories:
        try:
            return Helper(directory).root
        except (Stop, OSError):
            continue
    return None


def main():
    parser = argparse.ArgumentParser(description="팀 GitHub 작업 도우미")
    parser.add_argument("--path", type=Path, help="팀 저장소 폴더")
    args = parser.parse_args()
    if not shutil.which("git"):
        parser.exit(1, "Git을 먼저 설치하고 터미널을 다시 여세요.\n")
    directory = args.path
    if directory is None:
        directory = find_project([Path(__file__).resolve().parent, Path.cwd()])
    if directory is None:
        answer = (
            input("팀 프로젝트 폴더 전체 경로 (Enter: 현재 폴더): ").strip().strip('"')
        )
        directory = Path(answer) if answer else Path.cwd()
    try:
        helper = Helper(directory.expanduser().resolve())
        helper.branch()
    except (Stop, OSError) as error:
        parser.exit(1, f"실행 중단: {error}\n")
    actions = {
        "1": helper.status,
        "2": helper.new_branch,
        "3": helper.commit,
        "4": helper.push,
        "5": helper.pr,
        "6": helper.update_feature,
        "7": helper.return_develop,
        "8": lambda: helper.pr(release=True),
        "9": helper.identity,
    }
    while True:
        print("\n[팀 GitHub 도우미]", helper.branch())
        print("1 상태  2 새 작업 브랜치  3 파일 선택·커밋  4 push  5 develop PR 창")
        print(
            "6 develop 변경 반영  7 develop 복귀·최신화  8 릴리스 PR 창(담당자용)  9 작성자 설정  0 종료"
        )
        choice = input("선택: ").strip()
        if choice == "0":
            break
        try:
            if choice not in actions:
                raise Stop("메뉴 번호를 선택하세요.")
            actions[choice]()
        except (Stop, OSError) as error:
            print("\n중단:", error)
            print(
                "충돌 시 git status를 확인하세요. 강제 push·자동 reset·자동 stash는 실행하지 않습니다."
            )


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n종료했습니다. 이미 생성한 커밋·stage는 유지됩니다.")
