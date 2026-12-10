"""Each file format of dev-kit has one owning module: no other Python file names its path.

FORMATS lists the formats, the path fragments that name them, and their owner. A string
constant of any other tracked Python file outside `tests/` that matches a fragment fails
(docstrings excepted: they describe, they do not read). A copy under `.github/scripts/`
counts as its template of `plugins/core/templates/github-scripts/`.

Only distinctive fragments are checked. Names shared with other things (`dev-journal`,
also the plugin's folder; `config.json`; `journal`) are left to the owner's functions:
`dev_journal.journal_folder`, `config_file` and `day_files`, `local_config.config_file`.
Files other than Python (skills, hooks in sh) are not read.
"""

import ast
import re
import subprocess
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_SCRIPTS = "plugins/core/templates/github-scripts/"
COPIED_SCRIPTS = ".github/scripts/"


@dataclass(frozen=True)
class Format:
    name: str
    fragment: str  # regex searched in each string constant
    owner: str
    sample: str  # a path a new reader would write


def segment(name: str) -> str:
    """A whole path segment, alone or within a longer path."""
    return rf"(^|[/\\]){name}($|[/\\])"


DEV_JOURNAL = "plugins/dev-journal/scripts/dev_journal.py"
TICKET_MEASURES = "scripts/ticket_measures.py"
RECORD_TESTS = "plugins/dev-journal/scripts/record_tests.py"
FORMATS = (
    Format("dev-kit's per-machine configuration", segment(r"\.dev-kit"), "plugins/core/scripts/local_config.py",
           "~/.dev-kit/config.json"),
    Format("journal configuration and state", segment(r"\.dev-journal"), DEV_JOURNAL, ".dev-journal"),
    Format("journal's watched repositories", segment(r"repos\.json"), DEV_JOURNAL, "repos.json"),
    Format("journal's measures folder", segment("measures"), DEV_JOURNAL, "dev-journal/measures/dev-kit"),
    Format("ticket measures", segment(r"tickets\.jsonl"), TICKET_MEASURES, "tickets.jsonl"),
    Format("test-run measures", r"(^|[/\\])tests-(\*?\.jsonl)?$", RECORD_TESTS, "tests-*.jsonl"),
    Format("private words", segment(r"\.?private-words"), "plugins/core/scripts/private_words.py",
           "../dev-journal/private-words"),
    Format("token usage history", segment("token-usage"), "scripts/token_usage.py", "history/token-usage"),
    Format("shared rules history", segment(r"shared_rules_history\.json"), "plugins/core/scripts/init_project.py",
           "shared_rules_history.json"),
    Format("template copies history", segment(r"templates_history\.json"), "plugins/core/scripts/templates_history.py",
           "templates_history.json"),
    Format("doc size budgets", segment(r"\.doc-budgets\.json"), "plugins/core/scripts/doc_budget.py",
           ".doc-budgets.json"),
    Format("context size state", segment("dev-kit-context-size"), "plugins/core/scripts/context_size.py",
           "/tmp/dev-kit-context-size/s.json"),
    Format("decision log", segment(r"architecture[/\\]decisions(\.md)?"), "plugins/core/scripts/decision_log.py",
           "docs/architecture/decisions/2026-12-10-a-choice.md"),
    Format("auto-merge configuration", segment(r"auto-merge\.json"), TEMPLATE_SCRIPTS + "structure.py",
           ".github/auto-merge.json"),
)


def docstrings(tree: ast.AST) -> set[int]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def constants(source: str) -> list[str]:
    """The string constants of a Python source, f-string parts included, docstrings excepted."""
    tree = ast.parse(source)
    skipped = docstrings(tree)
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skipped]


def module(path: str) -> str:
    """The module a file is: a copied script is its template."""
    return TEMPLATE_SCRIPTS + path[len(COPIED_SCRIPTS):] if path.startswith(COPIED_SCRIPTS) else path


def misplaced(sources: dict[str, str]) -> list[str]:
    """`<file>: <format> (<constant>)` for each constant naming a format outside its owner."""
    return [f"{path}: {f.name} ({text!r}), owned by {f.owner}"
            for path, source in sorted(sources.items()) for text in constants(source)
            for f in FORMATS if module(path) != f.owner and re.search(f.fragment, text)]


def tracked_sources() -> dict[str, str]:
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "*.py"], capture_output=True, text=True,
                           encoding="utf-8", check=True).stdout.splitlines()
    return {path: (ROOT / path).read_text(encoding="utf-8") for path in files
            if not path.startswith("tests/") and (ROOT / path).is_file()}


class FormatOwnersTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = tracked_sources()

    def test_only_the_owner_names_a_format(self):
        self.assertEqual(misplaced(self.sources), [])

    def test_each_fragment_is_named_by_its_owner(self):
        for f in FORMATS:
            with self.subTest(format=f.name):
                self.assertTrue(any(re.search(f.fragment, text) for text in constants(self.sources[f.owner])))

    def test_a_new_reader_elsewhere_fails(self):
        for f in FORMATS:
            with self.subTest(format=f.name):
                found = misplaced({"scripts/new_reader.py": f'"""Reads {f.sample}."""\nPATH = {f.sample!r}\n'})
                self.assertEqual(len([line for line in found if f.name in line]), 1, found)

    def test_a_copied_script_is_its_template(self):
        self.assertEqual(module(".github/scripts/structure.py"), TEMPLATE_SCRIPTS + "structure.py")
        self.assertEqual(module("scripts/structure.py"), "scripts/structure.py")

    def test_f_string_parts_are_constants_docstrings_are_not(self):
        source = 'def f(m):\n    """Writes tests-<machine>.jsonl."""\n    return f"tests-{m}.jsonl"\n'
        self.assertEqual(constants(source), ["tests-", ".jsonl"])


if __name__ == "__main__":
    unittest.main()
