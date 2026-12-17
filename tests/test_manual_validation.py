"""Tests of the items gathered for a manual validation session (plugins/core/scripts/manual_validation.py)."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "core" / "scripts"))
import manual_validation as mv  # noqa: E402

NOW = datetime(2026, 12, 17, tzinfo=timezone.utc)


def git(repo, *args, date="2026-11-20T10:00:00+01:00"):
    env = dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date, GIT_AUTHOR_NAME="t",
               GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=env).stdout


class FakeGitHub:
    def __init__(self, prs):
        self.prs = prs

    def merged_prs(self, since):
        return self.prs


def pull(number, merged, body):
    return {"number": number, "url": f"https://github.com/o/r/pull/{number}", "mergedAt": merged, "body": body}


BODY = """Fixes #3

## What was done
A board. [manual] The board reads well at night.

## Test results
OK; `[manual]` markers are read.

## Manual checks
<!-- guidance -->
- [ ] [manual] The menu opens.
* Colours match the theme.

## Values to validate
1. Delay before discard: 5 s
2. Max items: 20

## Assumptions
The input is sorted
by date.

## Known limitations
- No retry on a network error.
"""


class ItemsTest(unittest.TestCase):
    def test_every_kind_is_read_one_line_per_item(self):
        items = [(i["kind"], i["item"]) for i in mv.pull_items(pull(3, "2026-11-12T08:00:00Z", BODY))]
        self.assertEqual(items, [
            ("manual", "[manual] The menu opens."), ("manual", "Colours match the theme."),
            ("manual", "A board. [manual] The board reads well at night."),
            ("value", "Delay before discard: 5 s"), ("value", "Max items: 20"),
            ("assumption", "The input is sorted by date."),
            ("limitation", "No retry on a network error.")])

    def test_a_description_without_sections_gives_nothing(self):
        self.assertEqual(mv.pull_items(pull(4, "2026-11-12T08:00:00Z", None)), [])


class CollectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "first")

    def collect(self, prs=()):
        return mv.collect(self.repo, FakeGitHub(list(prs)), NOW)

    def test_the_first_session_reads_the_whole_history(self):
        facts = self.collect([pull(3, "2026-11-12T08:00:00Z", "## Assumptions\n- Sorted input.\n")])
        self.assertEqual((facts["previous_tag"], facts["since"], facts["tag"], facts["deferred"]),
                         (None, None, "validation/2026-12-17", []))
        self.assertEqual(facts["commit"], git(self.repo, "rev-parse", "HEAD").strip())
        self.assertEqual(facts["items"], [{"kind": "assumption", "pr": 3, "url": "https://github.com/o/r/pull/3",
                                           "item": "Sorted input."}])

    def test_a_session_starts_after_the_last_tag_and_brings_back_its_deferred_items(self):
        answers = ("Session of 2026-11-20\n\n"
                   "- ok | manual | https://github.com/o/r/pull/1 | The menu opens.\n"
                   "- defer | value | https://github.com/o/r/pull/2 | Delay: 5 s\n")
        git(self.repo, "tag", "-a", "validation/2026-11-20", "-m", answers)
        prs = [pull(2, "2026-11-19T08:00:00Z", "## Values to validate\n- Delay: 5 s\n"),
               pull(5, "2026-11-25T08:00:00Z", "## Known limitations\n- No retry.\n")]
        facts = self.collect(prs)
        self.assertEqual((facts["previous_tag"], facts["since"]), ("validation/2026-11-20", "2026-11-20T09:00:00+00:00"))
        self.assertEqual([i["pr"] for i in facts["items"]], [5])
        self.assertEqual(facts["deferred"], [{"kind": "value", "url": "https://github.com/o/r/pull/2",
                                              "item": "Delay: 5 s"}])

    def test_a_lightweight_tag_has_no_deferred_items(self):
        git(self.repo, "tag", "validation/2026-11-20")
        self.assertEqual(self.collect()["deferred"], [])

    def test_a_session_already_tagged_today_is_reported(self):
        git(self.repo, "tag", "validation/2026-12-17")
        self.assertTrue(self.collect()["tag_exists"])

    def test_reaching_the_pr_limit_is_reported(self):
        self.assertTrue(self.collect([pull(n, "2026-11-12T08:00:00Z", None) for n in range(mv.PR_LIMIT)])
                        ["pr_limit_reached"])


class AnswersTest(unittest.TestCase):
    URL = "https://github.com/o/r/pull/3"

    def test_each_kind_takes_its_answers(self):
        good = [f"- ok | manual | {self.URL} | The menu opens.",
                f"- ko https://github.com/o/r/issues/9 | manual | {self.URL} | Colours match.",
                f"- change [#10 Delay](https://x/10) | value | {self.URL} | Delay: 5 s",
                f"- confirm | assumption | {self.URL} | Sorted input.",
                f"- reject declined: not worth it | assumption | {self.URL} | Sorted input.",
                f"- ticket https://x/11 | limitation | {self.URL} | No retry.",
                f"- defer | limitation | {self.URL} | No | pipe in the item."]
        self.assertEqual(mv.malformed("\n".join(good + ["Free text.", "- a plain note"])), [])

    def test_lines_out_of_the_format_are_reported(self):
        bad = [f"- accept | manual | {self.URL} | x",  # another kind's answer
               f"- ko | manual | {self.URL} | x",  # no ticket nor reason
               f"- ok https://x/1 | manual | {self.URL} | x",  # a detail on a settling answer
               f"- Reporter | value | {self.URL} | x",
               f"- defer | measure | {self.URL} | x",
               "- defer | value | x"]
        self.assertEqual(mv.malformed("\n".join(bad)), bad)

    def test_check_reads_stdin(self):
        with mock.patch("sys.stdin", io.StringIO(f"- Reporter | value | {self.URL} | x\n")), \
                mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(mv.main(["check"]), 1)
        with mock.patch("sys.stdin", io.StringIO(f"- defer | value | {self.URL} | x\n")):
            self.assertEqual(mv.main(["check"]), 0)

    def test_collect_prints_json(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            git(tmp, "init", "-q", "-b", "main")
            git(tmp, "commit", "-q", "--allow-empty", "-m", "first")
            out = io.StringIO()
            with mock.patch.object(mv, "GitHub", lambda repo: FakeGitHub([])), mock.patch("sys.stdout", out):
                mv.main(["collect", "--repo", tmp])
        self.assertEqual(json.loads(out.getvalue())["items"], [])


if __name__ == "__main__":
    unittest.main()
