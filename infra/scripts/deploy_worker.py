"""Deploy a verified Worker image and restore the prior configuration on failure."""

import argparse
import fcntl
import os
import re
import subprocess
import tempfile
from pathlib import Path

from deploy_backend import atomic_write

# Rollback may restore an image built before the package split (PR #132), which only
# has ``app.worker_check``. Probe that top-level name: probing ``app.worker.check``
# would import the old ``app.worker`` module and fail instead of returning None.
SELECT_CHECK_MODULE = (
    "import importlib.util, runpy, sys; "
    "name = 'app.worker_check' if importlib.util.find_spec('app.worker_check') "
    "else 'app.worker.check'; "
    "sys.argv = [name, *sys.argv[1:]]; "
    "runpy.run_module(name, run_name='__main__', alter_sys=True)"
)


def deploy(directory: Path, source: Path, image: str) -> None:
    if not re.fullmatch(
        r"[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/"
        r"oneeat-backend@sha256:[a-f0-9]{64}",
        image,
    ):
        raise ValueError("Expected a oneeat-backend ECR image pinned by digest")

    env_file = directory / "worker.env"
    compose_file = directory / "compose.worker.yaml"
    previous_env = env_file.read_bytes()
    previous_compose = compose_file.read_bytes()
    next_compose = source.read_bytes()

    next_env, replacements = re.subn(
        rb"^WORKER_IMAGE=[^\r\n]*",
        lambda _: b"WORKER_IMAGE=" + image.encode("ascii"),
        previous_env,
        flags=re.MULTILINE,
    )
    if replacements != 1:
        raise ValueError("Expected exactly one WORKER_IMAGE in worker.env")

    # Compose gives shell variables precedence over values in --env-file.
    process_env = os.environ.copy()
    process_env.pop("WORKER_IMAGE", None)

    def compose(env_path: Path, config_path: Path, *args: str) -> None:
        subprocess.run(
            [
                "docker",
                "compose",
                "--project-directory",
                str(directory),
                "--env-file",
                str(env_path),
                "-f",
                str(config_path),
                *args,
            ],
            check=True,
            timeout=240,
            env=process_env,
        )

    start = ("up", "-d", "--no-deps", "--wait", "--wait-timeout", "120", "worker")
    smoke = ("exec", "-T", "worker", "python", "-m", "app.worker.check", "smoke")
    rollback_smoke = ("exec", "-T", "worker", "python", "-c", SELECT_CHECK_MODULE, "smoke")

    # Validate and pull before altering the installed configuration.
    with tempfile.TemporaryDirectory(prefix=".worker-deploy-", dir=directory) as temp:
        candidate = Path(temp)
        candidate_env = candidate / "worker.env"
        candidate_compose = candidate / "compose.worker.yaml"
        atomic_write(candidate_env, next_env)
        atomic_write(candidate_compose, next_compose)
        compose(candidate_env, candidate_compose, "config", "--quiet")
        compose(candidate_env, candidate_compose, "pull", "worker")

    atomic_write(directory / ".previous-worker.env", previous_env)
    atomic_write(directory / ".previous-worker.compose.yaml", previous_compose, 0o644)

    try:
        atomic_write(compose_file, next_compose, 0o644)
        atomic_write(env_file, next_env)
        compose(env_file, compose_file, *start)
        compose(env_file, compose_file, *smoke)
    except Exception:
        print("Worker deployment failed; restoring previous configuration.", flush=True)
        try:
            atomic_write(compose_file, previous_compose, 0o644)
            atomic_write(env_file, previous_env)
            compose(env_file, compose_file, *start)
            compose(env_file, compose_file, *rollback_smoke)
        except Exception as rollback_error:
            raise RuntimeError(
                "Worker rollback failed; manual recovery is required"
            ) from rollback_error
        raise

    print("Worker deployment and queue smoke test succeeded.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--directory", type=Path, default=Path("/opt/fridge-planner/infra")
    )
    parser.add_argument("--compose", type=Path, required=True)
    parser.add_argument("--image", required=True)
    args = parser.parse_args()

    directory = args.directory.resolve()
    with (directory / ".worker-deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        deploy(directory, args.compose, args.image)


if __name__ == "__main__":
    main()
