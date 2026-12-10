"""Tests of plugins/core/scripts/decision_log_check.py and of the decision log's layout (decision_log.py): the rules
on plain data, the check on a repository."""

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

A = "- 2026-12-01 A owns x, rather than B — reason"
B = "- 2026-12-02 C depends on D, rather than D on C — reason"
C = "- 2026-12-03 E is a port of F, rather than of G — reason"
LONG = "- 2026-12-04 " + "x" * decision_log_check.MAX_LINE


def folder(*lines: str) -> decision_log.Log:
    files = {"README.md": "# Architecture decisions\n\n- not read as a decision\n"}
    for line in lines:
        files[decision_log.file_name(line, set(files))] = line + "\n"
    return decision_log.Log(files=files)


class LayoutTest(unittest.TestCase):
    def test_a_file_name_is_the_date_and_the_first_words_of_the_choice(self):
        self.assertEqual("2026-12-01-a-owns-x-rather-than-b.md", decision_log.file_name(A, set()))

    def test_a_taken_file_name_is_numbered(self):
        name = decision_log.file_name(A, set())
        self.assertEqual(name[:-3] + "-2.md", decision_log.file_name(A, {name}))

    def test_accents_are_folded_into_the_file_name(self):
        self.assertEqual("2026-12-01-ecran-a-b.md", decision_log.file_name("- 2026-12-01 Écran à B", set()))

    def test_the_lines_are_read_in_file_name_order_without_the_readme(self):
        self.assertEqual([A, B], folder(B, A).lines())

    def test_split_gives_one_file_per_decision_line(self):
        files = decision_log.split(f"# Decisions\n\nIntro.\n\n{A}\n{B}\n")
        self.assertEqual([A + "\n", B + "\n"], list(files.values()))


class AddedTest(unittest.TestCase):
    def test_a_new_file_is_an_added_decision(self):
        self.assertEqual([B], decision_log.added(folder(A), folder(A, B)))

    def test_a_rewritten_or_settled_decision_keeps_its_file_and_adds_none(self):
        tip = decision_log.Log(files={**folder(A).files, decision_log.file_name(A, set()): A + " — settled\n"})
        self.assertEqual([], decision_log.added(folder(A), tip))

    def test_against_the_former_single_file_the_choices_are_compared(self):
        base = decision_log.Log(legacy_lines=[A + " — contested: other"])
        self.assertEqual([B], decision_log.added(base, folder(A, B)))


class ProblemsTest(unittest.TestCase):
    def test_one_added_decision_passes(self):
        self.assertEqual([], decision_log_check.problems(folder(A), folder(A, B)))

    def test_two_added_decisions_fail(self):
        found = decision_log_check.problems(folder(A), folder(A, B, C))
        self.assertTrue(any("2 decisions added" in problem for problem in found), found)

    def test_an_added_line_over_the_limit_fails(self):
        self.assertIn(f"over {decision_log_check.MAX_LINE} characters: {LONG}",
                      decision_log_check.problems(folder(A), folder(A, LONG)))

    def test_a_long_line_the_base_already_has_passes(self):
        self.assertEqual([], decision_log_check.problems(folder(LONG), folder(LONG)))

    def test_a_misnamed_file_fails(self):
        tip = decision_log.Log(files={**folder(A).files, "decision.md": B + "\n"})
        found = decision_log_check.problems(folder(A), tip)
        self.assertIn("decision.md: not named after its decision's date and choice, 2026-12-02-c-depends-on-d-rather-than.md",
                      found)

    def test_a_choice_changed_in_its_file_fails(self):
        name = decision_log.file_name(A, set())
        tip = decision_log.Log(files={**folder(A).files, name: B + "\n"})
        self.assertTrue(any(problem.startswith(name) for problem in decision_log_check.problems(folder(A), tip)))

    def test_a_numbered_file_and_a_settled_decision_keep_their_names(self):
        name = decision_log.file_name(A, set())
        tip = decision_log.Log(files={**folder().files, name: A + " — contested: other\n",
                                      name[:-3] + "-2.md": A + "\n"})
        self.assertEqual([], tip.misnamed())

    def test_a_file_with_two_decisions_fails(self):
        tip = decision_log.Log(files={**folder().files, "2026-12-01-two.md": f"{A}\n{B}\n"})
        self.assertIn("2026-12-01-two.md: not exactly one decision line", decision_log_check.problems(folder(), tip))


GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


class RepositoryTest(unittest.TestCase):
    """A branch adds decisions next to one the default branch added: no conflict, and its own count is checked."""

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
        self.add(A)
        self.git("push", "-q", "origin", "main")
        self.git("remote", "set-head", "origin", "main")
        self.git("checkout", "-q", "-b", "task")
        self.add(B)
        self.git("checkout", "-q", "main")
        self.add(C)
        self.git("push", "-q", "origin", "main")
        self.git("checkout", "-q", "task")
        self.git("rebase", "-q", "origin/main")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *args], cwd=cwd or self.repo, check=True, capture_output=True,
                              text=True).stdout

    def add(self, line: str) -> None:
        path = self.repo / decision_log.LOG / decision_log.file_name(line, set())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(line + "\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", line)

    def check(self, *args: str, stdin: str = "") -> tuple[int, str]:
        err = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin)), contextlib.redirect_stderr(err):
            code = decision_log_check.main(["--repo", str(self.repo), *args])
        return code, err.getvalue()

    def test_the_rebase_keeps_both_sides_decisions(self):
        self.assertEqual([A, B, C], decision_log.decision_lines_at(self.repo, "HEAD"))

    def test_one_decision_added_by_the_branch_passes(self):
        self.assertEqual((0, ""), self.check())

    def test_a_second_decision_fails_the_pushed_refs_of_the_hook(self):
        self.add("- 2026-12-05 H owns y, rather than I — reason")
        tip = self.git("rev-parse", "HEAD").strip()
        code, err = self.check("--stdin-refs", stdin=f"refs/heads/task {tip} refs/heads/task {'0' * 40}\n")
        self.assertEqual(1, code)
        self.assertIn("2 decisions added", err)


if __name__ == "__main__":
    unittest.main()
