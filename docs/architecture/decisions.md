# Architecture decisions

One line per decision: date, choice, reason.

- 2026-11-30 The shortcut-excuse check is a non-blocking PostToolUse hook of the core plugin, a script of its own beside `context_size.py` with the same output shape — a rule held by a reminder does not hold: the agent is told at the edit, without blocking it.
- 2026-11-30 The ticket-citation pattern (GitHub and tracker keys) lives in `ticket_refs.py`, and the doc classification in `vocabulary_check.py`; the excuse hook imports both — one definition of each concept.
- 2026-11-30 The excuse markers and the allowed places of a new Markdown file are plugin constants, with no per-project override until a project needs one — an override file can be added later without breaking any project.
- 2026-11-30 The Linear transport (key, help text, client, error) and its queries live in `plugins/tracking-linear/scripts/linear_api.py`, shared by `linear_order.py` and `scripts/ticket_measures.py` — one Linear client, owned by the Linear plugin.
- 2026-11-30 `linear_api.linked_issues` returns deduplicated records with a `related` flag; the bug rule (label, date, whole-word citation unless related) stays in `ticket_measures.py` — the query reports facts, the measure decides.
- 2026-11-30 `ticket_measures.py` reaches Linear through a `Linear` adapter passed to `refresh_bugs`, like `GitHub`; without a key a Linear ticket's bugs stay unknown, with one warning — an unknown count is not a zero.
- 2026-11-30 A ticket is a Linear ticket when its id is a tracker key (`ABC-12`), the `TRACKER_KEY` of `ticket_refs.py` — one definition of the key.
