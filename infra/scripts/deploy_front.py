"""Deploy Front Nginx configuration and restore the previous files on failure."""

import argparse
import fcntl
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
DEPLOY_FILES = (*COMPOSE_FILES, "nginx/default.conf", "nginx/https.conf")
HOST = "oneeat.duckdns.org"


def compose(directory: Path, *args: str) -> None:
    command = ["docker", "compose", "--project-name", "fridge-front"]
    for filename in COMPOSE_FILES:
        command.extend(("-f", str(directory / filename)))
    subprocess.run([*command, *args], check=True, timeout=180)


def verify_https() -> None:
    for attempt in range(6):
        try:
            response = subprocess.run(
                [
                    "curl",
                    "--disable",
                    "--fail",
                    "--silent",
                    "--show-error",
                    "--noproxy",
                    "*",
                    "--max-time",
                    "5",
                    "--resolve",
                    f"{HOST}:443:127.0.0.1",
                    f"https://{HOST}/api/health",
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=10,
            )
            if json.loads(response.stdout) == {"status": "ok"}:
                return
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            pass

        if attempt < 5:
            time.sleep(2)

    raise RuntimeError("Front HTTPS health check failed")


def deploy(directory: Path, source: Path) -> None:
    previous = {name: (directory / name).read_bytes() for name in DEPLOY_FILES}
    candidate = {name: (source / name).read_bytes() for name in DEPLOY_FILES}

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

    start = ("up", "-d", "--no-deps", "--pull", "never", "--force-recreate", "nginx")
    try:
        for name, content in candidate.items():
            atomic_write(directory / name, content, 0o644)
        compose(directory, *start)
        verify_https()
    except Exception:
        print("Front deployment failed; restoring previous configuration.", flush=True)
        try:
            for name, content in previous.items():
                atomic_write(directory / name, content, 0o644)
            compose(directory, *start)
            verify_https()
        except Exception as rollback_error:
            raise RuntimeError(
                "Front rollback failed; manual recovery is required"
            ) from rollback_error
        raise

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
