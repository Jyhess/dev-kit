#!/usr/bin/env python3
"""Set up a new project or equip an existing one, from the answers of /core:project-init.

    python3 init_project.py <project dir> <answers.json>            # list the changes
    python3 init_project.py <project dir> <answers.json> --apply    # make them

A file copied whole from a template (hooks, workflows, .github/scripts, design pages, ArchitectureTest.*)
left untouched since a past version (templates_history.py) is updated; edited by hand, it is kept and its
diff shown in a note. Other existing files are completed, never overwritten: missing AGENTS.md sections
are appended, CLAUDE.md imports AGENTS.md, missing design principle pages
(docs/design/, which AGENTS.md points to) are created, missing .gitignore / .gitattributes
lines are added (Python entries when there is a pyproject.toml), enabledPlugins keys are merged (the desktop app's
anthropic-skills plugin is disabled unless the project already sets it), and the
unused tools of DENIED_TOOLS are added to permissions.deny, REQUIRED_TOOLS removed from it, ALLOWED_TOOLS added to permissions.allow. The claude.ai
connectors of the local ~/.dev-kit/config.json ({"connectors": {name: "mcp__<id>"}};
their ids belong to the account, not to dev-kit) are denied in the unversioned
.claude/settings.local.json of the main clone, which Claude Code also reads from worktrees;
run from a worktree, the work journal and a glossary outside the repository also use the main clone. Created Git
hooks are added to the index as executable, since chmod does nothing on Windows. A second
run with the same answers changes nothing.

Once the GitHub repository exists, the script turns on its automatic deletion of
merged head branches and, for GitHub issues tracking, creates the ready label
(Definition of Ready): run it again after `gh repo create`.

Answers (JSON): name, purpose, audience, stack (strings); docs ("wiki-github",
"docs-folder" or "none"); tracking ("linear", "github-issues" or "none");
languages ({"chat", "docs", "code", "wiki"}: "fr" or "en", defaults fr/en/en/fr;
AGENTS.md and CLAUDE.md are in English whatever they say);
commands ({label: command}; a label "Launch (gui)", "Launch (terminal)" or "Launch (web <port>)" for each
program to start, also added to the Commands section of an existing AGENTS.md); verify (command run before each push and in CI, or null);
ci (bool, needs verify: the Verify workflow, the PR template and its check);
auto_merge (bool: copy the workflow that merges low-risk pull requests by itself,
see dev-kit's docs/auto-merge.md); glossary (path relative to the project, default docs/glossary.md, or ../<name>-wiki/Glossaire.md for a wiki, Glossary.md when the
wiki is in English; null for a project without domain vocabulary: no glossary and no Vocabulary section); glossary_entries (list of {fr, en, ui_fr, ui_en, definition,
synonyms}, written only when the glossary is created); design (bool, default true; false for a
repository without code, such as a wiki: no Design section and no docs/design/ pages); keep_tools (DENIED_TOOLS
entries or connector names the project uses and keeps, e.g. ["mcp__Claude_Browser"];
the "linear" connector is kept when tracking is "linear"); architecture ({"stack": a key of init_architecture.STACKS,
inferred from the project files when absent, and the stack's fields, given in the docstring of its class in
init_architecture.py}: the architecture file, docs/architecture.md with an empty `## Review questions` section and the
decision log docs/architecture/decisions/ (read by the core agent architecture-reviewer; a former single-file
docs/architecture/decisions.md is split into it, its path rewritten in AGENTS.md and its merge=union line dropped),
.github/scripts/architecture.py appended to verify, the Architecture section of AGENTS.md;
a note and none of them when the stack's project or package is not found).
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Callable

PLUGIN = Path(__file__).resolve().parents[1]
# Past texts of the template sections now in plugins/core/rules/shared-rules.md, ${placeholders} kept, and of the
# generic Communication bullets, from the history of AGENTS.md, AGENTS.en/fr.md and CLAUDE.en/fr.md (frozen data).
SHARED_HISTORY = Path(__file__).resolve().parent / "shared_rules_history.json"
MARKETPLACE_FILE = PLUGIN.parents[1] / ".claude-plugin" / "marketplace.json"
MARKETPLACE = "jyhess"
sys.path.insert(0, str(PLUGIN.parent / "dev-journal" / "scripts"))
import dev_journal  # noqa: E402
import local_config  # noqa: E402
import decision_log  # noqa: E402
import repository  # noqa: E402
import init_architecture  # noqa: E402
from init_files import (TEMPLATES, Change, copy_state, copy_templates, plan_copy, read_json, render,  # noqa: E402
                        unified_diff, write)

DEFAULT_LANGUAGES = {"chat": "fr", "docs": "en", "code": "en", "wiki": "fr"}
DOCS_PLUGINS = {"wiki-github": "docs-wiki-github", "docs-folder": "docs-folder"}
TRACKING_PLUGINS = {"linear": "tracking-linear", "github-issues": "tracking-github-issues"}
# Plugins switched off in coding projects, unless the project already sets them: the
# desktop app's anthropic-skills (docx, pptx, xlsx, pdf…) costs ~1.7k tokens of skills
# listing per session and is not used there (dev-kit#33).
DISABLED_PLUGINS = ("anthropic-skills@inline",)
# Tools and connectors denied by default: a bare name or an MCP server prefix in
# permissions.deny removes the definition from every request, not only the call
# (dev-kit#32, docs/token-usage.md). Connectors come from the local configuration instead.
DENIED_TOOLS = {
    "Artifact": "Artifact pages (9.4k tokens)",
    "mcp__Claude_Browser": "built-in browser (5.6k)",
    "Workflow": "multi-agent workflows",
    "ScheduleWakeup": "/loop pacing",
    "SuggestPluginInstall": "plugin suggestions",
    "SuggestSkills": "skill suggestions",
    "SearchPlugins": "plugin catalog search",
    "SendUserFile": "file cards",
    "mcp__claude-in-chrome": "Claude in Chrome",
}
# Tools the shared rules need (the `ask` form): removed from a project's permissions.deny.
REQUIRED_TOOLS = ("mcp__visualize",)
# Tool calls the shared rules make without the user's approval, added to permissions.allow:
# the PR's auto-fix, which the auto mode classifier refuses otherwise.
ALLOWED_TOOLS = ("mcp__ccd_pr__set_monitor",)
LINEAR_CONNECTOR = "linear"  # connector name kept for projects tracked in Linear

# AGENTS.md and CLAUDE.md are in English whatever the documentation language: shorter, and one template
# to keep within its budget.
LANGUAGE_NAMES = {"fr": "French", "en": "English"}
# Label prefix of the commands that start the program, e.g. "Launch (gui)" (shared rule "Manual checks").
LAUNCH_LABEL = "Launch ("
# What the core agent architecture-reviewer reads besides the architecture file: its review questions and the decision log.
ARCHITECTURE_DOCUMENT = "docs/architecture.md"
DECISION_LOG = decision_log.LOG
DECISION_LOG_README = f"{DECISION_LOG}/{decision_log.README}"
# The former single-file decision log merged by union; one file per decision needs neither.
OBSOLETE_ATTRIBUTES = ("# Every task appends to the decision log: keep the lines of both sides",
                       f"{decision_log.LEGACY_LOG} merge=union")
REVIEW_QUESTIONS = "## Review questions"
INSTRUCTIONS = {
    "wiki_line": "\n- The wiki is in {wiki}.",
    "docs": {"wiki-github": "Documentation lives in the project's GitHub wiki repository.",
             "docs-folder": "Documentation lives in `docs/`; no wiki. Before committing, check `docs/update-table.md`.",
             "none": "No documentation beyond the README."},
    "tracking": {"linear": "Tasks are tracked in Linear (team and labels: to be completed).",
                 "github-issues": "Tasks are GitHub issues of this repository.",
                 "none": "No task tracker."},
    "no_commands": "- (to be completed)",
    "verification": ("- The pre-push hook (`.githooks/`) runs `{verify}`; never bypass it.\n"
                     "- When it fails, squash each fix into the commit it corrects: `git commit --fixup <sha>`, then "
                     "`git -c sequence.editor=: rebase -i --autosquash --autostash origin/<default branch>`."),
    "no_verification": "- (to be completed)",
    "architecture_tests": ("- The tests mirror the components, no test file at the root of the test folder, and use only "
                           "the slow dependencies (engine, UI, database, network) their component uses: the `slow` "
                           "ones of the architecture file. The architecture checks fail otherwise; see "
                           "`docs/design/tests.md`."),
    "architecture_review": (f"- Responsibilities, rules and review questions: `{ARCHITECTURE_DOCUMENT}`; architecture "
                            f"decisions: `{DECISION_LOG}/` (shared rules, Architecture review)."),
    "architecture_cycles": ("- The allowed dependencies form no cycle between components: `.github/scripts/architecture.py` "
                            "fails on one that its architecture file does not admit as an `allowed cycle`."),
}
# The glossary keeps the language of the documentation (or of the wiki).
GLOSSARY_HEADINGS = {
    "en": ("Glossary", ["French", "English (code)", "Displayed (FR)", "Displayed (EN)", "Definition",
                        "Forbidden synonyms"]),
    "fr": ("Glossaire", ["Français", "Anglais (code)", "Affiché (FR)", "Affiché (EN)", "Définition",
                         "Synonymes interdits"]),
}
GLOSSARY_FIELDS = ["fr", "en", "ui_fr", "ui_en", "definition", "synonyms"]
READY_LABELS = {"fr": ("Prêt", "Respecte la définition de prêt"), "en": ("ready", "Meets the Definition of Ready")}
READY_COLOR = "0e8a16"
# Shared design principles: a page of principles linking to one page per topic, read before designing.
PRINCIPLES_FOLDER = "docs/design"
PRINCIPLES_PAGES = ("principles.md", "errors.md", "robustness.md", "tests.md")


def languages(answers: dict) -> dict[str, str]:
    """The languages of the answers, completed with the defaults."""
    return {**DEFAULT_LANGUAGES, **answers.get("languages", {})}


def instruction_values(answers: dict) -> dict[str, str]:
    langs = languages(answers)
    p = INSTRUCTIONS
    commands = answers.get("commands") or {}
    verify = verify_command(answers)
    return dict(
        name=answers["name"], purpose=answers.get("purpose", ""),
        audience=answers.get("audience", ""), stack=answers.get("stack", ""),
        chat=LANGUAGE_NAMES[langs["chat"]], docs=LANGUAGE_NAMES[langs["docs"]], code=LANGUAGE_NAMES[langs["code"]],
        wiki_line=p["wiki_line"].format(wiki=LANGUAGE_NAMES[langs["wiki"]])
        if answers.get("docs") == "wiki-github" else "",
        commands="\n".join(f"- `{cmd}` — {label}" for label, cmd in commands.items()) or p["no_commands"],
        docs_where=p["docs"][answers.get("docs", "none")],
        tracking_where=p["tracking"][answers.get("tracking", "none")],
        verification=p["verification"].format(verify=verify) if verify else p["no_verification"],
        glossary=glossary_path(answers),
        principles=f"{PRINCIPLES_FOLDER}/{PRINCIPLES_PAGES[0]}",
        architecture="\n".join((architecture.instruction(), p["architecture_cycles"], p["architecture_tests"],
                                p["architecture_review"]))
        if (architecture := answers.get("architecture")) else "",
    )


def has_glossary(answers: dict) -> bool:
    """False when the answers say `"glossary": null`: a project without domain vocabulary."""
    return not ("glossary" in answers and answers["glossary"] is None)


def has_design(answers: dict) -> bool:
    """False when the answers say `"design": false`: a repository without code needs no design principles."""
    return answers.get("design", True) is not False


def agents_md(answers: dict) -> str:
    text = render("AGENTS.md", **instruction_values(answers))
    if not has_glossary(answers):
        text = re.sub(r"(?ms)^## Vocabulary\n.*?(?=^## |\Z)", "", text)
    if not has_design(answers):
        text = re.sub(r"(?ms)^## Design\n.*?(?=^## |\Z)", "", text)
    if not answers.get("architecture"):
        text = re.sub(r"(?ms)^## Architecture\n.*?(?=^## |\Z)", "", text)
    return text


def claude_md(answers: dict) -> str:
    return render("CLAUDE.md", **instruction_values(answers))


def glossary_language(answers: dict) -> str:
    langs = languages(answers)
    return langs["wiki"] if answers.get("docs") == "wiki-github" else langs["docs"]


def glossary_path(answers: dict) -> str:
    if answers.get("glossary"):
        return answers["glossary"]
    if answers.get("docs") == "wiki-github":
        return f"../{answers['name'].lower()}-wiki/{GLOSSARY_HEADINGS[glossary_language(answers)][0]}.md"
    return "docs/glossary.md"


def glossary(answers: dict) -> str:
    """The glossary page: a title and one table, sorted by the term in the glossary's language."""
    language = glossary_language(answers)
    title, headers = GLOSSARY_HEADINGS[language]

    def cells(entry: dict) -> list[str]:
        values = [", ".join(v) if isinstance(v, list) else str(v or "") for v in map(entry.get, GLOSSARY_FIELDS)]
        return [v.replace("|", "\\|") for v in values]

    entries = sorted(answers.get("glossary_entries") or [], key=lambda e: str(e.get(language, "")).casefold())
    rows = [headers, ["---"] * len(headers)] + [cells(e) for e in entries]
    return f"# {title}\n\n" + "".join("| " + " | ".join(row) + " |\n" for row in rows)


