"""Deploy an approved backend digest; restore previous Compose/env on failure."""

import argparse
import fcntl
import json
import os
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path


def atomic_write(path, content, mode=0o600):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".deploy-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def replace_image(content, image):
    # Preserve all unrelated deployment settings, including future credentials.
    text = content.decode()
    pattern = r"^BACKEND_IMAGE=.*$"
    if len(re.findall(pattern, text, flags=re.MULTILINE)) != 1:
        raise ValueError("Expected exactly one BACKEND_IMAGE in deployment .env")
    return re.sub(
        pattern, lambda _: "BACKEND_IMAGE=" + image, text, flags=re.MULTILINE
    ).encode()


def deploy(directory, source, image):
    if not re.fullmatch(
        r"[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/"
        r"oneeat-backend@sha256:[a-f0-9]{64}",
        image,
    ):
        raise ValueError(
            "A oneeat-backend ECR image pinned by sha256 digest is required"
        )
    env_file = directory / ".env"
    compose_file = directory / "compose.backend.yaml"
    previous_env = env_file.read_bytes()
    previous_compose = compose_file.read_bytes()
    next_env = replace_image(previous_env, image)
    command = [
        "docker",
        "compose",
        "--env-file",
        str(env_file),
        "-f",
        str(compose_file),
    ]

    def compose(*args):
        subprocess.run(command + list(args), check=True, timeout=240)

    atomic_write(compose_file, source.read_bytes(), 0o644)
    try:
        atomic_write(env_file, next_env)
        compose("config", "--quiet")
        # Pull before replacing the running container. Never remove data volumes.
        compose("pull", "api")
        compose("up", "-d", "--no-deps", "--wait", "--wait-timeout", "120", "api")
        config = subprocess.run(
            command + ["config", "--format", "json"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        binding = json.loads(config.stdout)["services"]["api"]["ports"][0]["host_ip"]
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{binding}:8000/health", timeout=10) as response:
            if response.status != 200 or json.load(response) != {"status": "ok"}:
                raise RuntimeError("Backend health response did not match")
    except Exception:
        atomic_write(compose_file, previous_compose, 0o644)
        atomic_write(env_file, previous_env)
        print(
            "Deployment failed; restoring previous backend configuration.", flush=True
        )
        try:
            compose("up", "-d", "--no-deps", "--wait", "--wait-timeout", "120", "api")
        except Exception as rollback_error:
            raise RuntimeError(
                "Rollback failed; manual recovery is required"
            ) from rollback_error
        raise
    atomic_write(directory / ".previous-backend.env", previous_env)
    atomic_write(directory / ".previous-backend.compose.yaml", previous_compose, 0o644)
    print("Backend deployment and local health check succeeded.", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--directory", type=Path, default=Path("/opt/fridge-planner/infra")
    )
    parser.add_argument("--compose", type=Path, required=True)
    parser.add_argument("--image", required=True)
    args = parser.parse_args()
    # Also protect against concurrent manual invocations on this host.
    with (args.directory / ".backend-deploy.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        deploy(args.directory, args.compose, args.image)


if __name__ == "__main__":
    main()
