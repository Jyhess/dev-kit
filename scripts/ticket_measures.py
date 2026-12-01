#!/usr/bin/env python3
"""Measure each merged ticket from its own sessions and pull request, and flag the measures outside their usual spread.

    python3 scripts/ticket_measures.py update [--points 33=3 ...] [--limit 50]   # add the merged PRs missing
    python3 scripts/ticket_measures.py report [--last 10] [--json]               # measures and flags
    python3 scripts/ticket_measures.py period [--since <ISO date-time>] [--json] # spread and drift over a period
    python3 scripts/ticket_measures.py run-tests < command                       # pre-push: tests CPU time

`update` adds one row per merged pull request of the current repository missing
from the history, and refreshes the bugs of the rows merged in the last
BUG_REFRESH_DAYS days. A ticket's sessions are the Claude Code transcripts
(`~/.claude/projects`) that ran on its branch at least once; its tokens (quota
units of `token_usage.py`) and the user's interventions (human messages and
answers to questions) come from them, each session's split between the branches
it ran on by its share of turns on each. Review rounds, fix pushes and rebases
after the opening come from GitHub (`gh`); bugs after the merge from GitHub, and for a
Linear ticket (`ABC-12`) also from Linear (`linear_api.py`; without its key
`LINEAR_API_KEY`, they stay unknown); the tests' CPU time from the pre-push runs recorded by `run-tests`; the tests per layer are counted in the
merge commit.

The history lives in the journal clone, `<journal>/measures/<project>/`
(`tickets.jsonl`, one row per pull request; `tests-<machine>.jsonl`, one row per
pre-push run), committed by the journal's hourly sync. No measure is a target:
`report` gives each measure's usual spread (median and MAD of the SPREAD_WINDOW
previous tickets) and flags a value farther than SPREAD_MADS MADs from the
median; it sets no goal. `period` summarises each measure over the tickets merged
after `--since` (the whole history without it): the tickets outside their usual
spread, and the drift of the period's median, farther than DRIFT_MADS MADs from
that of the SPREAD_WINDOW tickets merged before (scripts/measure_spread.py). `run-tests` reads a shell command on stdin, runs it with
`sh`, records the CPU time of its whole process tree for the current branch (no
record without a journal clone, as in CI) and exits with its exit code.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import re
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "core" / "scripts"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "plugins" / "tracking-linear" / "scripts"))
import git_paths  # noqa: E402
import github_api  # noqa: E402
import linear_api  # noqa: E402
import token_usage  # noqa: E402
from ticket_refs import TRACKER_KEY  # noqa: E402
from measure_spread import MEASURES, flags, period  # noqa: E402

# Values confirmed with the user.
BUG_REFRESH_DAYS = 30   # rows merged since then get their bugs counted again
SESSION_LOOKBACK_DAYS = 30  # transcripts older than this before the PR opened are not read
UPDATE_LIMIT = 50       # merged PRs read by one update
REPORT_LAST = 10        # tickets shown by report

REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
BUG_HEADINGS = ("## Steps to reproduce", "## Étapes pour reproduire")
TICKET_IN_BRANCH = re.compile(r"(?:^|/)([A-Za-z][A-Za-z0-9]*-\d+|\d+)-")
TEST_PATTERN = r"^\s*(async\s+)?def test_|@Test\b|\[(Fact|Theory|Test|TestMethod)\b|#\[test\]|^\s*(it|test)\("
TEST_DIRS = {"test", "tests", "Tests", "spec", "__tests__"}
CREATE_SUSPENDED = 0x4
GIT_TIMEOUT_S = 60
FORCE_PUSHES = """query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) {
  pullRequest(number: $number) { timelineItems(itemTypes: [HEAD_REF_FORCE_PUSHED_EVENT], first: 100) {
    nodes { ... on HeadRefForcePushedEvent { beforeCommit { oid } afterCommit { oid } } } } } } }"""


# --- Sessions ---------------------------------------------------------------------------------------------------

@dataclass
class SessionFacts:
    path: Path
    branches: set = field(default_factory=set)
    interventions: int = 0
    turns: Counter = field(default_factory=Counter)  # branch -> assistant messages sent on it

    def share(self, branch: str) -> float:
        """The part of this session's cost and interventions that belongs to `branch`: its share of the turns."""
        total = sum(self.turns.values())
        if not total:
            return 1 / len(self.branches) if branch in self.branches else 0.0
        return self.turns[branch] / total


