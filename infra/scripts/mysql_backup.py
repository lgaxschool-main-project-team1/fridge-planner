"""Backup one application DB; restore only into a new, isolated MySQL container."""

import argparse
import gzip
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

DATABASE = "fridge_planner"
AUTH = 'export MYSQL_PWD="$(cat /run/secrets/mysql_root_password)"; '


def run(command, **kwargs):
    # SQL errors can contain row contents; do not print subprocess stderr.
    return subprocess.run(
        command, check=True, stderr=subprocess.PIPE, timeout=300, **kwargs
    )


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compose(directory):
    return [
        "docker",
        "compose",
        "--env-file",
        str(directory / "data.env"),
        "-f",
        str(directory / "compose.data.yaml"),
        "-f",
        str(directory / "compose.data.tls.yaml"),
    ]


def backup(directory, output):
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(output, 0o700)
    command = compose(directory)
    container = (
        run(
            command + ["ps", "-q", "mysql"],
            capture_output=False,
            stdout=subprocess.PIPE,
        )
        .stdout.decode()
        .strip()
    )
    if not container or "\n" in container:
        raise RuntimeError("Expected one running MySQL container")
    image = (
        run(
            ["docker", "inspect", "--format", "{{.Image}}", container],
            stdout=subprocess.PIPE,
        )
        .stdout.decode()
        .strip()
    )
    source_exec = ["docker", "exec", container, "sh", "-ec"]
    # Reject nontransactional tables: --single-transaction cannot snapshot them.
    engines = run(
        source_exec
        + [
            AUTH + 'mysql --protocol=SOCKET -u root -Nse "SELECT COUNT(*) FROM '
            "information_schema.tables WHERE table_schema='fridge_planner' "
            "AND table_type='BASE TABLE' AND engine <> 'InnoDB'\"",
        ],
        stdout=subprocess.PIPE,
    ).stdout.strip()
    if engines != b"0":
        raise RuntimeError("Only InnoDB application tables are supported")
    name = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    final = output / f"{DATABASE}-{name}.sql.gz"
    manifest = Path(str(final) + ".json")
    with tempfile.TemporaryDirectory(prefix=".mysql-backup-", dir=output) as temporary:
        work = Path(temporary)
        sql = work / "dump.sql"
        with sql.open("xb") as stream:
            os.chmod(sql, 0o600)
            run(
                source_exec
                + [
                    AUTH
                    + "exec mysqldump --protocol=SOCKET -u root --single-transaction --quick "
                    "--routines --events --triggers --no-tablespaces --set-gtid-purged=OFF "
                    "--hex-blob --default-character-set=utf8mb4 fridge_planner",
                ],
                stdout=stream,
            )
        if sql.stat().st_size == 0:
            raise RuntimeError("Empty SQL dump")
        archive = work / "dump.sql.gz"
        with sql.open("rb") as source, gzip.open(archive, "wb") as target:
            shutil.copyfileobj(source, target)
        os.chmod(archive, 0o600)
        metadata = work / "manifest.json"
        metadata.write_text(
            json.dumps(
                {
                    "format": 1,
                    "database": DATABASE,
                    "source_image": image,
                    "created_at": datetime.now(UTC).isoformat(),
                    "sha256": digest(archive),
                },
                indent=2,
            )
            + "\n"
        )
        os.chmod(metadata, 0o600)
        os.replace(archive, final)
        try:
            os.replace(metadata, manifest)
        except Exception:
            final.unlink()
            raise
    print(f"Backup created: {final}")
    return final


def validate_archive(archive):
    metadata = json.loads(Path(str(archive) + ".json").read_text())
    if metadata.get("format") != 1 or metadata.get("database") != DATABASE:
        raise ValueError("Unsupported backup manifest")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", metadata.get("source_image", "")):
        raise ValueError("Invalid source image ID")
    if digest(archive) != metadata.get("sha256"):
        raise ValueError("Backup checksum mismatch")
    return metadata


def check_restored_tables(execute):
    tables = execute(
        'mysql --protocol=SOCKET -u root -Nse "SELECT HEX(TABLE_NAME) FROM '
        'information_schema.tables WHERE table_schema=0x6672696467655f706c616e6e6572"',
        stdout=subprocess.PIPE,
    ).stdout.splitlines()
    for encoded in tables:
        name = bytes.fromhex(encoded.decode("ascii")).decode("utf-8")
        identifier = "`" + name.replace("`", "``") + "`"
        response = execute(
            f"exec mysql --protocol=SOCKET -u root --batch --skip-column-names {DATABASE}",
            input=f"CHECK TABLE {identifier};\n".encode(),
            stdout=subprocess.PIPE,
        ).stdout.splitlines()
        # SQL command exit status alone cannot establish a successful table check.
        fields = [row.split(b"\t") for row in response]
        errors = sum(
            len(row) != 4
            or row[2] == b"error"
            or (row[2] == b"status" and row[3] != b"OK")
            for row in fields
        )
        if errors or not any(row[2:] == [b"status", b"OK"] for row in fields):
            raise RuntimeError(f"Restored table check failed (error rows: {errors})")
    return len(tables)


