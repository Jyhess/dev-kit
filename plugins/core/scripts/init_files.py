"""The file helpers of project-init's scripts (init_project.py, init_architecture.py): a planned change, the
templates it renders or copies, the copies of a template left untouched since a past version (templates_history.py),
and the JSON files it reads."""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Callable

import templates_history

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"


@dataclass
class Change:
    description: str
    apply: Callable[[], None]


def render(template: str, **values: str) -> str:
    return Template((TEMPLATES / template).read_text(encoding="utf-8")).substitute(values)


def write(path: Path, text: str) -> Callable[[], None]:
    def do() -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return do


def read_json(path: Path):
    """A JSON file, which a Windows editor may have saved with a byte order mark."""
    return json.loads(path.read_text(encoding="utf-8-sig"))


def unified_diff(expected: str, actual: str, expected_label: str, actual_label: str,
                 limit: int | None = None) -> str:
    """The diff from `expected` to `actual`, one line of context, cut after `limit` lines when given."""
    lines = list(difflib.unified_diff(expected.splitlines(), actual.splitlines(), expected_label, actual_label,
                                      lineterm="", n=1))
    if limit is not None and len(lines) > limit:
        lines = lines[:limit] + [f"… {len(lines) - limit} more lines"]
    return "\n".join(lines)


# Lines of a hand-edited copy's diff shown in its note: enough for a few edits, short for a rewritten file.
COPY_DIFF_LINES = 40


@dataclass(frozen=True)
class Copy:
    """A file of the project copied from a template: its state, the template's text and the file's."""
    state: str  # "missing", "current", "past" (left untouched since a past version) or "edited"
    wanted: str
    text: str | None


def copy_state(target: Path, relative: str, template: str, values: dict[str, str] | None) -> Copy:
    """Compare the file with the template rendered with `values` (verbatim when they are None) and its past
    versions, rendered with the same values: a copy rendered with other answers counts as edited."""
    wanted = (TEMPLATES / template).read_text(encoding="utf-8") if values is None else render(template, **values)
    path = target / relative
    if not path.exists():
        return Copy("missing", wanted, None)
    text = path.read_text(encoding="utf-8")
    if text == wanted:
        return Copy("current", wanted, text)
    return Copy("past" if templates_history.is_past_copy(template, text, values) else "edited", wanted, text)


def plan_copy(target: Path, relative: str, template: str, values: dict[str, str] | None = None,
              writer: Callable[[Path, str, str], Callable[[], None]] | None = None,
              update_note: str | None = None) -> tuple[list[Change], list[str]]:
    """Write a template rendered with `values` (verbatim when they are None) to a missing file or over an untouched
    copy of a past version, with `update_note` ({} for the path) then; a copy edited by hand is kept and reported
    with its diff. `writer(target, relative, text)` writes the file (default: a plain file)."""
    copy = copy_state(target, relative, template, values)
    write_text = writer or (lambda folder, path, content: write(folder / path, content))
    if copy.state == "missing":
        return [Change(f"create {relative}", write_text(target, relative, copy.wanted))], []
    if copy.state == "past":
        notes = [update_note.format(relative)] if update_note else []
        return [Change(f"update {relative} (untouched copy of a past template)",
                       write_text(target, relative, copy.wanted))], notes
    if copy.state == "edited":
        return [], [f"{relative} edited by hand, kept; its diff from the current template:\n"
                    + unified_diff(copy.wanted, copy.text, f"template {template}", relative, COPY_DIFF_LINES)]
    return [], []


def copy_templates(target: Path, files: dict[str, str],
                   update_note: str | None = None) -> tuple[list[Change], list[str]]:
    """Copy the templates verbatim (plan_copy)."""
    changes, notes = [], []
    for path, template in files.items():
        copied, copy_notes = plan_copy(target, path, template, update_note=update_note)
        changes += copied
        notes += copy_notes
    return changes, notes
