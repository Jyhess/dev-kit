---
name: manual-validation
description: Run a manual validation session — gather from the pull requests merged since the last session their manual checks and [manual] criteria, values to validate, assumptions and known limitations, plus the items deferred last time; offer to launch the programs the checks need; ask every answer in one form; create the tickets the user agrees to; then tag the session. Use when the user says they are available to test or validate ("je suis dispo pour tester", "session de validation", "validation manuelle", `/core:manual-validation`).
---

# Manual validation session

Pull requests merge by themselves (shared rules, Git): what only the user can judge, running the product or confirming a choice, waits in their description until the user has time. This session asks it all at once, in the project it runs in. Rules behind it: dev-kit's `docs/auto-merge.md`.

`<dev-kit>` is the dev-kit clone, the `root` of `~/.dev-kit/config.json` (in Claude Code, the plugin's base directory `<dev-kit>/plugins/core` works too).

## 1. Gather the items

1. Read the project's `AGENTS.md`: its tracking skill ("Documentation and tracking"), its default branch, its programs (`## Commands` lines labelled `Launch (…)`).
2. Update the default branch (`git fetch`, then `git pull --rebase --autostash` on it) and run:

   ```sh
   python3 "<dev-kit>/plugins/core/scripts/manual_validation.py" collect
   ```

   It gives the period (`since`: the commit of the latest `validation/<date>` tag, null for the first session), the tag to create (`tag`) on `commit`, the `items` of the pull requests merged in it, each with its `kind` (`manual`, `value`, `assumption`, `limitation`) and pull request, and the `deferred` items of the previous session. `tag_exists`: a session already ran today; say so and stop. `pr_limit_reached`: older pull requests were not read; say so. No item and none deferred: say so, tag (step 4) and stop.

## 2. Run the manual checks

List the `manual` items (new and deferred), grouped by pull request, each linked. Offer to launch the programs they need as the shared rules say (Manual checks), from the default branch's checkout, and wait while the user checks; answer their questions about what each check means from its pull request (`gh pr view <n>`).

## 3. Ask

Ask every item in one form of the core skill `ask` (rounds beyond 10 questions), the manual checks first, then values, assumptions and limitations; each question names the item and links its pull request; deferred items say so. Options by kind, "Reporter" (`defer`) last in each:

| Kind | Options |
|---|---|
| `manual` | OK (`ok`) · KO, ticket to create (`ko`) · Reporter |
| `value` | Confirm (`confirm`) · Change, ticket to create (`change`; the new value in the free answer) · Reporter |
| `assumption` | Confirm (`confirm`) · Reject, ticket to create (`reject`) · Reporter |
| `limitation` | Accept (`accept`) · Ticket (`ticket`) · Reporter |

Then, for each `ko`, `change`, `reject` or `ticket` answer, propose its ticket (title, what breaks or what to change, the pull request's link) and create the ones the user agrees to with the project's tracking skill; one the user declines keeps its answer, with the reason instead of the link.

## 4. Tag

1. Write the answers, one line per item, in English, the format `manual_validation.py` reads back, and check them with `manual_validation.py check` (stdin):

   ```markdown
   - <ok | confirm | accept | defer | ko <ticket> | change <ticket> | reject <ticket> | ticket <ticket>> | <kind> | <pull request URL> | <item>
   ```

2. Once every item has an answer (`defer` included), tag the collected commit with the answers as message, and push the tag; deferred items come back at the next session:

   ```sh
   git tag -a <tag> <commit> -F <answers file> && git push origin <tag>
   ```

   An item left unanswered: no tag; the next session gathers everything again.

## End

Give the tickets created and the deferred items, each linked.
