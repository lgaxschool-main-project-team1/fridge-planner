import base64
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

if sys.platform == "win32":
    raise unittest.SkipTest("Linux 서버용 스크립트(fcntl)")

INFRA = Path(__file__).resolve().parents[1]
SCRIPTS = INFRA / "scripts"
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
        self.assertEqual(verify.call_args_list, [call(), call(require_probe=False)])
        self.assert_installed(self.previous)
        self.assertFalse((self.installed / deploy_front.SNAPSHOT).exists())

    def test_missing_installed_file_fails_before_touching_nginx(self):
        (self.installed / "nginx/https.conf").unlink()
        with (
            patch.object(deploy_front, "compose") as compose,
            self.assertRaisesRegex(
                RuntimeError, "Missing Front configuration.*nginx/https.conf"
            ),
        ):
            deploy_front.deploy(self.installed, self.source)

        compose.assert_not_called()
        self.assertFalse((self.installed / deploy_front.SNAPSHOT).exists())

    def test_interrupted_write_preserves_original_snapshot_for_next_run(self):
        atomic_write = deploy_front.atomic_write
        compose_path = self.installed / "compose.front.acme.yaml"

        def fail_write(path, content, mode=0o600):
            if path == compose_path:
                raise PermissionError("simulated write failure")
            atomic_write(path, content, mode)

        with (
            patch.object(deploy_front, "compose"),
            patch.object(deploy_front, "verify_https"),
            patch.object(deploy_front, "atomic_write", side_effect=fail_write),
            self.assertRaisesRegex(RuntimeError, "retained snapshot"),
        ):
            deploy_front.deploy(self.installed, self.source)

        snapshot = self.installed / deploy_front.SNAPSHOT
        self.assertTrue(snapshot.is_file())

        def inspect_restore(directory, *args):
            if args[0] == "up" and not restored:
                self.assert_installed(self.previous)
                restored.append(directory)

        restored = []
        with (
            patch.object(deploy_front, "compose", side_effect=inspect_restore),
            patch.object(deploy_front, "verify_https"),
        ):
            deploy_front.deploy(self.installed, self.source)

        self.assertEqual(restored, [self.installed])
        self.assert_installed(self.candidate)
        self.assertFalse(snapshot.exists())

    def test_recovery_preserves_manual_changes_before_touching_any_file(self):
        with (
            patch.object(
                deploy_front, "compose", side_effect=[None, None, KeyboardInterrupt]
            ),
            self.assertRaises(KeyboardInterrupt),
        ):
            deploy_front.deploy(self.installed, self.source)

        manual_path = self.installed / "nginx/https.conf"
        manual = b"manual recovery\n"
        manual_path.write_bytes(manual)
        expected = {**self.candidate, "nginx/https.conf": manual}
        snapshot = self.installed / deploy_front.SNAPSHOT
        recorded = snapshot.read_bytes()

        # Even if a later PR contains the manual contents, this is not the
        # candidate from the interrupted deployment.
        (self.source / "nginx/https.conf").write_bytes(manual)
        with (
            patch.object(deploy_front, "compose") as compose,
            self.assertRaisesRegex(
                RuntimeError,
                "Unexpected installed Front configuration: nginx/https.conf",
            ),
        ):
            deploy_front.deploy(self.installed, self.source)

        compose.assert_not_called()
        self.assert_installed(expected)
        self.assertEqual(snapshot.read_bytes(), recorded)

    def test_first_deploy_adds_share_page_missing_on_server(self):
        (self.installed / "nginx/share.html").unlink()
        with (
            patch.object(deploy_front, "compose"),
            patch.object(deploy_front, "verify_https"),
        ):
            deploy_front.deploy(self.installed, self.source)

        self.assert_installed(self.candidate)
        self.assertFalse((self.installed / deploy_front.SNAPSHOT).exists())

    def test_failed_first_deploy_removes_added_share_page(self):
        (self.installed / "nginx/share.html").unlink()
        with (
            patch.object(deploy_front, "compose"),
            patch.object(
                deploy_front,
                "verify_https",
                side_effect=[RuntimeError("Front HTTPS health check failed"), None],
            ),
            self.assertRaisesRegex(RuntimeError, "Front HTTPS health check failed"),
        ):
            deploy_front.deploy(self.installed, self.source)

        self.assertFalse((self.installed / "nginx/share.html").exists())
        for name in deploy_front.DEPLOY_FILES:
            if name != "nginx/share.html":
                self.assertEqual(
                    (self.installed / name).read_bytes(), self.previous[name]
                )
        self.assertFalse((self.installed / deploy_front.SNAPSHOT).exists())

    def _old_snapshot(self):
        """share.html 추가 전 스크립트가 남긴 5개 키 스냅샷"""
        old = [n for n in deploy_front.DEPLOY_FILES if n != "nginx/share.html"]
        (self.installed / "nginx/share.html").unlink()
        for name in old:
            (self.installed / name).write_bytes(self.candidate[name])
        saved = {
            "previous": {
                n: base64.b64encode(self.previous[n]).decode("ascii") for n in old
            },
            "candidate_sha256": {
                n: hashlib.sha256(self.candidate[n]).hexdigest() for n in old
            },
        }
        snapshot = self.installed / deploy_front.SNAPSHOT
        snapshot.write_text(json.dumps(saved))
        return snapshot

    def test_old_five_file_snapshot_is_restored_then_deploy_continues(self):
        snapshot = self._old_snapshot()

        def inspect_restore(directory, *args):
            if args[0] == "up" and not restored:
                for name in deploy_front.DEPLOY_FILES:
                    path = self.installed / name
                    if name == "nginx/share.html":
                        self.assertFalse(path.exists())
                    else:
                        self.assertEqual(path.read_bytes(), self.previous[name])
                restored.append(directory)

        restored = []
        with (
            patch.object(deploy_front, "compose", side_effect=inspect_restore),
            patch.object(deploy_front, "verify_https"),
        ):
            deploy_front.deploy(self.installed, self.source)

        self.assertEqual(restored, [self.installed])
        self.assert_installed(self.candidate)
        self.assertFalse(snapshot.exists())

    def test_old_snapshot_rejects_unexpected_share_page(self):
        snapshot = self._old_snapshot()
        (self.installed / "nginx/share.html").write_bytes(b"manual\n")
        recorded = snapshot.read_bytes()
        with (
            patch.object(deploy_front, "compose") as compose,
            self.assertRaisesRegex(
                RuntimeError,
                "Unexpected installed Front configuration: nginx/share.html",
            ),
        ):
            deploy_front.deploy(self.installed, self.source)

        compose.assert_not_called()
        self.assertEqual(snapshot.read_bytes(), recorded)


