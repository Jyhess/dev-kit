"""Tests of the facts gathered for a periodic review (plugins/core/scripts/periodic_review.py)."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "core" / "scripts"))
import periodic_review as pr  # noqa: E402

def git(repo, *args, date="2026-11-20T10:00:00+01:00"):
    env = {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "PATH": __import__("os").environ["PATH"],
           "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=env).stdout


class FakeGitHub:
    def __init__(self, prs):
        self.prs = prs

    def merged_prs(self, since):
        return self.prs


def pull(number, merged, body):
    return {"number": number, "url": f"https://github.com/o/r/pull/{number}", "mergedAt": merged, "body": body}


class PeriodTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "first", date="2026-11-01T10:00:00+01:00")

    def tearDown(self):
        self.tmp.cleanup()

    def test_without_a_review_tag_the_period_is_the_whole_history(self):
        facts = pr.collect(self.repo, FakeGitHub([]), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual((facts["previous_tag"], facts["since"], facts["tag"]), (None, None, "review/2026-12-01"))

    def test_with_a_tag_the_period_starts_at_its_commit_in_utc(self):
        git(self.repo, "tag", "review/2026-11-10")
        git(self.repo, "tag", "review/2026-11-03")
        facts = pr.collect(self.repo, FakeGitHub([]), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual((facts["previous_tag"], facts["since"]), ("review/2026-11-10", "2026-11-01T09:00:00+00:00"))

    def test_reaching_the_pr_limit_is_reported(self):
        prs = [pull(n, "2026-11-12T08:00:00Z", None) for n in range(pr.PR_LIMIT)]
        facts = pr.collect(self.repo, FakeGitHub(prs), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertTrue(facts["pr_limit_reached"])

    def test_a_review_already_tagged_today_is_reported(self):
        git(self.repo, "tag", "review/2026-12-01")
        facts = pr.collect(self.repo, FakeGitHub([]), datetime(2026, 12, 1, 15, tzinfo=timezone.utc))
        self.assertTrue(facts["tag_exists"])


class CandidateCriteriaTest(unittest.TestCase):
    SINCE = datetime(2026, 11, 10, tzinfo=timezone.utc)

    def test_the_section_items_of_the_prs_merged_in_the_period_are_kept(self):
        body = ("Fixes #3\n\n## What was done\nX.\n\n## Candidate criteria\n<!-- guidance -->\n"
                "- Does a script state its role? — automatable: no, it needs reading\n"
                "- Is each constant one meaning? — automatable: no\n\n## Test results\nOK.\n")
        found = pr.candidate_criteria([pull(3, "2026-11-12T08:00:00Z", body),
                                       pull(2, "2026-11-09T23:00:00Z", body)], self.SINCE)
        self.assertEqual(found, [{"pr": 3, "url": "https://github.com/o/r/pull/3", "criteria": [
            "Does a script state its role? — automatable: no, it needs reading",
            "Is each constant one meaning? — automatable: no"]}])

    def test_numbered_and_starred_items_are_read_too(self):
        body = "## Candidate criteria\n1. First question?\n* Second question?\n"
        self.assertEqual(pr.candidate_criteria([pull(6, "2026-11-12T08:00:00Z", body)], None)[0]["criteria"],
                         ["First question?", "Second question?"])

    def test_a_pr_without_the_section_or_body_gives_nothing(self):
        prs = [pull(4, "2026-11-12T08:00:00Z", "Fixes #4\n\n## What was done\nX.\n"), pull(5, "2026-11-12T08:00:00Z", None)]
        self.assertEqual(pr.candidate_criteria(prs, None), [])


class DecisionsToReviewTest(unittest.TestCase):
    SINCE = datetime(2026, 11, 10, tzinfo=timezone.utc)

    def test_the_section_lines_of_the_prs_merged_in_the_period_come_contested_first(self):
        first = ("Fixes #3\n\n## What was done\nX.\n\n## Decisions to review\n<!-- guidance -->\n"
                 "- A owns the format, rather than B — B only reads it\n\n## Test results\nOK.\n")
        second = ("Fixes #4\n\n## Decisions to review\n"
                  "- C calls D through a port, rather than directly — D is slow — contested: a direct call is simpler\n")
        found = pr.decisions_to_review([pull(3, "2026-11-12T08:00:00Z", first), pull(4, "2026-11-13T08:00:00Z", second),
                                        pull(2, "2026-11-09T23:00:00Z", first)], self.SINCE)
        self.assertEqual([(d["pr"], d["contested"]) for d in found], [(4, True), (3, False)])
        self.assertEqual(found[1]["line"], "A owns the format, rather than B — B only reads it")

    def test_collect_returns_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            git(tmp, "init", "-q", "-b", "main")
            git(tmp, "commit", "-q", "--allow-empty", "-m", "first")
            body = "## Decisions to review\n- A owns X, rather than B — reason\n"
            facts = pr.collect(Path(tmp), FakeGitHub([pull(5, "2026-11-12T08:00:00Z", body)]),
                               datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(facts["decisions"], [{"line": "A owns X, rather than B — reason", "contested": False,
                                               "pr": 5, "url": "https://github.com/o/r/pull/5"}])


class ArchitectureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "first")

    def collect(self, prs=()):
        return pr.collect(self.repo, FakeGitHub(list(prs)), datetime(2026, 12, 1, tzinfo=timezone.utc))

    def test_the_declared_architecture_changes_are_returned_whole(self):
        body = "Fixes #6\n\n## Architecture changes\n<!-- guidance -->\nA new `server/` component.\nIt owns X.\n"
        self.assertEqual(self.collect([pull(6, "2026-11-12T08:00:00Z", body)])["architecture_changes"], [
            {"pr": 6, "url": "https://github.com/o/r/pull/6", "text": "A new `server/` component.\nIt owns X."}])

    def test_the_first_review_has_no_structural_changes_to_list(self):
        self.assertIsNone(self.collect()["structural_changes"])

    def test_the_structural_changes_since_the_last_review_are_listed(self):
        git(self.repo, "tag", "review/2026-11-20")
        (self.repo / "server").mkdir()
        (self.repo / "server" / "app.py").write_text("x = 1\n", encoding="utf-8")
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "architecture.json").write_text("{}\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "server")
        self.assertEqual(self.collect()["structural_changes"], [
            "docs/architecture.json: architecture file changed", "docs/: top-level folder added",
            "server/: top-level folder added"])


class DeferredTest(unittest.TestCase):
    def test_only_deferred_decisions_are_read_back(self):
        comment = ("Decisions:\n\n"
                   "- accept | decision | A owns X, rather than B\n"
                   "- defer | candidate | Is each constant one meaning?\n"
                   "- ticket https://github.com/o/r/issues/9 | architecture | Split ticket_measures\n"
                   "- drop: covered by question 3 | candidate | Does a script state its role?\n"
                   "- defer | measure | quota_units drift\n")
        self.assertEqual(pr.deferred(comment), [{"kind": "candidate", "subject": "Is each constant one meaning?"},
                                                {"kind": "measure", "subject": "quota_units drift"}])

    def test_a_line_out_of_the_format_is_ignored(self):
        self.assertEqual(pr.deferred("- defer the rest\nsome text | defer | x\n"), [])

    def test_check_fails_on_a_decision_line_out_of_the_format(self):
        comment = ("Decisions:\n- defer | measure | sessions drift\n- Reporter | candidate | x\n"
                   "- rule [#12 a title](https://x/12) | decision | y\n- a plain note\n")
        self.assertEqual(pr.malformed(comment), ["- Reporter | candidate | x",
                                                 "- rule [#12 a title](https://x/12) | decision | y"])
        with mock.patch("sys.stdin", io.StringIO(comment)), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(pr.main(["check"]), 1)
        with mock.patch("sys.stdin", io.StringIO("- defer | measure | sessions drift\n")):
            self.assertEqual(pr.main(["check"]), 0)

    def test_the_command_reads_the_comment_on_stdin(self):
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO("- defer | measure | sessions drift\n")), mock.patch("sys.stdout", out):
            pr.main(["deferred"])
        self.assertEqual(json.loads(out.getvalue()), [{"kind": "measure", "subject": "sessions drift"}])


if __name__ == "__main__":
    unittest.main()
