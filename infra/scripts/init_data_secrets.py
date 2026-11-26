"""Create initial data-service credentials once, without printing secrets."""

import argparse
import os
import secrets
from pathlib import Path


def initialize(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    # Refuse partial or existing credentials; never rotate an initialized DB here.
    names = (
        "mysql_root_password",
        "mysql_password",
        "mysql_runtime_password",
        "redis_password",
        "redis.conf",
    )
    if any(directory.iterdir()):
        raise FileExistsError("Credentials already exist; refusing to overwrite")
    redis_password = secrets.token_hex(32)
    contents = (
        secrets.token_hex(32) + "\n",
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


def add_runtime_password(directory):
    """Add only the MySQL runtime password to an already initialized directory."""
    path = directory / "mysql_runtime_password"
    with path.open("x", encoding="utf-8") as stream:
        stream.write(secrets.token_hex(32) + "\n")
    os.chmod(path, 0o644)
    print("Created MySQL runtime password. Value was not printed.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument(
        "--add-mysql-runtime-password",
        action="store_true",
        help="existing installs: add only mysql_runtime_password, never overwrite",
    )
    args = parser.parse_args()
    if args.add_mysql_runtime_password:
        add_runtime_password(args.directory)
    else:
        initialize(args.directory)


if __name__ == "__main__":
    main()
