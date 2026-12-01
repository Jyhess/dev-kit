"""Tests of plugins/core/scripts/repository.py: the helpers of a git repository."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "core" / "scripts"))
import repository  # noqa: E402

GIT = ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com"]


class RepositoryTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "dépôt café"
        subprocess.run(GIT + ["init", "-q", str(self.repo)], check=True)
        subprocess.run(GIT + ["-C", str(self.repo), "commit", "-q", "--allow-empty", "-m", "init"], check=True)


class MainCloneTest(RepositoryTestCase):
    def test_main_clone_of_the_clone_itself(self):
        self.assertEqual(repository.main_clone(self.repo), self.repo)

    def test_main_clone_of_a_worktree_with_a_non_ascii_path(self):
        worktree = self.repo / ".claude" / "worktrees" / "tâche"
        subprocess.run(GIT + ["-C", str(self.repo), "worktree", "add", "-q", str(worktree)], check=True)
        self.assertEqual(repository.main_clone(worktree), self.repo)

    def test_outside_a_repository_is_none(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        self.assertIsNone(repository.main_clone(outside))

    def test_missing_folder_is_none(self):
        self.assertIsNone(repository.main_clone(self.tmp / "missing"))


class GitTest(RepositoryTestCase):
    def test_output_is_stdout_on_success(self):
        self.assertEqual(repository.output(self.repo, "rev-parse", "--abbrev-ref", "HEAD").strip(),
                         repository.run(self.repo, "branch", "--show-current").stdout.strip())

    def test_output_is_none_on_failure(self):
        self.assertIsNone(repository.output(self.repo, "rev-parse", "--verify", "--quiet", "missing"))

    def test_run_raises_on_failure_when_checked(self):
        with self.assertRaises(subprocess.CalledProcessError):
            repository.run(self.repo, "rev-parse", "--verify", "--quiet", "missing", check=True)

    def test_tracked_files_keep_non_ascii_names(self):
        (self.repo / "café.md").write_text("x", encoding="utf-8")
        repository.run(self.repo, "add", "café.md", check=True)
        self.assertEqual(repository.tracked_files(self.repo), [self.repo / "café.md"])

    def test_is_doc(self):
        self.assertTrue(repository.is_doc("docs/README.MD"))
        self.assertFalse(repository.is_doc("plugins/core/scripts/repository.py"))


if __name__ == "__main__":
    unittest.main()
