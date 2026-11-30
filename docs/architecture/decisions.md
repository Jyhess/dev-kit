# Architecture decisions

One line per decision: date, choice, reason.

- 2026-11-30 The shortcut-excuse check is a non-blocking PostToolUse hook of the core plugin, a script of its own beside `context_size.py` with the same output shape — a rule held by a reminder does not hold: the agent is told at the edit, without blocking it.
- 2026-11-30 The ticket-citation pattern (GitHub and tracker keys) lives in `ticket_refs.py`, and the doc classification in `vocabulary_check.py`; the excuse hook imports both — one definition of each concept.
- 2026-11-30 The excuse markers and the allowed places of a new Markdown file are plugin constants, with no per-project override until a project needs one — an override file can be added later without breaking any project.