def facts_of(path: Path) -> SessionFacts:
    """Branches a transcript ran on, its turns on each, and the user's interventions in it."""
    facts = SessionFacts(path)
    questions: set = set()
    turns: set = set()
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("gitBranch"):
                facts.branches.add(rec["gitBranch"])
            content = (rec.get("message") or {}).get("content")
            message = rec.get("message") or {}
            if rec.get("type") == "assistant" and rec.get("gitBranch") and message.get("model") != "<synthetic>":
                # Streamed messages repeat, one record per content block.
                turn = message.get("id") or rec.get("requestId") or rec.get("uuid")
                if turn not in turns:
                    turns.add(turn)
                    facts.turns[rec.get("gitBranch")] += 1
            if rec.get("type") == "assistant" and isinstance(content, list):
                questions.update(b.get("id") for b in content if isinstance(b, dict) and b.get("type") == "tool_use"
                                 and b.get("name") == "AskUserQuestion")
            elif rec.get("type") == "user" and not rec.get("isMeta"):
                if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                     and b.get("tool_use_id") in questions for b in content):
                    facts.interventions += 1
                elif (rec.get("origin") or {}).get("kind") == "human" \
                        and REMINDER.sub("", token_usage.text_of(content)).strip():
                    facts.interventions += 1
    return facts


def sessions_by_branch(root: Path, since: datetime | None) -> dict[str, list[SessionFacts]]:
    out: dict[str, list[SessionFacts]] = {}
    for path in sorted(root.glob("*/*.jsonl")):
        if since and datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) < since:
            continue
        facts = facts_of(path)
        for branch in facts.branches:
            out.setdefault(branch, []).append(facts)
    return out


# --- GitHub and git ---------------------------------------------------------------------------------------------

class GitHub:
    """The pull requests and issues of the repository in `repo`, through `gh`."""

    def __init__(self, repo: Path):
        self.repo = repo

    def _gh(self, *args) -> object:
        return github_api.gh(self.repo, *args)

    def merged_prs(self, limit: int) -> list[dict]:
        return self._gh("pr", "list", "--state", "merged", "--limit", str(limit), "--json",
                        "number,title,headRefName,baseRefName,createdAt,mergedAt,mergeCommit,closingIssuesReferences")

    def reviews(self, number: int) -> list[dict]:
        return self._gh("pr", "view", str(number), "--json", "reviews")["reviews"]

    def commits(self, number: int) -> list[dict]:
        return self._gh("pr", "view", str(number), "--json", "commits")["commits"]

    def force_pushes(self, number: int) -> list[tuple[str | None, str | None]]:
        """(commit before, commit after) of each force push of the PR's branch."""
        data = self._gh("api", "graphql", "-F", "owner={owner}", "-F", "name={repo}", "-F", f"number={number}",
                        "-f", "query=" + FORCE_PUSHES)
        nodes = data["data"]["repository"]["pullRequest"]["timelineItems"]["nodes"]
        return [((n.get("beforeCommit") or {}).get("oid"), (n.get("afterCommit") or {}).get("oid")) for n in nodes]

    def first_parent(self, sha: str) -> str | None:
        parents = self._gh("api", f"repos/{{owner}}/{{repo}}/commits/{sha}", "--jq", "[.parents[].sha]")
        return parents[0] if parents else None

    def patch(self, base: str, sha: str) -> str | None:
        """The changed lines of `sha` since its merge base with `base`; None when the commit is gone."""
        try:
            files = self._gh("api", f"repos/{{owner}}/{{repo}}/compare/{base}...{sha}", "--jq", ".files")
        except RuntimeError:
            return None
        return patch_signature(files or [])

    def issues_citing(self, ticket: str, since: str) -> list[dict]:
        ref = f"#{ticket}" if ticket.isdigit() else ticket
        return self._gh("issue", "list", "--state", "all", "--limit", "100", "--search",
                        f'"{ref}" in:body created:>={since[:10]}', "--json", "number,body,labels,createdAt")


