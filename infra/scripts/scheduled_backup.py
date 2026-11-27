"""Create, verify, encrypt and round-trip one backup. Never delete remote backups."""

import argparse
import fcntl
import json
import os
import stat
import subprocess
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import mysql_backup

BUCKET = "fridge-dev-backups-team1"
ENDPOINT = "https://kr.object.ncloudstorage.com"


def private_text(path):
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o077:
        raise ValueError("Expected a private regular credential file")
    value = path.read_text().strip()
    if not value:
        raise ValueError("Empty configuration file")
    return value


def aws_environment(secrets, *, use_instance_role=False):
    # Ignore inherited profiles, credentials and alternate AWS endpoints.
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("AWS_")
    }
    env.update(
        BOTO_CONFIG="/dev/null",
        AWS_CONFIG_FILE="/dev/null",
        AWS_SHARED_CREDENTIALS_FILE="/dev/null",
        AWS_PAGER="",
    )
    if not use_instance_role:
        env.update(
            AWS_ACCESS_KEY_ID=private_text(secrets / "backup_storage_access_key"),
            AWS_SECRET_ACCESS_KEY=private_text(secrets / "backup_storage_secret_key"),
            AWS_EC2_METADATA_DISABLED="true",
            AWS_REQUEST_CHECKSUM_CALCULATION="when_required",
            AWS_RESPONSE_CHECKSUM_VALIDATION="when_required",
        )
    return env


def command(args, **kwargs):
    # Keep CLI stderr out of logs because it may contain sensitive details.
    return subprocess.run(
        args,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=600,
        **kwargs,
    )


def save_status(path, record):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            os.chmod(temporary, 0o600)
            json.dump(record, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def pipeline(directory, output, secrets, *, bucket=None, region=None):
    record = {"started_at": datetime.now(UTC).isoformat(), "status": "running"}

    def phase(name):
        record["phase"] = name
        save_status(output / "last-attempt.json", record)

    try:
        phase("preflight")
        if (bucket is None) != (region is None) or bucket == "" or region == "":
            raise ValueError("Bucket and region must be provided together")

        use_instance_role = bucket is not None
        env = aws_environment(secrets, use_instance_role=use_instance_role)
        if use_instance_role:
            aws = ["aws", "--region", region, "s3api"]
            upload_options = []
        else:
            bucket = BUCKET
            aws = [
                "aws",
                "--endpoint-url",
                ENDPOINT,
                "--region",
                "kr-standard",
                "s3api",
            ]
            upload_options = ["--acl", "private"]

        recipient = secrets / "backup_age_recipient.txt"
        recipients = [
            line
            for line in private_text(recipient).splitlines()
            if line.strip() and not line.startswith("#")
        ]
        if not recipients or any(
            not line.startswith("age1") or any(char.isspace() for char in line)
            for line in recipients
        ):
            raise ValueError("Expected age recipient")

        phase("backup")
        archive = mysql_backup.backup(directory, output)
        phase("isolated-restore")
        record["objects"] = mysql_backup.verify(archive)
        metadata = mysql_backup.validate_archive(archive)
        record["source_image"] = metadata["source_image"]

        phase("encrypt")
        encrypted = output / (archive.name + ".tar.age")
        with tempfile.TemporaryDirectory(
            prefix=".scheduled-backup-", dir=output
        ) as temp:
            work = Path(temp)
            bundle = work / "backup.tar"
            with tarfile.open(bundle, "w") as tar:
                for path in (archive, Path(str(archive) + ".json")):
                    tar.add(path, arcname=path.name, recursive=False)
            os.chmod(bundle, 0o600)

            pending = work / "backup.age"
            command(["age", "-R", str(recipient), "-o", str(pending), str(bundle)])
            if not pending.is_file() or pending.stat().st_size == 0:
                raise ValueError("Empty encrypted archive")
            os.chmod(pending, 0o600)
            os.link(pending, encrypted)

            key = "mysql/" + datetime.now(UTC).strftime("%Y/%m/%d/") + encrypted.name
            record.update(
                bucket=bucket, object_key=key, sha256=mysql_backup.digest(encrypted)
            )
            target = ["--bucket", bucket, "--key", key]

            phase("upload")
            command(
                aws
                + ["put-object"]
                + target
                + ["--body", str(encrypted)]
                + upload_options,
                env=env,
            )
            phase("download-check")
            downloaded = work / "downloaded.age"
            command(aws + ["get-object"] + target + [str(downloaded)], env=env)
            if mysql_backup.digest(downloaded) != record["sha256"]:
                raise ValueError("Encrypted round-trip checksum mismatch")

        record.update(
            status="success",
            phase="complete",
            finished_at=datetime.now(UTC).isoformat(),
        )
        save_status(output / "last-success.json", record)
        save_status(output / "last-attempt.json", record)
        print("Scheduled backup succeeded; encrypted round-trip verified.")
        if record["objects"] == 0:
            print("Empty database: no business objects were verified.")
        return 0
    except Exception as error:  # noqa: BLE001 - status/logs must not expose SQL or keys
        record.update(
            status="failed",
            error_type=type(error).__name__,
            finished_at=datetime.now(UTC).isoformat(),
        )
        try:
            save_status(output / "last-attempt.json", record)
        except OSError as status_error:
            print(
                "Failure status could not be saved "
                f"(type={type(status_error).__name__}); inspect journal and previous status."
            )
        print(
            f"Scheduled backup failed (phase={record['phase']}; type={type(error).__name__})."
        )
        return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--directory", type=Path, default=Path("/opt/fridge-planner/infra")
    )
    parser.add_argument(
        "--output", type=Path, default=Path("/var/backups/fridge-planner")
    )
    parser.add_argument(
        "--secrets", type=Path, default=Path("/opt/fridge-planner/secrets")
    )
    parser.add_argument("--bucket", help="AWS S3 backup bucket")
    parser.add_argument("--region", help="AWS region of the backup bucket")
    args = parser.parse_args()
    if (
        (args.bucket is None) != (args.region is None)
        or args.bucket == ""
        or args.region == ""
    ):
        parser.error("--bucket and --region must be provided together")

    os.umask(0o077)
    output = args.output.resolve()
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.chmod(0o700)
    with (output / ".scheduled-backup.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Backup already running; no second run started.")
            return 75
        return pipeline(
            args.directory.resolve(),
            output,
            args.secrets.resolve(),
            bucket=args.bucket,
            region=args.region,
        )


if __name__ == "__main__":
    raise SystemExit(main())
