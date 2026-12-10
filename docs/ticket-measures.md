# Ticket measures

What each merged ticket cost and how it went, measured from its own sessions and pull request, so that the periodic review (`core:periodic-review`) can judge the architecture and the AI's efficiency without the user watching each ticket.

```
python3 scripts/ticket_measures.py update [--points 33=3 ...]   # add the merged PRs missing from the history
python3 scripts/ticket_measures.py report [--last 10] [--json]  # measures, usual spread, values outside it
python3 scripts/ticket_measures.py period [--since <ISO date-time>] [--json]  # spread and drift over a period
```

Run from the project's clone (or one of its worktrees), on the machine that ran the ticket's sessions. The periodic review runs `update` before reading the period, so a project reviewed periodically needs no other step.

## Why not the journal's hours

Several sessions run in parallel, and the journal's hours mix them with the user's own thinking time: an hour cannot be split between the tickets it served. Test durations depend on the machine's load. Each measure therefore comes from what belongs to the ticket alone: the transcripts of the sessions that ran on its branch, its pull request, the issues that cite it, and the CPU time (not wall time) of its pre-push runs.

## Measures

| Measure | Source | What it tells |
|---|---|---|
| `quota_units` | transcripts of the ticket's sessions, weighted as in [token-usage.md](token-usage.md) | what the ticket cost |
| `quota_units_per_point` | the same, divided by the ticket's points: those given with `--points`, else its Linear estimate read with `LINEAR_API_KEY` (none in GitHub-tracked projects) | cost against the expected size: a rising trend hints that the code got harder to change |
| `user_interventions` | messages the user wrote in those sessions (a reminder alone, a notification, a message from another session excluded) and answers to questions | the user's attention, the key measure of autonomy |
| `sessions` | transcripts that ran on the branch at least once | hand-overs and restarts |
| `review_rounds` | submitted reviews of the PR | how much the review had to say |
| `fix_pushes` | commits written after the PR opened (author date) and force pushes that changed the branch's own lines | round trips after the work was thought done |
| `rebases` | force pushes that left the branch's own lines unchanged | activity of the base branch, not of the ticket; an indicator |
| `bugs_after_merge` | issues created after the merge that cite the ticket and are bugs (label `bug` or a "Steps to reproduce" section); for a Linear ticket (`ABC-12`), also the Linear issues labelled `Bug` created after the merge that are related to it or cite it, read with the key `LINEAR_API_KEY` (without it they stay unknown, or keep their last count) | quality that the tests and the review missed; refreshed for BUG_REFRESH_DAYS days |
| `tests_cpu_s` | CPU time of the last passing pre-push verification on the branch | the suite's cost; an indicator, never an alarm alone |
| `tests`, `tests_per_layer` | test functions per folder under the tests folder, counted in the merge commit | where the tests are written; an indicator |

A ticket whose sessions ran on another machine has no transcript measures: they stay empty rather than zero. Size and coupling are not measured until the architecture checks print them.

## History

`<journal clone>/measures/<project>/`, private and shared between machines, committed by the journal's hourly sync:

- `tickets.jsonl`: one row per merged pull request, sorted by merge date; `update` adds the missing ones and recounts the bugs of the recent ones.
- `tests-<machine>.jsonl`: one row per pre-push run (branch, commit, exit code, CPU seconds), written by `plugins/dev-journal/scripts/record_tests.py`, which the pre-push hook of dev-kit and of the projects it generates goes through; nothing is written without a journal clone, as in CI.

## Usual spread

No measure is a target. The AI never optimises a measure that stays within its usual spread; `report` sets no goal and only says which values are unusual, to be understood:

- usual spread: median ± SPREAD_MADS median absolute deviations of the SPREAD_WINDOW tickets merged before, the deviation counting as at least SPREAD_FLOOR of the median, so that a history of constant values flags no small change, and the spread of a count (`bugs_after_merge` apart, the quality measure) as at least median ± COUNT_BAND events, so that one event against a median of 0 is not flagged;
- below MIN_HISTORY previous values, nothing is flagged;
- a flagged test measure is marked as an indicator.

`period` summarises the tickets merged after `--since` (the whole history without it): per measure, its median, the tickets outside their usual spread, and a drift when the period's median is farther than DRIFT_MADS MADs from that of the SPREAD_WINDOW tickets merged before (below MIN_HISTORY of them, or without `--since`, no drift). A slow drift stays inside each ticket's spread; only a period shows it. The statistics are in `scripts/measure_spread.py`.

What to do with a value outside its spread (re-measure, diagnose, one attempt, then alert) is a shared rule.
