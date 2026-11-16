"""Validate real generated certificate chains and endpoint names without Docker."""

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "init_redis_tls",
    Path(__file__).resolve().parents[1] / "scripts" / "init_redis_tls.py",
)
tls = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tls)


class RedisTLSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temporary.name) / "tls"
        tls.initialize(cls.directory, "10.20.2.6")

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def verify(self, *options):
        return subprocess.run(
            ["openssl", "verify", "-CAfile", "ca.crt", *options, "redis.crt"],
            check=False,
            cwd=self.directory,
            capture_output=True,
            timeout=10,
        ).returncode

    def test_chain_and_endpoint_validation(self):
        self.assertEqual(self.verify("-verify_hostname", "redis"), 0)
        self.assertEqual(self.verify("-verify_ip", "10.20.2.6"), 0)
        self.assertNotEqual(self.verify("-verify_hostname", "untrusted.example"), 0)

    def test_existing_keys_cannot_be_overwritten(self):
        before = (self.directory / "ca.key").read_bytes()
        with self.assertRaises(FileExistsError):
            tls.initialize(self.directory, "10.20.2.6")
        self.assertEqual(before, (self.directory / "ca.key").read_bytes())


if __name__ == "__main__":
    unittest.main()
