"""Check archive integrity and that failed operations cannot target production."""

import gzip
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "mysql_backup", Path(__file__).resolve().parents[1] / "scripts" / "mysql_backup.py"
)
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)
IMAGE = "sha256:" + "a" * 64


class MySQLBackupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def fake_source(self, command, **kwargs):
        if "mysqldump" in command[-1]:
            kwargs["stdout"].write(
                b"CREATE TABLE demo (id INT); INSERT INTO demo VALUES (1);\n"
            )
            return SimpleNamespace(stdout=b"")
        if "inspect" in command:
            return SimpleNamespace(stdout=IMAGE.encode())
        if "ps" in command:
            return SimpleNamespace(stdout=b"production-container")
        return SimpleNamespace(stdout=b"0\n")

    def create_archive(self):
        with patch.object(backup, "run", side_effect=self.fake_source):
            return backup.backup(self.directory, self.directory / "backups")

    def test_complete_archive_and_private_files(self):
        archive = self.create_archive()
        self.assertIn(b"INSERT INTO demo", gzip.decompress(archive.read_bytes()))
        self.assertEqual(backup.validate_archive(archive)["source_image"], IMAGE)
        # Windows cannot express POSIX permission bits.
        if sys.platform != "win32":
            self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
            self.assertEqual(archive.parent.stat().st_mode & 0o777, 0o700)

    def test_failed_dump_is_not_published(self):
        def fail_dump(command, **kwargs):
            if "mysqldump" in command[-1]:
                kwargs["stdout"].write(b"partial")
                raise subprocess.CalledProcessError(1, command)
            return self.fake_source(command, **kwargs)

        with (
            patch.object(backup, "run", side_effect=fail_dump),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            backup.backup(self.directory, self.directory / "backups")
        self.assertEqual(list((self.directory / "backups").iterdir()), [])

    def test_backup_exec_stays_pinned_to_initial_container(self):
        with patch.object(backup, "run", side_effect=self.fake_source) as calls:
            backup.backup(self.directory, self.directory / "backups")
        exec_commands = [
            call.args[0] for call in calls.call_args_list if "exec" in call.args[0]
        ]
        self.assertEqual(len(exec_commands), 2)
        for command in exec_commands:
            self.assertEqual(command[:3], ["docker", "exec", "production-container"])

    def test_removed_initial_container_does_not_switch_services(self):
        def removed(command, **kwargs):
            if command[:2] == ["docker", "exec"]:
                self.assertEqual(command[2], "production-container")
                raise subprocess.CalledProcessError(1, command)
            return self.fake_source(command, **kwargs)

        with (
            patch.object(backup, "run", side_effect=removed),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            backup.backup(self.directory, self.directory / "backups")
        self.assertFalse(list((self.directory / "backups").glob("*.sql.gz")))

    def test_cleanup_timeout_still_attempts_volume_and_reports_resources(self):
        def timeout(command, **kwargs):
            raise subprocess.TimeoutExpired(command, 60)

        with (
            patch.object(backup.subprocess, "run", side_effect=timeout) as calls,
            patch("builtins.print") as output,
        ):
            backup.cleanup_restore(
                "fridge-restore-test", "fridge-restore-test-data", True
            )
        self.assertEqual(len(calls.call_args_list), 2)
        self.assertEqual(
            calls.call_args_list[1].args[0][:3], ["docker", "volume", "rm"]
        )
        messages = " ".join(call.args[0] for call in output.call_args_list)
        self.assertIn("container fridge-restore-test", messages)
        self.assertIn("volume fridge-restore-test-data", messages)

    def test_non_ok_status_cannot_be_hidden_by_later_ok(self):
        calls = iter(
            [
                b"64656d6f\n",
                b"db.demo\tcheck\tstatus\tcorrupt\ndb.demo\tcheck\tstatus\tOK\n",
            ]
        )
        with self.assertRaises(RuntimeError):
            backup.check_restored_tables(
                lambda *args, **kwargs: SimpleNamespace(stdout=next(calls))
            )

    def test_corruption_rejected_before_starting_docker(self):
        archive = self.create_archive()
        archive.write_bytes(b"corrupt")
        with patch.object(backup, "run") as run:
            with self.assertRaisesRegex(ValueError, "checksum"):
                backup.verify(archive)
            run.assert_not_called()

    def test_invalid_image_rejected(self):
        archive = self.create_archive()
        manifest = Path(str(archive) + ".json")
        data = json.loads(manifest.read_text())
        data["source_image"] = "mysql:latest"
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "image"):
            backup.validate_archive(archive)

    def test_cli_reports_phase_and_code_without_sensitive_output(self):
        error = subprocess.CalledProcessError(
            1, ["mysql", "secret-command"], stderr=b"ERROR 1146: private row contents"
        )
        error.safe_phase = "import SQL archive"
        with (
            patch("sys.argv", ["mysql_backup", "verify", "backup.sql.gz"]),
            patch.object(backup, "verify", side_effect=error),
            patch("sys.stderr") as stderr,
            self.assertRaises(SystemExit),
        ):
            backup.main()
        message = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn("import SQL archive", message)
        self.assertIn("1146", message)
        self.assertNotIn("private row", message)
        self.assertNotIn("secret-command", message)

    def test_sql_table_check_quotes_identifiers_and_reads_status(self):
        commands = []

        def execute(command, **kwargs):
            commands.append((command, kwargs))
            if "HEX(TABLE_NAME)" in command:
                return SimpleNamespace(stdout=b"64656d6f606e616d65\n")
            return SimpleNamespace(stdout=b"fridge_planner.demo\tcheck\tstatus\tOK\n")

        self.assertEqual(backup.check_restored_tables(execute), 1)
        self.assertEqual(commands[1][1]["input"], b"CHECK TABLE `demo``name`;\n")
        self.assertNotIn("mysqlcheck", commands[1][0])

    def test_sql_table_error_status_is_not_success(self):
        calls = iter([b"64656d6f\n", b"db.demo\tcheck\terror\tcorrupt\n"])
        with self.assertRaises(RuntimeError):
            backup.check_restored_tables(
                lambda *args, **kwargs: SimpleNamespace(stdout=next(calls))
            )

    def test_import_failure_cleans_only_isolated_resources(self):
        archive = self.create_archive()
        created = []

        def fake_restore(command, **kwargs):
            if command[1] == "create":
                created.extend(command)
            if "--binary-mode" in command[-1]:
                raise subprocess.CalledProcessError(1, command)
            return SimpleNamespace(stdout=b"mysqld\n")

        with (
            patch.object(backup, "run", side_effect=fake_restore),
            patch.object(backup.subprocess, "run") as cleanup,
            self.assertRaises(subprocess.CalledProcessError),
        ):
            cleanup.return_value.returncode = 0
            backup.verify(archive)
        self.assertEqual(created[created.index("--network") + 1], "none")
        self.assertNotIn("production-container", created)
        for call in cleanup.call_args_list:
            command = call.args[0]
            self.assertTrue(command[-1].startswith("fridge-restore-"))


if __name__ == "__main__":
    unittest.main()
