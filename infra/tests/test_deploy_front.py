import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    import deploy_front
finally:
    sys.path.remove(str(SCRIPTS))


class DeployFrontTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.installed = root / "installed"
        self.source = root / "source"
        self.previous = {
            name: f"previous {name}\n".encode() for name in deploy_front.DEPLOY_FILES
        }
        self.candidate = {
            name: f"candidate {name}\n".encode() for name in deploy_front.DEPLOY_FILES
        }
        for directory, files in (
            (self.installed, self.previous),
            (self.source, self.candidate),
        ):
            for name, content in files.items():
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)

    def assert_installed(self, expected):
        actual = {
            name: (self.installed / name).read_bytes()
            for name in deploy_front.DEPLOY_FILES
        }
        self.assertEqual(actual, expected)

    def test_deploy_validates_candidate_before_recreating_nginx(self):
        with (
            patch.object(deploy_front, "compose") as compose,
            patch.object(deploy_front, "verify_https") as verify,
        ):
            deploy_front.deploy(self.installed, self.source)

        operations = [call.args[1] for call in compose.call_args_list]
        self.assertEqual(operations, ["config", "run", "up"])
        self.assertEqual(compose.call_args_list[1].args[-2:], ("nginx", "-t"))
        self.assertEqual(compose.call_args_list[2].args[0], self.installed)
        self.assertIn("--force-recreate", compose.call_args_list[2].args)
        self.assert_installed(self.candidate)
        verify.assert_called_once_with()

    def test_invalid_nginx_config_preserves_installed_files(self):
        error = subprocess.CalledProcessError(1, ["nginx", "-t"])
        with (
            patch.object(deploy_front, "compose", side_effect=[None, error]) as compose,
            patch.object(deploy_front, "verify_https") as verify,
            self.assertRaises(subprocess.CalledProcessError),
        ):
            deploy_front.deploy(self.installed, self.source)

        self.assertEqual(
            [call.args[1] for call in compose.call_args_list], ["config", "run"]
        )
        self.assert_installed(self.previous)
        verify.assert_not_called()

    def test_failed_https_check_restores_files_and_recreates_nginx(self):
        def check_config_at_recreation(directory, *args):
            if args[0] == "up":
                self.assertEqual(directory, self.installed)
                applied = len(recreations)
                self.assert_installed(self.candidate if applied == 0 else self.previous)
                recreations.append(args)

        recreations = []
        with (
            patch.object(
                deploy_front, "compose", side_effect=check_config_at_recreation
            ),
            patch.object(
                deploy_front,
                "verify_https",
                side_effect=[RuntimeError("Front HTTPS health check failed"), None],
            ) as verify,
            self.assertRaisesRegex(RuntimeError, "Front HTTPS health check failed"),
        ):
            deploy_front.deploy(self.installed, self.source)

        self.assertEqual(len(recreations), 2)
        self.assertEqual(verify.call_count, 2)
        self.assert_installed(self.previous)


if __name__ == "__main__":
    unittest.main()
