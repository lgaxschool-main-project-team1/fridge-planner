"""Run real Git operations only against temporary local repositories."""

import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "team_helper", Path(__file__).resolve().parents[1] / "github_helper.py"
)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class PolicyTests(unittest.TestCase):
    def test_names_and_messages_are_generated(self):
        self.assertEqual(
            helper.make_branch("feat", "r6", "Household Auth"), "feat/r6-household-auth"
        )
        self.assertEqual(
            helper.make_branch("fix", "r4", "camera_upload"), "fix/r4-camera-upload"
        )
        self.assertEqual(
            helper.make_message("feat", "가구 권한 검사 추가"),
            "feat: 가구 권한 검사 추가",
        )
        with self.assertRaises(helper.Stop):
            helper.make_branch("feat", "r6", "../../main")
        with self.assertRaises(helper.Stop):
            helper.make_message("feat", "first\nsecond")

    def test_remote_identity(self):
        for url in (
            "https://github.com/lgaxschool-main-project-team1/fridge-planner.git",
            "git@github.com:lgaxschool-main-project-team1/fridge-planner.git",
            "ssh://git@github.com/lgaxschool-main-project-team1/fridge-planner.git",
        ):
            self.assertEqual(helper.remote_repository(url), helper.REPOSITORY)
        self.assertIsNone(
            helper.remote_repository("https://token@github.com/owner/repo")
        )
        self.assertIsNone(helper.remote_repository("https://example.com/owner/repo"))

    def test_sensitive_paths(self):
        for path in (
            ".env",
            "backend/.env.prod",
            "infra/secrets/password",
            "redis-tls/ca.key",
            "app/upload.keystore",
            "tmp/data",
        ):
            self.assertTrue(helper.blocked_file(path), path)
        for path in ("backend/.env.example", "backend/app/main.py", "docs/guide.md"):
            self.assertFalse(helper.blocked_file(path), path)

    def test_status_handles_renames_and_spaces(self):
        entries = helper.status_entries("R  new name.md\0old name.md\0?? 새 파일.md\0")
        self.assertEqual(
            entries, [("R ", ["new name.md", "old name.md"]), ("??", ["새 파일.md"])]
        )


class LocalGitTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.origin, self.repo = root / "origin.git", root / "work"
        self.repo.mkdir()
        self.git(["init", "--bare", str(self.origin)], root)
        self.git(["init", "-b", "develop"], self.repo)
        self.git(["config", "user.name", "Test User"], self.repo)
        self.git(["config", "user.email", "test@example.invalid"], self.repo)
        (self.repo / "README.md").write_text("seed\n")
        self.git(["add", "README.md"], self.repo)
        self.git(["commit", "-m", "chore: seed"], self.repo)
        self.git(["remote", "add", "origin", str(self.origin)], self.repo)
        self.git(["push", "-u", "origin", "develop"], self.repo)
        self.origin_patch = patch.object(helper.Helper, "verify_origin")
        self.origin_patch.start()
        self.addCleanup(self.origin_patch.stop)
        self.which_patch = patch.object(helper.shutil, "which", return_value=None)
        self.which_patch.start()
        self.addCleanup(self.which_patch.stop)
        self.work = helper.Helper(self.repo)

    def git(self, args, cwd=None):
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.repo,
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"},
        ).stdout.strip()

    def test_protected_branches_cannot_push_or_commit(self):
        with self.assertRaises(helper.Stop):
            self.work.push()
        with self.assertRaises(helper.Stop):
            self.work.commit()

    def test_project_discovery_from_nested_folder_and_invalid_candidate(self):
        nested = self.repo / "tools" / "github-helper"
        nested.mkdir(parents=True)
        self.assertEqual(
            helper.find_project([self.repo / "missing", nested]), self.repo.resolve()
        )

    def test_project_discovery_does_not_accept_unrelated_origin(self):
        self.origin_patch.stop()
        self.assertIsNone(helper.find_project([self.repo]))

    def test_external_helper_falls_back_to_callers_checkout(self):
        external = Path(self.temporary.name) / "downloaded-helper"
        external.mkdir()
        self.assertEqual(
            helper.find_project([external, self.repo]), self.repo.resolve()
        )

    def test_new_branch_uses_origin_develop_without_tracking_it(self):
        self.work.new_branch("feat/r6-test")
        self.assertEqual(self.work.branch(), "feat/r6-test")
        self.assertEqual(
            self.git(["rev-parse", "HEAD"]), self.git(["rev-parse", "origin/develop"])
        )
        self.assertEqual(
            self.work.git(
                "config", "--get", "branch.feat/r6-test.merge", check=False
            ).returncode,
            1,
        )

    def test_wizard_remembers_role_and_formats_new_branch(self):
        with (
            patch("builtins.input", side_effect=["", "6", "Household Auth"]),
            patch.object(helper, "confirm", return_value=True),
        ):
            self.work.new_branch()
        self.assertEqual(self.work.branch(), "feat/r6-household-auth")
        self.assertEqual(
            self.git(["config", "--local", "--get", "team-helper.role"]), "r6"
        )
        with (
            patch("builtins.input", side_effect=["2", "", "camera_upload"]),
            patch.object(helper, "confirm", return_value=True),
        ):
            self.work.new_branch()
        self.assertEqual(self.work.branch(), "fix/r6-camera-upload")

    def test_dirty_tree_moves_to_new_branch_without_losing_stage_or_files(self):
        path = self.repo / "new.txt"
        path.write_text("do not lose")
        (self.repo / "README.md").write_text("staged change")
        self.git(["add", "README.md"])
        with patch.object(helper, "confirm", return_value=True):
            self.work.new_branch("feat/test")
        self.assertEqual(path.read_text(), "do not lose")
        self.assertEqual(self.work.branch(), "feat/test")
        self.assertEqual(self.git(["diff", "--cached", "--name-only"]), "README.md")

    def test_dirty_branch_creation_can_be_cancelled(self):
        (self.repo / "new.txt").write_text("keep")
        with patch.object(helper, "confirm", return_value=False):
            self.work.new_branch("feat/test")
        self.assertEqual(self.work.branch(), "develop")
        self.assertEqual(self.git(["branch", "--list", "feat/test"]), "")

    def test_branch_creation_uses_checked_oid_even_if_remote_ref_changes(self):
        original = self.git(["rev-parse", "HEAD"])
        tree = self.git(["rev-parse", "HEAD^{tree}"])
        newer = self.git(["commit-tree", tree, "-p", original, "-m", "new develop"])
        (self.repo / "README.md").write_text("keep staged change")
        self.git(["add", "README.md"])

        def update_ref_while_confirming(message):
            self.git(["update-ref", "refs/remotes/origin/develop", newer])
            return True

        with patch.object(helper, "confirm", side_effect=update_ref_while_confirming):
            self.work.new_branch("docs/r6-race-check")
        self.assertEqual(self.git(["rev-parse", "HEAD"]), original)
        self.assertEqual(self.git(["rev-parse", "origin/develop"]), newer)
        self.assertEqual(self.git(["diff", "--cached", "--name-only"]), "README.md")
        self.assertEqual((self.repo / "README.md").read_text(), "keep staged change")

    def test_dirty_tree_with_different_base_is_preserved_and_blocked(self):
        path = self.repo / "new.txt"
        path.write_text("committed")
        self.git(["add", "new.txt"])
        self.git(["commit", "-m", "docs: previous work"])
        path.write_text("do not lose")
        with self.assertRaises(helper.Stop):
            self.work.new_branch("feat/test")
        self.assertEqual(path.read_text(), "do not lose")
        self.assertEqual(self.work.branch(), "develop")

    def test_push_targets_same_feature_branch_only(self):
        self.work.new_branch("feat/r6-test")
        with patch.object(helper, "confirm", return_value=True):
            self.work.push()
        self.assertEqual(
            self.git(["rev-parse", "origin/feat/r6-test"]),
            self.git(["rev-parse", "HEAD"]),
        )
        self.assertEqual(
            self.git(["rev-parse", "origin/develop"]), self.git(["rev-parse", "HEAD"])
        )

    def test_pr_window_has_explicit_develop_base_and_summary_placeholder(self):
        self.work.new_branch("feat/r6-test")
        with patch.object(helper, "confirm", return_value=True):
            self.work.push()
        with (
            patch("builtins.input", return_value=""),
            patch.object(helper.webbrowser, "open") as browser,
        ):
            self.work.pr()
        url = browser.call_args.args[0]
        self.assertIn("/compare/develop...feat%2Fr6-test?", url)
        self.assertIn("coderabbitai", url)

    def test_existing_stage_is_preserved_and_not_auto_committed(self):
        self.work.new_branch("feat/r6-test")
        (self.repo / "new.txt").write_text("work")
        self.git(["add", "new.txt"])
        before = self.git(["rev-parse", "HEAD"])
        with self.assertRaises(helper.Stop):
            self.work.commit()
        self.assertEqual(self.git(["rev-parse", "HEAD"]), before)
        self.assertEqual(self.git(["diff", "--cached", "--name-only"]), "new.txt")

    def test_selected_filename_is_literal_and_other_files_are_not_committed(self):
        self.work.new_branch("feat/r6-test")
        selected = "a [1] file.txt"
        (self.repo / selected).write_text("selected")
        (self.repo / "b.txt").write_text("not selected")
        with (
            patch("builtins.input", side_effect=["1", "3", "selected file"]),
            patch.object(helper, "confirm", side_effect=[False, True]),
        ):
            self.work.commit()
        self.assertEqual(
            self.git(["show", "--pretty=format:", "--name-only", "HEAD"]), selected
        )
        self.assertTrue((self.repo / "b.txt").exists())
        self.assertIn("?? b.txt", self.git(["status", "--short"]))

    def test_release_opens_main_compare_without_merging_or_pushing(self):
        before = self.git(["rev-parse", "HEAD"])
        with (
            patch("builtins.input", return_value="release: test"),
            patch.object(helper, "confirm", return_value=True),
            patch.object(helper.webbrowser, "open") as browser,
        ):
            self.work.pr(release=True)
        self.assertIn("/compare/main...develop?", browser.call_args.args[0])
        self.assertEqual(self.git(["rev-parse", "HEAD"]), before)

    def test_unexpected_push_url_is_rejected(self):
        self.origin_patch.stop()
        self.git(
            [
                "remote",
                "set-url",
                "origin",
                "https://github.com/" + helper.REPOSITORY + ".git",
            ]
        )
        self.git(
            ["config", "remote.origin.pushurl", "https://github.com/other/repo.git"]
        )
        with self.assertRaises(helper.Stop):
            helper.Helper(self.repo)

    def test_origin_verification_rejects_other_repository(self):
        self.origin_patch.stop()
        with self.assertRaises(helper.Stop):
            helper.Helper(self.repo)


if __name__ == "__main__":
    unittest.main()
