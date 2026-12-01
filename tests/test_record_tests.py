"""Tests of plugins/dev-journal/scripts/record_tests.py: a real shell command, its CPU time and exit code."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "dev-journal" / "scripts"))
import record_tests  # noqa: E402


class RecordTest(unittest.TestCase):
    def test_records_the_cpu_time_of_the_process_tree_and_keeps_the_exit_code(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp) / "m"
            exe = Path(sys.executable).as_posix()
            code = record_tests.record(f'"{exe}" -c "sum(range(10**7))"; exit 3', ROOT, folder)
            (folder / "tests-other.jsonl").write_text('{"exit": 0}\nnot json\n', encoding="utf-8")
            rows = record_tests.tests_runs(folder)
        self.assertEqual(code, 3)
        self.assertEqual(len(rows), 2)
        row = next(r for r in rows if "cpu_s" in r)
        self.assertEqual(row["exit"], 3)
        self.assertGreater(row["cpu_s"], 0.05)
        self.assertTrue(row["branch"])

    def test_without_a_journal_nothing_is_recorded(self):
        self.assertEqual(record_tests.record("exit 0", ROOT, None), 0)


if __name__ == "__main__":
    unittest.main()
