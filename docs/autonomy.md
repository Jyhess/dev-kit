# Autonomy over the architecture

The AI defines and evolves each project's architecture alone, checked by a review agent. The user sets the goals and steps in only on a costly-to-undo disagreement, on a measure alarm that one attempt did not fix, and in a periodic review (`core:periodic-review`, launched by hand). The rules are the "Ticket work" and "Architecture review" sections of `plugins/core/rules/shared-rules.md`; the review agent is `plugins/core/agents/architecture-reviewer.md`.

| Decision | Reason |
|---|---|
| No measure is a numeric target; a measure within its usual spread gets no effort | a target makes the AI spend effort to hold it, and several targets block each other |
| Alarms on a measure well outside its usual spread, computed from its history | the spread tells a real change from noise, without a number the user must guess and keep up to date |
| Out of the spread: measure again once, alone on the machine, diagnose, one correction attempt, then ask the user | noise and a feature's normal cost need nothing; a single measure alone tells noise from a real change, while rerunning in a loop loads the machine further; a single attempt keeps the ticket bounded; the user decides only what the AI could not fix |
| The user reviews periodically (`core:periodic-review`), not per ticket | a ticket is too small to show a trend and a per-ticket review makes the user the bottleneck; a period of tickets shows how the measures and the architecture drift |
| Measures per ticket instead of the work journal's hours | hours mix pauses, other work and parallel sessions; a ticket's own measures compare tickets with each other |
| Three commits per ticket: prepare, implement, clean up | the preparation makes the change small, its unchanged tests prove the behaviour is kept; the clean-up removes what the change revealed before it settles |
| Preparing and cleaning up take about 15 to 20 % of a ticket, not measured | an order of size bounds them without a target to hold; a larger improvement becomes a ticket of its own, prioritised like the others |
| Goal order: no regression, easy next change, fast tests, runtime performance, the ticket's cost | conflicts are settled without the user; an easy next change keeps the AI cheap in tokens and time, and the ticket's cost is already bounded by the share |
| A test is weakened or skipped, or an error swallowed, only in the user's periodic review, with their agreement | weakening a test or swallowing an error is the cheapest way to pass a ticket and the hardest regression to see |
| The ticket's cost never justifies a shortcut; a comment, a Markdown file or a TODO never excuses one; a shortcut stays only beyond the clean-up share, as a known limitation listed in the PR | an agent writes its excuse next to the shortcut instead of doing the work; the goal order puts the ticket's cost last, and a limitation listed in the PR is seen where a comment is not |
| The review agent starts from a fresh context, given the subject and never the author's arguments | an agent handed the author's reasoning tends to confirm it |
| It reviews the approach before the prepare commit and the whole diff after the clean-up commit, only when files, public types or dependencies between components change | acting is cheapest before the code exists, and the clean-up is the last moment before the change settles; other changes cannot move the architecture |
| One answer per review question, with evidence and a verdict; then candidate criteria | a general opinion cannot be checked; a defect no question covers becomes a new question, and later a check |
| Two rounds of dialogue, then a reversible disagreement follows the reviewer, marked contested in the decision log | an unbounded debate costs more than undoing a reversible choice; the periodic review settles the contested ones and writes the outcome back to the log |
| A disagreement costly to undo (file format, protocol, public split) or loosening a check goes to the user | these are the choices an AI cannot cheaply take back |
| A decision log of one line per architecture decision, in the project | the periodic review reads it, and the reviewer does not reopen a decision without a new fact |
