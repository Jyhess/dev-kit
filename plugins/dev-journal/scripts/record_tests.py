#!/usr/bin/env python3
"""Run a project's verification and record its CPU time in the measures history; called by the pre-push hooks.

    python3 plugins/dev-journal/scripts/record_tests.py [--repo .] [--project NAME] < command

Reads a shell command on stdin, runs it with `sh`, appends the CPU time of its whole
process tree (user + system, not wall time) for the current branch to
`<journal>/measures/<project>/tests-<machine>.jsonl` (docs/ticket-measures.md), and
exits with the command's exit code. Without a journal clone, as in CI, it records
nothing. `tests_runs` reads these rows back for `scripts/ticket_measures.py`.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core" / "scripts"))
import dev_journal  # noqa: E402
import repository  # noqa: E402

CREATE_SUSPENDED = 0x4
GIT_TIMEOUT_S = 60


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


def current(repo: Path) -> tuple[str, str]:
    def rev_parse(*args):
        return repository.run(repo, "rev-parse", *args, timeout=GIT_TIMEOUT_S).stdout.strip()
    return rev_parse("--abbrev-ref", "HEAD"), rev_parse("HEAD")


def record(script: str, repo: Path, folder: Path | None, clock=time.time) -> int:
    """Run the shell `script`, append its row to `folder` (none when None) and return its exit code."""
    code, cpu = run_with_cpu(["sh", "-c", script])
    if folder is not None:
        branch, sha = current(repo)
        machine = re.sub(r"[^\w.-]", "_", dev_journal.machine())
        path = folder / f"tests-{machine}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(clock(), timezone.utc).isoformat(timespec="seconds")
        with path.open("a", encoding="utf-8") as f:
            row = {"branch": branch, "sha": sha, "at": stamp, "exit": code, "cpu_s": round(cpu, 2)}
            f.write(json.dumps(row) + "\n")
    return code


def tests_runs(folder: Path) -> list[dict]:
    """The recorded runs of every machine; an unreadable line is skipped."""
    rows = []
    for path in sorted(folder.glob("tests-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--project", help="folder of the history in the journal, default the main clone's name")
    args = parser.parse_args(argv)
    return record(sys.stdin.read(), args.repo, dev_journal.measures_folder(args.repo, args.project))


if __name__ == "__main__":
    sys.exit(main())
