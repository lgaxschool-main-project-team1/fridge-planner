"""MySQL certificate issued from the existing private CA, without Docker."""

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


redis_tls = load("init_redis_tls")
mysql_tls = load("init_mysql_tls")


class MySQLTLSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temporary.name) / "tls"
        redis_tls.initialize(cls.directory, "10.20.2.6")
        cls.ca_before = (cls.directory / "ca.crt").read_bytes()
        mysql_tls.initialize(cls.directory, "10.20.2.6")

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def verify(self, *options):
        return subprocess.run(
            ["openssl", "verify", "-CAfile", "ca.crt", *options, "mysql.crt"],
            check=False,
            cwd=self.directory,
            capture_output=True,
            timeout=10,
        ).returncode

    def test_same_ca_and_endpoint_names(self):
        self.assertEqual((self.directory / "ca.crt").read_bytes(), self.ca_before)
        self.assertEqual(self.verify("-verify_hostname", "mysql"), 0)
        self.assertEqual(self.verify("-verify_ip", "10.20.2.6"), 0)
        self.assertEqual(self.verify("-verify_ip", "127.0.0.1"), 0)
        self.assertNotEqual(self.verify("-verify_hostname", "redis"), 0)

    def test_existing_key_is_not_overwritten(self):
        before = (self.directory / "mysql.key").read_bytes()
        with self.assertRaises(FileExistsError):
            mysql_tls.initialize(self.directory, "10.20.2.6")
        self.assertEqual(before, (self.directory / "mysql.key").read_bytes())

    def test_requires_existing_ca(self):
        with (
            tempfile.TemporaryDirectory() as empty,
            self.assertRaises(FileNotFoundError),
        ):
            mysql_tls.initialize(Path(empty), "10.20.2.6")


if __name__ == "__main__":
    unittest.main()
