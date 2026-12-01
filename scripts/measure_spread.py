#!/usr/bin/env python3
"""The usual spread of the per-ticket measures: which values are unusual, to be understood, never a target.

Pure statistics over the rows of the measures history (docs/ticket-measures.md); ticket_measures.py
collects the rows and prints the reports.
"""

from __future__ import annotations

MEASURES = ("quota_units", "quota_units_per_point", "user_interventions", "sessions", "review_rounds",
            "fix_pushes", "rebases", "bugs_after_merge", "tests_cpu_s", "tests")
INDICATORS = {"tests_cpu_s", "tests", "rebases"}  # never an alarm alone

SPREAD_WINDOW = 20      # previous tickets the usual spread is computed on
SPREAD_MADS = 3         # a value farther than this many MADs from the median is outside the usual spread
MIN_HISTORY = 5         # below this many previous values, no flag
SPREAD_FLOOR = 0.1      # the MAD counts as at least this share of the median: a constant history flags no small change


def median(values: list[float]) -> float:
    s = sorted(values)
    mid = len(s) // 2
    return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def spread(values: list[float]) -> tuple[float, float] | None:
    """(median, MAD floored at SPREAD_FLOOR of the median) of the values; None below MIN_HISTORY values."""
    if len(values) < MIN_HISTORY:
        return None
    m = median(values)
    return m, max(median([abs(v - m) for v in values]), SPREAD_FLOOR * abs(m))


def flags(rows: list[dict], index: int) -> dict[str, dict]:
    """The measures of `rows[index]` outside the usual spread of the SPREAD_WINDOW rows merged before it."""
    row = rows[index]
    out = {}
    for name in MEASURES:
        value = row.get(name)
        if value is None:
            continue
        past = [r[name] for r in rows[max(0, index - SPREAD_WINDOW):index] if r.get(name) is not None]
        usual = spread(past)
        if usual is None:
            continue
        m, mad = usual
        low, high = m - SPREAD_MADS * mad, m + SPREAD_MADS * mad
        if not low <= value <= high:
            out[name] = {"value": value, "median": m, "low": low, "high": high, "indicator": name in INDICATORS}
    return out
