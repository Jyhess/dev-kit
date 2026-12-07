# Linear scripts

The Linear MCP cannot change the manual order nor see recurring tickets; these scripts of the `tracking-linear` plugin can. `<dev-kit>`: the `root` of `~/.dev-kit/config.json`; in Claude Code, the plugin's base directory `<dev-kit>/plugins/<plugin>` works too.

The Linear scripts read the user's personal key from `LINEAR_API_KEY`; without it, they print where to create and set it: relay that to the user, and never ask for the key nor write it in a file or a command.

## Order the tickets

After a split, a replanning, or when the user asks, run:

```bash
python3 "<dev-kit>/plugins/tracking-linear/scripts/linear_order.py" reorder <ID> <ID> [<ID> …]
```

It puts the tickets in this order at the first one's place; the team's other tickets do not move. It sets both manual orders Linear keeps; `--dry-run` changes nothing. Tell the user which tickets moved.

## Recurring tickets

Never send the user to Linear's interface. Run `python3 "<dev-kit>/plugins/tracking-linear/scripts/linear_recurring.py"`:

- `list --team <KEY>`: projects and cadences.
- `create --team <KEY> --title <t> --project <p> --start <YYYY-MM-DD> [--every <weeks>] [--description-from <ID> | --description-file <md>] [--label <name>]... [--estimate <n>]`: description from the templates or a ticket. Its dry run says the first ticket comes at once; relay any label Linear dropped.
- `move --team <KEY> (--from <p> | --name <t>) --to <p>`: the project of the next tickets.
- `cycles --team <KEY>`: puts each open ticket with a due date and no cycle in the cycle of its due date, the current one when that date is past; Linear does neither for recurring tickets. Run it after `create`, and daily from a scheduled task, since Linear creates each next ticket once the previous due date passes.

Run `create` and `move` with `--dry-run` first and wait for the user's go. A `templateData` refusal: Linear changed this undocumented format; report it.

## Time from the work journal

The journal counts one entry per hour, tagged with its project. Run:

```bash
python3 "<dev-kit>/plugins/tracking-linear/scripts/journal_time.py" <journal clone> <project> --since <YYYY-MM-DD> [--until <YYYY-MM-DD>]
```

The journal clone is `dev-journal`, next to dev-kit; the project is the journal entries' `--project` name. It prints the hours per category and lists the uncounted `❓` entries: the user says whether they count and confirms the total before it goes in the Review.
