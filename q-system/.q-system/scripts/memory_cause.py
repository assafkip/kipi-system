#!/usr/bin/env python3
"""One line naming memory as the cause of a low-disk reading (ASK-7790).

why: on 2026-12-21 free disk fell 11.2 GB to 8.6 GB in twenty minutes while the
worktree reaper and the disk janitor found almost nothing to delete. macOS had
made swapfile13 to swapfile16 in /System/Volumes/VM (swap shares the disk), and
fseventsd held 15 GB. Every disk line named worktrees for a memory condition.
The dispatcher, the reaper and the janitor all print this one line beside their
own floor line, so the wording cannot drift between them.

    python3 memory_cause.py      ->  swap 17.1 GB used of 17.4 GB; largest memory holder fseventsd 15 GB (pid 107, root)

Never raises. A read that fails, or a platform without vm.swapusage (CI is
Linux), prints "swap: could not read". A log line and a state field, never a
ticket (RULE-2026-12-21-NODISKTICKET).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

COULD_NOT_READ = "swap: could not read"
HOLDER_COULD_NOT_READ = "largest memory holder: could not read"
_SWAP = re.compile(r"total\s*=\s*([\d.]+)M\s+used\s*=\s*([\d.]+)M")
_MEM = re.compile(r"^([\d.]+)([BKMGT])[+-]?$")
_UNIT_GB = {"B": 1e-9, "K": 1e-6, "M": 1e-3, "G": 1.0, "T": 1e3}


def _run(argv: list) -> str:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def _gb(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".") if v < 10 else f"{v:.0f}"


def swap_part(text: str):
    """'vm.swapusage: total = 17408.00M  used = 17059.00M ...' -> 'swap 17.1 GB used of 17.4 GB'."""
    m = _SWAP.search(text or "")
    if not m:
        return None
    total, used = float(m.group(1)) / 1000, float(m.group(2)) / 1000
    return f"swap {used:.1f} GB used of {total:.1f} GB"


def holder_part(text: str):
    """The first process row of `top -l 1 -o mem -n 3 -stats pid,command,mem,user`.
    COMMAND may hold spaces, so pid is the first word, user the last, mem before it."""
    for line in (text or "").splitlines():
        words = line.split()
        if len(words) < 4 or not words[0].isdigit():
            continue
        m = _MEM.match(words[-2])
        if not m:
            continue
        gb = float(m.group(1)) * _UNIT_GB[m.group(2)]
        cmd = " ".join(words[1:-2])
        return f"largest memory holder {cmd} {_gb(gb)} GB (pid {words[0]}, {words[-1]})"
    return None


def _fixture(name: str):
    """Tests feed a recorded reading through the real emitters: a directory
    holding swap.txt and top.txt. Unset in production."""
    d = os.environ.get("KIPI_MEMORY_CAUSE_FIXTURE")
    if not d:
        return None
    try:
        with open(os.path.join(d, name)) as fh:
            return fh.read()
    except OSError:
        return ""


def cause_line(swap_text=None, top_text=None) -> str:
    try:
        if swap_text is None:
            swap_text = _fixture("swap.txt")
        if top_text is None:
            top_text = _fixture("top.txt")
        if swap_text is None:
            swap_text = _run(["sysctl", "vm.swapusage"])
        swap = swap_part(swap_text)
        if swap is None:
            return COULD_NOT_READ
        if top_text is None:
            top_text = _run(["top", "-l", "1", "-o", "mem", "-n", "3",
                             "-stats", "pid,command,mem,user"])
        return f"{swap}; {holder_part(top_text) or HOLDER_COULD_NOT_READ}"
    except Exception:  # a log helper must never take its caller down
        return COULD_NOT_READ


if __name__ == "__main__":
    print(cause_line())
    sys.exit(0)
