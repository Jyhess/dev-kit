#!/usr/bin/env python3
"""List, create and move a Linear team's recurring issues, and put dated tickets in their cycle,
which the Linear MCP cannot do.

    python3 linear_recurring.py list --team ABC
    python3 linear_recurring.py create --team ABC --title "Weekly review" --project "Step 1" --start 2026-12-07
        [--every 2] [--description-from ABC-12 | --description-file review.md] [--label Admin ...]
        [--estimate 1] [--dry-run]
    python3 linear_recurring.py move --team ABC --from "Step 1" --to "Step 2" [--dry-run]
    python3 linear_recurring.py move --team ABC --name "Weekly review" --to "Step 2" [--dry-run]
    python3 linear_recurring.py cycles --team ABC [--dry-run]

`list` prints each recurring issue with its project and cadence. `create` adds
one, every `--every` weeks from `--start`, in the team's first unstarted state,
its description copied from a ticket or a Markdown file; Linear creates its
first ticket at once, due on `--start`, which `create` reads back to report
what Linear did not keep (it may drop a label). `move` sets
the project of every recurring issue of the `--from` project, or of the one
named `--name`, to the `--to` project; the issues already created keep theirs.
Projects are given by name (case ignored) or id, among the team's projects.
`cycles` puts each open ticket of the team that has a due date and no cycle in
the cycle of its due date, or in the current cycle when that date is past:
neither Linear's recurring issues nor its cycles do it.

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
import time
from pathlib import Path

from linear_api import LinearError, run, team_nodes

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

CREATE = """mutation($input: TemplateCreateInput!) {
  templateCreate(input: $input) {
    success
    template { id name templateData }
  }
}"""

TEAM = """query($team: String!) {
  team(id: $team) { id states { nodes { id name type position } } }
}"""

LABELS = """query($name: String!) {
  issueLabels(filter: {name: {eqIgnoreCase: $name}}) {
    nodes { id name isGroup team { key } parent { name } }
  }
}"""

ISSUE = """query($team: String!, $number: Float!) {
  issues(filter: {team: {key: {eq: $team}}, number: {eq: $number}}) { nodes { description } }
}"""

OCCURRENCES = """query($team: String!, $title: String!, $since: DateTimeOrDuration!) {
  issues(filter: {team: {key: {eq: $team}}, title: {eq: $title}, createdAt: {gte: $since}}) { nodes {
    identifier url dueDate estimate state { id } project { id } labels { nodes { id } }
    recurringIssueTemplate { id }
  } }
}"""

# Linear creates the first ticket of a new recurring issue within a fraction of a second.
OCCURRENCE_TRIES = 5
OCCURRENCE_WAIT = 1.0

UPDATE = """mutation($id: String!, $input: TemplateUpdateInput!) {
  templateUpdate(id: $id, input: $input) {
    success
    template { id templateData }
  }
}"""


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
            for t in team_nodes(post, TEMPLATES, team, "templates") if t["type"] == RECURRING]


def projects(post, team: str) -> dict[str, str]:
    """The team's projects, id -> name."""
    return {p["id"]: p["name"] for p in team_nodes(post, PROJECTS, team, "projects")}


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


def team_id_and_state(post, team: str) -> tuple[str, str]:
    """The team's id and its first unstarted state, where the tickets to do wait."""
    data = post(TEAM, {"team": team})["team"]
    unstarted = sorted((s for s in data["states"]["nodes"] if s["type"] == "unstarted"), key=lambda s: s["position"])
    if not unstarted:
        raise LinearError(f"team {team} has no unstarted state")
    return data["id"], unstarted[0]["id"]


def label_ids(post, team: str, wanted: list[str]) -> dict[str, str]:
    """name -> id of each wanted label, among the team's labels and the workspace's."""
    found = {}
    for name in wanted:
        labels = [label for label in post(LABELS, {"name": name})["issueLabels"]["nodes"]
                  if not label["isGroup"] and (label["team"] is None or label["team"]["key"] == team)]
        if len(labels) != 1:
            problem = "several labels are" if labels else "no label is"
            groups = ", ".join(sorted((label["parent"] or {"name": "no group"})["name"] for label in labels))
            raise LinearError(f"{problem} named {name!r} in team {team}" + (f" (groups: {groups})" if groups else ""))
        found[labels[0]["name"]] = labels[0]["id"]
    return found


def issue_description(post, identifier: str) -> str:
    team, _, number = identifier.rpartition("-")
    if not team or not number.isdigit():
        raise LinearError(f"{identifier!r} is not a ticket identifier like ABC-12")
    nodes = post(ISSUE, {"team": team.upper(), "number": float(number)})["issues"]["nodes"]
    if not nodes:
        raise LinearError(f"no ticket {identifier}")
    return nodes[0]["description"] or ""


