#!/usr/bin/env python3
"""The usual spread of the per-ticket measures: which values are unusual, to be understood, never a target.

Pure statistics over the rows of the measures history (docs/ticket-measures.md); ticket_measures.py
collects the rows and prints the reports.
"""

from __future__ import annotations

from datetime import datetime

MEASURES = ("quota_units", "quota_units_per_point", "user_interventions", "sessions", "review_rounds",
            "fix_pushes", "rebases", "bugs_after_merge", "tests_cpu_s", "tests")
INDICATORS = {"tests_cpu_s", "tests", "rebases"}  # never an alarm alone
# bugs_after_merge is left out: it is the quality measure, a single bug is flagged
COUNTS = {"user_interventions", "sessions", "review_rounds", "fix_pushes", "rebases", "tests"}

SPREAD_WINDOW = 20      # previous tickets the usual spread is computed on
SPREAD_MADS = 3         # a value farther than this many MADs from the median is outside the usual spread
MIN_HISTORY = 5         # below this many previous values, no flag
SPREAD_FLOOR = 0.1      # the MAD counts as at least this share of the median: a constant history flags no small change
COUNT_BAND = 1          # the usual spread of a count is at least median ± this many events: one event against a median of 0 is not flagged, two are
DRIFT_MADS = 1          # a period median farther than this many MADs from the one before drifts


def median(values: list[float]) -> float:
    s = sorted(values)
    mid = len(s) // 2
    return s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2


def mad(name: str, values: list[float], m: float) -> float:
    """The median absolute deviation of the values of measure `name` from their median `m`, floored at SPREAD_FLOOR
    of `m`, and at COUNT_BAND / SPREAD_MADS for a count."""
    floor = COUNT_BAND / SPREAD_MADS if name in COUNTS else 0
    return max(median([abs(v - m) for v in values]), SPREAD_FLOOR * abs(m), floor)


def spread(name: str, values: list[float]) -> tuple[float, float] | None:
    """(median, floored MAD) of the values of measure `name`; None below MIN_HISTORY values."""
    if len(values) < MIN_HISTORY:
        return None
    m = median(values)
    return m, mad(name, values, m)


def flags(rows: list[dict], index: int) -> dict[str, dict]:
    """The measures of `rows[index]` outside the usual spread of the SPREAD_WINDOW rows merged before it."""
    row = rows[index]
    out = {}
    for name in MEASURES:
        value = row.get(name)
        if value is None:
            continue
        past = [r[name] for r in rows[max(0, index - SPREAD_WINDOW):index] if r.get(name) is not None]
        usual = spread(name, past)
        if usual is None:
            continue
        m, mad = usual
        low, high = m - SPREAD_MADS * mad, m + SPREAD_MADS * mad
        if not low <= value <= high:
            out[name] = {"value": value, "median": m, "low": low, "high": high, "indicator": name in INDICATORS}
    return out


def merged_at(row: dict) -> datetime:
    return datetime.fromisoformat(row["merged"].replace("Z", "+00:00"))


def period(rows: list[dict], since: datetime | None) -> dict[str, dict]:
    """Per measure, over the rows merged after `since` (all rows without it): their count, median and MAD, the
    tickets outside their usual spread, and the drift of their median against the SPREAD_WINDOW rows merged before
    (None without `since` or below MIN_HISTORY of them). A measure without value in the period is left out."""
    rows = sorted(rows, key=merged_at)
    start = next((i for i, r in enumerate(rows) if since is None or merged_at(r) > since), len(rows))
    out = {}
    for name in MEASURES:
        values = [r[name] for r in rows[start:] if r.get(name) is not None]
        if not values:
            continue
        m = median(values)
        before = spread(name, [r[name] for r in rows[:start] if r.get(name) is not None][-SPREAD_WINDOW:])
        drift = None
        if since is not None and before is not None:
            drift = {"before_median": before[0], "before_mad": before[1],
                     "drifted": abs(m - before[0]) > DRIFT_MADS * before[1]}
        out[name] = {"tickets": len(values), "median": m,
                     "mad": mad(name, values, m),
                     "outside": [rows[i]["ticket"] for i in range(start, len(rows)) if name in flags(rows, i)],
                     "drift": drift, "indicator": name in INDICATORS}
    return out
