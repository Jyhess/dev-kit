#!/usr/bin/env python3
"""List a Linear team's recurring issues and set their project, which the Linear MCP cannot do.

    python3 linear_recurring.py list --team ABC
    python3 linear_recurring.py move --team ABC --from "Step 1" --to "Step 2" [--dry-run]
    python3 linear_recurring.py move --team ABC --name "Weekly review" --to "Step 2" [--dry-run]

`list` prints each recurring issue with its project and cadence. `move` sets
the project of every recurring issue of the `--from` project, or of the one
named `--name`, to the `--to` project; the issues already created keep theirs.
Projects are given by name (case ignored) or id, among the team's projects.

Linear keeps a recurring issue as a `Template` of type `recurringIssue`, absent
from its documented API: its `templateData` JSON holds the issue's fields
(`projectId`, `title`…) and its `schedule`. The script sends the whole
`templateData` back with `projectId` changed (`templateUpdate`), checks that
Linear stored it as sent, and refuses a
`templateData` without `projectId` rather than guess a changed format.

The personal API key is the one of `linear_api.py`.
"""

from __future__ import annotations

import argparse
import datetime
import json
import sys

from linear_api import LinearError, run

PAGE = 100
RECURRING = "recurringIssue"

TEMPLATES = """query($team: String!, $after: String) {
  team(id: $team) {
    templates(first: %d, after: $after) {
      nodes { id name type templateData }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % PAGE

PROJECTS = """query($team: String!, $after: String) {
  team(id: $team) {
    projects(first: %d, after: $after) {
      nodes { id name }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % PAGE

UPDATE = """mutation($id: String!, $input: TemplateUpdateInput!) {
  templateUpdate(id: $id, input: $input) {
    success
    template { id templateData }
  }
}"""


def _pages(post, query: str, team: str, connection: str) -> list[dict]:
    nodes, after = [], None
    while True:
        page = post(query, {"team": team, "after": after})["team"][connection]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return nodes
        after = page["pageInfo"]["endCursor"]


def _data(template: dict) -> dict:
    """The template's `templateData` as a dict, checked to hold a `projectId`."""
    data = template["templateData"]
    if isinstance(data, str):
        data = json.loads(data)
    if not isinstance(data, dict) or "projectId" not in data:
        raise LinearError(f"{template['name']}: its templateData has no projectId; Linear changed this "
                          "undocumented format, linear_recurring.py must be updated")
    return data


def with_changes(data: dict, changes: dict) -> dict:
    """The whole `templateData` with only the fields of `changes` replaced: Linear replaces it as a whole."""
    return {**data, **changes}


def update_template(post, template: dict, data: dict) -> dict:
    """Send `data` as the template's whole `templateData` and return what Linear stored."""
    update = post(UPDATE, {"id": template["id"], "input": {"templateData": data}})["templateUpdate"]
    if not update["success"]:
        raise LinearError(f"{template['name']}: update refused")
    return _data({**update["template"], "name": template["name"]})


def recurring(post, team: str) -> list[dict]:
    """The team's recurring issues as {id, name, data}, `data` being the parsed `templateData`."""
    return [{"id": t["id"], "name": t["name"], "data": _data(t)}
            for t in _pages(post, TEMPLATES, team, "templates") if t["type"] == RECURRING]


def projects(post, team: str) -> dict[str, str]:
    """The team's projects, id -> name."""
    return {p["id"]: p["name"] for p in _pages(post, PROJECTS, team, "projects")}


def project_id(names: dict[str, str], wanted: str) -> str:
    if wanted in names:
        return wanted
    found = [i for i, name in names.items() if name.casefold() == wanted.casefold()]
    if len(found) != 1:
        problem = "several projects are" if found else "no project is"
        raise LinearError(f"{problem} named {wanted!r}; the team's projects: {', '.join(sorted(names.values()))}")
    return found[0]


def cadence(schedule: dict | None) -> str:
    if not schedule or "type" not in schedule or "interval" not in schedule:
        return "unknown cadence"
    interval, unit = schedule["interval"], schedule["type"]
    every = f"every {unit.rstrip('s')}" if interval == 1 else f"every {interval} {unit}"
    start = schedule.get("startAt")
    if unit == "weeks" and start:
        return f"{every} on {datetime.date.fromisoformat(start[:10]).strftime('%A')}"
    return f"{every} from {start}" if start else every


def project_name(names: dict[str, str], identifier: str | None) -> str:
    return "no project" if identifier is None else names.get(identifier, identifier)


def list_recurring(post, team: str, out=None) -> None:
    names = projects(post, team)
    for template in recurring(post, team):
        data = template["data"]
        print(f"{template['name']} | {project_name(names, data['projectId'])} | {cadence(data.get('schedule'))}",
              file=out)


def move(post, team: str, to: str, source: str | None = None, name: str | None = None,
         dry_run: bool = False, out=None) -> list[str]:
    """Set the project of the recurring issues of `source`, or of the one named `name`, to `to`.

    Returns the names of the recurring issues changed (or to change, in a dry run).
    """
    names = projects(post, team)
    target = project_id(names, to)
    templates = recurring(post, team)
    if name is not None:
        chosen = [t for t in templates if t["name"].casefold() == name.casefold()]
        if len(chosen) != 1:
            problem = "several recurring issues are" if chosen else "no recurring issue is"
            raise LinearError(f"{problem} named {name!r}; the team's recurring issues: "
                              f"{', '.join(t['name'] for t in templates) or 'none'}")
    else:
        origin = project_id(names, source)
        chosen = [t for t in templates if t["data"]["projectId"] == origin]
        if not chosen:
            print(f"no recurring issue in {names[origin]}", file=out)
    changed = []
    for template in chosen:
        current = template["data"]["projectId"]
        if current == target:
            print(f"{template['name']}: already in {names[target]}", file=out)
            continue
        if not dry_run:
            sent = with_changes(template["data"], {"projectId": target})
            stored = update_template(post, template, sent)
            differing = sorted(k for k in sent.keys() | stored.keys() if sent.get(k) != stored.get(k))
            if differing:
                raise LinearError(f"{template['name']}: Linear stored other values of {', '.join(differing)}; "
                                  "check it in Linear")
        changed.append(template["name"])
        print(f"{template['name']}: {project_name(names, current)} -> {names[target]}", file=out)
    if dry_run:
        print("dry run: nothing changed in Linear", file=out)
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="the team's recurring issues, their project and cadence")
    listing.add_argument("--team", required=True, help="team key, e.g. ABC")
    moving = commands.add_parser("move", help="set the project of recurring issues")
    moving.add_argument("--team", required=True, help="team key, e.g. ABC")
    moving.add_argument("--to", required=True, metavar="PROJECT", help="the new project, by name or id")
    which = moving.add_mutually_exclusive_group(required=True)
    which.add_argument("--from", dest="source", metavar="PROJECT", help="move every recurring issue of this project")
    which.add_argument("--name", help="move the recurring issue of this name")
    moving.add_argument("--dry-run", action="store_true", help="print the changes without making them")
    args = parser.parse_args(argv)
    if args.command == "list":
        return run(lambda post: list_recurring(post, args.team))
    return run(lambda post: move(post, args.team, args.to, args.source, args.name, args.dry_run))


if __name__ == "__main__":
    sys.exit(main())
