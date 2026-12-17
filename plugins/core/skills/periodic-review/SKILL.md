---
name: periodic-review
description: Review a project over the period since its last review — a global architecture review of the whole code, the decisions to review of the merged pull requests, the drift of the per-ticket measures, the architecture reviewer's candidate criteria — report it in the tracker's review ticket already scheduled (a recurring ticket) or a new one, ask the user's decisions in one form, create the tickets they agree to, then tag the review. Use when the user asks for the periodic or weekly review ("revue périodique", "revue de la semaine", `/core:periodic-review`).
---

# Periodic review

The user does not follow tickets one by one: this review shows them, once per period, how the architecture, the decisions and the measures drifted, and asks only what they must decide. The user launches it by hand, in the reviewed project; scheduling it is theirs. Rules behind it: dev-kit's `docs/autonomy.md`.

`<dev-kit>` is the dev-kit clone, the `root` of `~/.dev-kit/config.json` (in Claude Code, the plugin's base directory `<dev-kit>/plugins/core` works too).

## 1. Gather the facts

1. Read the project's `AGENTS.md`: its tracker and tracking skill ("Documentation and tracking"), its default branch, its architecture checks.
2. Update the default branch (`git fetch`, then `git pull --rebase --autostash` on it) and run:

   ```sh
   python3 "<dev-kit>/plugins/core/scripts/periodic_review.py" collect
   ```

   It gives the period (`since`: the commit of the latest `review/<date>` tag, null for the first review: the whole history), the tag to create (`tag`), the `## Decisions to review` lines (`decisions`, contested first), the `## Architecture changes` sections (`architecture_changes`) and the `## Candidate criteria` of the pull requests merged in it, and the period's structural changes (`structural_changes`: architecture files and checks, manifests and dependencies, top-level folders, public interfaces; null at the first review). `tag_exists`: a review already ran today; say so and stop. `pr_limit_reached`: older pull requests were not read; say so in the report.
3. Find the previous report, the latest review ticket holding a report (a scheduled one, or one titled `Periodic review <date>`). Still open: its decisions were not all answered; resume it at step 4 instead of starting a new review. Closed: pipe its decision comment to `periodic_review.py deferred`; those decisions are asked again.

## 2. Review

Run the four parts; each one gives findings and the decisions it needs.

- **Architecture**: call the core agent `architecture-reviewer` (outside Claude Code, a fresh sub-agent given `<dev-kit>/plugins/core/agents/architecture-reviewer.md`) on the whole code, giving it the period's diff to read first (`git diff <previous tag>..HEAD`; the first review has none), and the `decisions`, `architecture_changes` and `structural_changes` of `collect`: pull requests merge without a human review of their structure, so this run is the review of each structural change, a loosened architecture check first. Give it the subject only. Each "to fix" or "to decide" finding is a proposed improvement ticket.
- **Decisions to review**: list them, contested first, each with its pull request and the reviewer's verdict (its `### Decisions to review`): accept (the code carries the choice; nothing is kept), ticket (the code is improved), or rule (a ticket adds it to the architecture document with its check). Each is a decision, the reviewer's verdict recommended; a line that is no decision to review as the shared rules define it (Architecture review) is accepted in the report without a question.
- **Measures**: `python3 "<dev-kit>/scripts/ticket_measures.py" --repo . update` first, which records the tickets merged since the last run (each review fills the history, the first one included, with no other step), then `python3 "<dev-kit>/scripts/ticket_measures.py" --repo . period --since <since>` (`--since` left out at the first review; meaning of the columns: dev-kit's `docs/ticket-measures.md`). Each drift, and each measure outside its spread that is not an indicator, is a finding: diagnose it from the period's tickets; when it calls for action, a proposed ticket. No journal clone, no history, or no `scripts/` folder (core plugin alone): the part says it is skipped, and the review goes on.
- **Candidate criteria**: each one is a decision: a check ticket (an automatable check, or a review question added to the project's architecture document), or dropped with its reason (already covered, not worth it).

## 3. Report

Write the report, with the project's tracking skill, in the review ticket already scheduled: the one the project's tracking rules name (a recurring ticket), else an open ticket whose title names the periodic review, in any language, without a report yet; several, the nearest due date first, then the oldest. The report goes first in its description, any text it had kept below; its title, labels and estimate stay. None found: create a ticket titled `Periodic review <YYYY-MM-DD>`, without label.

The reader has not followed the period: each part says what was looked at before what was found, and each finding says why it matters before what to do.

- **Summary** first, at most 25 lines, fitting one screen:
  1. what was reviewed (period, commits, tickets merged, what each part covered), in two or three lines;
  2. the problems found, one line per part: its count of findings and the main one in plain words;
  3. what the user must decide first (costly to undo, contested decisions, drifts), each with its finding's identifier (`A3`, `M1`), linked to its section of the details, and one line on what the decision changes.
- **Details** after: one section per part, opening with what it covered; each finding under its identifier, as **problem** (what is wrong, in terms a reader new to the code follows), **impact** (what goes wrong, for whom, when, if it stays), **evidence** (files, lines, values), and **proposal** (the ticket or decision, and what it costs). A part without finding says so in one line.

## 4. Decisions

Ask every decision in one form of the core skill `ask` (rounds beyond 10 questions), most blocking first, each with the options of its kind plus "Reporter" (defer), the recommended one first. Give the report ticket's link above the form, and wait.

Then:

1. Create the tickets the user agreed to, with the tracking skill; nothing without agreement.
2. Comment the report ticket with the decisions, one line each, in English, the format `periodic_review.py deferred` reads; check the comment first with `periodic_review.py check` (stdin), which fails on a line out of the format:

   ```markdown
   - <accept | ticket <ticket link> | rule <ticket link> | drop: <reason> | defer> | <architecture | decision | measure | candidate> | <subject>
   ```

3. Once every decision has an answer (defer included), tag the default branch's head and push the tag, then close the report ticket:

   ```sh
   git tag <tag> origin/<default branch> && git push origin <tag>
   ```

   A decision left unanswered: no tag, and the ticket stays open.

## End

Give the report ticket's link (scheduled or created), the tickets created, and the deferred decisions.