class SharePageTests(unittest.TestCase):
    """카카오톡 도전 공유 카드가 여는 정적 페이지"""

    def setUp(self):
        self.page = (INFRA / "nginx/share.html").read_text(encoding="utf-8")
        self.conf = (INFRA / "nginx/https.conf").read_text(encoding="utf-8")

    def test_csp_allows_only_the_page_script(self):
        scripts = re.findall(r"<script>(.*?)</script>", self.page, re.S)
        self.assertEqual(len(scripts), 1)
        digest = base64.b64encode(
            hashlib.sha256(scripts[0].encode("utf-8")).digest()
        ).decode("ascii")
        self.assertIn(f"script-src 'sha256-{digest}'", self.conf)
        self.assertIn("default-src 'none'", self.conf)

    def test_page_shows_values_as_text_and_loads_nothing_external(self):
        self.assertNotIn("innerHTML", self.page)
        self.assertEqual(self.page.count(".textContent ="), 3)
        self.assertNotRegex(self.page, r"(src|href)=\"https?:")

    def test_share_page_is_mounted_and_routed(self):
        https = (INFRA / "compose.front.https.yaml").read_text(encoding="utf-8")
        self.assertIn("./nginx/share.html:/usr/share/oneeat/share.html:ro", https)
        self.assertIn("location ~ ^/(share/challenge)?$", self.conf)

    def test_every_challenge_vegetable_fits_the_page_pattern(self):
        # 카탈로그 도전 채소 이름이 페이지 형식에 안 맞으면 그 카드는 소개 화면만 보인다.
        pattern = "(?=.{1,20}$)[가-힣]+(?: [가-힣]+)*"
        self.assertIn(f"/^{pattern}$/.test(v)", self.page)
        data = json.loads(
            (INFRA.parent / "backend/app/planning/data/ingredients.json").read_text(
                encoding="utf-8"
            )
        )
        items = data if isinstance(data, list) else data["ingredients"]
        if isinstance(items, dict):
            items = list(items.values())
        names = [i["name"] for i in items if i.get("challenge") is True]
        self.assertTrue(names)
        self.assertEqual([n for n in names if not re.fullmatch(pattern, n)], [])


if __name__ == "__main__":
    unittest.main()
