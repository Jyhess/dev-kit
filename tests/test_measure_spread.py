"""Tests of the usual spread of the ticket measures, per ticket and over a period (scripts/measure_spread.py)."""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import measure_spread as ms  # noqa: E402

DAY7 = datetime(2026, 11, 7, tzinfo=timezone.utc)


def rows(values, name="quota_units"):
    return [{"ticket": str(i), "pr": i, "merged": f"2026-11-{i + 1:02d}T12:00:00Z", name: v}
            for i, v in enumerate(values)]


class SpreadTest(unittest.TestCase):
    def rows(self, values, name="quota_units"):
        return [{"ticket": str(i), "pr": i, "merged": f"2026-11-{i + 1:02d}", name: v} for i, v in enumerate(values)]

    def test_no_flag_below_the_minimum_history(self):
        rows = self.rows([10, 11, 12, 10, 500])
        self.assertEqual(ms.flags(rows, 4), {})

    def test_a_value_outside_median_plus_minus_three_mads_is_flagged_inside_is_not(self):
        rows = self.rows([100, 110, 90, 105, 95, 100, 130, 200])
        self.assertEqual(ms.flags(rows, 6), {})  # median 100, MAD 5 floored at 10: [70, 130]
        flagged = ms.flags(rows, 7)["quota_units"]
        self.assertEqual((flagged["median"], flagged["high"]), (100, 130))

    def test_a_constant_history_flags_no_small_change(self):
        rows = self.rows([576] * 6 + [579], name="tests")
        self.assertEqual(ms.flags(rows, 6), {})

    def test_one_event_against_a_median_of_zero_is_not_flagged_two_are(self):
        self.assertEqual(ms.flags(self.rows([0] * 6 + [1], name="fix_pushes"), 6), {})
        flagged = ms.flags(self.rows([0] * 6 + [2], name="fix_pushes"), 6)["fix_pushes"]
        self.assertEqual(flagged["high"], ms.COUNT_BAND)

    def test_a_single_bug_after_merge_is_still_flagged(self):
        self.assertIn("bugs_after_merge", ms.flags(self.rows([0] * 6 + [1], name="bugs_after_merge"), 6))

    def test_only_the_window_of_previous_tickets_counts(self):
        rows = self.rows([1000] * 30 + [100] * ms.SPREAD_WINDOW + [1000])
        self.assertIn("quota_units", ms.flags(rows, len(rows) - 1))

    def test_tests_are_flagged_as_an_indicator(self):
        rows = self.rows([10.0] * 6 + [40.0], name="tests_cpu_s")
        self.assertTrue(ms.flags(rows, 6)["tests_cpu_s"]["indicator"])


class PeriodTest(unittest.TestCase):
    def test_without_a_start_the_whole_history_gets_its_spread_and_no_drift(self):
        summary = ms.period(rows([100, 110, 90, 105, 95, 100]), None)["quota_units"]
        self.assertEqual((summary["tickets"], summary["median"], summary["mad"]), (6, 100, 10))
        self.assertIsNone(summary["drift"])

    def test_a_period_median_beyond_drift_mads_of_the_window_before_drifts(self):
        history = rows([100, 110, 90, 105, 95, 100, 112, 115, 118])  # before: median 100, MAD 5 floored at 10
        drift = ms.period(history, DAY7)["quota_units"]["drift"]
        self.assertEqual((drift["before_median"], drift["before_mad"], drift["drifted"]), (100, 10, True))

    def test_a_period_median_within_drift_mads_does_not_drift(self):
        history = rows([100, 110, 90, 105, 95, 100, 108, 104, 110])
        self.assertFalse(ms.period(history, DAY7)["quota_units"]["drift"]["drifted"])

    def test_only_the_window_before_the_period_counts(self):
        history = rows([1000] * 30 + [100] * ms.SPREAD_WINDOW + [1000, 1000], name="sessions")
        for i, row in enumerate(history):
            row["merged"] = f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}T12:00:00Z"
        since = ms.merged_at(history[-3])
        drift = ms.period(history, since)["sessions"]["drift"]
        self.assertEqual(drift["before_median"], 100)
        self.assertTrue(drift["drifted"])

    def test_no_drift_below_the_minimum_history_before_the_period(self):
        history = rows([100, 100, 100, 500, 500])
        self.assertIsNone(ms.period(history, datetime(2026, 11, 4, tzinfo=timezone.utc))["quota_units"]["drift"])

    def test_values_outside_their_usual_spread_are_listed(self):
        history = rows([100, 110, 90, 105, 95, 100, 130, 200])
        self.assertEqual(ms.period(history, DAY7)["quota_units"]["outside"], ["7"])

    def test_a_measure_without_value_in_the_period_is_left_out(self):
        self.assertEqual(ms.period(rows([1, 2, 3]), datetime(2026, 12, 1, tzinfo=timezone.utc)), {})

    def test_the_period_starts_after_the_given_instant_whatever_its_offset(self):
        history = rows([100] * 6 + [200])
        since = datetime.fromisoformat("2026-11-07T12:30:00+01:00")  # 11:30 UTC: the ticket merged at 12:00 UTC is in
        self.assertEqual(ms.period(history, since)["quota_units"]["tickets"], 1)


if __name__ == "__main__":
    unittest.main()
