#!/usr/bin/env python3
"""Merge a pull request by itself, or label it "to review" when it changes how agents or checks work.

Run by .github/workflows/auto-merge.yml on every non-draft pull request opened or
updated, and again when the pull request's "Verify" workflow completes. Without GitHub
Actions, `python3 auto_merge.py <pr number>` (local mode) judges one pull request from a
clone: agents run the default branch's copy through dev-kit's plugins/core/scripts/merge_pr.py
after `gh pr create`. It reads the pull request's diff and description and:

- when the description fails the check of pr_description.py (same folder), exits non-zero
  with its errors, neither labelling nor merging; editing the description and running the
  decision again settles it; a structural change (structure.py) without an "Architecture
  changes" section fails it;
- when the pull request was opened by the repository owner from a branch of the
  repository itself and every changed file passes, fast-forwards the base branch to the
  pull request's head and deletes its branch once GitHub shows the pull request merged;
  the description's sections (manual checks, values, assumptions, limitations,
  architecture changes) never hold it: the user reads them later;
- otherwise adds "to review" and lists the reasons in the job summary. A pull request
  opened by anyone else, or from a fork, gets "to review" whatever its files: on a
  public repository anyone can open one, and the job holds a write token. The informational
  label "no ticket" never holds the merge.

When the repository has a .github/workflows/verify.yml, a pull request whose files all
pass is merged only once the latest Verify run of its head commit has succeeded: while
the run is missing or in progress the script waits for its completion event, and after
a failure it leaves the pull request open (the next push runs Verify again).

A file passes unless, added, changed or deleted:

- it is under .github/ or .githooks/, or it is an AGENTS.md or CLAUDE.md;
- it is agent instructions or configuration: a SKILL.md, a hooks/hooks.json, a
  .claude/settings*.json, or a file under a .claude-plugin/ folder;
- it is an existing test file and an added line switches a test off (SKIP_MARKER:
  unittest, pytest, NUnit, xUnit, JUnit, Rust and JavaScript skips, or a bare
  `return`, which the diff cannot tell from any other).

A pull request that already carries "to review" is never merged: add it to hold one.

The merge is a fast-forward, never a rebase by GitHub, which rewrites the commits: the base
branch gets exactly the head commits the checks ran on. A head that does not contain the
current base branch is not merged, and the script exits non-zero saying to rebase and push:
the push's checks then run on the tree the base branch will get. GitHub refuses the
fast-forward when the base branch moved after the check, so of two merges at once the
second is refused the same way.

Test files: a path under a `tests/` folder, or a file named `test_*`, `*_test.*`,
`*Test.cs`, `*Tests.cs` or `*.spec.*`. More patterns go in .github/auto-merge.json:
{"test_patterns": ["e2e/", "*.feature", "src/fixtures/*.json"]} — a pattern ending in
`/` is a folder name anywhere in the path, a pattern with a `/` is matched against the
whole path, any other against the file name.

The workflow runs on pull_request_target: this script and its configuration come from
the base branch, so a pull request cannot change the check that judges it, and the
pull request's code is never run.

The local mode reads the pull request with `gh api`, its diff and configuration at
origin's copy of the base branch, and never waits for Verify (the pre-push hook is the
check); it checks that the head contains origin's base branch before the fast-forward. It labels "to review" a pull request based on another branch than the default
one, whose scripts judged it. When the base branch has .github/workflows/auto-merge.yml,
it only checks the description: the workflow labels or merges.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

import pr_description
import structure
from pr_description import NO_TICKET
from structure import CONFIG, git, load_config, matches, test_patterns

TO_REVIEW = "to review"
# name: (color, description), created when missing. Only TO_REVIEW holds the merge.
LABELS = {
    TO_REVIEW: ("fbca04", "Needs a careful human review before merging"),
    NO_TICKET: ("ededed", "Pull request without a ticket"),
}
HOLD_LABELS = (TO_REVIEW,)
VERIFY_WORKFLOW = ".github/workflows/verify.yml"
AUTO_MERGE_WORKFLOW = ".github/workflows/auto-merge.yml"
ALWAYS_REVIEW_FOLDERS = (".github/", ".githooks/")
# GitHub marks a pull request merged shortly after its head lands on the base branch; its branch is deleted after.
MERGED_POLLS = 10
MERGED_POLL_SECONDS = 1.0
ALWAYS_REVIEW_NAMES = {"AGENTS.md", "CLAUDE.md"}
AGENT_CONFIG = ("SKILL.md", "*/SKILL.md", "hooks/hooks.json", "*/hooks/hooks.json",
                ".claude/settings*.json", "*/.claude/settings*.json", ".claude-plugin/*", "*/.claude-plugin/*")
SKIP_MARKER = re.compile(r"""
    \bunittest\.skip | \bSkipTest\b | \.skipTest\( | \bpytest\.(mark\.)?skip   # Python
  | \[\s*Ignore\b | \bSkip\s*=                                              # NUnit, xUnit
  | @Disabled\b | @Ignore\b                                                 # JUnit
  | \#\[ignore\b                                                             # Rust
  | \b(it|test|describe|context)\.skip\b | \bx(it|test|describe|context)\s*\(  # JavaScript
  | ^\s*return\s*;?\s*$                                                     # a test cut short
""", re.VERBOSE)


@dataclass
class FileChange:
    path: str
    status: str  # A, M, D or T, as given by git diff --name-status --no-renames
    added: list[str] = field(default_factory=list)  # the lines added by the diff


def is_test_file(path: str, patterns: list[str]) -> bool:
    return any(matches(path, p) for p in patterns)


def added_lines(diff: str) -> list[str]:
    """The lines added by a `git diff --unified=0` of one file."""
    lines, in_hunk = [], False
    for line in diff.splitlines():
        if line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            lines.append(line[1:])
    return lines


def file_reasons(change: FileChange, patterns: list[str]) -> list[str]:
    path = change.path
    name = path.rsplit("/", 1)[-1]
    if path.startswith(ALWAYS_REVIEW_FOLDERS) or path == CONFIG:
        return [f"{path}: CI, hooks or auto-merge configuration"]
    if name in ALWAYS_REVIEW_NAMES:
        return [f"{path}: agent instructions"]
    if any(fnmatchcase(path, pattern) for pattern in AGENT_CONFIG):
        return [f"{path}: agent instructions or configuration"]
    if change.status == "M" and is_test_file(path, patterns):
        skips = [line.strip() for line in change.added if SKIP_MARKER.search(line)]
        if skips:
            return [f"{path}: test skip marker added: {skips[0]}"]
    return []


def review_reasons(files: list[FileChange], config: dict) -> list[str]:
    """Why the changed files need a careful review; empty when they can be merged by themselves."""
    patterns = test_patterns(config)
    reasons = []
    for change in files:
        reasons += file_reasons(change, patterns)
    if not files:
        reasons.append("no changed file")
    return reasons


def origin_reasons(pr: dict, repo: str) -> list[str]:
    """Why the pull request's origin needs a review: an author other than the owner, or a fork."""
    owner = repo.split("/", 1)[0]
    author = (pr.get("user") or {}).get("login") or "unknown"
    head_repo = (pr["head"].get("repo") or {}).get("full_name")
    reasons = []
    if author.lower() != owner.lower():
        reasons.append(f"opened by {author}, not by the repository owner {owner}")
    if head_repo is None or head_repo.lower() != repo.lower():
        reasons.append(f"head branch in {head_repo or 'a deleted repository'}, not in {repo}")
    return reasons


def decide(pr: dict, repo: str, files: list[FileChange], description: pr_description.Description,
           config: dict) -> dict[str, list[str]]:
    """Labels to add, with their reasons; none of HOLD_LABELS means the pull request can be merged."""
    labels = {name: list(reasons) for name, reasons in description.labels.items()}
    reasons = origin_reasons(pr, repo) + review_reasons(files, config)
    if reasons:
        labels.setdefault(TO_REVIEW, []).extend(reasons)
    return labels


def changed_files(base: str, head: str, cwd: Path | None = None) -> list[FileChange]:
    """Files changed by head since its merge base with base."""
    files = []
    for status, path in structure.name_status(base, head, cwd):
        diff = git("diff", "--unified=0", "--no-renames", "--no-color", "--no-ext-diff", "--no-textconv",
                   f"{base}...{head}", "--", path, cwd=cwd)
        files.append(FileChange(path, status, added_lines(diff)))
    return files


def verify_state(runs: list[dict]) -> str:
    """State of the Verify runs of the head commit: "waiting", "success" or "failure"."""
    if not runs:
        return "waiting"
    latest = max(runs, key=lambda run: run["created_at"])
    if latest["status"] != "completed":
        return "waiting"
    return "success" if latest["conclusion"] == "success" else "failure"


def gh(*args: str) -> str | None:
    """Output of `gh api`, or None when it fails."""
    result = subprocess.run(["gh", "api", *args], capture_output=True, text=True, encoding="utf-8")
    if result.returncode != 0:
        print(f"gh api {' '.join(args)}: {result.stderr.strip()}", file=sys.stderr)
        return None
    return result.stdout


def gh_api(*args: str) -> bool:
    return gh(*args) is not None


def gh_json(*args: str):
    output = gh(*args)
    return None if output is None else json.loads(output)


def event_pull_request(event: dict, repo: str) -> dict | None:
    """The pull request to judge: the event's own, or the one a completed Verify run belongs to."""
    if "pull_request" in event:
        return event["pull_request"]
    run = event["workflow_run"]
    for ref in run.get("pull_requests") or []:
        if ref["head"]["sha"] == run["head_sha"]:
            pr = gh_json(f"repos/{repo}/pulls/{ref['number']}")
            if pr and pr["state"] == "open" and pr["head"]["sha"] == run["head_sha"]:
                return pr
    return None


def summary(text: str) -> None:
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as out:
            out.write(text + "\n")


def add_labels(repo: str, number: int, labels: dict[str, list[str]]) -> None:
    """Add the labels (created when missing) and list their reasons in the job summary."""
    if not labels:
        return
    for name in labels:
        color, description = LABELS[name]
        gh_api("-X", "POST", f"repos/{repo}/labels", "-f", f"name={name}",
               "-f", f"color={color}", "-f", f"description={description}")
    labelled = gh_api("-X", "POST", f"repos/{repo}/issues/{number}/labels",
                      *[arg for name in labels for arg in ("-f", f"labels[]={name}")])
    summary("".join(f"## {name.capitalize()}\n\n" + "".join(f"- {reason}\n" for reason in reasons) + "\n"
                    for name, reasons in labels.items()))
    if not labelled:
        sys.exit(f"could not add the labels {', '.join(labels)}")


def check_description(pr: dict, base: str, head: str, config: dict,
                      cwd: Path | None = None) -> pr_description.Description:
    """The description's check; exits non-zero, listing its errors, when it fails."""
    description = pr_description.check(pr.get("body") or "", structure.diff_signals(base, head, config, cwd))
    if description.errors:
        summary("## Not merged\n\nThe description fails the PR description check; editing it runs "
                "the decision again.\n\n" + "".join(f"- {error}\n" for error in description.errors))
        sys.exit("the pull request description fails its check")
    return description


def main() -> None:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    repo = os.environ["GITHUB_REPOSITORY"]
    pr = event_pull_request(event, repo)
    if pr is None:
        print("No open pull request at this commit: nothing to do.")
        return
    if pr.get("draft"):
        print("Draft pull request: nothing to do.")
        return
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    git("fetch", "--no-tags", "--quiet", "origin", f"+refs/pull/{pr['number']}/head")
    config = load_config(Path(CONFIG))
    description = check_description(pr, base, head, config)
    labels = decide(pr, repo, changed_files(base, head), description, config)
    settle(pr, repo, labels, wait_for_verify=Path(VERIFY_WORKFLOW).is_file())


def local_main(number: int, cwd: Path | None = None) -> None:
    """Judge the pull request from a clone of the repository: the agent's merge step, without GitHub Actions.

    Everything is read at origin's copy of the base branch, never in the working tree."""
    pr = gh_json(f"repos/{{owner}}/{{repo}}/pulls/{number}")
    if pr is None:
        sys.exit(f"could not read the pull request {number}")
    if pr["state"] != "open":
        sys.exit(f"the pull request {number} is {pr['state']}")
    if pr.get("draft"):
        print("Draft pull request: nothing to do.")
        return
    repo, base_ref = pr["base"]["repo"]["full_name"], pr["base"]["ref"]
    try:
        git("fetch", "--no-tags", "--quiet", "origin", f"+refs/heads/{base_ref}:refs/remotes/origin/{base_ref}",
            f"+refs/pull/{number}/head", cwd=cwd)
    except subprocess.CalledProcessError as error:
        sys.exit(f"git fetch failed: {error.stderr.strip()}")
    base, head = f"origin/{base_ref}", pr["head"]["sha"]
    config = structure.config_at(base, cwd)
    description = check_description(pr, base, head, config, cwd)
    if structure.exists_at(base, AUTO_MERGE_WORKFLOW, cwd):
        print(f"The description passes; {AUTO_MERGE_WORKFLOW} labels or merges the pull request.")
        return
    labels = decide(pr, repo, changed_files(base, head, cwd), description, config)
    default = pr["base"]["repo"]["default_branch"]
    if base_ref != default:
        labels.setdefault(TO_REVIEW, []).append(
            f"based on {base_ref}, not on the default branch {default} whose scripts judged it")
    settle(pr, repo, labels, wait_for_verify=False, up_to_date=contains(head, base, cwd))


def contains(head: str, base: str, cwd: Path | None = None) -> bool:
    """Whether head contains base: base is head or one of its ancestors."""
    result = subprocess.run(["git", "merge-base", "--is-ancestor", base, head], cwd=cwd, capture_output=True,
                            text=True, encoding="utf-8")
    if result.returncode > 1:
        sys.exit(f"git merge-base --is-ancestor {base} {head} failed: {result.stderr.strip()}")
    return result.returncode == 0


def rebase_and_push(base_ref: str) -> str:
    return (f"not merged: the head does not contain the current {base_ref}: rebase the branch on origin/{base_ref}, "
            "push it (its checks run on the tree that will land), then run the merge step again.")


def shown_merged(repo: str, number: int) -> bool:
    """Whether GitHub shows the pull request merged, waiting for it a few seconds."""
    for attempt in range(MERGED_POLLS):
        if attempt:
            time.sleep(MERGED_POLL_SECONDS)
        pr = gh_json(f"repos/{repo}/pulls/{number}")
        if pr and pr.get("merged"):
            return True
    return False


def settle(pr: dict, repo: str, labels: dict[str, list[str]], wait_for_verify: bool, up_to_date: bool = True) -> None:
    """Add the labels, then fast-forward the base branch to the head and delete the branch unless a label holds it.

    up_to_date is False when the head is known not to contain the base branch; GitHub refuses the fast-forward then
    anyway, the check only gives the reason before trying."""
    number, head, base_ref = pr["number"], pr["head"]["sha"], pr["base"]["ref"]
    add_labels(repo, number, labels)
    if any(name in labels for name in HOLD_LABELS):
        return
    held = [name for name in HOLD_LABELS if name in {label["name"] for label in pr.get("labels", [])}]
    if held:
        summary(f"## Not merged\n\nThe pull request carries the label {held[0]}.")
        return
    if wait_for_verify:
        runs = gh_json(f"repos/{repo}/actions/workflows/verify.yml/runs?head_sha={head}&event=pull_request")
        if runs is None:
            sys.exit("could not read the Verify runs")
        state = verify_state(runs.get("workflow_runs", []))
        if state == "waiting":
            summary("## Waiting for Verify\n\nNo changed file needs a review; "
                    "the pull request is merged once Verify passes.")
            return
        if state == "failure":
            summary("## Not merged\n\nVerify failed on the head commit; a new push runs it again.")
            return
    if not up_to_date or not gh_api("-X", "PATCH", f"repos/{repo}/git/refs/heads/{base_ref}", "-f", f"sha={head}",
                                    "-F", "force=false"):
        summary(f"## Not merged\n\n{rebase_and_push(base_ref)}")
        sys.exit(rebase_and_push(base_ref))
    if not shown_merged(repo, number):
        sys.exit(f"{base_ref} was fast-forwarded to the head, but GitHub does not show the pull request {number} "
                 "merged: its branch is kept")
    summary("## Merged\n\nNo changed file needs a review.")
    branch = pr["head"]["ref"]
    if pr["head"]["repo"] and pr["head"]["repo"]["full_name"] == repo:
        # GitHub may already have deleted it (delete_branch_on_merge): only a branch still there is a failure.
        if not gh_api("-X", "DELETE", f"repos/{repo}/git/refs/heads/{branch}") and branch_exists(repo, branch):
            sys.exit(f"merged, but the branch {branch} could not be deleted")


def branch_exists(repo: str, branch: str) -> bool:
    """Whether the branch is on GitHub; exits when GitHub cannot tell (network, authentication)."""
    result = subprocess.run(["gh", "api", f"repos/{repo}/branches/{branch}"], capture_output=True, text=True,
                            encoding="utf-8")
    if result.returncode == 0:
        return True
    if "HTTP 404" in result.stderr:
        return False
    sys.exit(f"could not read the branch {branch}: {result.stderr.strip()}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        local_main(int(sys.argv[1]))
    else:
        main()