def plan_glossary(target: Path, answers: dict, main: Path) -> tuple[list[Change], list[str]]:
    """A glossary outside the repository (a wiki beside it) is found from the main clone `main`."""
    if not has_glossary(answers):
        return [], []
    relative = glossary_path(answers)
    path = target / relative
    outside = not path.resolve().is_relative_to(target)
    if outside:
        path = main / relative
    if path.exists():
        return [], []
    if outside and not path.parent.exists():
        return [], [f"{path.parent} does not exist (wiki not cloned?): glossary {relative} not created"]
    count = len(answers.get("glossary_entries") or [])
    notes = [f"add {path.name} to the wiki's Index page"] if answers.get("docs") == "wiki-github" else []
    return [Change(f"create the glossary {relative} ({count} term{'s' if count != 1 else ''})",
                   write(path, glossary(answers)))], notes


def sections(text: str) -> dict[str, str]:
    """Level-2 sections of a Markdown file: {lowercase title: section text}."""
    parts = re.split(r"(?m)^(?=## )", text)
    return {part.splitlines()[0][3:].strip().lower(): part for part in parts if part.startswith("## ")}


def normalized(section: str) -> str:
    return "\n".join(line.rstrip() for line in section.strip("\n").splitlines()) + "\n"


def is_past_version(text: str, versions: list[str]) -> bool:
    """True when the section is one of the versions, a `${placeholder}` matching any text within its line."""
    return any(re.fullmatch("[^\n]*".join(map(re.escape, re.split(r"\$\{\w+\}", version))), normalized(text))
               for version in versions)


