#!/usr/bin/env python3
"""Gather the facts of a periodic review (skill core:periodic-review), run in the reviewed project.

    python3 periodic_review.py collect [--repo .] [--decisions docs/architecture/decisions.md]
    python3 periodic_review.py deferred < comment.md

`collect` prints as JSON the period and what was added in it: the period starts at
the commit of the latest `review/<YYYY-MM-DD>` tag (`since`, in UTC; no tag: the
whole history, `since` null), and the tag to create today; the decision-log lines
added since the tag, contested ones first; the `## Candidate criteria` items of the
pull requests merged since then, read with `gh`.

`pr_limit_reached`: PR_LIMIT pull requests were read, older ones may be missing.

`deferred` reads a previous report's decision comment on stdin and prints its
deferred decisions; `check` fails on a line of it that looks like a decision but
breaks the format, so that no deferred decision is lost. The comment holds one line per decision,
`- <answer> | <kind> | <subject>`: answer `keep`, `undo <ticket>`, `ticket <ticket>`,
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
import github_api  # noqa: E402
from pr_description import CANDIDATES, COMMENT, sections  # noqa: E402

TAG_PREFIX = "review/"
DECISIONS = "docs/architecture/decisions.md"
CONTESTED = "— contested:"
PR_LIMIT = 1000  # merged pull requests read when the period is the whole history
DECISION_LINE = re.compile(r"^- (keep|undo \S+|ticket \S+|drop: [^|]+|defer) \| "
                           r"(architecture|decision|measure|candidate) \| (.+)$")
LOOKS_LIKE_DECISION = re.compile(r"^- .*\|")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout


class GitHub:
    def __init__(self, repo: Path):
        self.repo = repo

    def merged_prs(self, since: datetime | None) -> list[dict]:
        search = ["--search", f"merged:>={since.date().isoformat()}"] if since else []
        return github_api.gh(self.repo, "pr", "list", "--state", "merged", "--limit", str(PR_LIMIT),
                             "--json", "number,url,mergedAt,body", *search)


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc)


def previous_tag(repo: Path) -> str | None:
    tags = git(repo, "tag", "--list", TAG_PREFIX + "*", "--sort=-refname").split()
    return tags[0] if tags else None


def added_decisions(repo: Path, tag: str | None, path: str) -> list[dict]:
    """The decision lines at HEAD that the tag's commit did not have (all without tag), contested first; a line
    whose `contested` part was removed is not added."""
    def lines(ref: str) -> list[str]:
        try:
            text = git(repo, "show", f"{ref}:{path}")
        except subprocess.CalledProcessError:
            return []
        return [line[2:].strip() for line in text.splitlines() if line.startswith("- ")]
    def choice(line: str) -> str:  # a contested line settled by a review is not a new decision
        return line.split(CONTESTED)[0].strip()
    before = {choice(line) for line in lines(tag)} if tag else set()
    added = [{"line": line, "contested": CONTESTED in line} for line in lines("HEAD") if choice(line) not in before]
    return sorted(added, key=lambda d: not d["contested"])


def candidate_criteria(prs: list[dict], since: datetime | None) -> list[dict]:
    """The `## Candidate criteria` items of the pull requests merged after `since` (all without it)."""
    found = []
    for pull in sorted(prs, key=lambda p: p["mergedAt"]):
        if since and utc(pull["mergedAt"]) <= since:
            continue
        section = sections(COMMENT.sub("", (pull.get("body") or "").replace("\r\n", "\n"))).get(CANDIDATES, "")
        criteria = [line[2:].strip() for line in section.splitlines() if line.startswith("- ")]
        if criteria:
            found.append({"pr": pull["number"], "url": pull["url"], "criteria": criteria})
    return found


def collect(repo: Path, decisions: str, github, now: datetime) -> dict:
    tag = previous_tag(repo)
    since = utc(git(repo, "log", "-1", "--format=%cI", tag).strip()) if tag else None
    today = TAG_PREFIX + now.astimezone().date().isoformat()
    prs = github.merged_prs(since)
    return {"previous_tag": tag, "since": since.isoformat() if since else None, "tag": today,
            "tag_exists": bool(git(repo, "tag", "--list", today).strip()),
            "decisions": added_decisions(repo, tag, decisions),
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
    col.add_argument("--decisions", default=DECISIONS, help="the decision log, relative to the repository")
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
        facts = collect(args.repo, args.decisions, GitHub(args.repo), datetime.now(timezone.utc))
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
    print(json.dumps(facts, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
