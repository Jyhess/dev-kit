# Shared rules

Rules shared by every project that opts in with a `## Shared rules` section in its `AGENTS.md`; a section of the project's `AGENTS.md` that contradicts them wins.

## Communication

- A question gets an answer, not an action: change files, tickets or remote state only on an explicit request; "Is it possible to…?" is a question: answer, propose, wait.
- Before designing anything non-trivial, use the shared clarification workflow.
- A single question with choices goes in the agent's interactive question tool (`AskUserQuestion`); several at once, or one with more than four options, in the form of the core skill `ask` (`show_widget`), its fallbacks when that tool is missing; an open question needing a long written answer stays in text.
- A warning or notice of a skill: a quote block whose first line is the emoji and a bold title (`> ⚠️ **Warning: budget exceeded**`), then the detail.
- An error or warning from a tool (command, hook, test, script): a heading `### 🛑 FAILURE: <tool>` or `### ⚠️ WARNING: <tool>` (non-blocking), then its raw output in a fenced code block.
- No GitHub alert blocks (`> [!WARNING]`): the desktop app shows them raw.
- Every ticket, issue, pull request, card, email or calendar event mentioned to the user is a Markdown link to its URL, everywhere (answers, question forms, reports, sub-sessions): `[KAT-290 title](url)`, `[#<n> title](url)`, `[card title](url)`. The URL comes from the item's tool (`url`, Trello `shortUrl`, calendar `htmlLink`, Gmail `https://mail.google.com/mail/u/0/#all/<threadId>`); unknown, read it with that tool before mentioning the item. The Writing rule below still keeps ticket references out of files.

## Writing

- Write what is needed to act, nothing else: no history (git keeps it), no paraphrase of the code, no copy of a ticket and no ticket reference (`#<n>`, `ABC-<n>`, an issue URL; the commit or PR links the ticket); a decision is its choice and its reason in one line.
- An architecture document holds each component's role in one generic sentence, changed only with it, and the rules between components and why; it names components, categories and architecture checks, never a type, port, constant or functional test. Flows and type-level rules: design docs.
- A code comment gives only what the code cannot show (an external constraint, a non-obvious reason): never what the code does, its history, or why it is not done better.
- A Markdown file is created only when the user asks for it or a project rule requires it; a task's notes go in its PR.

## Context

