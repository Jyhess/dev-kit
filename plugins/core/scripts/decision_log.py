#!/usr/bin/env python3
"""The decision log of a project: its layout, its decision lines, and what a branch adds to it.

The log is a folder, one file per decision named `<YYYY-MM-DD>-<slug>.md` and holding its one decision line
(`- <YYYY-MM-DD> <choice>, rather than … — <reason>`), read in file-name order; its README.md is no decision.
One file per decision, so that parallel branches adding one never touch the same file: GitHub ignores
`merge=union` when it judges a pull request's conflicts.

The former layout, one file `LEGACY_LOG` (`<folder>.md`) with a line per decision, is still read at the refs that predate a
project's migration (merge bases, the last periodic review's tag); that fallback goes once every equipped project
has had a periodic review after its migration.
"""

from __future__ import annotations

import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repository  # noqa: E402

LOG = "docs/architecture/decisions"
LEGACY_LOG = f"{LOG}.md"
README = "README.md"
DECISION_PREFIX = "- "
CONTESTED = "— contested:"
FILE_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
SLUG_WORDS = 6  # enough to tell decisions of one day apart, short enough to read in a listing


def decision_lines(text: str) -> list[str]:
    """The decision lines of a text, trailing spaces removed."""
    return [line.rstrip() for line in text.splitlines() if line.startswith(DECISION_PREFIX)]


def choice(line: str) -> str:
    """A decision line without its `contested` part: settling a contested decision keeps its choice."""
    return line.split(CONTESTED)[0].strip()


@dataclass(frozen=True)
class Log:
    """The log at one ref: its decision files by name, or the lines of the former single file."""
    files: dict[str, str] = field(default_factory=dict)
    legacy_lines: list[str] = field(default_factory=list)

    @property
    def legacy(self) -> bool:
        return not self.files

    def lines(self) -> list[str]:
        if self.legacy:
            return list(self.legacy_lines)
        return [line for name in sorted(self.files) if name != README for line in decision_lines(self.files[name])]

    def misnamed(self) -> list[str]:
        """The files that are neither the README nor named after their decision's date and choice (`file_name`,
        numbered or not): a changed choice is a new decision, so it gets a new file."""
        def named_after(name: str) -> bool:
            lines = decision_lines(self.files[name])
            if not FILE_NAME.match(name) or len(lines) != 1:
                return bool(FILE_NAME.match(name))
            stem = file_name(lines[0], set())[:-len(".md")]
            return re.fullmatch(rf"{re.escape(stem)}(-\d+)?\.md", name) is not None
        return [name for name in sorted(self.files) if name != README and not named_after(name)]

    def not_one_decision(self) -> list[str]:
        """The decision files that do not hold exactly one decision line."""
        return [name for name in sorted(self.files)
                if FILE_NAME.match(name) and len(decision_lines(self.files[name])) != 1]


def at(repo: Path, ref: str, path: str = LOG) -> Log:
    """The log at `ref`: the folder's files, else the former single file `<path>.md`; empty without either."""
    names = (repository.output(repo, "ls-tree", "--name-only", f"{ref}:{path}") or "").split("\n")
    names = [name for name in names if name]
    if names:
        texts = repository.blobs(repo, [f"{ref}:{path}/{name}" for name in names])
        return Log(files={name: texts[f"{ref}:{path}/{name}"] or "" for name in names})
    try:
        text = repository.run(repo, "show", f"{ref}:{path}.md", check=True).stdout
    except subprocess.CalledProcessError:
        return Log()
    return Log(legacy_lines=decision_lines(text))


def decision_lines_at(repo: Path, ref: str, path: str = LOG) -> list[str]:
    """The decision lines of the log at `ref`, in file-name order; none when the log is missing there."""
    return at(repo, ref, path).lines()


def added(base: Log, tip: Log) -> list[str]:
    """The decisions `tip` adds to `base`, in the tip's order.

    Between two folders, the lines of the files `base` lacks: settling a decision or rewording its reason keeps its
    file and adds none; a changed choice changes the file's name (`Log.misnamed`). With the former single file on either side, the lines whose choice `base` lacks."""
    if not base.legacy and not tip.legacy:
        return [line for name in sorted(tip.files) if name != README and name not in base.files
                for line in decision_lines(tip.files[name])]
    before = {choice(line) for line in base.lines()}
    return [line for line in tip.lines() if choice(line) not in before]


def slug(text: str) -> str:
    """The first words of a text, in lower-case ASCII joined by hyphens."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    words = re.findall(r"[a-z0-9]+", ascii_text)
    return "-".join(words[:SLUG_WORDS]) or "decision"


def file_name(line: str, taken: set[str]) -> str:
    """The file name of a decision line, `<YYYY-MM-DD>-<slug of its choice>.md`, numbered when `taken` holds it."""
    text = line[len(DECISION_PREFIX):].split(" — ")[0].strip()  # the choice: settling or a new reason keeps the name
    date = DATE.match(text)
    day = date.group(0) if date else "0000-00-00"
    stem = f"{day}-{slug(text[len(day):] if date else text)}"
    name, number = f"{stem}.md", 2
    while name in taken:
        name, number = f"{stem}-{number}.md", number + 1
    return name


def split(text: str, taken: set[str] | frozenset[str] = frozenset()) -> dict[str, str]:
    """The decision files of a former single-file log's text, by name, each holding its line; no name of `taken`."""
    files: dict[str, str] = {}
    for line in decision_lines(text):
        files[file_name(line, set(taken) | set(files))] = line + "\n"
    return files
