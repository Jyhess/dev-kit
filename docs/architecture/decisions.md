# Architecture decisions

One line per decision: date, choice, reason.

- 2026-11-30 The shortcut-excuse check is a non-blocking PostToolUse hook of the core plugin, a script of its own beside `context_size.py` with the same output shape — a rule held by a reminder does not hold: the agent is told at the edit, without blocking it.
- 2026-11-30 The ticket-citation pattern (GitHub and tracker keys) lives in `ticket_refs.py`, and the doc classification in `vocabulary_check.py`; the excuse hook imports both — one definition of each concept.
- 2026-11-30 The excuse markers and the allowed places of a new Markdown file are plugin constants, with no per-project override until a project needs one — an override file can be added later without breaking any project.
- 2026-11-30 The Linear transport (key, help text, client, error) and its queries live in `plugins/tracking-linear/scripts/linear_api.py`, shared by `linear_order.py` and `scripts/ticket_measures.py` — one Linear client, owned by the Linear plugin.
- 2026-11-30 `linear_api.linked_issues` returns deduplicated records with a `related` flag; the bug rule (label, date, whole-word citation unless related) stays in `ticket_measures.py` — the query reports facts, the measure decides.
- 2026-11-30 `ticket_measures.py` reaches Linear through a `Linear` adapter passed to `refresh_bugs`, like `GitHub`; without a key a Linear ticket's bugs stay unknown, with one warning — an unknown count is not a zero.
- 2026-11-30 A ticket is a Linear ticket when its id is a tracker key (`ABC-12`), the `TRACKER_KEY` of `ticket_refs.py` — one definition of the key.
- 2026-12-01 The usual-spread statistics (median, spread, flags, and the period summary with its drift) live in the pure module `scripts/measure_spread.py`, which `ticket_measures.py` imports — one definition of the usual spread, tested without the collection's adapters.
- 2026-12-01 The architecture reviewer's candidate criteria travel in an optional `## Candidate criteria` section of the PR, which sets no label (`UNLABELLED`, apart from the section-to-label `OPTIONAL`) and is checked as not empty and not N/A — a task's notes go in its PR, and the periodic review reads the merged PRs of its period.
- 2026-12-01 The periodic review's mechanical steps (period from the latest `review/<date>` tag, decision lines added since, candidate criteria of the merged PRs, deferred decisions) are the tested script `plugins/core/scripts/periodic_review.py`; the skill keeps the judgment, the form and the tracker calls — a wrong date or a missed line would otherwise only show as a quietly incomplete report.
- 2026-12-01 A periodic review covers the commits since the git tag `review/<YYYY-MM-DD>`, created and pushed once every decision has an answer — the repository holds the review's position, whatever the tracker.
- 2026-12-01 A settled contested decision is written back to the log (its `contested` part removed on keep; a new line from the undoing ticket), and a line that only lost its `contested` part is not a new decision — the reviewer must not raise a settled decision again.
- 2026-12-01 Deferred decisions are carried in the report issue's decision comment, one `- <answer> | <kind> | <subject>` line each, read back by `periodic_review.py deferred` — the tracker comment is the only state shared between two reviews.
- 2026-12-01 `periodic_review.py` reads PR sections with `sections` and `COMMENT` of the template's `pr_description.py`, and imports the section name `CANDIDATES` from it — one parser and one name for the PR description.
- 2026-12-01 The `gh` calls of `ticket_measures.py` and `periodic_review.py` go through `plugins/core/scripts/github_api.py` (timeout, no stdin) — one GitHub client, like the Linear one.
- 2026-12-01 A decision comment line that looks like a decision but does not parse fails `periodic_review.py check` before the tag — a deferred decision must not vanish quietly.
