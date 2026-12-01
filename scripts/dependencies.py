#!/usr/bin/env python3
"""Check dev-kit's own dependencies between its script folders against docs/architecture.json.

    python3 scripts/dependencies.py

A component is a folder holding Python files (tests/ apart: a test may import any component).
`components` maps each one to the components it may import, `allowed_cycles` admits a known
cycle: the format and the rules of the generated JS/TS projects (`declaration_problems` and
`import_problems` of the template architecture.py). A script reaches another folder by
`sys.path.insert`, read statically anywhere in the file: its folders are its own and its insert
targets. Besides those rules, the check fails when an insert cannot be read or targets no
component, or an import resolves in none of its file's folders (nor the standard library, nor
the `external` modules) or in several. `unchecked_inserts` lists the files whose unreadable
inserts are skipped, the ones computed at run time; their readable ones are still checked.

Not read: a script run by another as a process (`python3 <folder>/x.py`), and dynamic imports
(`importlib`, `runpy`).
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "core" / "templates" / "github-scripts"))
from architecture import ARCHITECTURE_JSON, declaration_problems, import_problems  # noqa: E402

TESTS = "tests"


class Unreadable(Exception):
    """An expression the static evaluator does not read."""


def python_files(root: Path) -> list[str]:
    """The tracked Python files of the repository, as POSIX paths relative to it."""
    output = subprocess.run(["git", "ls-files", "*.py"], cwd=root, capture_output=True, text=True,
                            stdin=subprocess.DEVNULL, check=True).stdout
    return [line for line in output.splitlines() if line]


def folder(file: str) -> str:
    return str(PurePosixPath(file).parent)


class Evaluator:
    """Evaluates the path expressions of a script: `Path(__file__)`, `.resolve()`, `.parent`, `.parents[n]`,
    `/ "name"`, `str()` and module-level names; the result is a POSIX path relative to the repository."""

    def __init__(self, file: str, tree: ast.Module):
        self.file = file
        self.names = {target.id: node.value for node in tree.body if isinstance(node, ast.Assign)
                      for target in node.targets if isinstance(target, ast.Name)}

    def path(self, node: ast.expr) -> PurePosixPath:
        if isinstance(node, ast.Name):
            if node.id == "__file__":
                return PurePosixPath(self.file)
            if node.id in self.names:
                return self.path(self.names[node.id])
        elif isinstance(node, ast.Call) and len(node.args) == 1 and not node.keywords:
            if isinstance(node.func, ast.Name) and node.func.id in {"Path", "str"}:
                return self.path(node.args[0])
        elif isinstance(node, ast.Call) and not node.args and isinstance(node.func, ast.Attribute):
            if node.func.attr == "resolve":
                return self.path(node.func.value)
        elif isinstance(node, ast.Attribute) and node.attr == "parent":
            return self.path(node.value).parent
        elif (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute)
              and node.value.attr == "parents" and isinstance(node.slice, ast.Constant)):
            parents = self.path(node.value.value).parents
            if isinstance(node.slice.value, int) and 0 <= node.slice.value < len(parents):
                return parents[node.slice.value]
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and isinstance(node.right, ast.Constant):
            return self.path(node.left) / node.right.value
        raise Unreadable(ast.unparse(node))


def is_path_insert(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "insert"
            and ast.unparse(node.func.value) == "sys.path" and len(node.args) == 2)


def imported_modules(tree: ast.Module) -> set[str]:
    """The top-level names of the absolute imports, anywhere in the file."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def modules_by_folder(files: list[str]) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for file in files:
        path = PurePosixPath(file)
        if path.name == "__init__.py":
            found.setdefault(str(path.parent.parent), set()).add(path.parent.name)
        else:
            found.setdefault(str(path.parent), set()).add(path.stem)
    return found


def check(root: Path, files: list[str]) -> list[str]:
    """The problems of the repository at root, whose Python files are files."""
    try:
        declaration = json.loads((root / ARCHITECTURE_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [f"{ARCHITECTURE_JSON}: unreadable architecture file ({error})"]
    declared = {name: set(allowed) for name, allowed in declaration.get("components", {}).items()}
    external = set(declaration.get("external", []))
    unchecked = set(declaration.get("unchecked_inserts", []))
    cycles = [tuple(names) for names in declaration.get("allowed_cycles", [])]
    files = sorted(file for file in files if PurePosixPath(file).parts[0] != TESTS)
    modules = modules_by_folder(files)
    in_code: dict[str, str] = {}
    for file in files:
        in_code.setdefault(folder(file), file)
    problems: list[str] = []
    imports: list[tuple[str, str, str, str]] = []
    for file in files:
        source = folder(file)
        tree = ast.parse((root / file).read_text(encoding="utf-8"), filename=file)
        evaluator = Evaluator(file, tree)
        folders = [source]
        for node in ast.walk(tree):
            if not is_path_insert(node):
                continue
            try:
                target = str(evaluator.path(node.args[1]))
            except Unreadable as error:
                if file not in unchecked:
                    problems.append(f"{file}: sys.path.insert target not read: {error}")
                continue
            if target not in in_code:
                problems.append(f"{file}: sys.path.insert target {target} is no component")
            elif target not in folders:
                folders.append(target)
        for name in sorted(imported_modules(tree)):
            homes = [candidate for candidate in folders if name in modules.get(candidate, ())]
            if len(homes) > 1:
                problems.append(f"{file}: import {name} found in several folders: {', '.join(homes)}")
            elif not homes and name not in sys.stdlib_module_names and name not in external:
                problems.append(f"{file}: import {name} found in none of its folders ({', '.join(folders)}) "
                                f"nor in `external`")
            imports += [(file, name, source, home) for home in homes if home != source]
    found = declaration_problems(declared, in_code, cycles) + import_problems(declared, in_code, imports)
    return [str(problem) for problem in found] + problems


def main() -> None:
    problems = check(ROOT, python_files(ROOT))
    for problem in problems:
        print(problem, file=sys.stderr)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
