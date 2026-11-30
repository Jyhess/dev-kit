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
