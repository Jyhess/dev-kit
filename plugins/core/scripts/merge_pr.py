#!/usr/bin/env python3
"""Run the default branch's auto-merge on a pull request: the merge step agents run after `gh pr create`.

    python3 merge_pr.py <pr number>     # from the project's clone or worktree

Copies the `.github/scripts/*.py` of origin's default branch into a temporary folder and runs its
`auto_merge.py <pr number>` there, with the project as working folder: a branch cannot change the check that
judges it. Exits with auto_merge.py's code: non-zero when the description fails its check or GitHub refuses
a read. A default branch without `.github/scripts/auto_merge.py` (a project without auto-merge) does nothing.
Rules: dev-kit's docs/auto-merge.md.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repository  # noqa: E402

SCRIPTS = ".github/scripts"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("number", type=int, help="pull request number")
    args = parser.parse_args()
    project = Path.cwd()
    try:
        repository.run(project, "fetch", "--quiet", "origin", check=True)
        # origin/HEAD is set at clone time only: follow a default branch renamed on GitHub since.
        repository.run(project, "remote", "set-head", "origin", "--auto", check=True)
        default = repository.default_branch(project)
        if default is None:
            sys.exit("origin's default branch is unknown")
        listing = repository.run(project, "ls-tree", "-z", "--name-only", f"{default}:{SCRIPTS}").stdout
        names = [name for name in listing.split("\0") if name.endswith(".py")]
        if "auto_merge.py" not in names:
            print(f"no {SCRIPTS}/auto_merge.py on {default}: this project has no auto-merge, nothing to do.")
            return
        with tempfile.TemporaryDirectory() as folder:
            for name in names:
                text = repository.run(project, "show", f"{default}:{SCRIPTS}/{name}", check=True).stdout
                (Path(folder) / name).write_text(text, encoding="utf-8", newline="")
            code = subprocess.run([sys.executable, str(Path(folder) / "auto_merge.py"), str(args.number)],
                                  cwd=project).returncode
    except subprocess.CalledProcessError as error:
        sys.exit(f"{' '.join(error.cmd)} failed: {error.stderr.strip()}")
    sys.exit(code)


if __name__ == "__main__":
    main()
