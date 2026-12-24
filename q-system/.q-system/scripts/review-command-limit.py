#!/usr/bin/env python3
"""No command of a reviewer runs longer than the limit (ASK-7973).

    review-command-limit.py <pid of the review run> [--seconds 180] [--every 5]

Runs next to one review and ends with it. Prints one line for each command it ended.

WHY. Four Opus reads of 2026-12-24 ended at 2400 s with no verdict, and 22, 31, 22 and 27 of
their 40 minutes went into their own test runs and scan scripts. Kimi's commands have had a
limit since ASK-7446 (bedrock_review.py COMMAND_SECONDS); Claude's had a sentence in the prompt.

WHY FROM OUTSIDE. BASH_MAX_TIMEOUT_MS does not end a command. Measured on 2.1.358: at the limit
the CLI moves it to the background, lets it run up to 10 more minutes, and the model waits for
it. A hook that rewrites the command would hide it from the deny list and the other guards.

WHICH PROCESS IS A COMMAND. The CLI starts each command as a shell in a process group of its own
(ASK-7444). So: a shell below the review run that leads its group, and is not the run itself. A
shell with one lone command turns into that command (`bash -c "sleep 300"` is `sleep`), so any
other leader counts too when it began a minute after the run: what the reader keeps open for
itself, a plugin's server, starts with it. The outermost one is ended, with everything below it.
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time

SHELLS = {"bash", "zsh"}   # not sh: a plugin's server is an `sh` that lives as long as the reader
OWN = {"caffeinate"}       # the CLI starts this one again and again
LATE = 60                  # seconds after the run's start


def seconds_of(etime: str) -> int:
    """ps etime, [[dd-]hh:]mm:ss, in seconds. macOS ps has no etimes."""
    days, _, rest = etime.rpartition("-")
    total = 0
    for part in rest.split(":"):
        total = total * 60 + int(part)
    return total + int(days or 0) * 86400


def table() -> dict[int, tuple[int, int, int, str]]:
    """{pid: (parent, group, age in seconds, program)}; {} when ps gives nothing."""
    out = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,pgid=,etime=,comm="],
                         capture_output=True, text=True).stdout
    rows = {}
    for line in out.splitlines():
        f = line.split(None, 4)
        if len(f) == 5:
            rows[int(f[0])] = (int(f[1]), int(f[2]), seconds_of(f[3]), os.path.basename(f[4]).lstrip("-"))
    return rows


def below(rows: dict, root: int) -> list[int]:
    """Every process under root, nearest first."""
    found, layer = [], [root]
    while layer:
        layer = [p for p, r in rows.items() if r[0] in layer and p != root]
        found += layer
    return found


def too_long(rows: dict, run: int, limit: int) -> list[int]:
    """The outermost commands of the review run that are older than the limit."""
    old: list[int] = []
    began = rows[run][2] - LATE if run in rows else -1
    for pid in below(rows, run):
        _, group, age, program = rows[pid]
        if group == pid and age > limit and (program in SHELLS or (age < began and program not in OWN)) and not any(pid in below(rows, o) for o in old):
            old.append(pid)
    return old


def end(rows: dict, pid: int, grace: float = 3.0) -> None:
    """TERM, then KILL, to the command and all below it, each only while it is still the same one."""
    mine = {p: rows[p] for p in [pid, *below(rows, pid)]}

    def send(sig: int) -> bool:
        now, left = table(), False
        for p, was in mine.items():
            # A number can be given to a new process between two looks: age and program must fit.
            if p in now and now[p][2] >= was[2] and now[p][3] == was[3]:
                left = True
                try:
                    os.kill(p, sig)
                except (ProcessLookupError, PermissionError):
                    pass
        return left

    if send(signal.SIGTERM):
        time.sleep(grace)
        send(signal.SIGKILL)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run", type=int)
    ap.add_argument("--seconds", type=int, default=180)
    ap.add_argument("--every", type=float, default=5)
    a = ap.parse_args(argv)
    while True:
        rows = table()
        if rows and a.run not in rows:
            return 0
        for pid in too_long(rows, a.run, a.seconds):
            print(f"review-command-limit: ended a command of the reviewer after {rows[pid][2]}s "
                  f"(limit {a.seconds}s, pid {pid})", file=sys.stderr, flush=True)
            end(rows, pid)
        time.sleep(a.every)


if __name__ == "__main__":
    sys.exit(main())
