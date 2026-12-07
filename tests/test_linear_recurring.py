"""Tests of plugins/tracking-linear/scripts/linear_recurring.py against a fake Linear API."""

import datetime
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "tracking-linear" / "scripts"))
import linear_api  # noqa: E402
import linear_recurring  # noqa: E402

PROJECTS = {"p1": "1. First step", "p2": "2. Second step", "p3": "Admin"}
WEEKLY = {"startAt": "2026-12-04", "type": "weeks", "interval": 1, "lastRecurredAt": "2026-12-04"}


class FakeLinear:
    """Answers the script's queries for team ABC from templates {name: (type, templateData)};
    like Linear, it returns templateData as a JSON string."""

    def __init__(self, templates, page=1, store=None):
        self.templates = {name: {"id": f"id-{name}", "name": name, "type": kind, "templateData": json.dumps(data)}
                          for name, (kind, data) in templates.items()}
        self.page = page
        self.store = store
        self.success = True
        self.updates = []

    def __call__(self, query, variables):
        if variables.get("team") not in (None, "ABC"):
            raise linear_recurring.LinearError("Linear API: Entity not found")
        if query in (linear_recurring.TEMPLATES, linear_recurring.PROJECTS):
            connection = "templates" if query == linear_recurring.TEMPLATES else "projects"
            nodes = (list(self.templates.values()) if connection == "templates"
                     else [{"id": i, "name": n} for i, n in PROJECTS.items()])
            start = int(variables["after"] or 0)
            end = start + self.page
            return {"team": {connection: {"nodes": nodes[start:end], "pageInfo": {
                "hasNextPage": end < len(nodes), "endCursor": str(end)}}}}
        if query == linear_recurring.UPDATE:
            template = next(t for t in self.templates.values() if t["id"] == variables["id"])
            stored = {**variables["input"]["templateData"], **(self.store or {})}
            template["templateData"] = json.dumps(stored)
            self.updates.append((template["name"], variables["input"]["templateData"]))
            return {"templateUpdate": {"success": self.success, "template": template}}
        raise AssertionError(f"unexpected query {query}")

    def project(self, name):
        return json.loads(self.templates[name]["templateData"])["projectId"]


def recurring(project, schedule=WEEKLY, **fields):
    return ("recurringIssue", {"title": "t", "priority": 2, "labelIds": ["l1"], "projectId": project,
                               "teamId": "team", "schedule": schedule, **fields})


def a_team():
    return FakeLinear({"Weekly review": recurring("p1", {**WEEKLY, "startAt": "2026-11-30"}),
                       "Week content": recurring("p1", {**WEEKLY, "startAt": "2026-12-01"}),
                       "Week report": recurring("p1"),
                       "Accounts": recurring("p3", {"startAt": "2026-12-01", "type": "months", "interval": 1}),
                       "Bug": ("issue", {"title": "bug"})})


class ListTest(unittest.TestCase):
    def test_name_project_and_cadence_of_each_recurring_issue(self):
        out = io.StringIO()
        linear_recurring.list_recurring(a_team(), "ABC", out=out)
        self.assertEqual(out.getvalue().splitlines(), [
            "Weekly review | 1. First step | every week on Monday",
            "Week content | 1. First step | every week on Tuesday",
            "Week report | 1. First step | every week on Friday",
            "Accounts | Admin | every month from 2026-12-01"])

    def test_cadences(self):
        for schedule, expected in (({**WEEKLY, "interval": 2}, "every 2 weeks on Friday"),
                                   ({"type": "days", "interval": 3}, "every 3 days"),
                                   ({"type": "weeks", "startAt": "2026-12-04"}, "unknown cadence"),
                                   (None, "unknown cadence")):
            with self.subTest(expected):
                self.assertEqual(linear_recurring.cadence(schedule), expected)

    def test_without_project(self):
        out = io.StringIO()
        linear_recurring.list_recurring(FakeLinear({"Loose": recurring(None)}), "ABC", out=out)
        self.assertEqual(out.getvalue(), "Loose | no project | every week on Friday\n")

    def test_template_data_without_project_id_is_refused(self):
        api = FakeLinear({"Odd": ("recurringIssue", {"title": "t", "schedule": WEEKLY})})
        with self.assertRaisesRegex(linear_recurring.LinearError, "Odd: its templateData has no projectId"):
            linear_recurring.list_recurring(api, "ABC", out=io.StringIO())