def deviation(title: str, text: str, versions: list[str], values: dict[str, str]) -> str:
    """The section's diff against the closest past version, rendered with the project's answers."""
    rendered = [Template(version).safe_substitute(values) for version in versions]
    closest = max(rendered, key=lambda version: difflib.SequenceMatcher(None, version, normalized(text)).ratio())
    return f"AGENTS.md: section {title} kept as a local deviation from the shared rules, which it overrides:\n" + \
        unified_diff(closest, normalized(text), "shared rules", "AGENTS.md")


def without_shared_copies(text: str, values: dict[str, str]) -> tuple[str, list[str], list[str]]:
    """The text without the verbatim copies of past shared rules; what was removed; the deviations kept."""
    history = json.loads(SHARED_HISTORY.read_text(encoding="utf-8"))
    bullets = set(history["communication_bullets"])
    kept, removed, deviations, bullet_count = [], [], [], 0
    for part in re.split(r"(?m)^(?=## )", text):
        title = part.splitlines()[0][3:].strip() if part.startswith("## ") else ""
        versions = history["sections"].get(title.lower())
        if versions and is_past_version(part, versions):
            removed.append(title)
            continue
        if versions:
            deviations.append(deviation(title, part, versions, values))
        elif title.lower().startswith("communication"):
            lines = part.splitlines(keepends=True)
            part = "".join(line for line in lines if line.rstrip() not in bullets)
            bullet_count += len(lines) - len(part.splitlines())
        kept.append(part)
    if bullet_count:
        removed.append(f"{bullet_count} Communication bullet{'s' if bullet_count > 1 else ''}")
    return "".join(kept), removed, deviations


