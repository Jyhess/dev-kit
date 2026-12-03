"""Tests of plugins/core/scripts/decision_log_check.py: the restored-lines and line-length rules on plain data, the
check on a rebase."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "core" / "scripts"))
import decision_log  # noqa: E402
import decision_log_check  # noqa: E402

A, B, C, D = "- a", "- b", "- c", "- d"


def Version(tip: str, base: str, base_lines: list[str], lines: list[str]) -> decision_log_check.Version:
    return decision_log_check.Version(tip, base, base_lines, lines)


class RestoredTest(unittest.TestCase):
    def test_a_line_removed_on_an_older_base_and_present_at_the_tip_is_restored(self):
        earlier = Version("v", "old", [A, B, C], [A, B])
        self.assertEqual([C], decision_log_check.restored(Version("t", "new", [A, B, C, D], [A, B, C, D]), [earlier]))

    def test_a_line_removed_again_at_the_tip_is_not_restored(self):
        earlier = Version("v", "old", [A, B, C], [A, B])
        self.assertEqual([], decision_log_check.restored(Version("t", "new", [A, B, C, D], [A, B, D]), [earlier]))

    def test_an_earlier_version_on_the_same_base_is_skipped(self):
        earlier = Version("v", "base", [A, B, C], [A, B])
        self.assertEqual([], decision_log_check.restored(Version("v", "base", [A, B, C], [A, B, C]), [earlier]))

    def test_a_rewritten_line_is_a_new_line(self):
        earlier = Version("v", "old", [A, B, C], [A, B])
        self.assertEqual([], decision_log_check.restored(Version("t", "new", [A, B, C, D], [A, B, "- c, settled", D]), [earlier]))

    def test_duplicate_lines_are_counted(self):
        earlier = Version("v", "old", [A, A, B], [A, B])
        self.assertEqual([], decision_log_check.restored(Version("t", "new", [A, A, B], [A, B]), [earlier]))
        self.assertEqual([A], decision_log_check.restored(Version("t", "new", [A, A, B], [A, A, B]), [earlier]))

    def test_the_walk_stops_at_a_restart_from_the_default_branch(self):
        abandoned = Version("v", "old", [A, B, C], [A, B])
        restart = Version("main", "main", [A, B, C, D], [A, B, C, D])
        tip = Version("t", "main", [A, B, C, D], [A, B, C, D, "- e"])
        self.assertEqual([], decision_log_check.restored(tip, [restart, abandoned]))

    def test_other_lines_are_not_decisions(self):
        self.assertEqual([A, "- b"], decision_log.decision_lines("# Decisions\n\nOne line per decision.\n- a\n- b  \n"))


LONG = "- " + "x" * decision_log_check.MAX_LINE


class TooLongTest(unittest.TestCase):
    def test_an_added_line_over_the_limit_is_too_long(self):
        self.assertEqual([LONG], decision_log_check.too_long(Version("t", "base", [A], [A, LONG])))

    def test_a_line_at_the_limit_passes(self):
        line = LONG[:decision_log_check.MAX_LINE]
        self.assertEqual([], decision_log_check.too_long(Version("t", "base", [A], [A, line])))

    def test_a_long_line_the_base_already_has_passes(self):
        self.assertEqual([], decision_log_check.too_long(Version("t", "base", [LONG], [LONG, B])))

    def test_a_second_copy_of_a_long_line_is_added(self):
        self.assertEqual([LONG], decision_log_check.too_long(Version("t", "base", [LONG], [LONG, LONG])))


GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


class RebaseTest(unittest.TestCase):
    """A branch removes a line next to one the default branch appends; its rebase brings it back through union."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        origin = Path(tmp.name) / "origin.git"
        env = mock.patch.dict(os.environ, GIT_ENV)
        env.start()
        self.addCleanup(env.stop)
        self.git("init", "-q", "--bare", "-b", "main", str(origin), cwd=Path(tmp.name))
        self.git("clone", "-q", str(origin), str(self.repo), cwd=Path(tmp.name))
        (self.repo / ".gitattributes").write_text(f"{decision_log.LOG} merge=union\n", encoding="utf-8")
        self.commit([A, B, C], "log")
        self.git("push", "-q", "origin", "main")
        self.git("remote", "set-head", "origin", "main")
        self.git("checkout", "-q", "-b", "task")
        self.commit([A, B], "remove c")
        self.git("checkout", "-q", "main")
        self.commit([A, B, C, D], "append d")
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "task")
        self.git("rebase", "-q", "origin/main")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True,
                              text=True).stdout

    def commit(self, lines: list[str], message: str) -> None:
        log = self.repo / decision_log.LOG
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("# Decisions\n\n" + "".join(f"{line}\n" for line in lines), encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def check(self, *args: str, stdin: str = "") -> tuple[int, str]:
        err = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin)), contextlib.redirect_stderr(err):
            code = decision_log_check.main(["--repo", str(self.repo), *args])
        return code, err.getvalue()

    def test_the_rebase_brings_the_removed_line_back(self):
        self.assertIn(C, decision_log.decision_lines((self.repo / decision_log.LOG).read_text(encoding="utf-8")))

    def test_the_restored_line_fails_the_check(self):
        code, err = self.check()
        self.assertEqual(1, code)
        self.assertIn(f"{decision_log.LOG}: {C}\n", err)

    def test_the_pushed_refs_of_the_hook_are_checked(self):
        tip = self.git("rev-parse", "HEAD").strip()
        code, _ = self.check("--stdin-refs", stdin=f"refs/heads/task {tip} refs/heads/task {'0' * 40}\n")
        self.assertEqual(1, code)

    def test_a_restart_from_the_default_branch_forgets_the_abandoned_work(self):
        self.git("reset", "-q", "--hard", "origin/main")
        self.commit([A, B, C, D, "- e"], "another approach")
        self.assertEqual((0, ""), self.check())

    def test_the_line_removed_again_passes(self):
        self.commit([A, B, D], "remove c again")
        self.assertEqual((0, ""), self.check())

    def test_a_long_line_the_branch_adds_fails_the_check(self):
        self.commit([A, B, D, LONG], "remove c again, add a long line")
        code, err = self.check()
        self.assertEqual(1, code)
        self.assertIn(f"{decision_log.LOG}: {LONG}\n", err)
        self.assertIn(f"over {decision_log_check.MAX_LINE} characters", err)


if __name__ == "__main__":
    unittest.main()
