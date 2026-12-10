"""Tests of plugins/core/scripts/shortcut_excuse.py on hook inputs built in memory."""

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins" / "core" / "scripts" / "shortcut_excuse.py"
spec = importlib.util.spec_from_file_location("shortcut_excuse", SCRIPT)
shortcut_excuse = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shortcut_excuse)

CWD = "/work/project"


def edit(path, old, new, patch=None):
    response = {"filePath": path, "oldString": old, "newString": new}
    if patch is not None:
        response["structuredPatch"] = patch
    return {"cwd": CWD, "tool_name": "Edit", "tool_input": {"file_path": path, "old_string": old, "new_string": new},
            "tool_response": response}


def write(path, content, created=True, original=None):
    response = {"type": "create" if created else "update", "filePath": path, "content": content,
                "structuredPatch": [], "originalFile": original}
    return {"cwd": CWD, "tool_name": "Write", "tool_input": {"file_path": path, "content": content},
            "tool_response": response}


def hits(event):
    return shortcut_excuse.findings(event)


class MarkerTest(unittest.TestCase):
    def test_each_marker_fires_case_insensitively(self):
        for line in ("# Hack: skip the cache", "// workaround for the parser", "x = 1  # for simplicity",
                     "# FOR NOW we ignore it", "/* quick fix */", "# good enough", "# temporary fix",
                     "# hacky but works", "# a Workaround"):
            with self.subTest(line=line):
                self.assertEqual(hits(edit(f"{CWD}/a.py", "", line)), [f"a.py: {line}"])

    def test_words_that_only_contain_a_marker_do_not_fire(self):
        for line in ("tmp = tempfile.TemporaryDirectory()", "# write through a temporary file", "hackathon = 1",
                     "todo = []", "while todo:"):
            with self.subTest(line=line):
                self.assertEqual(hits(edit(f"{CWD}/a.py", "", line)), [])

    def test_a_marker_inside_a_string_or_inline_code_does_not_fire(self):
        for line in ('MARKERS = ("hack", "for now")', "MARKERS = ('quick fix',)", 'msg = "a \\"hack\\" here"',
                     "# the word `workaround` is refused", 'if "TODO" in text:'):
            with self.subTest(line=line):
                self.assertEqual(hits(edit(f"{CWD}/a.py", "", line)), [])

    def test_an_apostrophe_does_not_hide_a_marker(self):
        self.assertEqual(hits(edit(f"{CWD}/a.py", "", "# don't care, it's a hack")),
                         ["a.py: # don't care, it's a hack"])

    def test_doc_lines_are_not_checked_for_markers(self):
        for path in ("docs/rules.md", "notes.txt", "guide.rst"):
            with self.subTest(path=path):
                self.assertEqual(hits(edit(f"{CWD}/{path}", "", "- never a hack or a workaround")), [])


class TodoTest(unittest.TestCase):
    def test_a_todo_comment_citing_no_ticket_fires(self):
        for line in ("# TODO: cover several modules", "    // TODO handle errors", "/* TODO */", "TODO later",
                     "<!-- TODO: fill in -->", "-- TODO: index"):
            with self.subTest(line=line):
                self.assertEqual(hits(edit(f"{CWD}/a.sql", "", line)), [f"a.sql: {line.strip()}"])

    def test_a_todo_citing_a_ticket_does_not_fire(self):
        for line in ("# TODO(#81): cover several modules", "# TODO: see Jyhess/dev-kit#12",
                     "# TODO https://github.com/Jyhess/dev-kit/issues/37", "// TODO(KAT-290): drop it"):
            with self.subTest(line=line):
                self.assertEqual(hits(edit(f"{CWD}/a.py", "", line)), [])

    def test_todo_inside_prose_does_not_fire(self):
        self.assertEqual(hits(edit(f"{CWD}/a.py", "", "- a line made only of TODO, TBD")), [])