class Linear:
    """The Linear issues linked to a ticket; None, with one warning, without an API key."""

    def __init__(self, key: str | None, err=sys.stderr):
        self.post = linear_api.client(key) if key else None
        self.err, self.warned = err, False

    def linked_issues(self, ticket: str, since: str) -> list[dict] | None:
        if self.post:
            return linear_api.linked_issues(self.post, ticket, since)
        if not self.warned:
            print(f"Linear bugs not counted: {linear_api.KEY_HELP}", file=self.err)
            self.warned = True
        return None


def count_tests(repo: Path, sha: str) -> dict[str, int] | None:
    """Test functions per layer (the folder under the tests folder) in commit `sha`; None when it is not here."""
    result = subprocess.run(["git", "-C", str(repo), "grep", "-c", "-E", TEST_PATTERN, sha, "--"],
                            capture_output=True, text=True, encoding="utf-8", timeout=GIT_TIMEOUT_S)
    if result.returncode not in (0, 1):
        return None
    out: Counter = Counter()
    for line in result.stdout.splitlines():
        _, path, count = line.split(":", 2) if line.count(":") >= 2 else ("", "", "0")
        layer = layer_of(path)
        if layer:
            out[layer] += int(count)
    return dict(sorted(out.items()))


def layer_of(path: str) -> str | None:
    """`tests/domain/test_x.py` is `domain`, `tests/test_x.py` is `tests`; a file outside a tests folder, None."""
    parts = path.split("/")
    for i, part in enumerate(parts[:-1]):
        if part in TEST_DIRS or part.endswith(".Tests"):
            return parts[i + 1] if i + 2 < len(parts) else part
    return None


# --- Measures ---------------------------------------------------------------------------------------------------

def ticket_of(pr: dict) -> str:
    closing = pr.get("closingIssuesReferences") or []
    if closing:
        return str(closing[0]["number"])
    match = TICKET_IN_BRANCH.search(pr.get("headRefName") or "")
    return match.group(1).upper() if match and not match.group(1).isdigit() else (match.group(1) if match
                                                                                  else f"PR{pr['number']}")


def is_linear_ticket(ticket: str) -> bool:
    return bool(TRACKER_KEY.fullmatch(ticket))


def cites(text: str, ticket: str) -> bool:
    ref = re.compile(rf"#{ticket}\b" if ticket.isdigit() else rf"\b{re.escape(ticket)}\b", re.I)
    return bool(ref.search(text))


def is_bug(issue: dict, ticket: str) -> bool:
    body = issue.get("body") or ""
    labelled = any(label.get("name", "").lower() == "bug" for label in issue.get("labels") or [])
    return cites(body, ticket) and (labelled or any(h in body for h in BUG_HEADINGS))


def is_linear_bug(issue: dict, ticket: str, merged: str) -> bool:
    labelled = any(label.lower() == "bug" for label in issue["labels"])
    return labelled and issue["createdAt"] >= merged and (issue["related"] or cites(issue["description"], ticket))


def patch_signature(files: list[dict]) -> str:
    """The added and removed lines per file: equal before and after a rebase that changed nothing of the branch's own."""
    return "\n".join(f"{f.get('filename')}\n" + "\n".join(
        line for line in (f.get("patch") or "").splitlines() if line[:1] in "+-")
        for f in sorted(files, key=lambda f: f.get("filename", "")))


def pushes(pr: dict, github) -> tuple[int, int]:
    """(fix pushes, rebases) after the PR opened.

    A fix push is a commit written after the opening (its author date survives rebases) or a force push that changed
    the branch's own lines; a rebase is a force push that did not. A force push whose commit before is gone counts as
    a fix push."""
    new_commits = sum(1 for c in github.commits(pr["number"]) if (c.get("authoredDate") or "") > pr["createdAt"])
    rebases = fixes = 0
    forced = github.force_pushes(pr["number"])
    # The base branch just before the merge holds none of the branch's commits, whatever the merge method.
    merge = (pr.get("mergeCommit") or {}).get("oid")
    base = (github.first_parent(merge) if forced and merge else None) or pr.get("baseRefName") or "main"
    for before, after in forced:
        old = github.patch(base, before) if before else None
        if old is not None and old == (github.patch(base, after) if after else None):
            rebases += 1
        else:
            fixes += 1
    return new_commits + fixes, rebases


