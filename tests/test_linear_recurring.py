"""Tests of plugins/tracking-linear/scripts/linear_recurring.py against a fake Linear API."""

import io
import json
import sys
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

    def test_from_and_name_are_exclusive(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
            linear_recurring.main(["move", "--team", "ABC", "--from", "a", "--name", "b", "--to", "c"])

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
