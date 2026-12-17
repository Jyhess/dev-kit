#!/usr/bin/env python3
"""Gather what a manual validation session (skill core:manual-validation) asks the user, run in the project.

    python3 manual_validation.py collect [--repo .]
    python3 manual_validation.py check < answers.md

`collect` prints as JSON the period and what the pull requests merged in it left for
the user: the period starts at the commit of the latest `validation/<YYYY-MM-DD>` tag
(`since`, in UTC; no tag: the whole history, `since` null); `tag` is the tag to create
today, on `commit`, the HEAD read. `items`: the `## Manual checks` items and the other
lines holding a `[manual]` / `[manuel]` marker (kind `manual`), the `## Values to
validate` (`value`), `## Assumptions` (`assumption`) and `## Known limitations`
(`limitation`) items, each on one line; a section without list items is one item.
`deferred`: the items the previous session deferred, read from its tag's message.
`pr_limit_reached`: older pull requests may be missing.

The session's answers, the message of its annotated tag, hold one line per item,
`- <answer> | <kind> | <pull request URL> | <item>`, the answer one of ANSWERS for its
kind, or `defer`; an answer that asks for a ticket gives its link, or the reason why
none was created. Other lines are free text. `check` fails on a line that looks like an
answer but breaks the format, so that no deferred item is lost.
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
from merged_pulls import PR_LIMIT, GitHub, merged_after, section_text  # noqa: E402
from pr_description import ASSUMPTIONS, ITEM, LIMITATIONS, MANUAL_CHECKS, VALUES, entries, manual_lines  # noqa: E402

TAG_PREFIX = "validation/"
SECTIONS = {"value": VALUES, "assumption": ASSUMPTIONS, "limitation": LIMITATIONS}
# kind: (the answer that settles it, the answer that asks for a ticket); `defer` brings it back next time.
ANSWERS = {"manual": ("ok", "ko"), "value": ("confirm", "change"), "assumption": ("confirm", "reject"),
           "limitation": ("accept", "ticket")}
DEFER = "defer"
ANSWER_LINE = re.compile(r"^- (\w+)((?: [^|]*?)?) \| (\w+) \| (\S+) \| (.+)$")
LOOKS_LIKE_ANSWER = re.compile(r"^- .*\|")


def one_line(text: str) -> str:
    return " ".join(text.split())


def manual_items(pull: dict) -> list[str]:
    """The Manual checks items, then the [manual] lines found elsewhere in the description."""
    listed = [one_line(item) for item in entries(section_text(pull, MANUAL_CHECKS))]
    for line in manual_lines(pull.get("body") or ""):
        match = ITEM.match(line)
        item = one_line(match.group(1) if match else line)
        if item not in listed:
            listed.append(item)
    return listed


def pull_items(pull: dict) -> list[dict]:
    found = [("manual", item) for item in manual_items(pull)]
    for kind, title in SECTIONS.items():
        found += [(kind, one_line(item)) for item in entries(section_text(pull, title))]
    return [{"kind": kind, "pr": pull["number"], "url": pull["url"], "item": item} for kind, item in found]


def answer(line: str) -> dict | None:
    """The answer line's fields, None when the line breaks the format."""
    match = ANSWER_LINE.match(line.strip())
    if not match:
        return None
    word, detail, kind, url, item = match.groups()
    if kind not in ANSWERS:
        return None
    settles, ticket = ANSWERS[kind]
    if (word in (settles, DEFER) and detail) or (word == ticket and not detail.strip()) \
            or word not in (settles, ticket, DEFER):
        return None
    return {"answer": word, "detail": detail.strip(), "kind": kind, "url": url, "item": item.strip()}


def malformed(text: str) -> list[str]:
    """The lines that look like an answer (`- … | …`) but break the answer format."""
    return [line for line in text.splitlines() if LOOKS_LIKE_ANSWER.match(line.strip()) and answer(line) is None]


def deferred(text: str) -> list[dict]:
    found = [answer(line) for line in text.splitlines()]
    return [{"kind": a["kind"], "url": a["url"], "item": a["item"]} for a in found if a and a["answer"] == DEFER]


def tag_message(repo: Path, tag: str) -> str:
    """The message of an annotated tag; empty for a lightweight one."""
    kind, _, message = repository.run(repo, "for-each-ref", "--format=%(objecttype)%00%(contents)",
                                      f"refs/tags/{tag}", check=True).stdout.partition("\0")
    return message if kind == "tag" else ""


def collect(repo: Path, github, now: datetime) -> dict:
    tag, since = repository.latest_tag(repo, TAG_PREFIX) or (None, None)
    today = TAG_PREFIX + now.astimezone().date().isoformat()
    head = repository.run(repo, "rev-parse", "HEAD", check=True).stdout.strip()
    prs = github.merged_prs(since)
    return {"previous_tag": tag, "since": since.isoformat() if since else None, "tag": today, "commit": head,
            "tag_exists": repository.tag_exists(repo, today),
            "items": [item for pull in merged_after(prs, since) for item in pull_items(pull)],
            "deferred": deferred(tag_message(repo, tag)) if tag else [],
            "pr_limit_reached": len(prs) >= PR_LIMIT}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    col = sub.add_parser("collect", help="the period and the items left for the user, as JSON")
    col.add_argument("--repo", type=Path, default=Path.cwd())
    sub.add_parser("check", help="fail on a line of the answers read on stdin that breaks the format")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "check":
        bad = malformed(sys.stdin.read())
        for line in bad:
            print(f"not an answer line (- <answer> | <kind> | <pull request URL> | <item>): {line}", file=sys.stderr)
        return 1 if bad else 0
    try:
        facts = collect(args.repo, GitHub(args.repo), datetime.now(timezone.utc))
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
    print(json.dumps(facts, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
