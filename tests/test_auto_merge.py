"""Tests of the auto-merge decision script (plugins/core/templates/github-scripts/auto_merge.py)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "plugins" / "core" / "templates"
sys.path.insert(0, str(TEMPLATES / "github-scripts"))
import auto_merge  # noqa: E402
import pr_description  # noqa: E402
from auto_merge import FileChange  # noqa: E402


def reasons(*files, config=None):
    return auto_merge.review_reasons(list(files), config or {})


BODY = "Fixes #1\n## What was done\nA fix.\n## Test results\nAll pass.\n"


def pull_request(author="owner", head_repo="owner/repo"):
    return {"user": {"login": author}, "head": {"repo": head_repo and {"full_name": head_repo}}}


def decide(*files, body=BODY, pr=None):
    return auto_merge.decide(pr or pull_request(), "owner/repo", list(files), pr_description.check(body), {})


def changed(path, added=(), status="M"):
    return FileChange(path, status, list(added))


class FileRulesTest(unittest.TestCase):
    def test_source_test_and_markdown_changes_pass(self):
        self.assertEqual(reasons(changed("src/app.py", ["x = 2"]), changed("tests/test_app.py", ["assert 2"]),
                                 changed("README.md", ["Changed text."]), changed("tests/data/image.png")), [])

    def test_deleted_files_pass_outside_the_reviewed_paths(self):
        self.assertEqual(reasons(changed("src/old.py", status="D"), changed("tests/test_old.py", status="D"),
                                 changed("src/link", status="T")), [])

    def test_reviewed_paths_go_to_review_even_deleted(self):
        self.assertEqual(reasons(changed(".github/workflows/x.yml", status="D"), changed("CLAUDE.md", status="D"),
                                 changed("plugins/x/skills/y/SKILL.md", status="D")),
                         [".github/workflows/x.yml: CI, hooks or auto-merge configuration",
                          "CLAUDE.md: agent instructions",
                          "plugins/x/skills/y/SKILL.md: agent instructions or configuration"])

    def test_ci_hooks_and_config_go_to_review_even_when_added(self):
        for path in (".github/workflows/x.yml", ".githooks/pre-commit", ".github/auto-merge.json",
                     ".github/scripts/auto_merge.py"):
            with self.subTest(path=path):
                self.assertEqual(reasons(changed(path, status="A")),
                                 [f"{path}: CI, hooks or auto-merge configuration"])

    def test_agent_instructions_go_to_review_even_lines_added(self):
        for path in ("AGENTS.md", "CLAUDE.md", "sub/AGENTS.md"):
            with self.subTest(path=path):
                self.assertEqual(reasons(changed(path, ["- new rule"])), [f"{path}: agent instructions"])

    def test_agent_configuration_goes_to_review_even_when_added(self):
        for path in ("plugins/core/skills/clarify/SKILL.md", "SKILL.md", "plugins/core/hooks/hooks.json",
                     "hooks/hooks.json", ".claude/settings.json", ".claude/settings.local.json",
                     ".claude-plugin/marketplace.json", "plugins/core/.claude-plugin/plugin.json"):
            for status, added in (("A", []), ("M", ["more"])):
                with self.subTest(path=path, status=status):
                    self.assertEqual(reasons(FileChange(path, status, added)),
                                     [f"{path}: agent instructions or configuration"])

    def test_files_named_like_agent_configuration_elsewhere_pass(self):
        self.assertEqual(reasons(changed("docs/skill.md", ["x"]), changed("hooks.json", ["x"]),
                                 changed("src/hooks/other.json", ["x"]), changed("settings.json", ["x"]),
                                 changed("docs/claude-plugin.md", ["x"])), [])

    def test_skip_marker_added_to_an_existing_test_file_goes_to_review(self):
        for path, line in (("tests/test_app.py", "@unittest.skip('later')"),
                           ("tests/test_app.py", "    @unittest.skipIf(True, 'x')"),
                           ("tests/test_app.py", "    raise unittest.SkipTest('x')"),
                           ("tests/test_app.py", "        self.skipTest('x')"),
                           ("tests/test_app.py", "skip = unittest.skip('x')"),
                           ("tests/test_app.py", "@pytest.mark.skip"),
                           ("tests/test_app.py", "    pytest.skip('x')"),
                           ("FooTest.cs", "    [Ignore(\"later\")]"),
                           ("FooTest.cs", "[Ignore]"),
                           ("FooTest.cs", "    [Fact(Skip = \"later\")]"),
                           ("tests/FooTest.kt", "    @Disabled"),
                           ("tests/FooTest.java", "@Ignore"),
                           ("tests/app.rs", "#[ignore]"),
                           ("app.spec.ts", "  it.skip('works', () => {"),
                           ("app.spec.ts", "describe.skip('suite', () => {"),
                           ("app.spec.ts", "test.skip('works', () => {"),
                           ("app.spec.ts", "  xit('works', () => {"),
                           ("app.spec.ts", "xdescribe('suite', () => {"),
                           ("tests/test_app.py", "        return"),
                           ("app.spec.ts", "    return;")):
            with self.subTest(line=line):
                self.assertEqual(reasons(changed(path, [line])),
                                 [f"{path}: test skip marker added: {line.strip()}"])

    def test_skip_marker_in_a_new_test_file_passes(self):
        self.assertEqual(reasons(FileChange("tests/test_new.py", "A", ["@unittest.skip('x')"])), [])

    def test_lines_that_only_look_like_skip_markers_pass(self):
        for line in ("    return value", "    exit()", "    skipped = 0", "    edit('x')", "    # ignore this"):
            with self.subTest(line=line):
                self.assertEqual(reasons(changed("tests/test_app.py", [line])), [])

    def test_skip_marker_outside_test_files_passes(self):
        self.assertEqual(reasons(changed("src/app.py", ["        return"])), [])

    def test_no_changed_file_goes_to_review(self):
        self.assertEqual(reasons(), ["no changed file"])


class TestFilesTest(unittest.TestCase):
    def test_default_patterns(self):
        patterns = auto_merge.test_patterns({})
        for path in ("tests/x.py", "src/tests/data.json", "test_app.py", "pkg/app_test.go", "FooTest.cs",
                     "FooTests.cs", "src/app.spec.ts"):
            with self.subTest(path=path):
                self.assertTrue(auto_merge.is_test_file(path, patterns))
        for path in ("src/app.py", "tests.py", "src/contest.py", "latest_tests.cs", "tests"):
            with self.subTest(path=path):
                self.assertFalse(auto_merge.is_test_file(path, patterns))

    def test_config_extends_the_patterns(self):
        config = {"test_patterns": ["e2e/", "*.feature", "src/fixtures/*.json"]}
        skip = ["xit('works', () => {"]
        self.assertTrue(reasons(changed("e2e/login.ts", skip), config=config))
        self.assertTrue(reasons(changed("specs/login.feature", skip), config=config))
        self.assertTrue(reasons(changed("src/fixtures/game.json", skip), config=config))
        self.assertEqual(reasons(changed("src/game.json", skip), config=config), [])

    def test_missing_config_is_empty(self):
        self.assertEqual(auto_merge.load_config(ROOT / "no-such-file.json"), {})


class DecisionTest(unittest.TestCase):
    def test_safe_pull_request_gets_no_label(self):
        self.assertEqual(decide(changed("src/a.py")), {})

    def test_file_rules_give_to_review(self):
        self.assertEqual(decide(changed("AGENTS.md")), {"to review": ["AGENTS.md: agent instructions"]})

    def test_description_sections_never_hold_the_merge(self):
        body = (BODY + "## Manual checks\n- [manual] Reads well.\n## Values to validate\n- Delay: 5 s\n"
                "## Assumptions\n- Ordered input.\n## Known limitations\n- No retry.\n"
                "## Architecture changes\nNew module.\n")
        self.assertEqual(decide(changed("src/a.py"), body=body), {})

    def test_pull_request_of_another_author_goes_to_review(self):
        self.assertEqual(decide(changed("src/a.py"), pr=pull_request(author="stranger")),
                         {"to review": ["opened by stranger, not by the repository owner owner"]})

    def test_pull_request_from_a_fork_goes_to_review(self):
        self.assertEqual(decide(changed("src/a.py"), pr=pull_request(head_repo="owner-fork/repo")),
                         {"to review": ["head branch in owner-fork/repo, not in owner/repo"]})

    def test_pull_request_from_a_deleted_fork_goes_to_review(self):
        self.assertEqual(decide(changed("src/a.py"), pr=pull_request(head_repo=None)),
                         {"to review": ["head branch in a deleted repository, not in owner/repo"]})

    def test_owner_is_compared_without_case(self):
        self.assertEqual(decide(changed("src/a.py"), pr=pull_request(author="Owner", head_repo="Owner/Repo")), {})

    def test_no_ticket_label_does_not_hold(self):
        labels = decide(changed("src/a.py"), body=BODY.replace("Fixes #1", "No ticket: quick CI fix"))
        self.assertEqual(list(labels), ["no ticket"])
        self.assertFalse(any(name in labels for name in auto_merge.HOLD_LABELS))


class GitDiffTest(unittest.TestCase):
    """changed_files on a real repository."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "core.autocrlf", "false")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def test_diff_is_read_per_file_since_the_merge_base(self):
        self.write("tests/test_a.py", "# header\nassert 1\n")
        self.write("src/old.py", "x = 1\n")
        self.write("docs/é space.md", "Text\n")
        base = self.commit()
        self.git("checkout", "-q", "-b", "feature")
        self.write("tests/test_a.py", "# new header\nassert 1\nassert 2\n")
        (self.repo / "src" / "old.py").unlink()
        self.write("docs/é space.md", "Text\nMore\n")
        self.write("assets/logo.png", "\0binary")
        head = self.commit()
        self.git("checkout", "-q", "main")
        self.write("src/main_only.py", "y = 1\n")
        main = self.commit()

        files = {f.path: f for f in auto_merge.changed_files(main, head, self.repo)}
        self.assertEqual(set(files), {"tests/test_a.py", "src/old.py", "docs/é space.md", "assets/logo.png"})
        self.assertEqual(files["src/old.py"].status, "D")
        self.assertEqual(files["assets/logo.png"].status, "A")
        self.assertEqual(files["tests/test_a.py"].added, ["# new header", "assert 2"])
        self.assertEqual(files["docs/é space.md"].added, ["More"])
        self.assertEqual(auto_merge.review_reasons(list(files.values()), {}), [])
        self.assertNotEqual(base, main)


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


