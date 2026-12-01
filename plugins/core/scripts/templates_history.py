#!/usr/bin/env python3
"""Past versions of the templates project-init copies whole into a project, so that it can update a copy left
untouched since an older version.

    python3 templates_history.py    # record the previous version of each template changed since its last record

templates_history.json holds, for each template (path under plugins/core/templates): `current`, the sha256 of
the text last recorded, and its past versions: as `texts` when they have placeholders (a copy is compared with
their rendering), as sha256 `hashes` otherwise. Recording finds the version whose sha256 is `current` in the
template's git log, so run it from the dev-kit repository after changing a template; tests/test_templates_history.py
fails until then.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from functools import cache
from pathlib import Path
from string import Template

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repository  # noqa: E402

HISTORY = Path(__file__).resolve().parent / "templates_history.json"
TEMPLATES = Path(__file__).resolve().parents[1] / "templates"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@cache
def load(history: Path = HISTORY) -> dict[str, dict]:
    return json.loads(history.read_text(encoding="utf-8"))


def is_past_copy(template: str, copy: str, values: dict[str, str] | None = None, history: Path = HISTORY) -> bool:
    """True when `copy` is a past version of the template, rendered with `values` (verbatim when None).
    A template without a history entry raises KeyError: every template copied whole must be recorded."""
    entry = load(history)[template]
    if digest(copy) in entry.get("hashes", []):
        return True
    return any((text if values is None else Template(text).safe_substitute(values)) == copy
               for text in entry.get("texts", []))


def past_texts(template: str, history: Path = HISTORY) -> list[str]:
    """The past versions of the template recorded as texts, oldest first."""
    return list(load(history)[template].get("texts", []))


def has_placeholders(text: str) -> bool:
    """True when rendering the text could change it: a placeholder, or an escaped `$$`."""
    return bool(Template(text).get_identifiers()) or "$$" in text


def unrecorded(history: dict[str, dict], templates: Path = TEMPLATES) -> list[str]:
    """The templates of the history whose text is not the one recorded as current."""
    return [name for name, entry in history.items()
            if digest((templates / name).read_text(encoding="utf-8")) != entry["current"]]


def git_versions(templates: Path, name: str) -> list[str]:
    """The texts of the template in its git log, newest first, with LF line endings as `read_text` gives them."""
    top = Path(repository.run(templates, "rev-parse", "--show-toplevel", check=True).stdout.strip()).resolve()
    relative = (templates / name).resolve().relative_to(top).as_posix()
    return [repository.run(top, "show", f"{commit}:{relative}", check=True).stdout.replace("\r\n", "\n")
            for commit in repository.run(top, "log", "--format=%H", "--", relative, check=True).stdout.split()]


def record(history_file: Path = HISTORY, templates: Path = TEMPLATES) -> list[str]:
    """Add the recorded version of each changed template to its past versions; return the templates recorded."""
    history = json.loads(history_file.read_text(encoding="utf-8"))
    changed = unrecorded(history, templates)
    for name in changed:
        entry = history[name]
        previous = next((text for text in git_versions(templates, name) if digest(text) == entry["current"]), None)
        if previous is None:
            raise LookupError(f"{name}: no version with the recorded sha256 in its git log")
        if has_placeholders(previous):
            entry.setdefault("texts", []).append(previous)
        else:
            entry.setdefault("hashes", []).append(entry["current"])
        entry["current"] = digest((templates / name).read_text(encoding="utf-8"))
    history_file.write_text(json.dumps(history, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return changed


def main() -> None:
    try:
        changed = record()
    except (LookupError, OSError, subprocess.SubprocessError) as exc:
        print(f"templates_history: {exc}", file=sys.stderr)
        sys.exit(1)
    print("\n".join(f"recorded: {name}" for name in changed) or "Nothing to record.")


if __name__ == "__main__":
    main()
