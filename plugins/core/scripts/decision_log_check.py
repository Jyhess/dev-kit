#!/usr/bin/env python3
"""Refuse a push whose decision log gets a line too long or a line the branch removed. Run by the pre-push hook.

    python3 plugins/core/scripts/decision_log_check.py [--stdin-refs] [--log PATH]

The log merges with git's `union` driver, which keeps the lines of both sides of a conflicting hunk: rebasing a
branch that removed or rewrote a line onto new default-branch commits next to it brings the line back silently,
and the rebased commits no longer show the removal. So the removed lines are read from the branch's earlier
versions: the tips in the local branch's reflog, newest first, then the remote tip the push replaces. An earlier
version on another merge base with the default branch (`origin/HEAD`) removed the decision lines its merge base
had and it has not; the push fails when the pushed tip has one of them again (counted, for duplicate lines). An
earlier version on the same merge base is skipped: without new default-branch commits, `union` brings nothing
back. The walk stops at a tip of the default branch itself (the branch created or reset there): the versions
before it belong to abandoned work.

A decision line the branch adds (one its merge base does not have) is refused over `MAX_LINE` characters: a
decision is its choice and its reason, and a longer line holds the implementation, the flow or the history.

A line removed on purpose cannot come back unchanged after a rebase: to keep it, re-add it rewritten (a settled
line loses its `contested` part). Nothing is checked without a default branch, or for a detached HEAD; a branch
rebased in another clone is seen only through the remote tip it replaces.

With `--stdin-refs`, the pushed branches are read from the pre-push hook's stdin; without it (a run by hand), the
checked-out branch is checked.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import decision_log  # noqa: E402
import repository  # noqa: E402

BRANCH_PREFIX = "refs/heads/"
MAX_LINE = 250


@dataclass(frozen=True)
class Version:
    """A tip of the branch: its merge base with the default branch, and the log's decision lines at both."""
    tip: str
    base: str
    base_lines: list[str]
    lines: list[str]


def restored(tip: Version, earlier: list[Version]) -> list[str]:
    """The tip's decision lines that an earlier version on another base had removed, in the tip's order.

    `earlier` is newest first; the walk stops at a version that is a tip of the default branch."""
    tip_count = Counter(tip.lines)
    back: Counter[str] = Counter()
    for version in earlier:
        if version.tip == version.base:
            break
        if version.base == tip.base:
            continue
        kept = Counter(version.lines)
        removed = Counter(version.base_lines) - kept
        back |= Counter({line: min(count, tip_count[line] - kept[line]) for line, count in removed.items()})
    back = +back
    found = []
    for line in tip.lines:
        if back[line]:
            back[line] -= 1
            found.append(line)
    return found


def too_long(tip: Version) -> list[str]:
    """The decision lines the tip adds to its merge base that are over `MAX_LINE` characters, in the tip's order."""
    added = Counter(tip.lines) - Counter(tip.base_lines)
    found = []
    for line in tip.lines:
        if added[line]:
            added[line] -= 1
            if len(line) > MAX_LINE:
                found.append(line)
    return found


def branch_of(repo: Path, local_ref: str) -> str | None:
    """The branch a pushed local ref names (`HEAD` as the checked-out one); None for a tag or a detached HEAD."""
    if local_ref == "HEAD":
        local_ref = (repository.output(repo, "symbolic-ref", "-q", "HEAD") or "").strip()
    return local_ref if local_ref.startswith(BRANCH_PREFIX) else None


def earlier_tips(repo: Path, branch: str, remote_sha: str | None) -> list[str]:
    """The branch's reflog tips, newest first, then the replaced remote tip when this clone has it."""
    tips = (repository.output(repo, "reflog", "show", "--format=%H", branch, "--") or "").split()
    if remote_sha and repository.output(repo, "cat-file", "-e", f"{remote_sha}^{{commit}}") is not None:
        tips.append(remote_sha)
    return list(dict.fromkeys(tips))


def versions(repo: Path, default: str, tips: list[str], path: str) -> dict[str, Version]:
    """The version of each tip that has a merge base with the default branch, the log read in one git call."""
    bases = {}
    for tip in tips:
        base = repository.output(repo, "merge-base", default, tip)
        if base:
            bases[tip] = base.strip()
    texts = repository.blobs(repo, list(dict.fromkeys(f"{sha}:{path}" for pair in bases.items() for sha in pair)))
    def lines(sha: str) -> list[str]:
        return decision_log.decision_lines(texts[f"{sha}:{path}"] or "")
    return {tip: Version(tip, base, lines(base), lines(tip)) for tip, base in bases.items()}


def check(repo: Path, default: str, ref: repository.PushedRef, path: str) -> tuple[list[str], list[str]]:
    """The decision lines the pushed ref brings back, and those it adds over `MAX_LINE` characters."""
    branch = branch_of(repo, ref.local_ref)
    if branch is None:
        return [], []
    found = versions(repo, default, [ref.local_sha, *earlier_tips(repo, branch, ref.remote_sha)], path)
    tip = found.pop(ref.local_sha, None)
    return (restored(tip, list(found.values())), too_long(tip)) if tip else ([], [])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--stdin-refs", action="store_true", help="read the pushed refs of the pre-push stdin")
    parser.add_argument("--log", default=decision_log.LOG,
                        help=f"the decision log, relative to the repository (default: {decision_log.LOG})")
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
    results = [check(args.repo, default, ref, args.log) for ref in refs]
    back = [line for found, _ in results for line in found]
    long = [line for _, found in results for line in found]
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    for line in back:
        print(f"{args.log}: {line}", file=sys.stderr)
    if back:
        print(f"these lines of {args.log} were removed by an earlier version of the branch and brought back by a "
              "rebase (union merge): remove them again; to keep one on purpose, re-add it rewritten", file=sys.stderr)
    for line in long:
        print(f"{args.log}: {line}", file=sys.stderr)
    if long:
        print(f"these lines the branch adds to {args.log} are over {MAX_LINE} characters: keep the choice and its "
              "reason; the implementation and the flow go to a design document, the rest to the PR", file=sys.stderr)
    return 1 if back or long else 0


if __name__ == "__main__":
    sys.exit(main())