def with_launch_lines(text: str, commands: dict[str, str]) -> tuple[str, list[str]]:
    """The text with the answered launch commands missing from its Commands section appended to it; their labels.

    Only launch commands are added: the other commands of an existing section are the project's own wording.
    """
    lines = [(label, f"- `{cmd}` — {label}") for label, cmd in commands.items()
             if label.startswith(LAUNCH_LABEL)]
    match = re.search(r"(?ms)^## Commands[ \t]*\n.*?(?=^## |\Z)", text)
    if not match:
        return text, []
    section = match.group(0)
    added = [(label, line) for label, line in lines if f"`{commands[label]}`" not in section]
    if not added:
        return text, []
    body = section.rstrip("\n").replace("\n" + INSTRUCTIONS["no_commands"], "")
    new = body + "\n" + "".join(line + "\n" for _, line in added) + ("\n" if match.end() < len(text) else "")
    return text[:match.start()] + new + text[match.end():], [label for label, _ in added]


def plan_agents_md(target: Path, answers: dict) -> tuple[list[Change], list[str]]:
    """Create AGENTS.md, or complete it: verbatim copies of shared rules give way to the Shared rules section."""
    path = target / "AGENTS.md"
    wanted = agents_md(answers)
    if not path.exists():
        return [Change("create AGENTS.md", write(path, wanted))], []
    current = path.read_text(encoding="utf-8")
    remaining, removed, deviations = without_shared_copies(current, instruction_values(answers))
    remaining, launches = with_launch_lines(remaining, answers.get("commands") or {})
    remaining, moved_log = with_decision_log_path(remaining)
    existing = sections(remaining)
    missing = [(title, text) for title, text in sections(wanted).items() if title not in existing]
    if not missing and not removed and not launches and not moved_log:
        return [], deviations
    merged = remaining.rstrip("\n") + "\n" + "".join("\n" + text.rstrip("\n") + "\n" for _, text in missing)
    done = [f"remove the copies of the shared rules: {', '.join(removed)}"] if removed else []
    if moved_log:
        done.append(f"point to the decision log `{DECISION_LOG}/`")
    if launches:
        done.append(f"add to Commands: {', '.join(launches)}")
    if missing:
        done.append(f"add the sections {', '.join(text.splitlines()[0][3:] for _, text in missing)}")
    return [Change(f"AGENTS.md: {'; '.join(done)} (other sections kept as they are)", write(path, merged))], deviations


def plan_principles(target: Path, answers: dict) -> tuple[list[Change], list[str]]:
    """The shared design principles AGENTS.md points to."""
    if not has_design(answers):
        return [], []
    return copy_templates(target, {f"{PRINCIPLES_FOLDER}/{page}": f"design/{page}" for page in PRINCIPLES_PAGES})


def plan_architecture_documents(target: Path, answers: dict) -> tuple[list[Change], list[str]]:
    """The architecture document, with its review questions, and the decision log; existing files are kept."""
    if not answers.get("architecture"):
        return [], []
    changes, notes = [], []
    for relative, template in ((ARCHITECTURE_DOCUMENT, "architecture.md"), (DECISION_LOG_README, "decisions/README.md")):
        path = target / relative
        if not path.exists():
            text = (TEMPLATES / "architecture" / template).read_text(encoding="utf-8")
            changes.append(Change(f"create {relative}", write(path, text)))
    document = target / ARCHITECTURE_DOCUMENT
    if document.is_file() and not re.search(rf"(?m)^{REVIEW_QUESTIONS}\s*$", document.read_text(encoding="utf-8")):
        notes.append(f"{ARCHITECTURE_DOCUMENT} has no `{REVIEW_QUESTIONS}` section: the architecture reviewer asks "
                     "its generic questions until one is added")
    return changes, notes


def plan_decision_log_split(target: Path) -> list[Change]:
    """A former single-file decision log split into one file per decision, its intro replaced by the README."""
    legacy = target / decision_log.LEGACY_LOG
    if not legacy.is_file():
        return []
    folder = target / DECISION_LOG
    taken = {path.name for path in folder.glob("*")} if folder.is_dir() else set()
    files = decision_log.split(legacy.read_text(encoding="utf-8"), taken)
    readme = (TEMPLATES / "architecture" / "decisions" / decision_log.README).read_text(encoding="utf-8")
    def do() -> None:
        for name, text in files.items():
            write(folder / name, text)()
        if not (folder / decision_log.README).exists():
            write(folder / decision_log.README, readme)()
        legacy.unlink()
    return [Change(f"split {decision_log.LEGACY_LOG} into {DECISION_LOG}/, one file per decision ({len(files)})", do)]


def with_decision_log_path(text: str) -> tuple[str, bool]:
    """AGENTS.md with the former single-file decision log's path replaced by the folder's."""
    new = text.replace(f"`{decision_log.LEGACY_LOG}`", f"`{DECISION_LOG}/`")
    return new, new != text


