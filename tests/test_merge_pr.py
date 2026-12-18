"""Tests of the local merge step (plugins/core/scripts/merge_pr.py), on a clone of a bare origin."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins" / "core" / "scripts" / "merge_pr.py"
# Stand-ins for the default branch's scripts: auto_merge.py imports a sibling, as the real one does.
BASE_AUTO_MERGE = "import sys\nimport judge\nprint(judge.NAME, sys.argv[1])\nsys.exit(int(sys.argv[1]) % 10)\n"


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


class MergePrTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        origin, self.clone = Path(tmp.name) / "origin.git", Path(tmp.name) / "clone"
        git(tmp.name, "init", "-q", "--bare", "-b", "main", str(origin))
        self.seed = Path(tmp.name) / "seed"
        git(tmp.name, "clone", "-q", str(origin), str(self.seed))
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com")):
            git(self.seed, "config", key, value)

    def push_main(self, files):
        for name, text in files.items():
            path = self.seed / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git(self.seed, "add", "-A")
        git(self.seed, "commit", "-q", "-m", "main")
        git(self.seed, "push", "-q", "origin", "HEAD:main")
        git(self.seed.parent, "clone", "-q", str(self.seed.parent / "origin.git"), str(self.clone))

    def merge_pr(self, number):
        return subprocess.run([sys.executable, str(SCRIPT), str(number)], cwd=self.clone, capture_output=True,
                              text=True)

    def test_runs_the_default_branch_scripts_even_when_the_branch_changes_them(self):
        self.push_main({".github/scripts/auto_merge.py": BASE_AUTO_MERGE,
                        ".github/scripts/judge.py": "NAME = 'base'\n"})
        git(self.clone, "checkout", "-q", "-b", "feature")
        scripts = self.clone / ".github" / "scripts"
        (scripts / "auto_merge.py").write_text("print('branch')\n", encoding="utf-8")
        (scripts / "judge.py").write_text("NAME = 'branch'\n", encoding="utf-8")
        result = self.merge_pr(13)
        self.assertEqual(result.stdout.strip(), "base 13")
        self.assertEqual(result.returncode, 3)

    def test_project_without_auto_merge_does_nothing(self):
        self.push_main({"README.md": "Project\n"})
        result = self.merge_pr(7)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no .github/scripts/auto_merge.py", result.stdout)

    def test_pull_request_number_is_required(self):
        self.push_main({"README.md": "Project\n"})
        self.assertNotEqual(self.merge_pr("seven").returncode, 0)


if __name__ == "__main__":
    unittest.main()
