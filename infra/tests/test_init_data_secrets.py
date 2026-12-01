"""Check credential generation and protection against accidental rotation."""

import importlib.util
import stat
import sys
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "init_data_secrets",
    Path(__file__).resolve().parents[1] / "scripts" / "init_data_secrets.py",
)
initializer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(initializer)


class SecretInitializationTests(unittest.TestCase):
    def test_independent_credentials_and_matching_redis_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "secrets"
            initializer.initialize(directory)
            passwords = [
                (directory / name).read_text().strip()
                for name in (
                    "mysql_root_password",
                    "mysql_password",
                    "mysql_runtime_password",
                    "redis_password",
                )
            ]
            self.assertEqual(len(set(passwords)), 4)
            for password in passwords:
                self.assertRegex(password, r"^[a-f0-9]{64}$")
            self.assertIn(
                "requirepass " + passwords[3], (directory / "redis.conf").read_text()
            )
            # Windows cannot express POSIX permission bits.
            if sys.platform != "win32":
                self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)

    def test_existing_or_partial_credentials_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            marker = directory / "mysql_password"
            marker.write_text("existing")
            with self.assertRaises(FileExistsError):
                initializer.initialize(directory)
            self.assertEqual(marker.read_text(), "existing")
            self.assertEqual(len(list(directory.iterdir())), 1)

    def test_runtime_password_can_be_added_once_to_existing_install(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "mysql_password").write_text("existing")
            initializer.add_runtime_password(directory)
            runtime = (directory / "mysql_runtime_password").read_text().strip()
            self.assertRegex(runtime, r"^[a-f0-9]{64}$")
            self.assertEqual((directory / "mysql_password").read_text(), "existing")
            with self.assertRaises(FileExistsError):
                initializer.add_runtime_password(directory)
            self.assertEqual(
                (directory / "mysql_runtime_password").read_text().strip(), runtime
            )


if __name__ == "__main__":
    unittest.main()
