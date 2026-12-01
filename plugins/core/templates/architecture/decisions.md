# Architecture decisions

One line per architecture decision, newest last, written in the commits of the task that takes it: `- <YYYY-MM-DD> <choice> — <reason>`, followed by ` — contested: <the other position>` when the implementing agent and the architecture reviewer still disagreed after two rounds. The periodic review (`core:periodic-review`) settles the contested ones: on keep it removes the ` — contested: …` part; on undo, the ticket that undoes it writes a new line.