- Every tool result stays in the context: ask only for what is needed (file ranges, `head`, `--stat`, `grep`, a tool's own filters).
- One ticket per session. When the context-size hook warns, finish the current work, then ask the user whether to hand over as it says.

## Provisional values

- A value the task does not give, with an effect the user sees in the product or its cost (threshold, duration, limit, count, price, text shown), gets a provisional one in a named constant or config entry; e.g. the delay before an unsaved draft is discarded.
- List them under "Values to validate" in the draft PR, with the label `to acknowledge`, then ask the user about each: confirm, change, or defer. Confirmed or changed values go into the ticket and the code, and leave the list; a deferred one gets a ticket and stays listed; with none left, drop the label.
- A technical value, forced by a library, protocol or format or already fixed by the repository, is a named constant the agent chooses, never asked about nor listed; e.g. a seed range of `range(2**31)` because the engines take an int32. It is an architecture decision only when a later agent could choose it again.

## Known limitations

- The current ticket's cost never justifies a shortcut (hack, workaround, special case, value hard-coded in place of its computation): do the clean version, preparing the code first if needed; a comment, a Markdown file or a TODO never excuses a shortcut.
- A shortcut stays only when the clean version needs a restructure beyond the clean-up share: it is then a known limitation, with what the clean version needs.
- A known limitation states what its clean version costs and why that exceeds the clean-up share; otherwise the clean version is done in the ticket. A check that needs an optional dependency (group, extra) is a test skipped where the dependency is missing, never a known limitation.
- A known limitation, or anything else deliberately left incomplete, is written where it applies (README, doc, comment, or a TODO, the only line that may cite a ticket, removed when that ticket is resolved) and listed at the end of the task and in the PR; their tickets are created with the user's agreement.

## Architecture review

- A task that adds a file, a public type or a dependency between components, or moves code between components, calls the core agent `architecture-reviewer` (outside Claude Code: a fresh sub-agent given `plugins/core/agents/architecture-reviewer.md`) twice: on its approach before the prepare commit, and on the whole diff after the clean-up commit (Ticket work); give it the subject, never your arguments.
- Answer its findings, two rounds at most; then a reversible disagreement follows its verdict and goes to the decision log marked `contested`; one costly to undo (file format, protocol, public split) or loosening a check stops the task and goes to the user.
- An architecture decision is a choice between components (role owner, component, dependency, port, shared format, check) that a later agent reading the code and the architecture document would likely make otherwise; each is one line of the decision log (`docs/architecture/decisions.md` by default) in the task's commits, as `architecture-reviewer` words it; most tasks have none. A choice inside one component is no line, at most a code comment. A new rule goes to the architecture document, its rejected alternative to the log. Settling, undoing or replacing a line rewrites or removes it.
- The reviewer's candidate criteria go, as it worded them, in the PR's `## Candidate criteria` section, which the periodic review reads.

## Manual checks

- The programs of a project are its `## Commands` lines labelled `Launch (gui)`, `Launch (terminal)` or `Launch (web <port>)`.
- When a task with `[manual]` / `[manuel]` criteria or a `## Manual checks` section ends, offer in the Claude desktop app's next-step box a "Lancer" button for the program the checks need (two at most), the one the task changed; give a launch command as a one-line bash block only for a `terminal` or `web` program, or outside the desktop app: a `gui` program's button is enough.
- On a click, run it from the task's worktree: `gui` as a background command, whose output you read on failure; `terminal` in a new tab of the Terminal panel; `web` as `terminal`, then open `http://localhost:<port>` in the built-in browser.
- No launch line: no button; offer to add one.

## Ticket work

No measure is a target: the AI never spends effort on a measure within its usual spread. Reasons: dev-kit's `docs/autonomy.md`.

- Three commits per ticket, an empty one skipped: prepare (restructure without changing behaviour so that the change becomes easy; tests unchanged), implement, clean up (what the implementation revealed). Preparing and cleaning up take about 15 to 20 % of the ticket, an order of size, not measured; an improvement beyond it becomes a ticket of its own.
- When goals conflict, the first wins:
  1. No regression reaches the product's users; a test is weakened or skipped, or an error swallowed, to go faster or to pass only in the user's periodic review, with their agreement.
  2. The next change stays easy: it touches few components, each with one role and clear names (this keeps an AI cheap in tokens and time).
  3. Fast test feedback: each test in the lowest layer that can check it.
  4. Runtime performance, where users feel it.
  5. The current ticket's cost, bounded by the share above.
- A measure well outside its usual spread on a PR (spread computed from its history, not a number given by the user):
  1. Measure again: noise (machine load) needs nothing.
  2. Diagnose: the feature's normal cost is accepted and written in the PR with its reason; an unknown cause alerts the user.
  3. One correction attempt, only if it worsens no higher goal and fits the clean-up share.
  4. Failing that, the PR stops and asks the user, with the diagnosis, what was tried and the options.

## Git

- One commit per feature, fix or change, a ticket's prepare and clean-up commits apart; commit messages in the language the project's "Communication and languages" section gives for code.
- Pull requests: once the task's verification passes, push its branch and open the PR as a draft (`gh pr create --draft`) without asking; in the Claude desktop app, turn on the PR's auto-fix (CI, conflicts, review comments), elsewhere say it is off. Only the user marks a PR ready (it may then be merged by itself): never `gh pr ready`, except a pilot's sub-session (its brief says so), which marks its PR ready once the verification passes. Any other push only when asked.
- A task's branch starts from the default branch and stays current with it: `git fetch`, then `git rebase --autostash origin/<default branch>`, when starting or resuming the task and before each push or PR (on the default branch: `git pull --rebase --autostash`). Never branch from another task's branch: work that depends on an unmerged branch or PR starts at once from the default branch, without that code and without asking, and is rebased once it is merged.
- Resolve and show mechanical conflicts (imports, lists, neighbouring lines); on a conflict of substance, `git rebase --abort` and describe it; a pilot's sub-session resolves it too, reruns the verification and pushes, with no label (the verification is the check). A pushed branch goes back with `git push --force-with-lease`.
