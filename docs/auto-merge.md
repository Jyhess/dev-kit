# Auto-merge of pull requests

The user does not read every pull request. Auto-merge merges by itself every pull request of the repository's owner whose checks pass, and labels `to review` only those that change how the agents or the checks work. What a pull request leaves for the user to judge waits in its description: manual checks, values, assumptions and limitations for a manual validation session (`core:manual-validation`), architecture changes and decisions for the periodic review (`core:periodic-review`).

## Local mode

A project without GitHub Actions (`project-init` answer `"auto_merge": "local"`) has the scripts but no workflow. After `gh pr create`, the agent runs the merge step from the project's clone (shared rules, Git):

```bash
python3 <dev-kit>/plugins/core/scripts/merge_pr.py <pr number>
```

It copies the `.github/scripts/*.py` of origin's default branch into a temporary folder and runs that `auto_merge.py <pr number>`: a branch cannot change the check that judges it. The script reads the pull request with `gh api`, and its diff and `.github/auto-merge.json` at origin's copy of the base branch, never in the working tree; then it decides as the workflow does, below. A failing description exits non-zero with its reasons: the agent fixes the description (`gh pr edit`) and runs the step again. It does not wait for `Verify`: the pre-push hook is the check. Two cases differ from the workflow:

- a pull request based on another branch than the default one → `to review`, since the default branch's scripts judged it;
- a base branch that has `.github/workflows/auto-merge.yml` (dev-kit's own) → the step only checks the description and leaves the label or merge to the workflow, so that both do not act.

A default branch without `.github/scripts/auto_merge.py` (no auto-merge) makes the step do nothing.

## What it does

On every non-draft pull request opened, reopened, updated, marked ready or edited, and whenever its `Verify` workflow completes, the script `.github/scripts/auto_merge.py` reads the diff and the description:

- the description fails the PR description check (`docs/pr-description.md`) → neither label nor merge, and the job fails with the errors; editing the description runs the decision again;
- the repository owner opened it from a branch of the repository itself and no changed file needs a review → once `Verify` has passed on the head commit, the base branch is fast-forwarded to the head, then the branch is deleted once GitHub shows the pull request merged;
- otherwise → the label `to review` (created if missing), reasons listed in the job summary.

When the repository has a `.github/workflows/verify.yml` (dev-kit's runs the pre-push checks on Linux), the merge waits for it:

- no run yet, or still running → nothing is done; the completion of `Verify` runs the workflow again (`workflow_run` trigger);
- the latest run of the head commit passed (every job) → merge;
- it failed or was cancelled → not merged and not labelled: the red check shows on the pull request, and the next push (or a re-run of the failed jobs) runs `Verify` and the decision again.

Without `verify.yml`, the merge trusts the local checks: the pre-push hook and the test results in the pull request description.

Agents open their pull requests ready once their verification passes (shared rules, Git). The one exception is a regression the agent found and could not fix: it opens a draft, which the workflow skips and GitHub refuses to merge, and tells the user; marking it ready is the user's go.

A pull request that already carries `to review` is never merged by the workflow: add it to hold one. The label `no ticket` (a `No ticket: <reason>` description) is informational and does not hold the merge.

## Rules

| Change | Decision |
|---|---|
| Pull request opened by anyone but the repository owner, or from a fork | `to review` |
| Anything under `.github/` or `.githooks/` (workflow, script, configuration `.github/auto-merge.json`), added, changed or deleted | `to review` |
| Any `AGENTS.md` or `CLAUDE.md` | `to review` |
| Agent instructions or configuration: any `SKILL.md`, `hooks/hooks.json`, `.claude/settings*.json`, or file under a `.claude-plugin/` folder | `to review` |
| Existing test file: an added line that switches a test off (`@unittest.skip`, `unittest.skip(`, `skipTest(`, `SkipTest`, `pytest.skip`, `pytest.mark.skip`, `[Ignore]`, `Skip =`, `@Disabled`, `@Ignore`, `#[ignore]`, `it.skip`/`test.skip`/`describe.skip`, `xit(`/`xdescribe(`, or a bare `return`, which the diff, without context, cannot tell from the first statement of a test) | `to review` |
| Head that does not contain the current base branch (checked in local mode), or fast-forward refused because the base branch moved | not merged, exits non-zero: rebase, push, run the merge step again |
| Any other file added, changed or deleted, tests and Markdown included | passes |
| Structural change in the diff (`docs/pr-description.md`) | passes when declared in `## Architecture changes`, reviewed in the next periodic review; not declared, the description fails |
| Description sections `## Manual checks`, `## Values to validate`, `## Assumptions`, `## Known limitations`, a `[manual]` / `[manuel]` marker | pass; asked in the next manual validation session |

Test files: a path under a `tests/` folder, or a file named `test_*`, `*_test.*`, `*Test.cs`, `*Tests.cs`, `*.spec.*`. A project adds its own patterns in `.github/auto-merge.json`:

```json
{"test_patterns": ["e2e/", "*.feature", "src/fixtures/*.json"]}
```

A pattern ending in `/` is a folder name anywhere in the path, a pattern with a `/` is matched against the whole path, any other against the file name.

## Why this design

- **Only what changes the agents or the checks waits for the user.** A change to CI, hooks or agent instructions alters how every later change is made and judged, and a switched-off test hides a regression; anything else is caught by the tests, or by the periodic review for the structure, after the merge. Removed lines in tests and Markdown, deleted files and structural changes do not hold a pull request: they are frequent, and holding them would make the user read most pull requests.
- **Validation batched, not per pull request.** Manual checks and choices to confirm wait in the descriptions for a session the user starts when available (`core:manual-validation`), instead of holding each pull request.
- **No approval, no native auto-merge.** The repositories are private on GitHub Free: no branch protection, rulesets or auto-merge. The workflow merges with the GitHub token instead.
- **Local mode, no Actions.** On GitHub Free the Actions minutes are shared by every project and a red check blocks nothing; every check of a change already runs in the pre-push hook, and the description check runs in the merge step. The step is in the core plugin, outside the judged branch, and runs the default branch's scripts, as `pull_request_target` does.
- **`pull_request_target`.** The workflow, script and configuration come from the default branch, so a pull request cannot loosen the check that judges it. The pull request's code is diffed, never checked out or run.
- **Waiting through `workflow_run`, not polling.** The decision job ends as soon as it has nothing to do and runs again when `Verify` completes, so it uses no runner time while the `Verify` jobs queue. `workflow_run` also runs the default branch's workflow and script, so the second decision is as safe as the first. The decision reads the runs of `.github/workflows/verify.yml` (a workflow named `Verify`, as in the `project-init` template) for the pull request's head commit.
- **Fast-forward, never a rebase by GitHub.** GitHub's rebase merge writes new commits, even for a head that already contains the base branch, and onto a base branch that moved it lands a tree no check ran on: two pull requests checked apart can break the default branch together. A fast-forward lands exactly the commits the pre-push hook (or `Verify`) checked; GitHub refuses it when the base branch moved, so of two merges at once the second rebases and pushes, and its checks run on the tree that will land.
- **Owner's pull requests only.** On a public repository anyone can open a pull request, and the job holds a write token: a stranger's change to a script would otherwise be merged and then run on the user's machines (dev-kit's clone is fast-forwarded at each session start). The author (`user.login`) and head repository (`head.repo.full_name`) are in the pull request object of both triggers. A fork's `Verify` run lists no pull request, so a fork is judged only on `pull_request_target`.
- **A merge made with `GITHUB_TOKEN` starts no workflow.** GitHub does not run workflows for events caused by that token, so `verify` on `push: main` does not run after an auto-merge: the `Verify` run of the pull request's head commit is the only check of what lands. A GitHub App or a personal token would trigger them; not used.

## Installation

`core:project-init` copies the workflow and the scripts `auto_merge.py`, `pr_description.py` and `structure.py` (which it imports) into a project (answer `"auto_merge": true`); with `"auto_merge": "local"`, the scripts only, and it removes the workflows `auto-merge.yml`, `pr-description.yml` and `verify.yml`; with the answer `ci` it also writes the `verify.yml` the merge waits for, the PR template and its check. The templates are under `plugins/core/templates/` (`github-workflows/`, `github-scripts/`); dev-kit's own copies must stay identical to them (checked by `tests/test_auto_merge.py`). The repository must allow rebase merging (Settings > General > Pull Requests, on by default). Auto-merge acts from the first pull request opened after its scripts reach the default branch.
