# Architecture decisions

One line per architecture decision, a choice between components, as the shared rules ("Architecture review") and the core agent `architecture-reviewer` ("Decision log") define it, newest last: `- <YYYY-MM-DD> <choice>, rather than <rejected alternative> — <reason>`, at most 250 characters, followed by ` — contested: <the other position>` when the implementing agent and the reviewer still disagreed after two rounds. Most tasks add none. The periodic review (`core:periodic-review`) settles the contested lines and removes those that are no decision.