class WithChangesTest(unittest.TestCase):
    def test_only_the_changed_fields_differ(self):
        data = recurring("p1")[1]
        self.assertEqual(linear_recurring.with_changes(data, {"projectId": "p2"}), {**data, "projectId": "p2"})
        self.assertEqual(data["projectId"], "p1")


class ProjectIdTest(unittest.TestCase):
    def test_by_id_or_name_ignoring_case(self):
        self.assertEqual(linear_recurring.project_id(PROJECTS, "p3"), "p3")
        self.assertEqual(linear_recurring.project_id(PROJECTS, "admin"), "p3")

    def test_ambiguous_name_is_refused(self):
        with self.assertRaisesRegex(linear_recurring.LinearError, "several projects are named 'admin'"):
            linear_recurring.project_id({"a": "Admin", "b": "ADMIN"}, "admin")


class MoveTest(unittest.TestCase):
    def move(self, api, to, source=None, name=None, dry_run=False):
        out = io.StringIO()
        changed = linear_recurring.move(api, "ABC", to, source, name, dry_run, out=out)
        return changed, out.getvalue()

    def test_every_recurring_issue_of_a_project_moves(self):
        api = a_team()
        changed, _ = self.move(api, "2. second STEP", source="1. First step")
        self.assertEqual(changed, ["Weekly review", "Week content", "Week report"])
        self.assertEqual([api.project(n) for n in ("Weekly review", "Week content", "Week report", "Accounts")],
                         ["p2", "p2", "p2", "p3"])

    def test_the_rest_of_template_data_is_sent_unchanged(self):
        api = a_team()
        before = json.loads(api.templates["Week report"]["templateData"])
        self.move(api, "p2", name="Week report")
        self.assertEqual(api.updates, [("Week report", {**before, "projectId": "p2"})])

    def test_one_recurring_issue_by_name(self):
        api = a_team()
        changed, out = self.move(api, "2. Second step", name="week REPORT")
        self.assertEqual(changed, ["Week report"])
        self.assertEqual(out, "Week report: 1. First step -> 2. Second step\n")
        self.assertEqual(api.project("Weekly review"), "p1")

    def test_already_in_the_project(self):
        api = a_team()
        changed, out = self.move(api, "Admin", name="Accounts")
        self.assertEqual((changed, api.updates), ([], []))
        self.assertEqual(out, "Accounts: already in Admin\n")

    def test_project_without_recurring_issue(self):
        changed, out = self.move(a_team(), "Admin", source="2. Second step")
        self.assertEqual(changed, [])
        self.assertEqual(out, "no recurring issue in 2. Second step\n")

    def test_dry_run_changes_nothing(self):
        api = a_team()
        changed, out = self.move(api, "2. Second step", source="1. First step", dry_run=True)
        self.assertEqual(len(changed), 3)
        self.assertEqual(api.updates, [])
        self.assertIn("Weekly review: 1. First step -> 2. Second step", out)
        self.assertTrue(out.endswith("dry run: nothing changed in Linear\n"))

    def test_refused_update_is_reported(self):
        api = a_team()
        api.success = False
        with self.assertRaisesRegex(linear_recurring.LinearError, "Week report: update refused"):
            self.move(api, "2. Second step", name="Week report")

    def test_values_stored_otherwise_are_reported(self):
        api = a_team()
        api.store = {"projectId": "p1", "schedule": None}
        with self.assertRaisesRegex(linear_recurring.LinearError, "Week report: .* of projectId, schedule;"):
            self.move(api, "2. Second step", name="Week report")

    def test_errors(self):
        for kwargs, message in (({"to": "Nowhere", "name": "Week report"}, "no project is named 'Nowhere'"),
                                ({"to": "Admin", "source": "Nowhere"}, "no project is named 'Nowhere'"),
                                ({"to": "Admin", "name": "Nothing"}, "no recurring issue is named 'Nothing'"),
                                ({"to": "Admin", "name": "twin"}, "several recurring issues are named 'twin'")):
            api = a_team()
            api.templates.update(FakeLinear({"Twin": recurring("p1"), "TWIN": recurring("p2")}).templates)
            with self.subTest(kwargs), self.assertRaisesRegex(linear_recurring.LinearError, message):
                self.move(api, **kwargs)
            self.assertEqual(api.updates, [])


