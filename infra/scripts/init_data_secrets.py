"""Create initial data-service credentials once, without printing secrets."""

import argparse
import os
import secrets
from pathlib import Path


def initialize(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    # Refuse partial or existing credentials; never rotate an initialized DB here.
    names = ("mysql_root_password", "mysql_password", "redis_password", "redis.conf")
    if any(directory.iterdir()):
        raise FileExistsError("Credentials already exist; refusing to overwrite")
    redis_password = secrets.token_hex(32)
    contents = (
        secrets.token_hex(32) + "\n",
        secrets.token_hex(32) + "\n",
        redis_password + "\n",
        (
            "bind 0.0.0.0\nprotected-mode yes\nport 6379\ndir /data\n"
            "appendonly yes\nappendfsync everysec\nmaxmemory-policy noeviction\n"
            f"requirepass {redis_password}\n"
        ),
    )
    for name, content in zip(names, contents):
        # Local Compose secrets are bind mounts: the container service UID must
        # read them. Host access is restricted by the parent directory (0700).
        with (directory / name).open("x", encoding="utf-8") as stream:
            stream.write(content)
        os.chmod(directory / name, 0o644)
    print("Created data-service credentials. Values were not printed.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    initialize(args.directory)


if __name__ == "__main__":
    main()
