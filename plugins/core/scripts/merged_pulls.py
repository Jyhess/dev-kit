#!/usr/bin/env python3
"""The pull requests merged since a date, read with `gh`, and the items of a section of their descriptions.

Shared by the scripts that gather what merged pull requests left for the user to read later
(periodic_review.py, manual_validation.py); the sections are those of the PR template (pr_description.py).
"""

from __future__ import annotations

import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "templates" / "github-scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import github_api  # noqa: E402
from pr_description import COMMENT, sections  # noqa: E402

PR_LIMIT = 1000  # merged pull requests read when the period is the whole history
ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?(.*\S)")


class GitHub:
    def __init__(self, repo: Path):
        self.repo = repo

    def merged_prs(self, since: datetime | None) -> list[dict]:
        search = ["--search", f"merged:>={since.date().isoformat()}"] if since else []
        return github_api.gh(self.repo, "pr", "list", "--state", "merged", "--limit", str(PR_LIMIT),
                             "--json", "number,url,mergedAt,body", *search)


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def merged_after(prs: list[dict], since: datetime | None) -> list[dict]:
    """The pull requests merged after `since` (all without it), by merge date."""
    return [p for p in sorted(prs, key=lambda p: p["mergedAt"]) if not since or utc(p["mergedAt"]) > since]


def section_text(pull: dict, title: str) -> str:
    """The section `title` of the pull request's description, comments removed; empty when missing."""
    return sections(COMMENT.sub("", (pull.get("body") or "").replace("\r\n", "\n"))).get(title, "")


def section_items(prs: list[dict], since: datetime | None, title: str) -> list[dict]:
    """The `- ` items of section `title` of the pull requests merged after `since` (all without it), by merge date."""
    found = []
    for pull in merged_after(prs, since):
        items = [line[2:].strip() for line in section_text(pull, title).splitlines() if line.startswith("- ")]
        if items:
            found.append({"pr": pull["number"], "url": pull["url"], "items": items})
    return found


def entries(text: str) -> list[str]:
    """The list items of a section (`-`, `*`, `+` or numbered, checkboxes stripped); without any, its whole text."""
    items = [match.group(1) for match in map(ITEM.match, text.splitlines()) if match]
    return items or ([text.strip()] if text.strip() else [])


def section_texts(prs: list[dict], since: datetime | None, title: str) -> list[dict]:
    """The whole section `title` of the pull requests merged after `since` that have it, by merge date."""
    found = []
    for pull in merged_after(prs, since):
        text = section_text(pull, title)
        if text:
            found.append({"pr": pull["number"], "url": pull["url"], "text": text})
    return found
