#!/usr/bin/env python3
"""The one way dev-kit's scripts call GitHub: `gh` in a repository, its JSON output, with no prompt and a timeout."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

GH_TIMEOUT_S = 120  # a network stall fails instead of hanging the caller


def gh(repo: Path, *args: str) -> object:
    """The JSON output of `gh <args>` run in `repo`; RuntimeError when it fails."""
    try:
        result = subprocess.run(["gh", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8",
                                stdin=subprocess.DEVNULL, timeout=GH_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"gh {' '.join(args[:3])}: no answer after {GH_TIMEOUT_S} s") from exc
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {result.stderr.strip()}")
    return json.loads(result.stdout or "null")