LABELS = [{"id": "l-admin", "name": "Admin", "isGroup": False, "team": None, "parent": None},
          {"id": "l-promo", "name": "Promotion", "isGroup": False, "team": {"key": "ABC"}, "parent": {"name": "Area"}},
          {"id": "l-other", "name": "Promotion", "isGroup": False, "team": {"key": "XYZ"}, "parent": None},
          {"id": "l-bilan", "name": "Bilan", "isGroup": False, "team": None, "parent": {"name": "Type"}},
          {"id": "l-bilan2", "name": "Bilan", "isGroup": False, "team": None, "parent": {"name": "Area"}},
          {"id": "l-type", "name": "Type", "isGroup": True, "team": None, "parent": None}]
STATES = [{"id": "s-backlog", "name": "Backlog", "type": "backlog", "position": 0},
          {"id": "s-later", "name": "Later", "type": "unstarted", "position": 2},
          {"id": "s-todo", "name": "Todo", "type": "unstarted", "position": 1}]
NOW = datetime.datetime(2026, 12, 3, 12, tzinfo=datetime.timezone.utc)


class FakeLinearCreating(FakeLinear):
    """Also creates recurring issues and their first ticket, like Linear, dropping the labels in `drop`;
    the first ticket shows up after `late` searches."""

    def __init__(self, templates=None, drop=(), late=0):
        super().__init__(templates or {"Week report": recurring("p1")}, page=10)
        self.drop, self.late = set(drop), late
        self.created, self.issues = [], []
        self.descriptions = {("ABC", 12): "## Goal\nReview the week."}

    def __call__(self, query, variables):
        if query == linear_recurring.TEAM:
            return {"team": {"id": "team-abc", "states": {"nodes": STATES}}}
        if query == linear_recurring.LABELS:
            return {"issueLabels": {"nodes": [label for label in LABELS
                                              if label["name"].casefold() == variables["name"].casefold()]}}
        if query == linear_recurring.ISSUE:
            key = (variables["team"], int(variables["number"]))
            return {"issues": {"nodes": [{"description": self.descriptions[key]}] if key in self.descriptions else []}}
        if query == linear_recurring.CREATE:
            data = variables["input"]["templateData"]
            self.created.append(variables["input"])
            template_id = f"id-{variables['input']['name']}"
            self.issues.append({"identifier": "ABC-99", "url": "https://linear.app/x/issue/ABC-99", "title": data["title"],
                                "dueDate": data["schedule"]["startAt"], "estimate": data.get("estimate"),
                                "state": {"id": data["stateId"]}, "project": {"id": data["projectId"]},
                                "labels": {"nodes": [{"id": i} for i in data["labelIds"] if i not in self.drop]},
                                "recurringIssueTemplate": {"id": template_id}})
            self.issues.append({**self.issues[-1], "identifier": "ABC-98", "recurringIssueTemplate": None})
            self.issues.reverse()
            return {"templateCreate": {"success": self.success, "template": {"id": template_id}}}
        if query == linear_recurring.OCCURRENCES:
            self.since = variables["since"]
            if self.late:
                self.late -= 1
                return {"issues": {"nodes": []}}
            return {"issues": {"nodes": [i for i in self.issues if i["title"] == variables["title"]]}}
        return super().__call__(query, variables)