def first_occurrence(post, team: str, title: str, template_id: str, since: str, sleep=time.sleep) -> dict | None:
    for attempt in range(OCCURRENCE_TRIES):
        if attempt:
            sleep(OCCURRENCE_WAIT)
        issues = post(OCCURRENCES, {"team": team, "title": title, "since": since})["issues"]["nodes"]
        found = [i for i in issues if (i["recurringIssueTemplate"] or {}).get("id") == template_id]
        if found:
            return found[0]
    return None


def missing(issue: dict, data: dict, labels: dict[str, str]) -> list[str]:
    """What the first ticket does not have of `data`, the templateData sent."""
    problems = []
    kept = {label["id"] for label in issue["labels"]["nodes"]}
    problems += [f"label {name}" for name, i in labels.items() if i not in kept]
    if (issue["project"] or {}).get("id") != data["projectId"]:
        problems.append("project")
    if (issue["state"] or {}).get("id") != data["stateId"]:
        problems.append("state")
    if "estimate" in data and issue["estimate"] != data["estimate"]:
        problems.append(f"estimate {data['estimate']}")
    if issue["dueDate"] != data["schedule"]["startAt"]:
        problems.append(f"due date {data['schedule']['startAt']}")
    return problems


def create(post, team: str, title: str, project: str, start: str, every: int = 1, labels: list[str] = (),
           estimate: int | None = None, description: str = "", dry_run: bool = False, out=None,
           now=None, sleep=time.sleep) -> str | None:
    """Create a recurring issue, every `every` weeks from `start` (YYYY-MM-DD).

    Returns the identifier of its first ticket, None in a dry run.
    """
    if every < 1:
        raise LinearError("--every must be at least 1 week")
    try:
        datetime.date.fromisoformat(start)
    except ValueError:
        raise LinearError(f"--start {start!r} is not a date YYYY-MM-DD") from None
    taken = [t["name"] for t in recurring(post, team) if t["name"].casefold() == title.casefold()]
    if taken:
        raise LinearError(f"a recurring issue named {taken[0]!r} already exists; see `list`")
    names = projects(post, team)
    target = project_id(names, project)
    labelled = label_ids(post, team, list(labels))
    identifier, state = team_id_and_state(post, team)
    schedule = {"startAt": start, "type": "weeks", "interval": every}
    data = {"title": title, "description": description, "priority": 0, "labelIds": list(labelled.values()),
            "stateId": state, "projectId": target, "teamId": identifier, "schedule": schedule}
    if estimate is not None:
        data["estimate"] = estimate
    print(f"{title} | {names[target]} | {cadence(schedule)} | labels: {', '.join(labelled) or 'none'} | "
          f"estimate: {'none' if estimate is None else estimate} | description: {len(description)} characters",
          file=out)
    print(f"Linear creates its first ticket at once, due {start}", file=out)
    if dry_run:
        print("dry run: nothing created in Linear", file=out)
        return None
    since = (now or datetime.datetime.now(datetime.timezone.utc)).isoformat()
    created = post(CREATE, {"input": {"type": RECURRING, "teamId": identifier, "name": title,
                                      "templateData": data}})["templateCreate"]
    if not created["success"]:
        raise LinearError(f"{title}: creation refused")
    issue = first_occurrence(post, team, title, created["template"]["id"], since, sleep)
    if issue is None:
        raise LinearError(f"{title}: recurring issue created, but its first ticket was not found; check it in Linear")
    print(f"created: {issue['identifier']} {issue['url']}", file=out)
    problems = missing(issue, data, labelled)
    if problems:
        raise LinearError(f"{issue['identifier']}: Linear did not keep {', '.join(problems)}; "
                          "fix the recurring issue in Linear")
    return issue["identifier"]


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