def last_tests_run(runs: list[dict], branch: str) -> dict | None:
    passed = [r for r in runs if r.get("branch") == branch and r.get("exit") == 0]
    return max(passed, key=lambda r: r.get("at", "")) if passed else None


def measure(pr: dict, sessions: list[SessionFacts], github, linear, runs: list[dict], tests: dict | None,
            points: float | None) -> dict:
    ticket = ticket_of(pr)
    branch = pr["headRefName"]
    units = 0.0
    for facts in sessions:
        s = token_usage.read_session(facts.path)
        units += s.usage.units * facts.share(branch) if s else 0
    run = last_tests_run(runs, branch)
    fix_pushes, rebases = pushes(pr, github)
    row = {"ticket": ticket, "pr": pr["number"], "title": pr.get("title", ""), "branch": branch,
           "merged": pr["mergedAt"], "points": points,
           # No session on this machine: nothing measured, rather than zeros that would skew the spread.
           "sessions": len(sessions) or None, "quota_units": round(units) if sessions else None,
           "quota_units_per_point": round(units / points) if points and sessions else None,
           "user_interventions": round(sum(f.interventions * f.share(branch) for f in sessions)) if sessions else None,
           "review_rounds": sum(1 for r in github.reviews(pr["number"]) if r.get("state") != "PENDING"),
           "fix_pushes": fix_pushes, "rebases": rebases,
           "bugs_after_merge": None,
           "tests_cpu_s": run["cpu_s"] if run else None,
           "tests_per_layer": tests,
           "tests": sum(tests.values()) if tests else None}
    return refresh_bugs(row, github, linear)


def refresh_bugs(row: dict, github, linear) -> dict:
    """Count the bugs again; without Linear, a Linear ticket keeps its last count, unknown for a new row."""
    ticket, merged = row["ticket"], row["merged"]
    issues = github.issues_citing(ticket, merged)
    count = sum(1 for i in issues if i.get("createdAt", "") >= merged and is_bug(i, ticket))
    if is_linear_ticket(ticket):
        linked = linear.linked_issues(ticket, merged)
        if linked is None:
            return row
        count += sum(1 for i in linked if is_linear_bug(i, ticket, merged))
    row["bugs_after_merge"] = count
    return row


# --- History ----------------------------------------------------------------------------------------------------

def journal_dir() -> Path | None:
    """The journal clone: `journal` of `~/.dev-journal/config.json`, else `dev-journal` beside the dev-kit clone."""
    try:
        configured = json.loads((Path.home() / ".dev-journal" / "config.json").read_text(encoding="utf-8")).get("journal")
    except (OSError, ValueError):
        configured = None
    folder = Path(configured) if configured else (git_paths.main_clone(ROOT) or ROOT).parent / "dev-journal"
    return folder if folder.is_dir() else None


def project_name(repo: Path) -> str:
    return (git_paths.main_clone(repo) or repo).name


def read_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def write_rows(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: r["merged"])
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def tests_runs(folder: Path) -> list[dict]:
    return [r for path in sorted(folder.glob("tests-*.jsonl")) for r in read_rows(path)]


def update(history: Path, github, linear, repo: Path, sessions_root: Path, points: dict[str, float], limit: int,
           today: datetime) -> list[dict]:
    """Add the merged PRs missing from the history, refresh recent bugs and the given points; the new rows."""
    rows = read_rows(history)
    known = {r["pr"] for r in rows}
    missing = [pr for pr in github.merged_prs(limit) if pr["number"] not in known]
    added = []
    if missing:
        oldest = min(token_usage.parse_time(pr["createdAt"]) for pr in missing)
        by_branch = sessions_by_branch(sessions_root, oldest - timedelta(days=SESSION_LOOKBACK_DAYS))
        runs = tests_runs(history.parent)
        for pr in missing:
            sha = (pr.get("mergeCommit") or {}).get("oid")
            added.append(measure(pr, by_branch.get(pr["headRefName"], []), github, linear, runs,
                                 count_tests(repo, sha) if sha else None, points.get(ticket_of(pr))))
    recent = (today - timedelta(days=BUG_REFRESH_DAYS)).isoformat()
    for row in rows:
        if row["merged"] >= recent:
            refresh_bugs(row, github, linear)
        if row["ticket"] in points:
            row["points"] = points[row["ticket"]]
            units = row.get("quota_units")
            row["quota_units_per_point"] = round(units / row["points"]) if row["points"] and units else None
    write_rows(history, rows + added)
    return added