class CreateTest(unittest.TestCase):
    def create(self, api, **kwargs):
        out, waits = io.StringIO(), []
        arguments = {"team": "ABC", "title": "Weekly review", "project": "admin", "start": "2026-12-07", **kwargs}
        identifier = linear_recurring.create(api, out=out, now=NOW, sleep=waits.append, **arguments)
        return identifier, out.getvalue(), waits

    def test_template_data_sent(self):
        api = FakeLinearCreating()
        identifier, _, _ = self.create(api, every=2, labels=["admin", "Promotion"], estimate=3, description="Do it")
        self.assertEqual(identifier, "ABC-99")
        self.assertEqual(api.created, [{"type": "recurringIssue", "teamId": "team-abc", "name": "Weekly review",
                                        "templateData": {
            "title": "Weekly review", "description": "Do it", "priority": 0, "labelIds": ["l-admin", "l-promo"],
            "stateId": "s-todo", "projectId": "p3", "teamId": "team-abc", "estimate": 3,
            "schedule": {"startAt": "2026-12-07", "type": "weeks", "interval": 2}}}])
        self.assertEqual(api.since, NOW.isoformat())

    def test_without_estimate_nor_labels(self):
        api = FakeLinearCreating()
        self.create(api)
        data = api.created[0]["templateData"]
        self.assertNotIn("estimate", data)
        self.assertEqual((data["labelIds"], data["description"]), ([], ""))

    def test_first_ticket_announced_then_reported(self):
        _, out, _ = self.create(FakeLinearCreating(), labels=["Admin"], estimate=1)
        self.assertEqual(out.splitlines(), [
            "Weekly review | Admin | every week on Monday | labels: Admin | estimate: 1 | description: 0 characters",
            "Linear creates its first ticket at once, due 2026-12-07",
            "created: ABC-99 https://linear.app/x/issue/ABC-99"])

    def test_dry_run_creates_nothing(self):
        api = FakeLinearCreating()
        identifier, out, _ = self.create(api, dry_run=True)
        self.assertEqual((identifier, api.created), (None, []))
        self.assertIn("Linear creates its first ticket at once, due 2026-12-07", out)
        self.assertTrue(out.endswith("dry run: nothing created in Linear\n"))

    def test_dropped_label_is_reported(self):
        api = FakeLinearCreating(drop={"l-promo"})
        with self.assertRaisesRegex(linear_recurring.LinearError, "ABC-99: Linear did not keep label Promotion;"):
            self.create(api, labels=["Admin", "Promotion"])

    def test_first_ticket_found_after_a_wait(self):
        _, _, waits = self.create(FakeLinearCreating(late=2))
        self.assertEqual(waits, [linear_recurring.OCCURRENCE_WAIT] * 2)

    def test_first_ticket_never_found(self):
        api = FakeLinearCreating(late=linear_recurring.OCCURRENCE_TRIES)
        with self.assertRaisesRegex(linear_recurring.LinearError, "first ticket was not found"):
            self.create(api)

    def test_refused_creation_is_reported(self):
        api = FakeLinearCreating()
        api.success = False
        with self.assertRaisesRegex(linear_recurring.LinearError, "Weekly review: creation refused"):
            self.create(api)

    def test_errors_create_nothing(self):
        for kwargs, message in (({"title": "week REPORT"}, "a recurring issue named 'Week report' already exists"),
                                ({"project": "Nowhere"}, "no project is named 'Nowhere'"),
                                ({"labels": ["Nothing"]}, "no label is named 'Nothing' in team ABC"),
                                ({"labels": ["Type"]}, "no label is named 'Type'"),
                                ({"labels": ["Bilan"]}, r"several labels are named 'Bilan' in team ABC \(groups: Area, Type\)"),
                                ({"start": "07/12/2026"}, "is not a date YYYY-MM-DD"),
                                ({"every": 0}, "at least 1 week")):
            api = FakeLinearCreating()
            with self.subTest(kwargs), self.assertRaisesRegex(linear_recurring.LinearError, message):
                self.create(api, **kwargs)
            self.assertEqual(api.created, [])

    def test_team_without_unstarted_state(self):
        with mock.patch.object(sys.modules[__name__], "STATES", STATES[:1]), \
                self.assertRaisesRegex(linear_recurring.LinearError, "team ABC has no unstarted state"):
            self.create(FakeLinearCreating())

    def test_description_of_a_ticket(self):
        api = FakeLinearCreating()
        self.assertEqual(linear_recurring.issue_description(api, "abc-12"), "## Goal\nReview the week.")
        for identifier, message in (("ABC-13", "no ticket ABC-13"), ("review", "not a ticket identifier")):
            with self.subTest(identifier), self.assertRaisesRegex(linear_recurring.LinearError, message):
                linear_recurring.issue_description(api, identifier)


