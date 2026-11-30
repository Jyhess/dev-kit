# Autonomy over the architecture

The AI defines and evolves each project's architecture alone, checked by a review agent. The user sets the goals and steps in only on a costly-to-undo disagreement, on a measure alarm that one attempt did not fix, and in a weekly review. The rules are the "Ticket work" section of `plugins/core/rules/shared-rules.md`.

| Decision | Reason |
|---|---|
| No measure is a numeric target; a measure within its usual spread gets no effort | a target makes the AI spend effort to hold it, and several targets block each other |
| Alarms on a measure well outside its usual spread, computed from its history | the spread tells a real change from noise, without a number the user must guess and keep up to date |
| Out of the spread: measure again, diagnose, one correction attempt, then ask the user | noise and a feature's normal cost need nothing; a single attempt keeps the ticket bounded; the user decides only what the AI could not fix |
| The user reviews weekly, not per ticket | a ticket is too small to show a trend and a per-ticket review makes the user the bottleneck; a week shows how the measures and the architecture drift |
| Measures per ticket instead of the work journal's hours | hours mix pauses, other work and parallel sessions; a ticket's own measures compare tickets with each other |
| Three commits per ticket: prepare, implement, clean up | the preparation makes the change small, its unchanged tests prove the behaviour is kept; the clean-up removes what the change revealed before it settles |
| Preparing and cleaning up take about 15 to 20 % of a ticket, not measured | an order of size bounds them without a target to hold; a larger improvement becomes a ticket of its own, prioritised like the others |
| Goal order: no regression, easy next change, fast tests, runtime performance, the ticket's cost | conflicts are settled without the user; an easy next change keeps the AI cheap in tokens and time, and the ticket's cost is already bounded by the share |
| A test is weakened to go faster only in the user's periodic review, with their agreement | weakening a test is the cheapest way to pass a ticket and the hardest regression to see |
