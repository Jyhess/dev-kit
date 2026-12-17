"""Run git in a repository, read its files and tell its docs from its code.

The main clone, also seen from one of its worktrees, is shared by the hooks and scripts that keep files in it
(the ignored `.private-words`, `history/`, a wiki beside it). Git prints paths in UTF-8, whatever the console
encoding (cp1252 on Windows).
"""

from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

# A git command that hangs (network, lock) would freeze a hook or the unattended journal.
TIMEOUT_S = 60
MAIN_CLONE_TIMEOUT_S = 5
DOC_SUFFIXES = {".md", ".markdown", ".txt", ".rst"}
ZERO_SHA = re.compile(r"^0+$")


def run(folder: Path, *args: str, timeout: float = TIMEOUT_S, check: bool = False) -> subprocess.CompletedProcess:
    """git in `folder`, never prompting; raises like subprocess.run (OSError, TimeoutExpired, CalledProcessError)."""
    # core.quotePath=false: non-ASCII paths as they are, not quoted with octal escapes.
    return subprocess.run(["git", "-C", str(folder), "-c", "core.quotePath=false", *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout, check=check,
                          env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))


def output(folder: Path, *args: str, timeout: float = TIMEOUT_S) -> str | None:
    """Output of git in `folder`; None when it fails, times out or git is missing."""
    try:
        result = run(folder, *args, timeout=timeout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return result.stdout if result.returncode == 0 else None


def latest_tag(folder: Path, prefix: str) -> tuple[str, datetime] | None:
    """The last tag named `<prefix><YYYY-MM-DD>` and its commit's date in UTC; None without one; raises like `run`."""
    tags = run(folder, "tag", "--list", prefix + "*", "--sort=-refname", check=True).stdout.split()
    if not tags:
        return None
    date = run(folder, "log", "-1", "--format=%cI", tags[0], check=True).stdout.strip()
    return tags[0], datetime.fromisoformat(date).astimezone(timezone.utc)


def tag_exists(folder: Path, tag: str) -> bool:
    return bool(run(folder, "tag", "--list", tag, check=True).stdout.strip())


def default_branch(folder: Path, timeout: float = TIMEOUT_S) -> str | None:
    """`origin/main` when origin's default branch is known, else None; raises like `run`."""
    ref = run(folder, "rev-parse", "--abbrev-ref", "origin/HEAD", timeout=timeout)
    return ref.stdout.strip() if ref.returncode == 0 and ref.stdout.strip() != "origin/HEAD" else None


class PushedRef(NamedTuple):
    """A line of the pre-push hook's stdin; `remote_sha` is None for a ref new on the remote."""
    local_ref: str
    local_sha: str
    remote_ref: str
    remote_sha: str | None


def pushed_refs(lines: list[str]) -> list[PushedRef]:
    """The pushed refs of the pre-push stdin lines, deleted refs skipped."""
    refs = []
    for line in lines:
        parts = line.split()
        if len(parts) != 4 or ZERO_SHA.match(parts[1]):
            continue
        refs.append(PushedRef(parts[0], parts[1], parts[2], None if ZERO_SHA.match(parts[3]) else parts[3]))
    return refs


def blobs(folder: Path, specs: list[str], timeout: float = TIMEOUT_S) -> dict[str, str | None]:
    """Text of each `<commit>:<path>` in one git call; None for a missing one. Raises like `run`."""
    if not specs:
        return {}
    out = subprocess.run(["git", "-C", str(folder), "cat-file", "--batch"],
                         input="".join(f"{spec}\n" for spec in specs).encode("utf-8"), capture_output=True,
                         timeout=timeout, check=True, env=dict(os.environ, GIT_TERMINAL_PROMPT="0")).stdout
    texts, at = {}, 0
    for spec in specs:
        end = out.index(b"\n", at)
        header = out[at:end].split()
        at = end + 1
        if len(header) == 3 and header[1] == b"blob":
            size = int(header[2])
            texts[spec] = out[at:at + size].decode("utf-8", errors="replace")
            at += size + 1
        else:
            texts[spec] = None
    return texts


def main_clone(folder: Path) -> Path | None:
    """Working tree of the main clone of the repository holding `folder`; None outside a repository."""
    common = output(folder, "rev-parse", "--path-format=absolute", "--git-common-dir", timeout=MAIN_CLONE_TIMEOUT_S)
    if common is None:
        return None
    common_dir = Path(common.strip())
    return common_dir.parent if common_dir.name == ".git" else None


def staged_lines(project: Path) -> dict[str, list[tuple[int, str]]]:
    """Added lines of the staged changes: {path: [(line number, text)]}."""
    diff = output(project, "diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--diff-filter=AMR") or ""
    lines: dict[str, list[tuple[int, str]]] = {}
    path, number = None, 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            # git ends the name with a TAB when it holds a space
            path = line[6:].rstrip("\t") if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            number = int(re.search(r"\+(\d+)", line).group(1))
        elif line.startswith("+") and path:
            lines.setdefault(path, []).append((number, line[1:]))
            number += 1
    return lines


def tracked_files(folder: Path) -> list[Path]:
    listed = output(folder, "ls-files", "-z")
    if listed is None:
        return []
    return [folder / name for name in listed.split("\0") if name]


def read_text(path: Path) -> str | None:
    """Text of a file, None for a binary or unreadable one."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.decode("utf-8", errors="replace")


def is_doc(path: str) -> bool:
    return Path(path).suffix.lower() in DOC_SUFFIXES