# Weekly cycles of a team in UTC+1, starting on Monday at midnight local time.
CYCLES = [{"id": f"c{n}", "number": n, "startsAt": f"2026-{start}T23:00:00.000Z", "endsAt": f"2026-{end}T23:00:00.000Z"}
          for n, start, end in [(5, "11-29", "12-06"), (6, "12-06", "12-13"), (7, "12-13", "12-20")]]
MONDAY_MORNING = datetime.datetime(2026, 12, 7, 8, tzinfo=datetime.timezone.utc)


class FakeLinearCycles:
    """Team ABC with `CYCLES` and its open tickets {identifier: due date} without cycle."""

    def __init__(self, dated, page=1, keep=True):
        self.dated = [{"id": f"id-{i}", "identifier": i, "dueDate": due} for i, due in dated.items()]
        self.page = page
        self.keep = keep
        self.cycles = {}

    def __call__(self, query, variables):
        if query in (linear_recurring.CYCLES, linear_recurring.DATED):
            connection = "cycles" if query == linear_recurring.CYCLES else "issues"
            nodes = CYCLES if connection == "cycles" else self.dated
            start = int(variables["after"] or 0)
            end = start + self.page
            return {"team": {connection: {"nodes": nodes[start:end], "pageInfo": {
                "hasNextPage": end < len(nodes), "endCursor": str(end)}}}}
        if query == linear_recurring.SET_CYCLE:
            cycle = variables["input"]["cycleId"]
            self.cycles[variables["id"]] = cycle
            return {"issueUpdate": {"success": True, "issue": {
                "identifier": variables["id"], "cycle": {"id": cycle} if self.keep else None}}}
        raise AssertionError(f"unexpected query {query}")


class CycleOfTest(unittest.TestCase):
    def number(self, due, now=MONDAY_MORNING):
        cycle = linear_recurring.cycle_of(due, CYCLES, now)
        return cycle and cycle["number"]

    def test_the_cycle_holding_the_due_date(self):
        self.assertEqual([self.number(d) for d in ("2026-12-07", "2026-12-11", "2026-12-13", "2026-12-14")],
                         [6, 6, 6, 7])

    def test_a_past_due_date_goes_to_the_current_cycle(self):
        self.assertEqual([self.number(d) for d in ("2026-12-04", "2026-11-02")], [6, 6])

    def test_no_cycle_yet(self):
        self.assertIsNone(self.number("2026-12-21"))
        self.assertIsNone(self.number("2026-12-04", now=datetime.datetime(2027, 1, 4, tzinfo=datetime.timezone.utc)))


class PlaceInCyclesTest(unittest.TestCase):
    def place(self, api, dry_run=False):
        out = io.StringIO()
        return linear_recurring.place_in_cycles(api, "ABC", dry_run, out, MONDAY_MORNING), out.getvalue()

    def test_each_dated_ticket_goes_to_its_cycle(self):
        api = FakeLinearCycles({"ABC-3": "2026-12-14", "ABC-1": "2026-12-04", "ABC-2": "2026-12-11"})
        placed, out = self.place(api)
        self.assertEqual(placed, ["ABC-1", "ABC-2", "ABC-3"])
        self.assertEqual(api.cycles, {"id-ABC-1": "c6", "id-ABC-2": "c6", "id-ABC-3": "c7"})
        self.assertIn("ABC-3: due 2026-12-14 -> cycle 7", out)

    def test_a_ticket_beyond_the_last_cycle_stays(self):
        api = FakeLinearCycles({"ABC-4": "2027-01-04", "ABC-2": "2026-12-11"})
        placed, out = self.place(api)
        self.assertEqual((placed, api.cycles), (["ABC-2"], {"id-ABC-2": "c6"}))
        self.assertIn("1 tickets wait for the cycle of their due date: ABC-4", out)

    def test_dry_run_changes_nothing(self):
        api = FakeLinearCycles({"ABC-2": "2026-12-11"})
        placed, out = self.place(api, dry_run=True)
        self.assertEqual((placed, api.cycles), (["ABC-2"], {}))
        self.assertIn("dry run", out)

    def test_cycle_not_kept_is_reported(self):
        with self.assertRaisesRegex(linear_recurring.LinearError, "ABC-2: Linear did not put it in cycle 6"):
            self.place(FakeLinearCycles({"ABC-2": "2026-12-11"}, keep=False))