def plan_claude_md(target: Path, answers: dict) -> list[Change]:
    path = target / "CLAUDE.md"
    wanted = claude_md(answers)
    if not path.exists():
        return [Change("create CLAUDE.md (imports AGENTS.md)", write(path, wanted))]
    current = path.read_text(encoding="utf-8")
    # The vocabulary hook injects a glossary index: a former import of the whole glossary goes.
    glossary_import = rf"(?m)^@{re.escape(glossary_path(answers))}[ \t]*(?:\r?\n|$)\n?"
    merged = re.sub(glossary_import, "", current)
    done = ["remove the glossary import (the vocabulary hook gives its index)"] if merged != current else []
    if not re.search(r"(?m)^@AGENTS\.md\s*$", merged):
        merged = "@AGENTS.md\n\n" + merged.lstrip("\n")
        done.insert(0, "import AGENTS.md")
    if not done:
        return []
    return [Change(f"CLAUDE.md: {', '.join(done)} (existing instructions kept as they are)", write(path, merged))]


def attribute_names(line: str) -> tuple[str, set[str]]:
    """A .gitattributes line's pattern and the names of the attributes it sets, unsets or unspecifies."""
    pattern, *attributes = line.split()
    return pattern, {attribute.lstrip("-!").split("=", 1)[0] for attribute in attributes}


def line_present(line: str, current: list[str], attributes: bool) -> bool:
    """Whether the file already has the line, or a line that decides it otherwise.

    Later lines win in .gitattributes and .gitignore, so an appended line would override the project's:
    an existing line of the same pattern that sets each of its attributes (`* text=auto eol=lf` for
    `* text=auto`, `* -text` too: the project's choice), or a .gitignore negation `!<line>`, counts.
    """
    if line in current:
        return True
    if not attributes:
        return "!" + line in current
    pattern, names = attribute_names(line)
    return any(not other.startswith("#") and attribute_names(other)[0] == pattern
               and names <= attribute_names(other)[1] for other in current if other)


def plan_lines(target: Path, filename: str, template: str, extra: str = "",
               obsolete: tuple[str, ...] = ()) -> list[Change]:
    """Create the file from its template and extra lines, or add the lines it lacks under their comments.

    Missing `*` catch-all lines go at the top: later lines win, so after specific patterns
    (`*.exe binary`) they would override them. The other lines are appended. The `obsolete` lines
    a former template wrote are removed.
    """
    path = target / filename
    wanted = (TEMPLATES / template).read_text(encoding="utf-8") + extra
    if not path.exists():
        return [Change(f"create {filename}", write(path, wanted))]
    current = path.read_text(encoding="utf-8")
    kept = [line for line in current.splitlines() if line.strip() not in obsolete]
    dropped = [line.strip() for line in current.splitlines() if line.strip() in obsolete]
    if dropped:
        current = re.sub(r"\n{3,}", "\n\n", "\n".join(kept).strip("\n")) + "\n"
    have = [line.strip() for line in current.splitlines()]
    missing, top, lines, comment = [], [], [], None
    for line in wanted.splitlines():
        if line.startswith("#"):
            comment = line
        elif line.strip() and not line_present(line.strip(), have, filename == ".gitattributes"):
            block = top if line.split()[0] == "*" else lines
            if comment and comment not in block:
                block.append(comment)
            missing.append(line)
            block.append(line)
    if not missing and not dropped:
        return []
    merged = current.rstrip("\n")
    if lines:
        merged += "\n\n" + "\n".join(lines)
    if top:
        merged = "\n".join(top) + "\n\n" + merged
    done = ([f"add {', '.join(missing)}"] if missing else []) + ([f"remove {', '.join(dropped)}"] if dropped else [])
    return [Change(f"{filename}: {'; '.join(done)}", write(path, merged + "\n"))]


def available_plugins() -> set[str]:
    try:
        catalog = read_json(MARKETPLACE_FILE)
    except (OSError, ValueError):
        return set()
    return {entry["name"] for entry in catalog.get("plugins", [])}


def plan_connectors(target: Path, answers: dict, config: Path) -> tuple[list[Change], list[str]]:
    """Deny the local connectors in the settings.local.json of `target`, the main clone."""
    connectors = local_config.connectors(config)
    if not connectors:
        return [], [f"no connector in {config}: claude.ai connectors are not denied"]
    keep = set(answers.get("keep_tools", [])) | ({LINEAR_CONNECTOR} if answers.get("tracking") == "linear" else set())
    path = target / ".claude" / "settings.local.json"
    settings = read_json(path) if path.exists() else {}
    deny = settings.get("permissions", {}).get("deny", [])
    denied = [prefix for name, prefix in connectors.items()
              if name not in keep and prefix not in keep and prefix not in deny]
    if not denied:
        return [], []
    settings.setdefault("permissions", {}).setdefault("deny", []).extend(denied)
    verb = "update" if path.exists() else "create"
    return [Change(f"{verb} .claude/settings.local.json (deny {len(denied)} connectors)",
                   write(path, json.dumps(settings, indent=2, ensure_ascii=False) + "\n"))], []


