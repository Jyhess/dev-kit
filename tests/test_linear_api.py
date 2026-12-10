"""Tests of plugins/tracking-linear/scripts/linear_api.py against a fake Linear API."""

import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "tracking-linear" / "scripts"))
import linear_api  # noqa: E402

QUERY = "query($id: String!) { issue(id: $id) { id } }"


class TransportTest(unittest.TestCase):
    def test_key_from_the_environment(self):
        with mock.patch.dict(os.environ, {"LINEAR_API_KEY": "lin_api_test"}):
            self.assertEqual(linear_api.api_key(), "lin_api_test")

    def test_client_sends_the_key_and_reads_graphql_errors(self):
        sent = {}

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def urlopen(request, timeout):
            sent["auth"] = request.get_header("Authorization")
            return Response(b'{"errors": [{"message": "Entity not found"}]}')

        with mock.patch("urllib.request.urlopen", urlopen):
            with self.assertRaisesRegex(linear_api.LinearError, "Entity not found"):
                linear_api.client("lin_api_test")(QUERY, {"id": "ABC-1"})
        self.assertEqual(sent["auth"], "lin_api_test")



def node(identifier, labels=("Bug",), created="2026-12-01T00:00:00.000Z", description=""):
    return {"identifier": identifier, "createdAt": created, "description": description,
            "labels": {"nodes": [{"name": n} for n in labels]}}


class LinkedIssuesTest(unittest.TestCase):
    def post(self, issue, pages):
        calls = []

        def post(query, variables):
            calls.append(variables)
            if "relations" in query:
                self.assertEqual((variables["team"], variables["number"]), ("ABC", 12))
                return {"issues": {"nodes": [issue] if issue else []}}
            page = pages[variables["after"] or 0]
            return {"issues": {"nodes": page, "pageInfo": {"hasNextPage": page is not pages[-1],
                                                           "endCursor": pages.index(page) + 1}}}
        return post, calls

    def test_related_and_citing_issues_once_each_with_how_they_were_found(self):
        issue = {"relations": {"nodes": [{"relatedIssue": node("ABC-20")}]},
                 "inverseRelations": {"nodes": [{"issue": node("ABC-21", labels=())}]}}
        post, calls = self.post(issue, [[node("ABC-20", description="after ABC-12")],
                                        [node("ABC-22", description="ABC-12 broke", labels=("bug", "UI"))]])
        found = linear_api.linked_issues(post, "ABC-12", "2026-11-30T12:00:00Z")
        self.assertEqual(sorted((i["identifier"], i["related"], tuple(i["labels"])) for i in found),
                         [("ABC-20", True, ("Bug",)), ("ABC-21", True, ()), ("ABC-22", False, ("bug", "UI"))])
        self.assertEqual(calls[1], {"text": "ABC-12", "since": "2026-11-30T12:00:00Z", "after": None})
        self.assertEqual(calls[2]["after"], 1)

    def test_an_identifier_unknown_to_linear_has_only_citing_issues(self):
        post, _ = self.post(None, [[node("ABC-22", description="ABC-12")]])
        found = linear_api.linked_issues(post, "ABC-12", "2026-11-30T12:00:00Z")
        self.assertEqual([(i["identifier"], i["related"]) for i in found], [("ABC-22", False)])


class EstimateTest(unittest.TestCase):
    def test_the_estimate_of_a_known_ticket_and_none_for_an_unknown_one(self):
        def post(query, variables):
            self.assertEqual((variables["team"], variables["number"]), ("ABC", 12))
            return {"issues": {"nodes": nodes}}
        nodes = [{"estimate": 3}]
        self.assertEqual(linear_api.estimate(post, "ABC-12"), 3)
        nodes = []
        self.assertIsNone(linear_api.estimate(post, "ABC-12"))


if __name__ == "__main__":
    unittest.main()