def cleanup_restore(name, volume, created):
    targets = []
    if created:
        targets.append((["docker", "rm", "--force", name], "container", name))
    targets.append((["docker", "volume", "rm", volume], "volume", volume))
    for command, kind, resource in targets:
        try:
            result = subprocess.run(
                command,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=60,
            )
            incomplete = result.returncode != 0
        except (subprocess.TimeoutExpired, OSError):
            incomplete = True
        if incomplete:
            print(f"Cleanup incomplete; inspect temporary {kind} {resource}.")


def verify(archive):
    metadata = validate_archive(archive)
    name = "fridge-restore-" + uuid.uuid4().hex
    volume = name + "-data"
    # The verifier cannot accept an existing container name or production target.
    with tempfile.TemporaryDirectory(prefix="fridge-restore-") as temporary:
        password = Path(temporary) / "root-password"
        password.write_text(secrets.token_hex(32))
        os.chmod(password, 0o644)  # Parent directory is 0700; MySQL UID can read mount.
        sql = Path(temporary) / "restore.sql"
        with gzip.open(archive, "rb") as source, sql.open("xb") as target:
            os.chmod(sql, 0o600)
            shutil.copyfileobj(source, target)

        def execute(shell, **kwargs):
            return run(
                ["docker", "exec", "-i", name, "sh", "-ec", AUTH + shell], **kwargs
            )

        created = False
        phase = "create isolated container"
        try:
            run(
                [
                    "docker",
                    "create",
                    "--name",
                    name,
                    "--network",
                    "none",
                    "--mount",
                    f"type=volume,source={volume},target=/var/lib/mysql",
                    "--mount",
                    f"type=bind,source={password},target=/run/secrets/mysql_root_password,readonly",
                    "-e",
                    "MYSQL_ROOT_PASSWORD_FILE=/run/secrets/mysql_root_password",
                    "-e",
                    "MYSQL_ROOT_HOST=localhost",
                    "-e",
                    f"MYSQL_DATABASE={DATABASE}",
                    metadata["source_image"],
                    "--event-scheduler=OFF",
                    "--character-set-server=utf8mb4",
                    "--collation-server=utf8mb4_0900_ai_ci",
                ],
                stdout=subprocess.DEVNULL,
            )
            created = True
            phase = "start isolated container"
            run(["docker", "start", name], stdout=subprocess.DEVNULL)
            phase = "wait for isolated MySQL"
            deadline = time.monotonic() + 180
            while True:
                try:
                    execute(
                        'mysql --protocol=SOCKET -u root -Nse "SELECT 1"',
                        stdout=subprocess.DEVNULL,
                    )
                    # Official image init temporarily starts MySQL without networking;
                    # wait until initialization completed and final mysqld is PID 1.
                    command = run(
                        ["docker", "exec", name, "cat", "/proc/1/comm"],
                        stdout=subprocess.PIPE,
                    ).stdout.strip()
                    if command == b"mysqld":
                        break
                except subprocess.CalledProcessError:
                    pass
                if time.monotonic() >= deadline:
                    raise TimeoutError("Isolated MySQL startup timed out")
                time.sleep(2)
            phase = "import SQL archive"
            with sql.open("rb") as source:
                execute(
                    f"exec mysql --protocol=SOCKET -u root --binary-mode {DATABASE}",
                    stdin=source,
                    stdout=subprocess.DEVNULL,
                )
            phase = "check restored tables"
            tables = check_restored_tables(execute)
            print(f"Isolated restore and table check succeeded (objects: {tables}).")
            return int(tables)
        except subprocess.CalledProcessError as error:
            error.safe_phase = phase
            raise
        finally:
            # Both removals are attempted independently; cleanup cannot mask failure.
            cleanup_restore(name, volume, created)


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    create = sub.add_parser("backup")
    create.add_argument(
        "--directory", type=Path, default=Path("/opt/fridge-planner/infra")
    )
    create.add_argument(
        "--output", type=Path, default=Path("/var/backups/fridge-planner")
    )
    restore = sub.add_parser("verify")
    restore.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "backup":
            backup(args.directory.resolve(), args.output.resolve())
        else:
            verify(args.archive.resolve())
    except Exception as error:  # noqa: BLE001 - CLI must not leak SQL or credentials
        # Do not expose SQL data, subprocess output, or credentials in logs.
        detail = type(error).__name__
        if isinstance(error, subprocess.CalledProcessError):
            phase = getattr(error, "safe_phase", "backup command")
            sql_code = re.search(rb"ERROR (\d+)", error.stderr or b"")
            detail = f"{phase}; exit={error.returncode}"
            if sql_code:
                detail += "; MySQL error=" + sql_code.group(1).decode("ascii")
        parser.exit(1, f"MySQL {args.mode} failed ({detail}).\n")


if __name__ == "__main__":
    main()
