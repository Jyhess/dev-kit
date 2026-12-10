"""Tests of scripts/ticket_measures.py with fake transcripts, a fake GitHub and small git repositories."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ticket_measures as tm  # noqa: E402

BRANCH = "33-ticket-measures"


def usage(output):
    return {"input_tokens": 0, "output_tokens": output, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}


def assistant(msg_id, output=100, content=None):
    return {"type": "assistant", "gitBranch": BRANCH, "timestamp": "2026-11-30T10:00:00Z",
            "message": {"id": msg_id, "model": "claude-opus-5-5", "usage": usage(output), "content": content or []}}


def user(content, kind="human", **extra):
    return {"type": "user", "gitBranch": BRANCH, "origin": {"kind": kind} if kind else None,
            "message": {"role": "user", "content": content}, **extra}


def transcript():
    """Started by a pilot session, one question answered, two messages of the user, noise that is not the user."""
    return [
        user("Task: implement 33", kind=None),
        assistant("m1", content=[{"type": "tool_use", "id": "q1", "name": "AskUserQuestion", "input": {}},
                                 {"type": "tool_use", "id": "r1", "name": "Read", "input": {}}]),
        user([{"type": "tool_result", "tool_use_id": "q1", "content": "Pre-push"}], kind=None),
        user([{"type": "tool_result", "tool_use_id": "r1", "content": "file"}], kind=None),
        user("<system-reminder>Linked sessions</system-reminder>\n"),
        user("<system-reminder>x</system-reminder>Réponses : 1. Journal"),
        user("<task-notification>done</task-notification>", kind="task-notification"),
        user("caveat", isMeta=True),
        assistant("m2", output=200),
        user("Oui, pousse"),
    ]


def write_jsonl(path: Path, records) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records) + "not json\n", encoding="utf-8")
    return path


def pr(number, branch=BRANCH, merged="2026-11-30T12:00:00Z", closing=33):
    return {"number": number, "title": f"PR {number}", "headRefName": branch, "createdAt": "2026-11-30T09:00:00Z",
            "mergedAt": merged, "mergeCommit": {"oid": "m"}, "baseRefName": "main",
            "closingIssuesReferences": [{"number": closing}] if closing else []}


class FakeGitHub:
    def __init__(self, prs, issues=()):
        self.prs, self.issues = prs, list(issues)

    def merged_prs(self, limit):
        return self.prs[:limit]

    def reviews(self, number):
        return [{"state": "COMMENTED"}, {"state": "CHANGES_REQUESTED"}, {"state": "PENDING"}]

    def commits(self, number):
        # Both rebased after the opening: only the author date tells the new one.
        return [{"authoredDate": "2026-11-30T08:00:00Z", "committedDate": "2026-11-30T11:00:00Z"},
                {"authoredDate": "2026-11-30T10:00:00Z", "committedDate": "2026-11-30T11:00:00Z"}]

    def force_pushes(self, number):
        # A rebase, a fix, and a force push whose commit before is gone.
        return [("a1", "a2"), ("a2", "b1"), ("gone", "b2")]

    def first_parent(self, sha):
        return "main-before-merge"

    def patch(self, base, sha):
        assert base == "main-before-merge"
        return {"a1": "x", "a2": "x", "b1": "y", "b2": "y"}.get(sha)

    def issues_citing(self, ticket, since):
        return self.issues


class FakeLinear:
    """The Linear issues linked to each ticket, as `linear_api.linked_issues` gives them; None: no key."""

    def __init__(self, linked=None, estimates=None):
        self.linked, self.asked, self.estimates = linked, [], estimates or {}

    def linked_issues(self, ticket, since):
        self.asked.append(ticket)
        return None if self.linked is None else self.linked.get(ticket, [])

    def estimate(self, ticket):
        return self.estimates.get(ticket)


def linear_issue(identifier, related=False, description="", labels=("Bug",), created="2026-12-01T00:00:00.000Z"):
    return {"identifier": identifier, "createdAt": created, "description": description, "labels": list(labels),
            "related": related}


def issue(body, created="2026-12-01T00:00:00Z", labels=()):
    return {"body": body, "createdAt": created, "labels": [{"name": n} for n in labels]}


class SessionsTest(unittest.TestCase):
    def test_interventions_are_the_users_messages_and_answers(self):
        with tempfile.TemporaryDirectory() as tmp:
            facts = tm.facts_of(write_jsonl(Path(tmp) / "p" / "s.jsonl", transcript()))
        self.assertEqual(facts.branches, {BRANCH})
        # The answer to the question, "Réponses : …" and "Oui, pousse"; not the pilot's task, a tool result,
        # a reminder alone, a notification nor a meta message.
        self.assertEqual(facts.interventions, 3)


class UpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.sessions = self.tmp / "projects"
        write_jsonl(self.sessions / "p" / "a.jsonl", transcript())
        other = [dict(r, gitBranch="34-other") for r in transcript()]
        write_jsonl(self.sessions / "p" / "b.jsonl", other)
        self.history = self.tmp / "measures" / "dev-kit" / "tickets.jsonl"
        write_jsonl(self.history.parent / "tests-win.jsonl", [
            {"branch": BRANCH, "at": "2026-11-30T10:00:00", "exit": 0, "cpu_s": 12.0},
            {"branch": BRANCH, "at": "2026-11-30T11:00:00", "exit": 0, "cpu_s": 14.0},
            {"branch": BRANCH, "at": "2026-11-30T11:30:00", "exit": 1, "cpu_s": 3.0},
            {"branch": "34-other", "at": "2026-11-30T12:00:00", "exit": 0, "cpu_s": 99.0}])
        self.today = datetime(2026, 12, 2, tzinfo=timezone.utc)

    def update(self, github, points=None, linear=None):
        return tm.update(self.history, github, linear or FakeLinear({}), self.tmp, self.sessions, points or {}, 50,
                         self.today)

    def linear_row(self, linked):
        self.history.unlink(missing_ok=True)
        linear = FakeLinear(linked)
        [row] = self.update(FakeGitHub([pr(42, branch="abc-12-login", closing=None)]), linear=linear)
        self.assertEqual(row["ticket"], "ABC-12")
        return row

    def test_a_linear_bug_related_or_citing_the_ticket_after_the_merge_is_counted(self):
        self.assertEqual(self.linear_row({"ABC-12": [linear_issue("ABC-20", related=True)]})["bugs_after_merge"], 1)
        self.assertEqual(self.linear_row({"ABC-12": [linear_issue("ABC-21", description="Since ABC-12, …",
                                                                  labels=("bug",))]})["bugs_after_merge"], 1)

    def test_a_linear_issue_not_a_bug_before_the_merge_or_citing_another_ticket_is_not_counted(self):
        linked = [linear_issue("ABC-30", related=True, labels=("Feature",)),
                  linear_issue("ABC-31", related=True, created="2026-11-29T00:00:00.000Z"),
                  linear_issue("ABC-32", description="After ABC-120")]
        self.assertEqual(self.linear_row({"ABC-12": linked})["bugs_after_merge"], 0)

    def test_without_a_linear_key_the_bugs_of_a_linear_ticket_are_unknown(self):
        self.assertIsNone(self.linear_row(None)["bugs_after_merge"])

    def test_a_github_ticket_never_asks_linear(self):
        linear = FakeLinear(None)
        [row] = self.update(FakeGitHub([pr(40)], [issue("#33", labels=["bug"])]), linear=linear)
        self.assertEqual((row["bugs_after_merge"], linear.asked), (1, []))

    def test_a_merged_pr_gets_the_measures_of_its_own_sessions_and_runs(self):
        bugs = [issue("Fixes after #33\n## Steps to reproduce\n1."), issue("See #33", labels=["bug"]),
                issue("#33\n## Steps to reproduce", created="2026-11-29T00:00:00Z"),  # before the merge
                issue("#330\n## Steps to reproduce"), issue("#33, an idea")]
        [row] = self.update(FakeGitHub([pr(40)], bugs), {"33": 2})
        self.assertEqual(row["ticket"], "33")
        self.assertEqual(row["sessions"], 1)
        self.assertEqual(row["quota_units"], 1500)  # 300 output tokens at weight 5
        self.assertEqual(row["quota_units_per_point"], 750)
        self.assertEqual(row["user_interventions"], 3)
        self.assertEqual(row["review_rounds"], 2)
        self.assertEqual((row["fix_pushes"], row["rebases"]), (3, 1))
        self.assertEqual(row["bugs_after_merge"], 2)
        self.assertEqual(row["tests_cpu_s"], 14.0)

    def test_a_session_on_two_branches_splits_its_cost_and_interventions_by_its_turns(self):
        # One turn (m1) on BRANCH, three (m2, n0, n1) on the other branch.
        later = [dict(r, gitBranch="35-next") for r in transcript()[-2:]]
        later += [dict(assistant(f"n{i}"), gitBranch="35-next") for i in range(2)]
        write_jsonl(self.sessions / "p" / "a.jsonl", transcript()[:-2] + later)
        rows = self.update(FakeGitHub([pr(40), pr(43, branch="35-next", closing=35)]))
        whole = 500 + 1000 + 500 + 500  # m1, m2, n0 and n1 at weight 5
        self.assertEqual(sum(r["quota_units"] for r in rows), whole)
        self.assertEqual([r["quota_units"] for r in rows], [whole / 4, whole * 3 / 4])
        self.assertEqual([r["user_interventions"] for r in rows], [1, 2])  # 3 interventions, a quarter and 3 quarters

    def test_without_session_nothing_is_measured_from_transcripts(self):
        [row] = self.update(FakeGitHub([pr(41, branch="99-elsewhere", closing=None)]))
        self.assertEqual(row["ticket"], "99")
        self.assertIsNone(row["sessions"])
        self.assertIsNone(row["quota_units"])
        self.assertIsNone(row["user_interventions"])
        self.assertIsNone(row["tests_cpu_s"])

    def test_a_second_update_adds_nothing_and_refreshes_recent_bugs_and_points(self):
        self.update(FakeGitHub([pr(40), pr(39, closing=32, merged="2026-10-01T00:00:00Z")]))
        late_bug = issue("#33 #32\n## Steps to reproduce")
        added = self.update(FakeGitHub([pr(40), pr(39, closing=32, merged="2026-10-01T00:00:00Z")], [late_bug]),
                            {"33": 3})
        self.assertEqual(added, [])
        rows = tm.read_rows(self.history)
        self.assertEqual([r["pr"] for r in rows], [39, 40])
        self.assertEqual(rows[0]["bugs_after_merge"], 0)  # merged before the refresh window
        self.assertEqual(rows[1]["bugs_after_merge"], 1)
        self.assertEqual(rows[1]["quota_units_per_point"], 500)

    def test_a_linear_ticket_gets_its_points_from_its_estimate_once_it_has_one_and_given_points_win(self):
        prs = [pr(42, branch="abc-12-x", closing=None), pr(43, branch="abc-13-x", closing=None)]
        self.update(FakeGitHub(prs), linear=FakeLinear({}, {"ABC-13": 2}))
        self.assertEqual([r["points"] for r in tm.read_rows(self.history)], [None, 2])
        self.update(FakeGitHub(prs), {"ABC-13": 5}, linear=FakeLinear({}, {"ABC-12": 3, "ABC-13": 2}))
        self.assertEqual([r["points"] for r in tm.read_rows(self.history)], [3, 5])


class LinearTest(unittest.TestCase):
    def test_without_a_key_one_warning_names_it_and_the_bugs_are_unknown(self):
        err = io.StringIO()
        linear = tm.Linear(None, err)
        self.assertIsNone(linear.linked_issues("ABC-12", "2026-11-30T12:00:00Z"))
        self.assertIsNone(linear.linked_issues("ABC-13", "2026-11-30T12:00:00Z"))
        self.assertEqual(err.getvalue().count("Linear bugs not counted"), 1)
        self.assertIn("LINEAR_API_KEY", err.getvalue())

    def test_a_linear_error_stops_update_with_its_message(self):
        class Failing(FakeLinear):
            def linked_issues(self, ticket, since):
                raise tm.linear_api.LinearError("Linear API unreachable: timed out")
        github = FakeGitHub([pr(42, branch="abc-12-x", closing=None)])
        with (tempfile.TemporaryDirectory() as tmp,
              mock.patch.object(tm, "GitHub", lambda repo: github),
              mock.patch.object(tm, "Linear", lambda key, err: Failing()),
              self.assertRaisesRegex(SystemExit, "unreachable")):
            tm.main(["--measures", tmp, "--project", "p", "update", "--root", tmp])


class TicketTest(unittest.TestCase):
    def test_ticket_from_closing_issue_branch_or_pr(self):
        self.assertEqual(tm.ticket_of(pr(1, branch="x", closing=12)), "12")
        self.assertEqual(tm.ticket_of(pr(1, branch="claude/33-measures-59e9c0", closing=None)), "33")
        self.assertEqual(tm.ticket_of(pr(1, branch="kat-290-login", closing=None)), "KAT-290")
        self.assertEqual(tm.ticket_of(pr(7, branch="architecture-rules", closing=None)), "PR7")


class GitHubTest(unittest.TestCase):
    def test_a_repository_without_issues_has_no_issue_citing_a_ticket_and_is_asked_once(self):
        calls = []

        def gh(repo, *args):
            calls.append(args[:2])
            return {"hasIssuesEnabled": False}

        github = tm.GitHub(Path("."))
        with mock.patch.object(tm.github_api, "gh", gh):
            self.assertEqual(github.issues_citing("KAT-12", "2026-12-01T00:00:00Z"), [])
            self.assertEqual(github.issues_citing("KAT-13", "2026-12-01T00:00:00Z"), [])
        self.assertEqual(calls, [("repo", "view")])


class ReportTest(unittest.TestCase):
    def test_a_flagged_test_measure_is_reported_as_an_indicator_not_a_target(self):
        rows = [{"ticket": str(i), "pr": i, "merged": f"2026-11-{i + 1:02d}", "tests_cpu_s": v}
                for i, v in enumerate([10.0] * 6 + [40.0])]
        self.assertIn("indicator", tm.report(rows, 3))
        self.assertIn("not a target", tm.report(rows, 3))

class PeriodReportTest(unittest.TestCase):
    def rows(self, values):
        return [{"ticket": str(i), "pr": i, "merged": f"2026-11-{i + 1:02d}T12:00:00Z", "quota_units": v}
                for i, v in enumerate(values)]

    def test_the_text_says_when_nothing_was_measured(self):
        self.assertIn("No ticket measured", tm.period_report({}))

    def test_the_text_names_the_drift_and_the_outside_values_and_says_it_is_no_target(self):
        rows = self.rows([100, 110, 90, 105, 95, 100, 112, 115, 300])
        text = tm.period_report(tm.period(rows, datetime(2026, 11, 7, tzinfo=timezone.utc)))
        self.assertIn("| quota_units | 3 | 115 |", text)
        self.assertIn("drift", text)
        self.assertIn("outside the usual spread: 8", text)
        self.assertIn("not a target", text)

    def test_the_period_command_reads_since_as_a_datetime_with_its_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "proj"
            write_jsonl(folder / "tickets.jsonl", self.rows([100, 110, 90, 105, 95, 100, 112, 115, 118]))
            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                tm.main(["--measures", tmp, "--project", "proj", "period", "--since", "2026-11-07T12:30:00+01:00",
                         "--json"])
            self.assertEqual(json.loads(out.getvalue())["quota_units"]["tickets"], 3)

class GitTest(unittest.TestCase):
    def test_tests_are_counted_per_layer_in_a_commit(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            repo = Path(tmp)
            files = {"tests/test_a.py": "def test_a():\n    pass\n\n    async def test_b(self):\n",
                     "tests/domain/test_c.py": "def test_c():\n", "src/Shop.Tests/OrderTest.cs": "[Fact]\n[Theory]\n",
                     "src/app.py": "def test_not_a_test():\n"}
            for name, text in files.items():
                (repo / name).parent.mkdir(parents=True, exist_ok=True)
                (repo / name).write_text(text, encoding="utf-8")
            git = ["git", "-C", tmp, "-c", "user.name=t", "-c", "user.email=t@t"]
            subprocess.run(["git", "init", "-q", tmp], check=True)
            subprocess.run(git + ["add", "."], check=True)
            subprocess.run(git + ["commit", "-qm", "c"], check=True)
            self.assertEqual(tm.count_tests(repo, "HEAD"), {"Shop.Tests": 2, "domain": 1, "tests": 2})
            self.assertIsNone(tm.count_tests(repo, "0" * 40))


class RunTestsAliasTest(unittest.TestCase):
    def test_the_old_run_tests_command_of_existing_hooks_still_records(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
                mock.patch("sys.stdin", io.StringIO("exit 4")):
            code = tm.main(["--measures", tmp, "--project", "p", "run-tests"])
            [row] = tm.record_tests.tests_runs(Path(tmp) / "p")
        self.assertEqual((code, row["exit"]), (4, 4))


class PatchTest(unittest.TestCase):
    def test_a_rebase_keeps_the_signature_a_changed_line_does_not(self):
        before = [{"filename": "a.py", "patch": "@@ -1,3 +1,3 @@\n ctx\n-old\n+new"}]
        rebased = [{"filename": "a.py", "patch": "@@ -10,3 +10,3 @@\n other ctx\n-old\n+new"}]
        fixed = [{"filename": "a.py", "patch": "@@ -1,3 +1,3 @@\n ctx\n-old\n+newer"}]
        self.assertEqual(tm.patch_signature(before), tm.patch_signature(rebased))
        self.assertNotEqual(tm.patch_signature(before), tm.patch_signature(fixed))


if __name__ == "__main__":
    unittest.main()
