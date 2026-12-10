"""Tests of plugins/core/scripts/templates_history.py."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "core" / "scripts"))
import templates_history  # noqa: E402

# Templates project-init merges into an existing file, or writes once as a starting point the project fills.
NOT_COPIED_WHOLE = {"AGENTS.md", "CLAUDE.md", "gitignore", "gitattributes", "architecture/architecture.md",
                    "architecture/decisions/README.md"}


class HistoryTest(unittest.TestCase):
    def test_every_template_copied_whole_has_its_current_version_recorded(self):
        history = templates_history.load()
        # The tracked files only: other tests import the template scripts, which leaves __pycache__ beside them.
        tracked = subprocess.run(["git", "-C", str(templates_history.TEMPLATES), "ls-files"], capture_output=True,
                                 text=True, encoding="utf-8", check=True).stdout
        templates = set(tracked.splitlines())
        self.assertEqual(set(history), templates - NOT_COPIED_WHOLE)
        self.assertEqual(templates_history.unrecorded(history), [],
                         "a template changed: run python3 plugins/core/scripts/templates_history.py")

    def test_past_versions_match_by_hash_or_by_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "history.json"
            history.write_text(json.dumps({
                "plain": {"current": "x", "hashes": [templates_history.digest("old\n")]},
                "rendered": {"current": "x", "texts": ["run ${verify}\n"]}}), encoding="utf-8")
            self.assertTrue(templates_history.is_past_copy("plain", "old\n", history=history))
            self.assertFalse(templates_history.is_past_copy("plain", "old, edited\n", history=history))
            self.assertTrue(templates_history.is_past_copy("rendered", "run make\n", {"verify": "make"}, history))
            self.assertFalse(templates_history.is_past_copy("rendered", "run make\n", {"verify": "tox"}, history))
            with self.assertRaises(KeyError):
                templates_history.is_past_copy("unknown", "old\n", history=history)


class RecordTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.templates = self.repo / "templates"
        self.templates.mkdir()
        self.history = self.repo / "history.json"
        self.git("init", "-q")
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"), ("core.autocrlf", "true")):
            self.git("config", key, value)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], capture_output=True, check=True)

    def commit(self, name, text):
        (self.templates / name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", name)

    def test_the_recorded_version_becomes_a_past_one(self):
        self.commit("script.py", "v1\n")
        self.commit("hook", "run ${verify}\n")
        self.history.write_text(json.dumps({
            name: {"current": templates_history.digest((self.templates / name).read_text(encoding="utf-8"))}
            for name in ("script.py", "hook")}), encoding="utf-8")
        self.commit("script.py", "v2\n")
        self.commit("hook", "run ${verify} --all\n")
        self.assertEqual(templates_history.record(self.history, self.templates), ["script.py", "hook"])
        history = json.loads(self.history.read_text(encoding="utf-8"))
        self.assertEqual(history["script.py"], {"current": templates_history.digest("v2\n"),
                                                "hashes": [templates_history.digest("v1\n")]})
        self.assertEqual(history["hook"]["texts"], ["run ${verify}\n"])
        self.assertEqual(templates_history.record(self.history, self.templates), [])

    def test_a_recorded_version_missing_from_the_log_is_an_error(self):
        self.commit("script.py", "v1\n")
        self.history.write_text(json.dumps({"script.py": {"current": templates_history.digest("never\n")}}),
                                encoding="utf-8")
        with self.assertRaises(LookupError):
            templates_history.record(self.history, self.templates)


if __name__ == "__main__":
    unittest.main()