def plan_settings(target: Path, answers: dict, available: set[str]) -> tuple[list[Change], list[str]]:
    wanted = [plugins[answers[key]] for key, plugins in (("docs", DOCS_PLUGINS), ("tracking", TRACKING_PLUGINS))
              if answers.get(key) in plugins]
    notes = [f"plugin {p}@{MARKETPLACE} is not available yet: enable it once it exists"
             for p in wanted if p not in available]
    ids = [f"{p}@{MARKETPLACE}" for p in wanted if p in available]
    path = target / ".claude" / "settings.json"
    settings = read_json(path) if path.exists() else {}
    enabled = settings.setdefault("enabledPlugins", {})
    new = [i for i in ids if enabled.get(i) is not True]
    off = [i for i in DISABLED_PLUGINS if i not in enabled]
    keep = set(answers.get("keep_tools", []))
    deny = settings.get("permissions", {}).get("deny", [])
    denied = [t for t in DENIED_TOOLS if t not in keep and t not in deny]
    allowed = [t for t in REQUIRED_TOOLS if t in deny]
    allow = settings.get("permissions", {}).get("allow", [])
    granted = [t for t in ALLOWED_TOOLS if t not in allow]
    if not new and not off and not denied and not allowed and not granted:
        return [], notes
    for i in new:
        enabled[i] = True
    for i in off:
        enabled[i] = False
    if denied:
        settings.setdefault("permissions", {}).setdefault("deny", []).extend(denied)
    if allowed:
        settings["permissions"]["deny"] = [t for t in settings["permissions"]["deny"] if t not in allowed]
    if granted:
        settings.setdefault("permissions", {}).setdefault("allow", []).extend(granted)
    verb = "update" if path.exists() else "create"
    actions = (([f"enable {', '.join(new)}"] if new else []) + ([f"disable {', '.join(off)}"] if off else [])
               + ([f"deny {len(denied)} unused tools"] if denied else [])
               + ([f"allow {', '.join(allowed + granted)}"] if allowed or granted else []))
    return [Change(f"{verb} .claude/settings.json ({'; '.join(actions)})",
                   write(path, json.dumps(settings, indent=2, ensure_ascii=False) + "\n"))], notes


PYTHON_GITIGNORE = "\n# Python builds, caches and virtual environments\n*.egg-info/\n__pycache__/\n.venv/\n"


def verify_command(answers: dict) -> str | None:
    """The verification, followed by the architecture check when the project has an architecture."""
    verify = answers.get("verify")
    architecture = answers.get("architecture")
    return f"{verify} && {architecture.check}" if verify and architecture else verify


def ci_install(answers: dict) -> str:
    """The step of verify.yml installing what the architecture check needs."""
    architecture = answers.get("architecture")
    return f"      - run: {architecture.ci_command}\n" if architecture and architecture.ci_command else ""


def stack_gitignore(answers: dict) -> str:
    architecture = answers.get("architecture")
    return architecture.gitignore if architecture else ""


def is_python(target: Path, answers: dict) -> bool:
    """A Python project: the Python architecture, or a pyproject.toml without it."""
    architecture = answers.get("architecture")
    return bool(architecture and architecture.python_project) or (target / "pyproject.toml").is_file()


def architecture_verification_notes(target: Path, answers: dict) -> list[str]:
    """Say when the verification files kept by the plan lack the architecture check or its install step."""
    architecture = answers.get("architecture")
    if not architecture:
        return []
    notes = []
    workflow = verification_after_plan(target, answers, VERIFY_WORKFLOW)
    if architecture.ci_command and workflow is not None and architecture.ci_command not in workflow:
        notes.append(f"architecture: add `- run: {architecture.ci_command}` before the verification in "
                     f"{VERIFY_WORKFLOW}")
    hook = verification_after_plan(target, answers, PRE_PUSH)
    if hook is not None and architecture.check not in hook:
        notes.append(f"architecture: add `{architecture.check}` to the verification in .githooks/pre-push "
                     "(and .github/workflows/verify.yml)")
    return notes


def pre_push_notes(target: Path, answers: dict) -> list[str]:
    """Say what the pre-push hook kept by the plan lacks of the template."""
    hook = verification_after_plan(target, answers, PRE_PUSH)
    if hook is None:
        return []
    notes = []
    if "private_words.py" not in hook:
        notes.append("add the private_words.py check of dev-kit's templates/pre-push to .githooks/pre-push; it reads "
                     "the pushed refs on stdin (--stdin-refs): if the hook also reads them, capture them first "
                     "(REFS=\"$(cat)\") and pass them to both (printf '%s\\n' \"$REFS\" | ...)")
    if "ticket_measures.py\" run-tests" in hook:
        notes.append("in .githooks/pre-push, record the verification's CPU time with "
                     "plugins/dev-journal/scripts/record_tests.py instead of scripts/ticket_measures.py run-tests, "
                     "as in dev-kit's templates/pre-push")
    return notes


def write_hook(target: Path, relative: str, text: str) -> Callable[[], None]:
    """Write a Git hook, executable on this machine and, through the index, on every clone: chmod does nothing on
    Windows. plan_git's `git init` comes first, so the repository exists when the hook is written."""
    def do() -> None:
        path = target / relative
        write(path, text)()
        path.chmod(path.stat().st_mode | 0o111)
        result = repository.run(target, "update-index", "--add", "--chmod=+x", relative)
        if result.returncode != 0:
            raise RuntimeError(f"git update-index --chmod=+x {relative} failed: {result.stderr.strip()}")
    return do


@dataclass(frozen=True)
class TemplateCopy:
    template: str
    values: dict[str, str]
    hook: bool  # written as an executable Git hook


def verification_copies(answers: dict) -> dict[str, TemplateCopy]:
    """The verification files project-init writes, by path: the hooks with verify, the workflow with ci too."""
    if not answers.get("verify"):
        return {}
    copies = {PRE_PUSH: TemplateCopy("pre-push", {"verify": verify_command(answers)}, True),
              PRE_COMMIT: TemplateCopy("pre-commit", {}, True)}
    if answers.get("ci"):
        copies[VERIFY_WORKFLOW] = TemplateCopy("github-workflows/verify.yml", {
            "verify": verify_command(answers), "install": ci_install(answers)}, False)
    return copies