class MainTest(unittest.TestCase):
    def run_main(self, argv, api=None, key="k"):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(linear_api, "api_key", return_value=key), \
                mock.patch.object(linear_api, "client", return_value=api), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            return linear_recurring.main(argv), out.getvalue(), err.getvalue()

    def test_move_from_the_command_line(self):
        api = a_team()
        code, _, _ = self.run_main(["move", "--team", "ABC", "--from", "Admin", "--to", "p1"], api)
        self.assertEqual((code, api.project("Accounts")), (0, "p1"))

    def test_create_from_the_command_line(self):
        api = FakeLinearCreating()
        code, out, _ = self.run_main(["create", "--team", "ABC", "--title", "Weekly review", "--project", "Admin",
                                      "--start", "2026-12-07", "--description-from", "ABC-12", "--label", "Admin",
                                      "--label", "Promotion", "--estimate", "1", "--every", "2"], api)
        self.assertEqual(code, 0)
        self.assertIn("created: ABC-99", out)
        data = api.created[0]["templateData"]
        self.assertEqual((data["description"], data["labelIds"], data["estimate"], data["schedule"]["interval"]),
                         ("## Goal\nReview the week.", ["l-admin", "l-promo"], 1, 2))

    def test_create_with_a_description_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "review.md"
            path.write_text("Révision *hebdo*", encoding="utf-8")
            api = FakeLinearCreating()
            arguments = ["create", "--team", "ABC", "--title", "Weekly review", "--project", "Admin",
                         "--start", "2026-12-07", "--description-file"]
            code, _, _ = self.run_main(arguments + [str(path)], api)
            self.assertEqual((code, api.created[0]["templateData"]["description"]), (0, "Révision *hebdo*"))
            code, _, err = self.run_main(arguments + [str(path.with_name("missing.md"))], FakeLinearCreating())
            self.assertEqual(code, 1)
            self.assertIn("missing.md", err)

    def test_description_sources_are_exclusive(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
            linear_recurring.main(["create", "--team", "ABC", "--title", "t", "--project", "p", "--start", "2026-12-07",
                                   "--description-from", "ABC-1", "--description-file", "a.md"])

    def test_from_and_name_are_exclusive(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
            linear_recurring.main(["move", "--team", "ABC", "--from", "a", "--name", "b", "--to", "c"])

    def test_cycles_from_the_command_line(self):
        api = FakeLinearCycles({"ABC-2": "2026-12-11"})
        with mock.patch.object(linear_recurring.datetime, "datetime", wraps=datetime.datetime) as clock:
            clock.now.return_value = MONDAY_MORNING
            code, out, _ = self.run_main(["cycles", "--team", "ABC", "--dry-run"], api)
        self.assertEqual((code, api.cycles), (0, {}))
        self.assertIn("ABC-2: due 2026-12-11 -> cycle 6", out)

    def test_missing_key_explains_how_to_set_it(self):
        code, _, err = self.run_main(["list", "--team", "ABC"], key=None)
        self.assertEqual(code, 2)
        self.assertIn("LINEAR_API_KEY", err)

    def test_api_errors_are_reported(self):
        code, _, err = self.run_main(["list", "--team", "XYZ"], a_team())
        self.assertEqual(code, 1)
        self.assertIn("Entity not found", err)


if __name__ == "__main__":
    unittest.main()
