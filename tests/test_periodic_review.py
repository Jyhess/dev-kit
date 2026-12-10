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

LOG = "docs/architecture/decisions"
HEADER = "# Architecture decisions\n\nOne line per decision: date, choice, reason.\n\n"


def git(repo, *args, date="2026-11-20T10:00:00+01:00"):
    env = {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "PATH": __import__("os").environ["PATH"],
           "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=env).stdout


def commit_log(repo, lines, date, legacy=False):
    """The log holding `lines`, one file per decision (`legacy`: the former single file)."""
    folder = Path(repo) / LOG
    for path in folder.glob("*.md"):
        path.unlink()
    text = HEADER + "".join(f"- {line}\n" for line in lines)
    folder.parent.mkdir(parents=True, exist_ok=True)
    if legacy:
        folder.with_suffix(".md").write_text(text, encoding="utf-8")
    else:
        folder.with_suffix(".md").unlink(missing_ok=True)
        folder.mkdir(exist_ok=True)
        for name, decision in pr.decision_log.split(text).items():
            (folder / name).write_text(decision, encoding="utf-8")
    git(repo, "add", ".", date=date)
    git(repo, "commit", "-q", "-m", "log", date=date)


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
        commit_log(self.repo, ["2026-11-01 Old choice — old reason"], "2026-11-01T10:00:00+01:00")

    def tearDown(self):
        self.tmp.cleanup()

    def test_without_a_review_tag_the_period_is_the_whole_history(self):
        facts = pr.collect(self.repo, LOG, FakeGitHub([]), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual((facts["previous_tag"], facts["since"], facts["tag"]), (None, None, "review/2026-12-01"))
        self.assertEqual([d["line"] for d in facts["decisions"]], ["2026-11-01 Old choice — old reason"])

    def test_with_a_tag_the_period_starts_at_its_commit_in_utc(self):
        git(self.repo, "tag", "review/2026-11-10")
        git(self.repo, "tag", "review/2026-11-03")
        facts = pr.collect(self.repo, LOG, FakeGitHub([]), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual((facts["previous_tag"], facts["since"]), ("review/2026-11-10", "2026-11-01T09:00:00+00:00"))

    def test_only_the_decision_lines_added_since_the_tag_count_contested_first(self):
        git(self.repo, "tag", "review/2026-11-10")
        commit_log(self.repo, ["2026-11-01 Old choice — old reason", "2026-11-20 New choice — a reason",
                               "2026-11-21 Disputed choice — a reason — contested: the other way"],
                   "2026-11-21T10:00:00+01:00")
        facts = pr.collect(self.repo, LOG, FakeGitHub([]), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual([(d["line"][:10], d["contested"]) for d in facts["decisions"]],
                         [("2026-11-21", True), ("2026-11-20", False)])

    def test_a_contested_line_settled_since_the_tag_is_not_a_new_decision(self):
        commit_log(self.repo, ["2026-11-02 Disputed choice — a reason — contested: the other way"],
                   "2026-11-02T10:00:00+01:00")
        git(self.repo, "tag", "review/2026-11-10")
        commit_log(self.repo, ["2026-11-02 Disputed choice — a reason"], "2026-11-21T10:00:00+01:00")
        facts = pr.collect(self.repo, LOG, FakeGitHub([]), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(facts["decisions"], [])

    def test_a_tag_before_the_split_of_the_former_single_file_compares_the_choices(self):
        commit_log(self.repo, ["2026-11-02 Disputed choice — a reason — contested: the other way"],
                   "2026-11-02T10:00:00+01:00", legacy=True)
        git(self.repo, "tag", "review/2026-11-10")
        commit_log(self.repo, ["2026-11-02 Disputed choice — a reason", "2026-11-20 New choice — a reason"],
                   "2026-11-21T10:00:00+01:00")
        facts = pr.collect(self.repo, LOG, FakeGitHub([]), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual([d["line"] for d in facts["decisions"]], ["2026-11-20 New choice — a reason"])

    def test_a_missing_decision_log_gives_no_decision(self):
        facts = pr.collect(self.repo, "docs/none.md", FakeGitHub([]), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(facts["decisions"], [])

    def test_reaching_the_pr_limit_is_reported(self):
        prs = [pull(n, "2026-11-12T08:00:00Z", None) for n in range(pr.PR_LIMIT)]
        facts = pr.collect(self.repo, LOG, FakeGitHub(prs), datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertTrue(facts["pr_limit_reached"])

    def test_a_review_already_tagged_today_is_reported(self):
        git(self.repo, "tag", "review/2026-12-01")
        facts = pr.collect(self.repo, LOG, FakeGitHub([]), datetime(2026, 12, 1, 15, tzinfo=timezone.utc))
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

    def test_a_pr_without_the_section_or_body_gives_nothing(self):
        prs = [pull(4, "2026-11-12T08:00:00Z", "Fixes #4\n\n## What was done\nX.\n"), pull(5, "2026-11-12T08:00:00Z", None)]
        self.assertEqual(pr.candidate_criteria(prs, None), [])


class DeferredTest(unittest.TestCase):
    def test_only_deferred_decisions_are_read_back(self):
        comment = ("Decisions:\n\n"
                   "- keep | decision | 2026-11-21 Disputed choice\n"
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
                   "- undo [#12 a title](https://x/12) | decision | y\n- a plain note\n")
        self.assertEqual(pr.malformed(comment), ["- Reporter | candidate | x",
                                                 "- undo [#12 a title](https://x/12) | decision | y"])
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