def verification_after_plan(target: Path, answers: dict, relative: str) -> str | None:
    """The text of pre-push or verify.yml once the changes are applied; None without the file."""
    planned = verification_copies(answers).get(relative)
    if planned is None:
        path = target / relative
        return path.read_text(encoding="utf-8") if path.is_file() else None
    copy = copy_state(target, relative, planned.template, planned.values)
    return copy.text if copy.state == "edited" else copy.wanted


def plan_verification(target: Path, answers: dict) -> tuple[list[Change], list[str]]:
    changes, notes = [], []
    for relative, planned in verification_copies(answers).items():
        # The verification runs before each push; a pre-commit hook that still runs it is replaced by the warnings.
        path = target / relative
        if relative == PRE_COMMIT and path.is_file() and answers["verify"] in path.read_text(encoding="utf-8"):
            changes.append(Change(f"update {PRE_COMMIT} (warnings only, the verification moves to pre-push)",
                                  write_hook(target, PRE_COMMIT, render("pre-commit"))))
            continue
        copied, copy_notes = plan_copy(target, relative, planned.template, planned.values,
                                       write_hook if planned.hook else None)
        changes += copied
        notes += copy_notes
    return changes, notes


PRE_PUSH = ".githooks/pre-push"
PRE_COMMIT = ".githooks/pre-commit"
VERIFY_WORKFLOW = ".github/workflows/verify.yml"
# The scripts checking a PR description, which auto_merge.py imports (checked by tests/test_init_project.py).
PR_SCRIPTS = {".github/scripts/pr_description.py": "github-scripts/pr_description.py",
              ".github/scripts/structure.py": "github-scripts/structure.py"}
# The PR template and its check (dev-kit's docs/pr-description.md), copied with ci.
PR_CHECK_FILES = {".github/pull_request_template.md": "pull_request_template.md",
                  ".github/workflows/pr-description.yml": "github-workflows/pr-description.yml", **PR_SCRIPTS}
AUTO_MERGE_FILES = {".github/workflows/auto-merge.yml": "github-workflows/auto-merge.yml",
                    ".github/scripts/auto_merge.py": "github-scripts/auto_merge.py", **PR_SCRIPTS}


def github_files(answers: dict) -> dict[str, str]:
    """The PR check (with ci, which needs verify) and auto-merge files; the scripts they share are copied once."""
    files = dict(PR_CHECK_FILES) if answers.get("ci") and answers.get("verify") else {}
    return {**files, **AUTO_MERGE_FILES} if answers.get("auto_merge") else files


def plan_auto_merge(answers: dict, github_repo: dict | None) -> list[str]:
    """Check that the repository allows rebase merging, which auto-merge needs (its files: github_files)."""
    if not answers.get("auto_merge"):
        return []
    if github_repo is None:
        return ["auto-merge needs rebase merging allowed in the GitHub repository settings: "
                "check it once the repository exists"]
    if github_repo.get("rebaseMergeAllowed") is not True:
        return ["auto-merge needs rebase merging: allow it in the GitHub repository settings (General > Pull Requests)"]
    return []


def git_config(target: Path) -> str:
    return repository.run(target, "config", "--local", "core.hooksPath").stdout.strip()


def plan_git(target: Path, answers: dict) -> list[Change]:
    changes = []
    is_repo = (target / ".git").exists()
    if not is_repo:
        changes.append(Change("git init (branch main)", lambda: repository.run(
            target, "init", "-q", "-b", "main", check=True)))
    if answers.get("verify") and (not is_repo or git_config(target) != ".githooks"):
        changes.append(Change("point Git hooks at .githooks", lambda: repository.run(
            target, "config", "core.hooksPath", ".githooks", check=True)))
    return changes


