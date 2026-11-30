#!/usr/bin/env python3
"""Tell the agent when an edit writes an excuse for a shortcut instead of the clean version.

Run by the core plugin on `PostToolUse` for Edit, Write and MultiEdit. Two kinds of hits:

- an added line of a file that is not a doc (vocabulary_check.is_doc) holding a word of MARKERS,
  or a `TODO` comment citing no ticket (ticket_refs.TICKET_CITATION); text in quotes or backticks
  is skipped, so code naming a marker does not fire;
- a new Markdown file inside the session's folder, outside ALLOWED_MD_DIRS and ALLOWED_MD_NAMES.

The added lines are the `+` lines of the tool's `structuredPatch`, else the lines of the new text
missing from the old one. On a hit, Claude gets the lines and the rule in `additionalContext`.

Never blocks the edit: it always exits 0 and prints nothing or one JSON object.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ticket_refs import TICKET_CITATION  # noqa: E402
from vocabulary_check import is_doc  # noqa: E402

MARKERS = re.compile(
    r"\b(?:hack(?:s|y|ed)?|work-?arounds?|for simplicity|for now|quick fix|good enough"
    r"|temporary (?:fix|solution|workaround|hack))\b", re.IGNORECASE)
TODO_COMMENT = re.compile(r"(?:^|#|//|/\*|\*|--|;|<!--)\s*TODO\b")
QUOTED = re.compile(r"\"(?:\\.|[^\"\\])*\"|(?<!\w)'(?:\\.|[^'\\])*'(?!\w)|`[^`]*`")
ALLOWED_MD_DIRS = frozenset({"docs", ".github", ".claude", "agents", "commands", "rules", "skills", "templates"})
ALLOWED_MD_NAMES = frozenset({"README.md", "AGENTS.md", "CLAUDE.md"})
SHOWN_CHARS = 160
RULE = ("Shortcut excuse: do the clean version, or, beyond the clean-up share, make it a known limitation "
        "listed in the PR (shared rules, Known limitations); a comment, a Markdown file or a TODO never "
        "excuses a shortcut, and a Markdown file is created only when the user or a project rule asks for it.")


def excuse(line: str) -> bool:
    code = QUOTED.sub("", line)
    if MARKERS.search(code):
        return True
    return bool(TODO_COMMENT.search(code)) and not TICKET_CITATION.search(line)


def _lines(text) -> list[str]:
    return text.splitlines() if isinstance(text, str) else []


def added_lines(tool: str, given: dict, response: dict) -> list[str]:
    patch = response.get("structuredPatch")
    if patch:
        return [line[1:] for hunk in patch if isinstance(hunk, dict)
                for line in hunk.get("lines", []) if isinstance(line, str) and line.startswith("+")]
    if tool == "Write":
        pairs = [(response.get("originalFile"), given.get("content"))]
    elif tool == "MultiEdit":
        pairs = [(e.get("old_string"), e.get("new_string")) for e in given.get("edits", []) if isinstance(e, dict)]
    else:
        pairs = [(given.get("old_string"), given.get("new_string"))]
    added = []
    for old, new in pairs:
        before = set(_lines(old))
        added += [line for line in _lines(new) if line not in before]
    return added


def _normal(path: str) -> str:
    path = path.replace("\\", "/").rstrip("/")
    return path.casefold() if re.match(r"[A-Za-z]:", path) else path


def relative(path: str, cwd: str) -> str | None:
    """The path from the session's folder, None outside it."""
    if not path or not cwd:
        return None
    root, full = _normal(cwd), _normal(path)
    if not full.startswith(root + "/"):
        return None
    return path.replace("\\", "/")[len(root) + 1:]


def new_markdown_allowed(path: str) -> bool:
    *dirs, name = path.split("/")
    return name in ALLOWED_MD_NAMES or any(part in ALLOWED_MD_DIRS for part in dirs)


def findings(event: dict) -> list[str]:
    tool = event.get("tool_name")
    given = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    response = event.get("tool_response") if isinstance(event.get("tool_response"), dict) else {}
    path = relative(str(given.get("file_path") or ""), str(event.get("cwd") or ""))
    if path is None:
        return []
    if path.lower().endswith(".md"):
        created = tool == "Write" and response.get("type") == "create"
        return [] if not created or new_markdown_allowed(path) else [f"{path}: new Markdown file"]
    if is_doc(path):
        return []
    found = []
    for line in added_lines(tool, given, response):
        if excuse(line):
            text = line.strip()
            found.append(f"{path}: {text[:SHOWN_CHARS] + '…' if len(text) > SHOWN_CHARS else text}")
    return found


def main() -> None:
    try:
        event = json.loads(sys.stdin.buffer.read() or b"{}")
        found = findings(event) if isinstance(event, dict) else []
    except ValueError:
        found = []
    if found:
        context = "\n".join([RULE, *found])
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}))


if __name__ == "__main__":
    main()