# --- Report -----------------------------------------------------------------------------------------------------

def report(rows: list[dict], last: int) -> str:
    rows = sorted(rows, key=lambda r: r["merged"])
    if not rows:
        return "No ticket measured yet."
    lines = ["| ticket | PR | merged | " + " | ".join(MEASURES) + " |", "|---" * (len(MEASURES) + 3) + "|"]
    notes = []
    for i in range(max(0, len(rows) - last), len(rows)):
        row, out = rows[i], flags(rows, i)
        cells = []
        for name in MEASURES:
            value = row.get(name)
            cell = "" if value is None else str(value)
            cells.append(f"**{cell}** ⚠" if name in out else cell)
            if name in out:
                f = out[name]
                kind = "indicator" if f["indicator"] else "measure"
                notes.append(f"- {row['ticket']} {name} = {value}: outside the usual spread "
                             f"[{f['low']:g}, {f['high']:g}] (median {f['median']:g}), {kind}.")
        lines.append(f"| {row['ticket']} | {row['pr']} | {row['merged'][:10]} | " + " | ".join(cells) + " |")
    if notes:
        lines += ["", "Outside the usual spread (to understand, not a target):"] + notes
    return "\n".join(lines)


def period_report(summary: dict[str, dict]) -> str:
    """The text of a `period` summary: one row per measure, then its drifts and the tickets outside their spread."""
    if not summary:
        return "No ticket measured in the period."
    lines = ["| measure | tickets | median | MAD | median before | drift |", "|---" * 6 + "|"]
    notes = []
    for name, s in summary.items():
        drift = s["drift"]
        before = f"{drift['before_median']:g} ± {drift['before_mad']:g}" if drift else ""
        moved = "" if drift is None else ("**yes** ⚠" if drift["drifted"] else "no")
        lines.append(f"| {name} | {s['tickets']} | {s['median']:g} | {s['mad']:g} | {before} | {moved} |")
        kind = "indicator" if s["indicator"] else "measure"
        if drift and drift["drifted"]:
            notes.append(f"- {name}: drift, median {s['median']:g} against {before} before, {kind}.")
        if s["outside"]:
            notes.append(f"- {name}: outside the usual spread: {', '.join(s['outside'])}, {kind}.")
    if notes:
        lines += ["", "To understand, not a target:"] + notes
    return "\n".join(lines)


# --- Tests CPU time ---------------------------------------------------------------------------------------------

class _Accounting(ctypes.Structure):
    _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                ("TotalPageFaultCount", ctypes.c_uint32), ("TotalProcesses", ctypes.c_uint32),
                ("ActiveProcesses", ctypes.c_uint32), ("TotalTerminatedProcesses", ctypes.c_uint32)]


def run_with_cpu(command: list[str]) -> tuple[int, float]:
    """Run `command`; its exit code and the CPU seconds (user + system) of its whole process tree."""
    if os.name != "nt":
        import resource
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        code = subprocess.run(command).returncode
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        return code, (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)
    # Windows: a job object sums the CPU time of every process started in it.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    job = kernel.CreateJobObjectW(None, None)
    # The app execution aliases of WindowsApps (python3) start their program outside the job: try them last.
    paths = os.environ.get("PATH", "").split(os.pathsep)
    env = dict(os.environ, PATH=os.pathsep.join(sorted(paths, key=lambda p: "WindowsApps" in p)))
    # Started suspended, so that it is in the job before it can start any child.
    process = subprocess.Popen(command, creationflags=CREATE_SUSPENDED, env=env)
    handle = ctypes.c_void_p(int(process._handle))
    kernel.AssignProcessToJobObject(ctypes.c_void_p(job), handle)
    ctypes.WinDLL("ntdll").NtResumeProcess(handle)
    code = process.wait()
    info = _Accounting()
    kernel.QueryInformationJobObject(ctypes.c_void_p(job), 1, ctypes.byref(info), ctypes.sizeof(info), None)
    kernel.CloseHandle(ctypes.c_void_p(job))
    return code, (info.TotalUserTime + info.TotalKernelTime) / 1e7


