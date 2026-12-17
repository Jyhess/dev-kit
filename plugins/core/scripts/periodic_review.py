#!/usr/bin/env python3
"""Gather the facts of a periodic review (skill core:periodic-review), run in the reviewed project.

    python3 periodic_review.py collect [--repo .]
    python3 periodic_review.py deferred < comment.md

`collect` prints as JSON the period and what was added in it: the period starts at
the commit of the latest `review/<YYYY-MM-DD>` tag (`since`, in UTC; no tag: the
whole history, `since` null), and the tag to create today; the `## Decisions to review`
and `## Candidate criteria` items and the `## Architecture changes` sections of the pull
requests merged since then, read with `gh`; and the structural changes of the period
(`structural_changes`, from the PR check's structure.py; null at the first review),
which no pull request holds for a human review any more.

`pr_limit_reached`: PR_LIMIT pull requests were read, older ones may be missing.

`deferred` reads a previous report's decision comment on stdin and prints its
deferred decisions; `check` fails on a line of it that looks like a decision but
breaks the format, so that no deferred decision is lost. The comment holds one line per decision,
`- <answer> | <kind> | <subject>`: answer `accept`, `ticket <ticket>`, `rule <ticket>`,
`drop: <reason>` or `defer`; kind `architecture`, `decision`, `measure` or
`candidate`. Other lines are free text.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "templates" / "github-scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import repository  # noqa: E402
import structure  # noqa: E402
from merged_pulls import PR_LIMIT, GitHub, section_items, section_texts  # noqa: E402
from pr_description import ARCHITECTURE, CANDIDATES, DECISIONS  # noqa: E402

TAG_PREFIX = "review/"
DECISION_LINE = re.compile(r"^- (accept|ticket \S+|rule \S+|drop: [^|]+|defer) \| "
                           r"(architecture|decision|measure|candidate) \| (.+)$")
CONTESTED = "contested"  # marks a disagreement left after the dialogue (agent architecture-reviewer)
LOOKS_LIKE_DECISION = re.compile(r"^- .*\|")


def candidate_criteria(prs: list[dict], since: datetime | None) -> list[dict]:
    """The `## Candidate criteria` items of the pull requests merged after `since`."""
    return [{"pr": f["pr"], "url": f["url"], "criteria": f["items"]} for f in section_items(prs, since, CANDIDATES)]


def decisions_to_review(prs: list[dict], since: datetime | None) -> list[dict]:
    """The `## Decisions to review` items of the pull requests merged after `since`, contested ones first."""
    found = [{"line": line, "contested": CONTESTED in line, "pr": f["pr"], "url": f["url"]}
             for f in section_items(prs, since, DECISIONS) for line in f["items"]]
    return sorted(found, key=lambda d: not d["contested"])


def structural_changes(repo: Path, tag: str | None) -> list[str] | None:
    """The structural changes of HEAD since the tag, as the PR check words them; None without a tag."""
    if tag is None:
        return None
    config = structure.load_config(repo / structure.CONFIG)
    return [str(signal) for signal in structure.diff_signals(tag, "HEAD", config, cwd=repo)]


def collect(repo: Path, github, now: datetime) -> dict:
    tag, since = repository.latest_tag(repo, TAG_PREFIX) or (None, None)
    today = TAG_PREFIX + now.astimezone().date().isoformat()
    prs = github.merged_prs(since)
    return {"previous_tag": tag, "since": since.isoformat() if since else None, "tag": today,
            "tag_exists": repository.tag_exists(repo, today),
            "decisions": decisions_to_review(prs, since),
            "architecture_changes": section_texts(prs, since, ARCHITECTURE),
            "structural_changes": structural_changes(repo, tag),
            "candidate_criteria": candidate_criteria(prs, since), "pr_limit_reached": len(prs) >= PR_LIMIT}


def deferred(comment: str) -> list[dict]:
    out = []
    for line in comment.splitlines():
        match = DECISION_LINE.match(line.strip())
        if match and match.group(1) == "defer":
            out.append({"kind": match.group(2), "subject": match.group(3).strip()})
    return out


def malformed(comment: str) -> list[str]:
    """The lines that look like a decision (`- … | …`) but do not follow the decision format."""
    return [line for line in comment.splitlines()
            if LOOKS_LIKE_DECISION.match(line.strip()) and not DECISION_LINE.match(line.strip())]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    col = sub.add_parser("collect", help="the period and what was added in it, as JSON")
    col.add_argument("--repo", type=Path, default=Path.cwd())
    sub.add_parser("deferred", help="the deferred decisions of a decision comment read on stdin, as JSON")
    sub.add_parser("check", help="fail on a line of the decision comment read on stdin that breaks the format")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "check":
        bad = malformed(sys.stdin.read())
        for line in bad:
            print(f"not a decision line (- <answer> | <kind> | <subject>): {line}", file=sys.stderr)
        return 1 if bad else 0
    if args.command == "deferred":
        print(json.dumps(deferred(sys.stdin.read()), indent=1, ensure_ascii=False))
        return 0
    try:
        facts = collect(args.repo, GitHub(args.repo), datetime.now(timezone.utc))
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
    print(json.dumps(facts, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
