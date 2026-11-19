"""Check archive integrity and that failed operations cannot target production."""

import gzip
import importlib.util
import json
import subprocess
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