class AddedLinesTest(unittest.TestCase):
    def test_only_the_added_lines_of_the_patch_are_checked(self):
        patch = [{"lines": [" # hack kept from before", "-x = 1", "+x = 2", "+# for now"]}]
        self.assertEqual(hits(edit(f"{CWD}/a.py", "x = 1", "x = 2\n# for now", patch)), ["a.py: # for now"])

    def test_without_a_patch_the_lines_already_in_the_old_text_are_skipped(self):
        self.assertEqual(hits(edit(f"{CWD}/a.py", "# hack\nx = 1", "# hack\nx = 2")), [])

    def test_multi_edit_checks_each_new_text(self):
        event = {"cwd": CWD, "tool_name": "MultiEdit", "tool_response": {},
                 "tool_input": {"file_path": f"{CWD}/a.py", "edits": [
                     {"old_string": "a", "new_string": "a  # quick fix"},
                     {"old_string": "b", "new_string": "b"}]}}
        self.assertEqual(hits(event), ["a.py: a  # quick fix"])

    def test_a_write_over_an_existing_file_skips_its_original_lines(self):
        self.assertEqual(hits(write(f"{CWD}/a.py", "# hack\nx = 2\n", created=False, original="# hack\nx = 1\n")), [])

    def test_a_long_line_is_shortened(self):
        line = "# hack " + "x" * 300
        [hit] = hits(edit(f"{CWD}/a.py", "", line))
        self.assertLess(len(hit), 220)


class NewMarkdownTest(unittest.TestCase):
    def test_a_new_markdown_file_outside_the_allowed_places_fires(self):
        for path in ("NOTES.md", "src/design-notes.md", "plugins/x/PLAN.md", "notes.txt"):
            with self.subTest(path=path):
                self.assertEqual(hits(write(f"{CWD}/{path}", "# Notes\n")), [f"{path}: new doc file"])

    def test_a_new_markdown_file_in_an_allowed_place_does_not_fire(self):
        for path in ("docs/x.md", "docs/architecture/decisions/2026-12-10-a-choice.md", "README.md", "src/README.md", "AGENTS.md",
                     "CLAUDE.md", ".github/pull_request_template.md", "plugins/core/skills/ask/SKILL.md",
                     "plugins/core/agents/reviewer.md", "plugins/core/rules/shared-rules.md",
                     "plugins/core/templates/design/tests.md", ".claude/commands/go.md"):
            with self.subTest(path=path):
                self.assertEqual(hits(write(f"{CWD}/{path}", "# Doc\n")), [])

    def test_an_edit_or_overwrite_of_an_existing_markdown_file_does_not_fire(self):
        self.assertEqual(hits(edit(f"{CWD}/NOTES.md", "a", "b")), [])
        self.assertEqual(hits(write(f"{CWD}/NOTES.md", "b\n", created=False, original="a\n")), [])

    def test_a_file_outside_the_project_is_ignored(self):
        self.assertEqual(hits(write("/home/me/.claude/plans/plan.md", "# Plan\n")), [])
        self.assertEqual(hits(edit("/tmp/scratch.py", "", "# hack")), [])

    def test_windows_paths_are_compared_case_insensitively(self):
        event = write("c:\\Work\\Project\\NOTES.md", "# Notes\n")
        event["cwd"] = "C:\\work\\project"
        self.assertEqual(hits(event), ["NOTES.md: new doc file"])


class MainTest(unittest.TestCase):
    def run_hook(self, payload):
        return subprocess.run([sys.executable, str(SCRIPT)], input=payload, capture_output=True, timeout=30)

    def test_a_hit_is_told_to_the_agent_without_blocking(self):
        result = self.run_hook(json.dumps(edit(f"{CWD}/a.py", "", "# hack")).encode())
        self.assertEqual(result.returncode, 0)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "PostToolUse")
        self.assertIn("a.py: # hack", output["additionalContext"])
        self.assertIn("Known limitations", output["additionalContext"])
        self.assertNotIn("decision", json.loads(result.stdout))

    def test_silent_without_a_hit_or_on_a_bad_input(self):
        for payload in (json.dumps(edit(f"{CWD}/a.py", "", "x = 1")).encode(), b"", b"not json", b"[]"):
            with self.subTest(payload=payload):
                result = self.run_hook(payload)
                self.assertEqual((result.returncode, result.stdout), (0, b""))


if __name__ == "__main__":
    unittest.main()
