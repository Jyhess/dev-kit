# Architecture decisions

One line per architecture decision, as the shared rules ("Architecture review") and the core agent `architecture-reviewer` ("Decision log") define it, newest last: `- <YYYY-MM-DD> <choice>, rather than <rejected alternative> — <reason>`, at most 250 characters, followed by ` — contested: <the other position>` when the implementing agent and the reviewer still disagreed after two rounds. Most tasks add none. The periodic review (`core:periodic-review`) settles the contested lines and removes those that are no decision.

- 2026-11-30 The shortcut-excuse check is a non-blocking PostToolUse hook of the core plugin, rather than a written rule — a rule held by a reminder does not hold: the agent is told at the edit, without being stopped.
- 2026-11-30 The excuse markers and the allowed places of a new Markdown file are core plugin constants, rather than overridable per project — an override file can come when a project needs one, without breaking any.
- 2026-11-30 Scripts reach Linear and GitHub through one client each, `linear_api.py` in the Linear plugin and `github_api.py` in core, rather than their own calls — one place for the key, the timeout and the errors.
- 2026-11-30 The Linear queries report facts and the bug rule (label, date, citation) stays in `ticket_measures.py`, rather than in the query — the query reports, the measure decides.
- 2026-12-01 The periodic review's mechanical steps are the tested script `periodic_review.py`, rather than steps of the skill — a wrong date or a missed line would only show as a quietly incomplete report.
- 2026-12-01 A periodic review covers the commits since the git tag `review/<date>`, rather than a date kept in the tracker — the repository holds the review's position, whatever the tracker.
- 2026-12-01 Deferred decisions travel in the review issue's decision comment, rather than in a state file — the tracker comment is the only state shared between two reviews.
- 2026-12-01 The decision log merges with git's `union` driver, rather than one file per decision — every task appends to it, and a folder of files costs the reviewer more to read.
- 2026-12-01 The dev-journal plugin imports core's `repository.py`, a cycle between the two plugins, rather than a copy of it — all plugins load in place from one clone, and the module graph stays acyclic.
- 2026-12-01 Past template versions are kept as sha256, with raw texts only for templates with placeholders, rather than all as raw texts — texts only where a rendering is needed, ~50 KB instead of ~1 MB.
- 2026-12-01 The template `structure.py` keeps its own git call, rather than importing `repository.py` — the template is copied into projects without dev-kit's modules.
- 2026-12-01 `scripts/dependencies.py` applies the rules of `docs/architecture.json` through the template `architecture.py`, rather than its own copy — one implementation and one message per rule.
- 2026-12-01 Only the files listed in `unchecked_inserts` skip their unreadable `sys.path.insert` targets, rather than any unreadable one — a loosening shows in the declaration.
- 2026-12-01 An import found in none of its file's folders, or in two, fails `dependencies.py`, rather than being skipped — an arrow reached through another file's insert must not pass unseen.
- 2026-12-01 Each stack of project-init is one class of `init_architecture.py`, rather than parallel tables keyed by stack in `init_project.py` — adding a stack touches one class; the copied template `architecture.py` keeps its tables.
- 2026-12-01 The file helpers shared by `init_project.py` and `init_architecture.py` are in `init_files.py`, rather than imported lazily from `init_project.py` — no import cycle between the two.
- 2026-12-01 The pre-push test recorder is `record_tests.py` of the dev-journal plugin, rather than part of `ticket_measures.py` — the dev-journal plugin owns the measures history.
- 2026-12-01 A project's measures are keyed by the folder name of its main clone, rather than its origin name — the existing histories are keyed that way.
- 2026-12-01 Format ownership is checked with no exception list, rather than with allowed second readers — a second reader goes through the owner's functions.
- 2026-12-01 `~/.dev-kit/` is owned by core's `local_config.py`, rather than by the install scripts — core skills read its `root`.
- 2026-12-01 Decision lines brought back by a rebase are refused at pre-push by `decision_log_check.py`, rather than by a step of the rewriting skills or `union` on part of the log — a reminder does not hold, and the split log is heavier.
- 2026-12-01 A decision line removed on purpose comes back only rewritten, rather than through a flag letting an exact restore pass — a way around the check would loosen it.
- 2026-12-03 Decision lines over 250 characters are refused at pre-push, rather than warned at commit like the Markdown budgets — the warnings on the logs' size were ignored.
- 2026-12-03 Linear recurring tickets go through Linear's undocumented GraphQL in `linear_recurring.py`, each update read back and compared, rather than left manual — no documented API exposes them, and an undocumented call must not fail silently.
