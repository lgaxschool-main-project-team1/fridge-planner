"""Deploy Front Nginx configuration and restore the previous files on failure."""

import argparse
import base64
import fcntl
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path

from deploy_backend import atomic_write

COMPOSE_FILES = (
    "compose.front.yaml",
    "compose.front.acme.yaml",
    "compose.front.https.yaml",
)
DEPLOY_FILES = (
    *COMPOSE_FILES,
    "nginx/default.conf",
    "nginx/https.conf",
    "nginx/share.html",
)
# Files added after the first Front deployment may be absent on the server.
# They are recorded as absent and removed again on rollback.
OPTIONAL_INSTALLED = frozenset({"nginx/share.html"})
HOST = "oneeat.duckdns.org"
SNAPSHOT = ".front-deploy-rollback.json"
START = ("up", "-d", "--no-deps", "--pull", "never", "--force-recreate", "nginx")


def compose(directory: Path, *args: str) -> None:
    command = ["docker", "compose", "--project-name", "fridge-front"]
    for filename in COMPOSE_FILES:
        command.extend(("-f", str(directory / filename)))
    subprocess.run([*command, *args], check=True, timeout=180)


def verify_https(*, require_probe: bool = True) -> None:
    command = [
        "curl",
        "--disable",
        "--silent",
        "--show-error",
        "--noproxy",
        "*",
        "--max-time",
        "5",
        "--resolve",
        f"{HOST}:443:127.0.0.1",
    ]
    if require_probe:
        command.extend(("--fail", f"https://{HOST}/_front/health"))
    else:
        # The pre-deployment configuration may not have the Front health route.
        command.extend(("--output", "/dev/null", f"https://{HOST}/"))

    for attempt in range(6):
        try:
            response = subprocess.run(
                command, check=True, capture_output=True, text=True, timeout=10
            )
            if not require_probe or response.stdout.strip() == "front-ok":
                return
        except (OSError, subprocess.SubprocessError):
            pass

        if attempt < 5:
            time.sleep(2)

    raise RuntimeError("Front HTTPS health check failed")


def read_installed(directory: Path) -> dict[str, bytes | None]:
    missing = [
        name
        for name in DEPLOY_FILES
        if name not in OPTIONAL_INSTALLED and not (directory / name).is_file()
    ]
    if missing:
        raise RuntimeError(
            f"Missing Front configuration in {directory}: {', '.join(missing)}"
        )
    return {
        name: (directory / name).read_bytes() if (directory / name).is_file() else None
        for name in DEPLOY_FILES
    }


def install(directory: Path, files: dict[str, bytes | None]) -> None:
    for name, content in files.items():
        if content is None:
            (directory / name).unlink(missing_ok=True)
        else:
            atomic_write(directory / name, content, 0o644)


def read_configs(directory: Path) -> dict[str, bytes]:
    missing = [name for name in DEPLOY_FILES if not (directory / name).is_file()]
    if missing:
        raise RuntimeError(
            f"Missing Front configuration in {directory}: {', '.join(missing)}"
        )
    return {name: (directory / name).read_bytes() for name in DEPLOY_FILES}


def restore(directory: Path, snapshot: Path) -> None:
    try:
        saved = json.loads(snapshot.read_bytes())
        previous_files = saved["previous"]
        candidate_hashes = saved["candidate_sha256"]
        # A snapshot written before an optional file existed has no key for it:
        # that file was absent then and was not part of that candidate.
        required = set(DEPLOY_FILES) - OPTIONAL_INSTALLED
        recorded = set(previous_files)
        if (
            not required <= recorded <= set(DEPLOY_FILES)
            or set(candidate_hashes) != recorded
        ):
            raise ValueError("Invalid Front rollback snapshot")
        previous = {
            name: None
            if previous_files.get(name) is None and name in OPTIONAL_INSTALLED
            else base64.b64decode(previous_files[name], validate=True)
            for name in DEPLOY_FILES
        }
        installed = read_installed(directory)
        unexpected = [
            name
            for name, content in installed.items()
            if content != previous[name]
            and (
                content is None
                or hashlib.sha256(content).hexdigest() != candidate_hashes.get(name)
            )
        ]
        if unexpected:
            raise ValueError(
                "Unexpected installed Front configuration: " + ", ".join(unexpected)
            )

        install(directory, previous)
        compose(directory, *START)
        compose(directory, "exec", "-T", "nginx", "nginx", "-t")
        verify_https(require_probe=False)
        snapshot.unlink()
    except Exception as error:
        raise RuntimeError(
            f"Front restoration stopped; retained snapshot at {snapshot}: {error}"
        ) from error


def deploy(directory: Path, source: Path) -> None:
    snapshot = directory / SNAPSHOT
    if snapshot.exists():
        print("Recovering the previous interrupted Front deployment.", flush=True)
        restore(directory, snapshot)

    previous = read_installed(directory)
    candidate = read_configs(source)

    with tempfile.TemporaryDirectory(prefix=".front-deploy-", dir=directory) as temp:
        staging = Path(temp)
        (staging / "nginx").mkdir()
        for name, content in candidate.items():
            atomic_write(staging / name, content, 0o644)

        compose(staging, "config", "--quiet")
        compose(
            staging,
            "run",
            "--rm",
            "--no-deps",
            "--pull",
            "never",
            "nginx",
            "nginx",
            "-t",
        )

    saved = {
        "previous": {
            name: None if data is None else base64.b64encode(data).decode("ascii")
            for name, data in previous.items()
        },
        "candidate_sha256": {
            name: hashlib.sha256(data).hexdigest() for name, data in candidate.items()
        },
    }
    atomic_write(snapshot, json.dumps(saved).encode("utf-8"))
    try:
        install(directory, candidate)
        compose(directory, *START)
        verify_https()
    except Exception:
        print("Front deployment failed; restoring previous configuration.", flush=True)
        restore(directory, snapshot)
        raise
    snapshot.unlink()

    print("Front deployment and HTTPS health check succeeded.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--directory", type=Path, default=Path("/opt/fridge-planner/infra")
    )
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()

    directory = args.directory.resolve()
    with (directory / ".front-deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        deploy(directory, args.source.resolve())


if __name__ == "__main__":
    main()
