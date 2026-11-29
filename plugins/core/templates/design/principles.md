# Design principles

Read before designing or changing code; each principle links to its details.

- **Errors are typed values.** Lower layers never return display text; the interface turns each error kind into its translated message. Details: [errors.md](errors.md).
- **Rules are guaranteed by structure or a failing test**, never by a comment or a reminder; the likely next change must not break silently. Details: [robustness.md](robustness.md).
- **An engine is reached through a port** (files, physics, network…): an interface born in its own component without dependencies, implemented for the engine in a single adapter component, so that the code using it and its tests never see the engine, and a change of engine stays in the adapter.
- **Business logic stays out of slow dependencies** (engine, UI, database, network), and so do its tests; a test through one checks only what cannot be checked without it. Details: [tests.md](tests.md).