class LocalModeTest(unittest.TestCase):
    """local_main on a clone of a bare origin, gh faked at the module's helper."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.origin, self.clone = Path(tmp.name) / "origin.git", Path(tmp.name) / "clone"
        git(tmp.name, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(tmp.name, "clone", "-q", str(self.origin), str(self.clone))
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"), ("core.autocrlf", "false")):
            git(self.clone, "config", key, value)
        self.commit({"src/app.py": "x = 1\n", "tests/test_app.py": "assert 1\n", ".github/CODEOWNERS": "* @o\n"})
        git(self.clone, "push", "-q", "origin", "HEAD:main")
        git(self.clone, "checkout", "-q", "-b", "feature")
        self.calls, self.pr, self.refused, self.shown_merged = [], None, False, True
        original = auto_merge.gh
        auto_merge.gh = self.fake_gh
        self.addCleanup(setattr, auto_merge, "gh", original)
        self.addCleanup(setattr, auto_merge, "MERGED_POLL_SECONDS", auto_merge.MERGED_POLL_SECONDS)
        auto_merge.MERGED_POLL_SECONDS = 0

    def commit(self, files):
        for name, text in files.items():
            path = self.clone / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode("utf-8"))
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-q", "-m", "change")
        return git(self.clone, "rev-parse", "HEAD")

    def open_pr(self, files, body=BODY, base="main"):
        head = self.commit(files)
        git(self.clone, "push", "-q", "origin", "HEAD:refs/pull/7/head")
        self.pr = {"number": 7, "state": "open", "draft": False, "body": body, "labels": [],
                   "user": {"login": "owner"},
                   "head": {"sha": head, "ref": "feature", "repo": {"full_name": "owner/repo"}},
                   "base": {"ref": base, "repo": {"full_name": "owner/repo", "default_branch": "main"}}}
        return head

    def fake_gh(self, *args):
        self.calls.append(args)
        if args == ("repos/{owner}/{repo}/pulls/7",):
            return None if self.pr is None else json.dumps(self.pr)
        if args == ("repos/owner/repo/pulls/7",):
            return json.dumps({"merged": self.shown_merged})
        if args[:3] == ("-X", "PATCH", "repos/owner/repo/git/refs/heads/main") and self.refused:
            return None
        return "{}"

    def run_local(self):
        auto_merge.local_main(7, self.clone)

    def merged(self):
        return any(call[:3] == ("-X", "PATCH", "repos/owner/repo/git/refs/heads/main") for call in self.calls)

    def branch_deleted(self):
        return ("-X", "DELETE", "repos/owner/repo/git/refs/heads/feature") in self.calls

    def advance_main(self):
        git(self.clone, "checkout", "-q", "main")
        self.commit({"src/other.py": "y = 1\n"})
        git(self.clone, "push", "-q", "origin", "HEAD:main")
        git(self.clone, "checkout", "-q", "feature")

    def labelled(self):
        return [call[-1] for call in self.calls if call[:3] == ("-X", "POST", "repos/owner/repo/issues/7/labels")]

    def test_pull_request_on_the_current_base_is_fast_forwarded_and_its_branch_deleted(self):
        head = self.open_pr({"src/app.py": "x = 2\n"})
        self.run_local()
        self.assertIn(("-X", "PATCH", "repos/owner/repo/git/refs/heads/main", "-f", f"sha={head}", "-F", "force=false"),
                      self.calls)
        self.assertNotIn("PUT", [call[1] for call in self.calls if len(call) > 1])
        self.assertTrue(self.branch_deleted())
        self.assertEqual(self.labelled(), [])

    def test_pull_request_behind_the_base_is_not_merged_and_says_to_rebase_and_push(self):
        self.advance_main()
        self.open_pr({"src/app.py": "x = 2\n"})
        with self.assertRaises(SystemExit) as raised:
            self.run_local()
        self.assertIn("rebase", str(raised.exception.code))
        self.assertIn("push", str(raised.exception.code))
        self.assertFalse(self.merged())
        self.assertEqual(self.labelled(), [])

    def test_pull_request_rebased_on_the_moved_base_is_merged(self):
        self.advance_main()
        git(self.clone, "rebase", "-q", "origin/main")
        self.open_pr({"src/app.py": "x = 2\n"})
        self.run_local()
        self.assertTrue(self.merged())

    def test_base_moved_after_the_check_refuses_the_fast_forward_and_says_to_rebase(self):
        self.open_pr({"src/app.py": "x = 2\n"})
        self.refused = True
        with self.assertRaises(SystemExit) as raised:
            self.run_local()
        self.assertIn("rebase", str(raised.exception.code))
        self.assertFalse(self.branch_deleted())
        self.assertEqual(self.labelled(), [])

    def test_branch_is_kept_while_github_does_not_show_the_pull_request_merged(self):
        self.open_pr({"src/app.py": "x = 2\n"})
        self.shown_merged = False
        with self.assertRaises(SystemExit) as raised:
            self.run_local()
        self.assertTrue(raised.exception.code)
        self.assertFalse(self.branch_deleted())

    def test_pull_request_touching_github_is_labelled_to_review(self):
        self.open_pr({".github/workflows/x.yml": "on: push\n"})
        self.run_local()
        self.assertEqual(self.labelled(), ["labels[]=to review"])
        self.assertFalse(self.merged())

    def test_bad_description_fails_without_label_nor_merge(self):
        self.open_pr({"src/app.py": "x = 2\n"}, body="A fix.\n")
        with self.assertRaises(SystemExit) as raised:
            self.run_local()
        self.assertTrue(raised.exception.code)
        self.assertEqual(self.labelled(), [])
        self.assertFalse(self.merged())

    def test_unreadable_pull_request_fails(self):
        with self.assertRaises(SystemExit) as raised:
            self.run_local()
        self.assertTrue(raised.exception.code)
        self.assertFalse(self.merged())

    def test_configuration_is_read_at_the_base_not_in_the_working_tree(self):
        git(self.clone, "checkout", "-q", "main")
        self.commit({".github/auto-merge.json": '{"test_patterns": ["e2e/"]}', "e2e/check.py": "assert 1\n"})
        git(self.clone, "push", "-q", "origin", "HEAD:main")
        git(self.clone, "checkout", "-q", "feature")
        git(self.clone, "rebase", "-q", "main")
        self.open_pr({"e2e/check.py": "assert 1\nreturn\n"})
        (self.clone / ".github" / "auto-merge.json").unlink()
        self.run_local()
        self.assertEqual(self.labelled(), ["labels[]=to review"])

    def test_pull_request_based_on_another_branch_goes_to_review(self):
        self.open_pr({"src/app.py": "x = 2\n"}, base="main")
        self.pr["base"]["repo"]["default_branch"] = "trunk"
        self.run_local()
        self.assertEqual(self.labelled(), ["labels[]=to review"])
        self.assertFalse(self.merged())

    def test_base_with_the_auto_merge_workflow_only_checks_the_description(self):
        git(self.clone, "checkout", "-q", "main")
        self.commit({auto_merge.AUTO_MERGE_WORKFLOW: "name: Auto-merge\n"})
        git(self.clone, "push", "-q", "origin", "HEAD:main")
        git(self.clone, "checkout", "-q", "feature")
        self.open_pr({"src/app.py": "x = 2\n"})
        self.run_local()
        self.assertEqual(self.calls, [("repos/{owner}/{repo}/pulls/7",)])
        self.pr["body"] = "A fix.\n"
        with self.assertRaises(SystemExit):
            self.run_local()


def verify_run(created_at, status="completed", conclusion="success"):
    return {"created_at": created_at, "status": status, "conclusion": conclusion}


class VerifyStateTest(unittest.TestCase):
    def test_no_run_yet_waits(self):
        self.assertEqual(auto_merge.verify_state([]), "waiting")

    def test_run_in_progress_waits(self):
        self.assertEqual(auto_merge.verify_state([verify_run("2026-11-04T10:00:00Z", "in_progress", None)]), "waiting")

    def test_latest_run_decides(self):
        old, new = "2026-11-04T10:00:00Z", "2026-11-04T11:00:00Z"
        self.assertEqual(auto_merge.verify_state([verify_run(new), verify_run(old, conclusion="failure")]), "success")
        self.assertEqual(auto_merge.verify_state([verify_run(old), verify_run(new, conclusion="failure")]), "failure")

    def test_cancelled_run_is_not_a_success(self):
        self.assertEqual(auto_merge.verify_state([verify_run("2026-11-04T10:00:00Z", conclusion="cancelled")]), "failure")


class EventPullRequestTest(unittest.TestCase):
    def setUp(self):
        self.fetched = []
        self.pulls = {}
        original = auto_merge.gh_json
        auto_merge.gh_json = lambda path: self.fetched.append(path) or self.pulls.get(path)
        self.addCleanup(setattr, auto_merge, "gh_json", original)

    def workflow_run(self, sha="abc", refs=((7, "abc"),)):
        return {"workflow_run": {"head_sha": sha,
                                 "pull_requests": [{"number": n, "head": {"sha": s}} for n, s in refs]}}

    def test_pull_request_event_is_used_as_is(self):
        pr = {"number": 3}
        self.assertIs(auto_merge.event_pull_request({"pull_request": pr}, "o/r"), pr)
        self.assertEqual(self.fetched, [])

    def test_verify_run_fetches_its_open_pull_request(self):
        pr = {"number": 7, "state": "open", "head": {"sha": "abc"}}
        self.pulls["repos/o/r/pulls/7"] = pr
        self.assertIs(auto_merge.event_pull_request(self.workflow_run(), "o/r"), pr)

    def test_verify_run_of_an_outdated_or_closed_pull_request_is_ignored(self):
        for pr in ({"number": 7, "state": "open", "head": {"sha": "def"}},
                   {"number": 7, "state": "closed", "head": {"sha": "abc"}}):
            with self.subTest(pr=pr):
                self.pulls["repos/o/r/pulls/7"] = pr
                self.assertIsNone(auto_merge.event_pull_request(self.workflow_run(), "o/r"))

    def test_verify_run_without_pull_request_is_ignored(self):
        self.assertIsNone(auto_merge.event_pull_request(self.workflow_run(refs=()), "o/r"))
        self.assertIsNone(auto_merge.event_pull_request(self.workflow_run(refs=((7, "old"),)), "o/r"))
        self.assertEqual(self.fetched, [])


class InstalledCopiesTest(unittest.TestCase):
    def test_dev_kit_runs_the_template_versions(self):
        for installed, template in ((".github/workflows/auto-merge.yml", "github-workflows/auto-merge.yml"),
                                    (".github/scripts/auto_merge.py", "github-scripts/auto_merge.py"),
                                    (".github/workflows/pr-description.yml", "github-workflows/pr-description.yml"),
                                    (".github/scripts/pr_description.py", "github-scripts/pr_description.py"),
                                    (".github/scripts/structure.py", "github-scripts/structure.py"),
                                    (".github/pull_request_template.md", "pull_request_template.md")):
            with self.subTest(file=installed):
                self.assertEqual((ROOT / installed).read_text(encoding="utf-8"),
                                 (TEMPLATES / template).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
