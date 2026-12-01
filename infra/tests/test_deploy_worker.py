import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if sys.platform == "win32":
    raise unittest.SkipTest("Linux 서버용 스크립트(fcntl)")

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import deploy_worker
finally:
    sys.path.remove(str(SCRIPTS))


class DeployWorkerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.env_file = self.directory / "worker.env"
        self.compose_file = self.directory / "compose.worker.yaml"
        self.source = self.directory / "candidate.yaml"

        self.previous_env = b"WORKER_IMAGE=previous-image\nREDIS_HOST=10.20.2.6\n"
        self.previous_compose = b"name: previous\n"
        self.next_compose = b"name: candidate\n"
        self.image = (
            "123456789012.dkr.ecr.ap-northeast-2.amazonaws.com/"
            "oneeat-backend@sha256:" + "a" * 64
        )

        self.env_file.write_bytes(self.previous_env)
        self.compose_file.write_bytes(self.previous_compose)
        self.source.write_bytes(self.next_compose)

    def deploy(self):
        deploy_worker.deploy(self.directory, self.source, self.image)

    def test_success_replaces_digest_and_runs_smoke(self):
        with patch.object(deploy_worker.subprocess, "run") as run:
            self.deploy()

        self.assertEqual(
            self.env_file.read_text(),
            f"WORKER_IMAGE={self.image}\nREDIS_HOST=10.20.2.6\n",
        )
        self.assertEqual(self.compose_file.read_bytes(), self.next_compose)
        self.assertEqual(
            (self.directory / ".previous-worker.env").read_bytes(),
            self.previous_env,
        )
        self.assertEqual(
            [call.args[0][8] for call in run.call_args_list],
            ["config", "pull", "up", "exec"],
        )

    def test_pull_failure_leaves_installed_configuration_intact(self):
        def fail_pull(command, **kwargs):
            if command[8] == "pull":
                raise subprocess.CalledProcessError(1, command)

        with (
            patch.object(deploy_worker.subprocess, "run", side_effect=fail_pull) as run,
            self.assertRaises(subprocess.CalledProcessError),
        ):
            self.deploy()

        self.assertEqual(self.env_file.read_bytes(), self.previous_env)
        self.assertEqual(self.compose_file.read_bytes(), self.previous_compose)
        self.assertEqual(
            [call.args[0][8] for call in run.call_args_list], ["config", "pull"]
        )

    def test_failed_smoke_restores_previous_worker(self):
        smoke_attempts = 0

        def fail_first_smoke(command, **kwargs):
            nonlocal smoke_attempts
            if command[8] == "exec":
                smoke_attempts += 1
                if smoke_attempts == 1:
                    raise subprocess.CalledProcessError(1, command)
                self.assertEqual(self.env_file.read_bytes(), self.previous_env)
                self.assertEqual(self.compose_file.read_bytes(), self.previous_compose)

        with (
            patch.object(
                deploy_worker.subprocess, "run", side_effect=fail_first_smoke
            ) as run,
            self.assertRaises(subprocess.CalledProcessError),
        ):
            self.deploy()

        self.assertEqual(
            [call.args[0][8] for call in run.call_args_list],
            ["config", "pull", "up", "exec", "up", "exec"],
        )
        deploy_smoke = run.call_args_list[3].args[0][-4:]
        rollback_smoke = run.call_args_list[5].args[0][-4:]
        self.assertEqual(deploy_smoke, ["python", "-m", "app.worker.check", "smoke"])
        self.assertEqual(
            rollback_smoke,
            ["python", "-c", deploy_worker.SELECT_CHECK_MODULE, "smoke"],
        )


class RollbackCheckModuleTests(unittest.TestCase):
    """Run the rollback probe against both backend image layouts."""

    CHECK = "import sys\nprint(__name__, __spec__.name, sys.argv[1:])\n"

    def run_probe(self, files):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for relative, content in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            result = subprocess.run(
                [sys.executable, "-c", deploy_worker.SELECT_CHECK_MODULE, "smoke"],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
        return result.stdout.strip()

    def test_image_before_package_split_uses_worker_check(self):
        output = self.run_probe(
            {
                "app/__init__.py": "",
                # The old Celery module must not be imported by the probe.
                "app/worker.py": "raise RuntimeError('celery app imported')\n",
                "app/worker_check.py": self.CHECK,
            }
        )
        self.assertEqual(output, "__main__ app.worker_check ['smoke']")

    def test_image_after_package_split_uses_worker_package(self):
        output = self.run_probe(
            {
                "app/__init__.py": "",
                "app/worker/__init__.py": "",
                "app/worker/check.py": self.CHECK,
            }
        )
        self.assertEqual(output, "__main__ app.worker.check ['smoke']")


if __name__ == "__main__":
    unittest.main()
