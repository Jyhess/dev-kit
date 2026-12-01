"""Tests of dev-kit's own dependency check (scripts/dependencies.py) and its run on the repository."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dependencies  # noqa: E402

INSERT = 'import sys\nfrom pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n' \
         'sys.path.insert(0, str(ROOT / "{target}"))\nimport {module}\n'


class CheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.files = []
        self.write("lib/shared.py", "import json\n")
        self.write("tool/main.py", INSERT.format(target="lib", module="shared"))
        self.declare({"lib": [], "tool": ["lib"]})

    def write(self, file, text):
        (self.root / file).parent.mkdir(parents=True, exist_ok=True)
        (self.root / file).write_text(text, encoding="utf-8")
        self.files.append(file)

    def declare(self, components, **other):
        (self.root / "docs").mkdir(exist_ok=True)
        (self.root / dependencies.ARCHITECTURE_JSON).write_text(json.dumps({"components": components, **other}))

    def check(self):
        return dependencies.check(self.root, self.files)

    def test_declared_arrows_pass(self):
        self.assertEqual([], self.check())

    def test_undeclared_arrow_fails(self):
        self.write("lib/back.py", INSERT.format(target="tool", module="main"))
        self.assertEqual(["lib/back.py: lib -> tool (main): import not allowed in docs/architecture.json"], self.check())

    def test_unused_arrow_fails(self):
        self.write("other/x.py", "")
        self.declare({"lib": [], "tool": ["lib", "other"], "other": []})
        self.assertEqual(["docs/architecture.json: tool -> other: allowed dependency not found in the code"], self.check())

    def test_undeclared_and_empty_components_fail(self):
        self.write("new/x.py", "")
        self.declare({"lib": [], "tool": ["lib"], "gone": []})
        self.assertEqual(["new/x.py: new: component not declared in docs/architecture.json",
                          "docs/architecture.json: gone: component declared but no code in it"], self.check())

    def test_tests_are_not_components(self):
        self.write("tests/test_x.py", INSERT.format(target="tool", module="main"))
        self.assertEqual([], self.check())

    def test_insert_inside_a_function_is_read(self):
        self.write("lib/late.py", 'from pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n\n\n'
                                  'def run():\n    import sys\n    sys.path.insert(0, str(ROOT / "tool"))\n'
                                  '    import main\n')
        self.assertEqual(["lib/late.py: lib -> tool (main): import not allowed in docs/architecture.json"], self.check())

    def test_unreadable_insert_fails(self):
        self.write("lib/odd.py", "import sys\nsys.path.insert(0, compute())\n")
        self.assertEqual(["lib/odd.py: sys.path.insert target not read: compute()"], self.check())

    def test_unchecked_insert_skips_only_unreadable_targets(self):
        self.write("lib/odd.py", "sys.path.insert(0, compute())\n" + INSERT.format(target="tool", module="main"))
        self.declare({"lib": [], "tool": ["lib"]}, unchecked_inserts=["lib/odd.py"])
        self.assertEqual(["lib/odd.py: lib -> tool (main): import not allowed in docs/architecture.json"], self.check())

    def test_insert_outside_the_components_fails(self):
        self.write("lib/far.py", INSERT.format(target="nowhere", module="json"))
        self.assertEqual(["lib/far.py: sys.path.insert target nowhere is no component"], self.check())

    def test_import_reached_through_another_files_insert_fails(self):
        self.write("tool/helper.py", "import shared\n")
        self.assertEqual(["tool/helper.py: import shared found in none of its folders (tool) nor in `external`"],
                         self.check())

    def test_declared_external_module_passes(self):
        self.write("lib/ext.py", "import requests\n")
        self.declare({"lib": [], "tool": ["lib"]}, external=["requests"])
        self.assertEqual([], self.check())

    def test_import_found_in_two_folders_fails(self):
        self.write("tool/shared.py", "")
        self.assertEqual(["tool/main.py: import shared found in several folders: tool, lib"], self.check())

    def test_cycle_fails_unless_admitted(self):
        self.write("lib/back.py", INSERT.format(target="tool", module="main"))
        self.declare({"lib": ["tool"], "tool": ["lib"]})
        self.assertEqual(["docs/architecture.json: lib -> tool -> lib: cycle between components"], self.check())
        self.declare({"lib": ["tool"], "tool": ["lib"]}, allowed_cycles=[["lib", "tool"]])
        self.assertEqual([], self.check())


class RepositoryTest(unittest.TestCase):
    def test_dev_kit_dependencies_are_declared(self):
        self.assertEqual([], dependencies.check(dependencies.ROOT, dependencies.python_files(dependencies.ROOT)))


if __name__ == "__main__":
    unittest.main()
