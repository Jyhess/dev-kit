#!/usr/bin/env python3
"""Refuse a push whose decision log breaks its layout or gets more than one decision. Run by the pre-push hook.

    python3 plugins/core/scripts/decision_log_check.py [--stdin-refs] [--log PATH]

At the pushed tip, every file of the log (`decision_log.py`) but its README is named after its decision's date and
choice and holds exactly one decision line: the reviewer and the periodic review read the decisions in file-name order.
Against its merge base with the default branch (`origin/HEAD`), a branch adds at most one decision (a ticket has
one at most, its contested disagreements folded into it; rewriting or settling one adds none), and no added
decision line is over `MAX_LINE` characters: a decision is its choice and its reason, and a longer line holds the
implementation, the flow or the history.

Nothing is checked without a default branch, or for a tag or a detached HEAD. With `--stdin-refs`, the pushed
branches are read from the pre-push hook's stdin; without it (a run by hand), the checked-out branch is checked.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import decision_log  # noqa: E402
import repository  # noqa: E402

BRANCH_PREFIX = "refs/heads/"
MAX_LINE = 250
MAX_ADDED = 1


def problems(base: decision_log.Log, tip: decision_log.Log) -> list[str]:
    """What the tip breaks, one message per problem."""
    found = [f"{name}: not named after its decision's date and choice, " + expected
             for name, expected in ((name, expected_name(tip, name)) for name in tip.misnamed())]
    found += [f"{name}: not exactly one decision line" for name in tip.not_one_decision()]
    new = decision_log.added(base, tip)
    if len(new) > MAX_ADDED:
        found.append(f"{len(new)} decisions added, {MAX_ADDED} at most per branch: keep the one a later agent would "
                     "most likely get wrong, or none")
    found += [f"over {MAX_LINE} characters: {line}" for line in new if len(line) > MAX_LINE]
    return found


def expected_name(log: decision_log.Log, name: str) -> str:
    """The name a misnamed file should have, as a hint."""
    lines = decision_log.decision_lines(log.files[name])
    return decision_log.file_name(lines[0], set()) if len(lines) == 1 else "<YYYY-MM-DD>-<slug>.md"


def branch_of(repo: Path, local_ref: str) -> str | None:
    """The branch a pushed local ref names (`HEAD` as the checked-out one); None for a tag or a detached HEAD."""
    if local_ref == "HEAD":
        local_ref = (repository.output(repo, "symbolic-ref", "-q", "HEAD") or "").strip()
    return local_ref if local_ref.startswith(BRANCH_PREFIX) else None


def check(repo: Path, default: str, ref: repository.PushedRef, path: str) -> list[str]:
    """The problems of the pushed ref's log."""
    if branch_of(repo, ref.local_ref) is None:
        return []
    base = (repository.output(repo, "merge-base", default, ref.local_sha) or "").strip()
    if not base:
        return []
    return problems(decision_log.at(repo, base, path), decision_log.at(repo, ref.local_sha, path))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--stdin-refs", action="store_true", help="read the pushed refs of the pre-push stdin")
    parser.add_argument("--log", default=decision_log.LOG,
                        help=f"the decision log folder, relative to the repository (default: {decision_log.LOG})")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    default = repository.default_branch(args.repo)
    if default is None:
        return 0
    if args.stdin_refs:
        refs = repository.pushed_refs(sys.stdin.read().splitlines())
    else:
        head = (repository.output(args.repo, "rev-parse", "HEAD") or "").strip()
        refs = [repository.PushedRef("HEAD", head, "", None)] if head else []
    found = [problem for ref in refs for problem in check(args.repo, default, ref, args.log)]
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    for problem in found:
        print(f"{args.log}: {problem}", file=sys.stderr)
    if found:
        print("a decision is a choice between declared components that a later agent would likely make otherwise "
              "(shared rules, Architecture review): most branches add none", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