def run_gh(target: Path, *args: str) -> str | None:
    """Output of a gh command run in the project, or None when gh is missing or fails."""
    try:
        result = subprocess.run(["gh", *args], cwd=target, capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return None
    return result.stdout if result.returncode == 0 else None


def ready_label(answers: dict) -> tuple[str, str]:
    """Name and description of the label that marks a ticket ready, in the documentation's language."""
    return READY_LABELS[languages(answers)["docs"]]


def has_github_remote(target: Path) -> bool:
    return (target / ".git").exists() and "github.com" in repository.run(target, "remote", "-v").stdout


def github_repository(target: Path, gh: Callable[..., str | None]) -> dict | None:
    """The settings of the GitHub repository this script reads, None when gh is unavailable or fails."""
    output = gh(target, "repo", "view", "--json", "rebaseMergeAllowed,deleteBranchOnMerge")
    try:
        return json.loads(output) if output is not None else None
    except ValueError:
        return None


def plan_ready_label(target: Path, answers: dict, gh: Callable[..., str | None],
                     on_github: bool) -> tuple[list[Change], list[str]]:
    name, description = ready_label(answers)
    if answers.get("tracking") == "linear":
        return [], [f"create the label {name} in the Linear team unless it exists (Definition of Ready)"]
    if answers.get("tracking") != "github-issues":
        return [], []
    listed = gh(target, "label", "list", "--json", "name", "--limit", "1000") if on_github else None
    if listed is None:
        return [], [f"GitHub label {name} not created (no GitHub repository, or gh unavailable): "
                    "run the script again once the repository exists"]
    if name.casefold() in {label["name"].casefold() for label in json.loads(listed)}:
        return [], []

    def create() -> None:
        if gh(target, "label", "create", name, "--description", description, "--color", READY_COLOR) is None:
            raise RuntimeError(f"gh label create {name} failed")
    return [Change(f"create the GitHub label {name} (Definition of Ready)", create)], []


def plan_branch_deletion(target: Path, gh: Callable[..., str | None],
                         github_repo: dict | None) -> tuple[list[Change], list[str]]:
    """Turn on GitHub's deletion of head branches once their pull request is merged."""
    if github_repo is None:
        return [], ["automatic deletion of merged branches not turned on (no GitHub repository, or gh unavailable): "
                    "run the script again once the repository exists"]
    if github_repo.get("deleteBranchOnMerge") is True:
        return [], []

    def enable() -> None:
        if gh(target, "api", "-X", "PATCH", "repos/{owner}/{repo}", "-F", "delete_branch_on_merge=true") is None:
            raise RuntimeError("gh api PATCH delete_branch_on_merge failed")
    return [Change("turn on the GitHub deletion of head branches after merge", enable)], []


def plan_journal(target: Path, journal: Path) -> tuple[list[Change], list[str]]:
    if not (journal / ".git").exists():
        return [], ["the work journal (dev-journal) is not cloned on this machine: project not registered; "
                    "run dev-kit's scripts/install.py"]
    try:
        name = dev_journal.relative_name(journal, target)
    except ValueError:
        return [], [f"{target} is outside the dev folder {journal.parent}: not registered in the work journal"]
    if name.casefold() in {r.casefold() for r in dev_journal.watched_names(journal)}:
        return [], []
    return [Change(f"watch {name} in the work journal ({dev_journal.REPOS_FILE} of {journal}, commit and push)",
                   lambda: dev_journal.register(journal, [target]))], []


def plan(target: Path, answers: dict, journal: Path | None = None,
         available: set[str] | None = None,
         gh: Callable[..., str | None] = run_gh,
         machine_config: Path = local_config.CONFIG) -> tuple[list[Change], list[str]]:
    """Changes to make, and notes for the user."""
    target = target.resolve()
    # From a worktree, what lives outside the repository's tracked files goes to the main clone: the
    # unversioned local settings, the journal entry, a wiki beside the clone.
    main = repository.main_clone(target) or target
    architecture, architecture_notes = init_architecture.resolve_architecture(target, answers)
    answers = {**answers, "architecture": architecture}
    architecture_changes, more_notes = init_architecture.plan_architecture(target, answers)
    architecture_notes += (more_notes + architecture_verification_notes(target, answers)
                           + pre_push_notes(target, answers))
    settings, notes = plan_settings(target, answers, available_plugins() if available is None else available)
    connector_changes, connector_notes = plan_connectors(main, answers, machine_config)
    settings += connector_changes
    notes += connector_notes
    journal_changes, journal_notes = plan_journal(main, journal or dev_journal.journal_folder())
    glossary_changes, glossary_notes = plan_glossary(target, answers, main)
    on_github = has_github_remote(target)
    github_repo = github_repository(target, gh) if on_github else None
    label_changes, label_notes = plan_ready_label(target, answers, gh, on_github)
    merge_notes = plan_auto_merge(answers, github_repo)
    branch_changes, branch_notes = plan_branch_deletion(target, gh, github_repo)
    agents_changes, agents_notes = plan_agents_md(target, answers)
    document_changes, document_notes = plan_architecture_documents(target, answers)
    principles_changes, copy_notes = plan_principles(target, answers)
    verification_changes, verification_notes = plan_verification(target, answers)
    github_changes, github_notes = copy_templates(target, github_files(answers))
    copy_notes += verification_notes + github_notes
    changes = (plan_git(target, answers) + agents_changes + principles_changes + document_changes
               + plan_claude_md(target, answers)
               + settings + glossary_changes
               + plan_decision_log_split(target)
               + plan_lines(target, ".gitattributes", "gitattributes", obsolete=OBSOLETE_ATTRIBUTES)
               + plan_lines(target, ".gitignore", "gitignore", stack_gitignore(answers)
                            + (PYTHON_GITIGNORE if is_python(target, answers) else ""))
               + verification_changes + github_changes
               + architecture_changes + branch_changes
               + label_changes + journal_changes)
    claude_file = target / "CLAUDE.md"
    if claude_file.is_file():
        claude_body = re.sub(r"(?m)^@\S+\s*$", "", claude_file.read_text(encoding="utf-8")).strip()
        if claude_body and not claude_body.startswith("## Claude Code"):
            notes.append("existing CLAUDE.md content was preserved; review it for shared sections that can move to AGENTS.md")
    return changes, notes + agents_notes + document_notes + copy_notes + glossary_notes + architecture_notes + merge_notes + branch_notes + label_notes + journal_notes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", type=Path)
    parser.add_argument("answers", type=Path)
    parser.add_argument("--apply", action="store_true", help="make the changes (default: only list them)")
    parser.add_argument("--journal", type=Path,
                        help="dev-journal clone (default: next to dev-kit)")
    args = parser.parse_args()
    answers = read_json(args.answers)
    if args.apply:
        args.target.mkdir(parents=True, exist_ok=True)
    changes, notes = plan(args.target, answers, args.journal)
    if not changes:
        print("Nothing to change.")
    for change in changes:
        print(("done: " if args.apply else "to do: ") + change.description)
        if args.apply:
            change.apply()
    for note in notes:
        print("note: " + note)
    sys.exit(0)


if __name__ == "__main__":
    main()