CYCLES = """query($team: String!, $after: String) {
  team(id: $team) {
    cycles(first: %d, after: $after) {
      nodes { id number startsAt endsAt }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % PAGE

DATED = """query($team: String!, $after: String) {
  team(id: $team) {
    issues(first: %d, after: $after, filter: {dueDate: {null: false}, cycle: {null: true},
                                             state: {type: {nin: ["completed", "canceled"]}}}) {
      nodes { id identifier dueDate }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % PAGE

SET_CYCLE = """mutation($id: String!, $input: IssueUpdateInput!) {
  issueUpdate(id: $id, input: $input) {
    success
    issue { identifier cycle { id } }
  }
}"""

# A due date has no hour while a cycle starts at midnight of the team's time zone, given in UTC:
# noon UTC falls on the due date in every time zone from UTC-11 to UTC+11.
DUE_HOUR = datetime.time(12, tzinfo=datetime.timezone.utc)


def _instant(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def cycle_of(due: str, cycles: list[dict], now: datetime.datetime) -> dict | None:
    """The cycle holding the due date, or the current one when the due date is past; None without such a cycle."""
    moment = max(datetime.datetime.combine(datetime.date.fromisoformat(due), DUE_HOUR), now)
    return next((c for c in cycles if _instant(c["startsAt"]) <= moment < _instant(c["endsAt"])), None)


def place_in_cycles(post, team: str, dry_run: bool = False, out=None, now=None) -> list[str]:
    """Put each open ticket with a due date and no cycle in `cycle_of` its due date.

    Returns the identifiers of the tickets placed (or to place, in a dry run).
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    cycles = team_nodes(post, CYCLES, team, "cycles")
    placed, waiting = [], []
    for issue in sorted(team_nodes(post, DATED, team, "issues"), key=lambda i: (i["dueDate"], i["identifier"])):
        cycle = cycle_of(issue["dueDate"], cycles, now)
        if cycle is None:
            waiting.append(issue["identifier"])
            continue
        if not dry_run:
            update = post(SET_CYCLE, {"id": issue["id"], "input": {"cycleId": cycle["id"]}})["issueUpdate"]
            if not update["success"] or (update["issue"]["cycle"] or {}).get("id") != cycle["id"]:
                raise LinearError(f"{issue['identifier']}: Linear did not put it in cycle {cycle['number']}")
        placed.append(issue["identifier"])
        print(f"{issue['identifier']}: due {issue['dueDate']} -> cycle {cycle['number']}", file=out)
    if waiting:
        print(f"{len(waiting)} tickets wait for the cycle of their due date: {', '.join(waiting)}", file=out)
    if dry_run:
        print("dry run: nothing changed in Linear", file=out)
    return placed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="the team's recurring issues, their project and cadence")
    listing.add_argument("--team", required=True, help="team key, e.g. ABC")
    creating = commands.add_parser("create", help="create a recurring issue every N weeks")
    creating.add_argument("--team", required=True, help="team key, e.g. ABC")
    creating.add_argument("--title", required=True, help="the title of its tickets, and its name")
    creating.add_argument("--project", required=True, help="its project, by name or id")
    creating.add_argument("--start", required=True, metavar="YYYY-MM-DD", help="the due date of its first ticket")
    creating.add_argument("--every", type=int, default=1, metavar="WEEKS", help="weeks between tickets (default 1)")
    source = creating.add_mutually_exclusive_group()
    source.add_argument("--description-from", metavar="TICKET", help="copy the description of this ticket, e.g. ABC-12")
    source.add_argument("--description-file", type=Path, metavar="FILE", help="the description, in Markdown")
    creating.add_argument("--label", action="append", default=[], help="a label name, repeatable")
    creating.add_argument("--estimate", type=int, help="the estimate of each ticket")
    creating.add_argument("--dry-run", action="store_true", help="print what would be created without creating it")
    moving = commands.add_parser("move", help="set the project of recurring issues")
    moving.add_argument("--team", required=True, help="team key, e.g. ABC")
    moving.add_argument("--to", required=True, metavar="PROJECT", help="the new project, by name or id")
    which = moving.add_mutually_exclusive_group(required=True)
    which.add_argument("--from", dest="source", metavar="PROJECT", help="move every recurring issue of this project")
    which.add_argument("--name", help="move the recurring issue of this name")
    moving.add_argument("--dry-run", action="store_true", help="print the changes without making them")
    placing = commands.add_parser("cycles", help="put the open tickets with a due date in the cycle of that date")
    placing.add_argument("--team", required=True, help="team key, e.g. ABC")
    placing.add_argument("--dry-run", action="store_true", help="print the changes without making them")
    args = parser.parse_args(argv)
    if args.command == "list":
        return run(lambda post: list_recurring(post, args.team))
    if args.command == "create":
        def create_from_args(post):
            description = ""
            if args.description_from:
                description = issue_description(post, args.description_from)
            elif args.description_file:
                try:
                    description = args.description_file.read_text(encoding="utf-8")
                except OSError as error:
                    raise LinearError(f"{args.description_file}: {error.strerror}") from None
            create(post, args.team, args.title, args.project, args.start, args.every, args.label, args.estimate,
                   description, args.dry_run)
        return run(create_from_args)
    if args.command == "cycles":
        return run(lambda post: place_in_cycles(post, args.team, args.dry_run))
    return run(lambda post: move(post, args.team, args.to, args.source, args.name, args.dry_run))


if __name__ == "__main__":
    sys.exit(main())
