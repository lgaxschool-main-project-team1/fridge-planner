import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

if sys.platform == "win32":
    raise unittest.SkipTest("Linux 서버용 스크립트(fcntl)")

spec = importlib.util.spec_from_file_location(
    "deploy_backend", Path(__file__).parents[1] / "scripts/deploy_backend.py"
)
deployment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deployment)
REPOSITORY = "146415808960.dkr.ecr.ap-northeast-2.amazonaws.com/oneeat-backend"
IMAGE = REPOSITORY + "@sha256:" + "a" * 64


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.env = (
            b"BACKEND_IMAGE=previous:commit\nBACKEND_BIND_IP=10.20.2.6\nOTHER=keep\n"
        )
        self.compose = b"previous compose\n"
        (self.directory / ".env").write_bytes(self.env)
        (self.directory / "compose.backend.yaml").write_bytes(self.compose)
        self.source = self.directory / "new.yaml"
        self.source.write_text("new compose\n")

    def test_success_preserves_settings_and_previous_release(self):
        result = MagicMock(
            stdout=json.dumps(
                {"services": {"api": {"ports": [{"host_ip": "10.20.2.6"}]}}}
            )
        )
        response = MagicMock(status=200)
        response.read.return_value = b'{"status":"ok"}'
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        with (
            patch.object(deployment.subprocess, "run", return_value=result),
            patch.object(
                deployment.urllib.request, "build_opener", return_value=opener
            ),
        ):
            deployment.deploy(self.directory, self.source, IMAGE)
        updated = (self.directory / ".env").read_text()
        self.assertIn("BACKEND_IMAGE=" + IMAGE, updated)
        self.assertIn("OTHER=keep", updated)
        self.assertEqual(
            (self.directory / ".previous-backend.env").read_bytes(), self.env
        )

    def test_failed_pull_restores_previous_configuration(self):
        calls = []

        def execute(command, **kwargs):
            calls.append(command)
            if "pull" in command:
                raise subprocess.CalledProcessError(1, command)
            return MagicMock()

        with (
            patch.object(deployment.subprocess, "run", side_effect=execute),
            self.assertRaises(subprocess.CalledProcessError),
        ):
            deployment.deploy(self.directory, self.source, IMAGE)
        self.assertEqual((self.directory / ".env").read_bytes(), self.env)
        self.assertEqual(
            (self.directory / "compose.backend.yaml").read_bytes(), self.compose
        )
        self.assertIn("up", calls[-1])

    def test_failed_health_restores_previous_configuration(self):
        calls = []

        def execute(command, **kwargs):
            calls.append(command)
            return MagicMock(
                stdout=json.dumps(
                    {"services": {"api": {"ports": [{"host_ip": "10.20.2.6"}]}}}
                )
            )

        response = MagicMock(status=200)
        response.read.return_value = b'{"status":"failed"}'
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value = response
        with (
            patch.object(deployment.subprocess, "run", side_effect=execute),
            patch.object(
                deployment.urllib.request, "build_opener", return_value=opener
            ),
            self.assertRaises(RuntimeError),
        ):
            deployment.deploy(self.directory, self.source, IMAGE)
        self.assertEqual((self.directory / ".env").read_bytes(), self.env)
        self.assertEqual(
            (self.directory / "compose.backend.yaml").read_bytes(), self.compose
        )
        self.assertEqual(sum("up" in command for command in calls), 2)

    def test_reports_when_rollback_also_fails(self):
        def execute(command, **kwargs):
            if "pull" in command or "up" in command:
                raise subprocess.CalledProcessError(1, command)
            return MagicMock()

        with (
            patch.object(deployment.subprocess, "run", side_effect=execute),
            self.assertRaisesRegex(RuntimeError, "manual recovery"),
        ):
            deployment.deploy(self.directory, self.source, IMAGE)
        self.assertEqual((self.directory / ".env").read_bytes(), self.env)

    def test_rejects_mutable_image_before_changing_files(self):
        with self.assertRaises(ValueError):
            deployment.deploy(self.directory, self.source, REPOSITORY + ":latest")
        self.assertEqual((self.directory / ".env").read_bytes(), self.env)


if __name__ == "__main__":
    unittest.main()