def machine_name() -> str:
    try:
        name = json.loads((Path.home() / ".dev-journal" / "config.json").read_text(encoding="utf-8")).get("machine")
    except (OSError, ValueError):
        name = None
    return re.sub(r"[^\w.-]", "_", name or platform.node() or "machine")


def current(repo: Path) -> tuple[str, str]:
    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                              encoding="utf-8", timeout=GIT_TIMEOUT_S).stdout.strip()
    return git("rev-parse", "--abbrev-ref", "HEAD"), git("rev-parse", "HEAD")


def run_tests(script: str, repo: Path, folder: Path | None, clock=time.time) -> int:
    code, cpu = run_with_cpu(["sh", "-c", script])
    if folder is not None:
        branch, sha = current(repo)
        path = folder / f"tests-{machine_name()}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(clock(), timezone.utc).isoformat(timespec="seconds")
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"branch": branch, "sha": sha, "at": stamp, "exit": code, "cpu_s": round(cpu, 2)}) + "\n")
    return code


# --- Command line -----------------------------------------------------------------------------------------------

def parse_points(values: list[str]) -> dict[str, float]:
    out = {}
    for value in values:
        ticket, _, n = value.partition("=")
        try:
            out[ticket.strip().upper().lstrip("#")] = float(n)
        except ValueError:
            sys.exit(f"--points {value}: expected <ticket>=<points>")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--project", help="folder of the history in the journal, default the main clone's name")
    parser.add_argument("--measures", type=Path, help=argparse.SUPPRESS)  # tests: instead of <journal>/measures
    sub = parser.add_subparsers(dest="command", required=True)
    up = sub.add_parser("update", help="add the merged PRs missing from the history")
    up.add_argument("--points", action="append", default=[], metavar="TICKET=N")
    up.add_argument("--limit", type=int, default=UPDATE_LIMIT)
    up.add_argument("--root", type=Path, default=Path.home() / ".claude" / "projects")
    rep = sub.add_parser("report", help="measures of the last tickets and those outside their usual spread")
    rep.add_argument("--last", type=int, default=REPORT_LAST)
    rep.add_argument("--json", action="store_true")
    per = sub.add_parser("period", help="spread and drift of each measure over the tickets merged since a date")
    per.add_argument("--since", type=datetime.fromisoformat, help="ISO date-time with offset; none: the whole history")
    per.add_argument("--json", action="store_true")
    sub.add_parser("run-tests", help="run the shell command read on stdin and record its CPU time")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    measures = args.measures or (journal_dir() / "measures" if journal_dir() else None)
    folder = measures / (args.project or project_name(args.repo)) if measures else None
    if args.command == "run-tests":
        return run_tests(sys.stdin.read(), args.repo, folder)
    if folder is None:
        sys.exit("no journal clone: set `journal` in ~/.dev-journal/config.json")
    history = folder / "tickets.jsonl"
    if args.command == "update":
        try:
            added = update(history, GitHub(args.repo), Linear(linear_api.api_key(), sys.stderr), args.repo, args.root, parse_points(args.points), args.limit,
                           datetime.now(timezone.utc))
        except (RuntimeError, OSError, subprocess.SubprocessError, linear_api.LinearError) as exc:
            sys.exit(str(exc))
        print(f"{len(added)} ticket(s) added to {history}; the journal's hourly sync pushes it.")
        print(report(read_rows(history), max(len(added), 1)))
        return 0
    if args.command == "period":
        summary = period(read_rows(history), args.since)
        print(json.dumps(summary, indent=1, ensure_ascii=False) if args.json else period_report(summary))
        return 0
    rows = sorted(read_rows(history), key=lambda r: r["merged"])
    if args.json:
        print(json.dumps([dict(r, outside=flags(rows, i)) for i, r in enumerate(rows)][-args.last:], indent=1,
                         ensure_ascii=False))
    else:
        print(report(rows, args.last))
    return 0


if __name__ == "__main__":
    sys.exit(main())
