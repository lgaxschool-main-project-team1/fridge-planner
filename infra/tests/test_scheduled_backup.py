"""No server credentials, Docker operations or remote writes in these tests."""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if sys.platform == "win32":
    raise unittest.SkipTest("Linux 서버용 스크립트(fcntl)")

scripts = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(scripts))
try:
    spec = importlib.util.spec_from_file_location(
        "scheduled_backup", scripts / "scheduled_backup.py"
    )
    scheduled = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scheduled)
finally:
    sys.path.remove(str(scripts))


class ScheduledBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.output = self.root / "backups"
        self.output.mkdir(mode=0o700)
        self.secrets = self.root / "secrets"
        self.secrets.mkdir(mode=0o700)
        for name, text in {
            "backup_storage_access_key": "test-access",
            "backup_storage_secret_key": "test-secret",
            "backup_age_recipient.txt": "age1test-recipient",
        }.items():
            path = self.secrets / name
            path.write_text(text)
            path.chmod(0o600)
        self.remote = self.root / "remote.age"
        self.commands = []
        self.archive = self.output / "fridge_planner-test.sql.gz"

    def fake_backup(self, directory, output):
        self.archive.write_bytes(b"fake dump")
        Path(str(self.archive) + ".json").write_text('{"test": true}')
        return self.archive

    def fake_command(self, args, **kwargs):
        self.commands.append(args)
        if args[0] == "age":
            with tarfile.open(args[-1]) as bundle:
                self.assertEqual(
                    bundle.getnames(), [self.archive.name, self.archive.name + ".json"]
                )
            Path(args[args.index("-o") + 1]).write_bytes(b"encrypted test archive")
        elif "put-object" in args:
            shutil.copyfile(args[args.index("--body") + 1], self.remote)
        elif "get-object" in args:
            shutil.copyfile(self.remote, args[-1])

    def run_pipeline(self, command=None, verify=None):
        with (
            patch.object(
                scheduled.mysql_backup, "backup", side_effect=self.fake_backup
            ),
            patch.object(
                scheduled.mysql_backup, "verify", side_effect=verify, return_value=0
            ),
            patch.object(
                scheduled.mysql_backup,
                "validate_archive",
                return_value={"source_image": "test-image"},
            ),
            patch.object(
                scheduled, "command", side_effect=command or self.fake_command
            ),
        ):
            return scheduled.pipeline(self.root, self.output, self.secrets)

    def test_success_records_empty_database_and_round_trip_without_delete(self):
        self.assertEqual(self.run_pipeline(), 0)
        record = json.loads((self.output / "last-success.json").read_text())
        self.assertEqual(record["status"], "success")
        self.assertEqual(record["objects"], 0)
        self.assertTrue(record["object_key"].startswith("mysql/"))
        self.assertTrue(self.remote.exists())
        self.assertFalse(any("delete-object" in args for args in self.commands))
        self.assertEqual(
            (self.output / "last-attempt.json").stat().st_mode & 0o777, 0o600
        )
        self.assertFalse(list(self.output.glob(".scheduled-backup-*")))

    def test_failed_encrypt_never_uploads_and_preserves_last_success(self):
        (self.output / "last-success.json").write_text("previous success")

        def fail(args, **kwargs):
            raise subprocess.CalledProcessError(1, args, stderr=b"sensitive details")

        self.assertEqual(self.run_pipeline(command=fail), 1)
        self.assertFalse(self.remote.exists())
        self.assertEqual(
            (self.output / "last-success.json").read_text(), "previous success"
        )
        status = json.loads((self.output / "last-attempt.json").read_text())
        self.assertEqual(status["phase"], "encrypt")
        self.assertNotIn("sensitive", json.dumps(status))

    def test_failed_restore_does_not_encrypt_or_upload(self):
        self.assertEqual(self.run_pipeline(verify=RuntimeError("restore failed")), 1)
        self.assertEqual(self.commands, [])

    def test_recipient_comments_and_blank_lines_are_allowed(self):
        (self.secrets / "backup_age_recipient.txt").write_text(
            "# backup recipient\n\nage1test-recipient\n\n"
        )
        self.assertEqual(self.run_pipeline(), 0)

    def test_recipient_without_keys_or_with_invalid_entry_is_rejected(self):
        for text in ("# comments only\n\n", "# comment\ninvalid-recipient\n", ""):
            with self.subTest(text=text):
                (self.secrets / "backup_age_recipient.txt").write_text(text)
                self.assertEqual(self.run_pipeline(), 1)
                self.assertFalse(self.archive.exists())
                self.assertEqual(self.commands, [])

    def test_failed_status_write_still_logs_phase_and_returns_failure(self):
        captured = io.StringIO()
        previous = self.output / "last-success.json"
        previous.write_text("previous success")
        with (
            patch.object(
                scheduled, "save_status", side_effect=OSError("private path details")
            ),
            patch("sys.stdout", captured),
        ):
            self.assertEqual(self.run_pipeline(), 1)
        self.assertIn("phase=preflight", captured.getvalue())
        self.assertIn("Failure status could not be saved", captured.getvalue())
        self.assertNotIn("private path details", captured.getvalue())
        self.assertEqual(previous.read_text(), "previous success")

    def test_round_trip_corruption_is_failure_not_success(self):
        def corrupt(args, **kwargs):
            self.fake_command(args, **kwargs)
            if "get-object" in args:
                Path(args[-1]).write_bytes(b"corrupt")

        self.assertEqual(self.run_pipeline(command=corrupt), 1)
        self.assertFalse((self.output / "last-success.json").exists())
        self.assertTrue(self.remote.exists())

    def test_credentials_reject_public_file_and_symlink(self):
        path = self.secrets / "backup_storage_secret_key"
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            scheduled.aws_environment(self.secrets)
        path.unlink()
        path.symlink_to(self.secrets / "backup_storage_access_key")
        with self.assertRaises(ValueError):
            scheduled.aws_environment(self.secrets)

    def test_inherited_aws_configuration_is_not_used(self):
        with patch.dict(
            os.environ, {"AWS_SESSION_TOKEN": "unexpected", "AWS_PROFILE": "other"}
        ):
            env = scheduled.aws_environment(self.secrets)
        self.assertNotIn("AWS_SESSION_TOKEN", env)
        self.assertNotIn("AWS_PROFILE", env)
        self.assertEqual(env["AWS_CONFIG_FILE"], "/dev/null")

    def test_lock_blocks_second_run_without_overwriting_status(self):
        (self.output / "last-attempt.json").write_text("running")
        with (self.output / ".scheduled-backup.lock").open("a") as lock:
            scheduled.fcntl.flock(
                lock, scheduled.fcntl.LOCK_EX | scheduled.fcntl.LOCK_NB
            )
            with patch.object(
                sys, "argv", ["scheduled_backup", "--output", str(self.output)]
            ):
                previous = os.umask(0o077)
                try:
                    self.assertEqual(scheduled.main(), 75)
                finally:
                    os.umask(previous)
        self.assertEqual((self.output / "last-attempt.json").read_text(), "running")


if __name__ == "__main__":
    unittest.main()
