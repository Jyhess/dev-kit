#!/usr/bin/env python3
"""The Linear GraphQL API, shared by the scripts that reach Linear.

The personal API key is read from the `LINEAR_API_KEY` environment variable
(on Windows, also from the user environment, so that a key set after Claude
Code started is found). Nothing is stored in a repository.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.linear.app/graphql"

KEY_HELP = """LINEAR_API_KEY is not set.

Create a personal API key in Linear: Settings > Account > Security & access >
Personal API keys (https://linear.app/settings/account/security), then set it
without writing it in a repository or in your shell history:

  PowerShell (Windows):
    [Environment]::SetEnvironmentVariable('LINEAR_API_KEY', (Read-Host 'Linear API key' -MaskInput), 'User')

  zsh (macOS), then open a new terminal:
    read -s 'k?Linear API key: ' && echo "export LINEAR_API_KEY='$k'" >> ~/.zshrc && unset k
"""


class LinearError(Exception):
    pass


def api_key() -> str | None:
    """The key from the environment, or on Windows from the user environment."""
    key = os.environ.get("LINEAR_API_KEY")
    if key or sys.platform != "win32":
        return key or None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as env:
            return winreg.QueryValueEx(env, "LINEAR_API_KEY")[0] or None
    except OSError:
        return None


def client(key: str):
    """A function that sends a GraphQL query to Linear and returns its data."""
    def post(query: str, variables: dict) -> dict:
        body = json.dumps({"query": query, "variables": variables}).encode()
        request = urllib.request.Request(API, data=body, headers={
            "Content-Type": "application/json", "Authorization": key,
            "User-Agent": "dev-kit"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.load(response)
        except urllib.error.HTTPError as error:
            try:
                payload = json.load(error)
            except ValueError:
                raise LinearError(f"Linear API: HTTP {error.code}") from None
        except urllib.error.URLError as error:
            raise LinearError(f"Linear API unreachable: {error.reason}") from None
        if payload.get("errors"):
            raise LinearError("Linear API: " + "; ".join(e.get("message", "?") for e in payload["errors"]))
        return payload["data"]
    return post


def run(action) -> int:
    """A script's exit code after calling `action` with a client: 2 without key (with the help), 1 on a Linear error."""
    key = api_key()
    if not key:
        print(KEY_HELP, file=sys.stderr)
        return 2
    try:
        action(client(key))
    except LinearError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


def team_nodes(post, query: str, team: str, connection: str) -> list[dict]:
    """Every node of `team { <connection>(after: $after) }`, page after page; `query` takes `$team` and `$after`."""
    nodes, after = [], None
    while True:
        page = post(query, {"team": team, "after": after})["team"][connection]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return nodes
        after = page["pageInfo"]["endCursor"]


ISSUE_FIELDS = "identifier createdAt description labels { nodes { name } }"

# A filter rather than `issue(id:)`, which fails on an identifier Linear does not know.
RELATED = """query($team: String!, $number: Float!) {
  issues(filter: {team: {key: {eq: $team}}, number: {eq: $number}}) { nodes {
    relations { nodes { relatedIssue { %s } } }
    inverseRelations { nodes { issue { %s } } }
  } }
}""" % (ISSUE_FIELDS, ISSUE_FIELDS)

ESTIMATE = """query($team: String!, $number: Float!) {
  issues(filter: {team: {key: {eq: $team}}, number: {eq: $number}}) { nodes { estimate } }
}"""

CITING = """query($text: String!, $since: DateTimeOrDuration!, $after: String) {
  issues(first: 100, after: $after,
         filter: {createdAt: {gte: $since}, description: {containsIgnoreCase: $text}}) {
    nodes { %s }
    pageInfo { hasNextPage endCursor }
  }
}""" % ISSUE_FIELDS


def linked_issues(post, identifier: str, since: str) -> list[dict]:
    """The issues related to `identifier` either way, and those created since `since` whose description contains it.

    Each issue comes once, as {identifier, createdAt, description, labels (names), related}; `related` tells a
    relation from a mere text match, which may be another identifier (`ABC-120` for `ABC-12`).
    """
    found: dict[str, dict] = {}
    team, number = identifier.rsplit("-", 1)
    related = []
    for issue in post(RELATED, {"team": team, "number": float(number)})["issues"]["nodes"]:
        related += [n["relatedIssue"] for n in issue["relations"]["nodes"]]
        related += [n["issue"] for n in issue["inverseRelations"]["nodes"]]
    for node in related:
        found[node["identifier"]] = _record(node, True)
    after = None
    while True:
        page = post(CITING, {"text": identifier, "since": since, "after": after})["issues"]
        for node in page["nodes"]:
            found.setdefault(node["identifier"], _record(node, False))
        if not page["pageInfo"]["hasNextPage"]:
            return list(found.values())
        after = page["pageInfo"]["endCursor"]


def estimate(post, identifier: str) -> float | None:
    """The estimate of `identifier`; None when it has none or Linear does not know it."""
    team, number = identifier.rsplit("-", 1)
    nodes = post(ESTIMATE, {"team": team, "number": float(number)})["issues"]["nodes"]
    return nodes[0]["estimate"] if nodes else None


def _record(node: dict, related: bool) -> dict:
    return {"identifier": node["identifier"], "createdAt": node["createdAt"], "description": node.get("description") or "",
            "labels": [label["name"] for label in (node.get("labels") or {}).get("nodes", [])], "related": related}
