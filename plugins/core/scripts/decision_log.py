#!/usr/bin/env python3
"""The decision log of a project: its path and its decision lines, read by the scripts that use it.

One line per decision, starting with `- `; the other lines (title, introduction) are not decisions.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repository  # noqa: E402

LOG = "docs/architecture/decisions.md"
DECISION_PREFIX = "- "


def decision_lines(text: str) -> list[str]:
    """The decision lines of a log's text, trailing spaces removed."""
    return [line.rstrip() for line in text.splitlines() if line.startswith(DECISION_PREFIX)]


def decision_lines_at(repo: Path, ref: str, path: str = LOG) -> list[str]:
    """The decision lines of the log at `ref`; none when the log is missing there."""
    try:
        return decision_lines(repository.run(repo, "show", f"{ref}:{path}", check=True).stdout)
    except subprocess.CalledProcessError:
        return []
