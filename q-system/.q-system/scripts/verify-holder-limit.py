#!/usr/bin/env python3
"""Ends one verify run that holds the machine lock far past its normal time.

    verify-holder-limit.py <verify pid> <limit seconds> <lock file> <what ran>

verify-throttle.sh starts this right before it becomes the verify. ASK-7444, 2026-12-23: one
commit check held verify.flock for more than three hours at 1.3% of a core, and every commit on
the machine waited. Nothing ended it: pr_verify.py limits only the verify it starts itself, and
linear-worker.sh only its own jobs.

Rules, from rca-verify-throttle-three-rounds-2026-12-16.md:
- The verify still owns the lock. This process never has the fd, so it cannot free the lock while
  the verify lives and cannot hold it after the verify is gone.
- It stays in the caller's process group, so the fleet's group kill takes it too.
- It ends only the pid it was given and what that pid started.
- It watches until the lock is free, not until the verify is gone. A verify that was killed can
  leave a test run behind, and that run still has the lock. Waiters have no time limit of their
  own, so one hung leftover would stop every commit on the machine for good. It knows the leftovers
  from the list it takes every few seconds; one that started and lost its parent between two lists
  is not seen.

A slow machine is a machine condition, so this is a log line, never a ticket
(RULE-2026-12-21-NOUNBUILDABLE). The line on stderr starts with "verify.sh: COLLISION", the marker
for "nothing was checked, commit again": auto-commit.py leaves it for its next turn, and the daily
jobs (state_commit.py) run again on their schedule.
"""
import fcntl
import os
import select
import signal
import subprocess
import sys
import time

GRACE_S = 5.0  # TERM to KILL, the same grace linear-worker.sh gives


def table():
    """{pid: (ppid, start time, cpu seconds)}. The start time tells a reused pid from the old one."""
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,time=,lstart="], capture_output=True, text=True, timeout=60).stdout
    rows = {}
    for line in out.splitlines():
        pid, ppid, cpu, start = line.split(None, 3)
        s = 0.0
        days, _, clock = cpu.rpartition("-")
        for part in clock.split(":"):
            s = s * 60 + float(part)
        rows[int(pid)] = (int(ppid), start, s + int(days or 0) * 86400)
    return rows


def tree(rows, root):
    """root and everything under it, without this process and what it started."""
    kids = {}
    for pid, (ppid, _, _) in rows.items():
        kids.setdefault(ppid, []).append(pid)
    found, todo = [], [root] if root in rows else []
    while todo:
        pid = todo.pop()
        if pid != os.getpid():
            found.append(pid)
            todo += kids.get(pid, [])
    return found


def ended(pid, wait_s):
    """True once `pid` has exited, at most wait_s from now."""
    if not hasattr(select, "kqueue"):  # not macOS: the verify is this process's parent
        end = time.monotonic() + wait_s
        while os.getppid() == pid and time.monotonic() < end:
            time.sleep(min(0.2, wait_s))
        return os.getppid() != pid
    kq = select.kqueue()
    try:
        ev = select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD, select.KQ_NOTE_EXIT)
        return bool(kq.control([ev], 1, wait_s))
    except ProcessLookupError:
        return True
    finally:
        kq.close()


def last(victims, rows):
    """The first list plus everything now under it. A pid counts only with its first
    start time: the check may be gone by now and its number given to another program."""
    same = [p for p, s in victims if p in rows and rows[p][1] == s]
    return list(set(victims) | {(p, rows[p][1]) for v in same for p in tree(rows, v)})


def still_held(lock, root):
    """True while something this run started has the lock. The file names the last run that took it."""
    try:
        with open(lock, encoding="utf-8", errors="replace") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
                return False
            except BlockingIOError:
                return fh.read(32).strip() == str(root)
    except OSError:
        return False


def send(victims, sig):
    """Signal each (pid, start) that is still the same process; the ones left."""
    now = table()
    left = [(p, s) for p, s in victims if p in now and now[p][1] == s]
    for pid, _ in left:
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass
    return left


def main():
    root, limit, lock, what = int(sys.argv[1]), float(sys.argv[2]), sys.argv[3], sys.argv[4]
    log = os.path.join(os.path.dirname(lock), "verify-holder-limit.log")
    began, gone, rows = time.monotonic(), False, table()
    if root not in rows:
        return 0
    cpu = {(root, rows[root][1]): 0.0}  # (pid, start time) of all this run started: cpu seconds
    while True:
        nap = max(0.0, min(10.0, limit / 10, limit - (time.monotonic() - began)))
        if gone:
            time.sleep(nap)
        else:
            gone = ended(root, nap)
        if gone and not still_held(lock, root):
            return 0
        rows = table()
        victims = last(list(cpu), rows)
        for pid, start in victims:  # the highest reading per process, so one that ended still counts
            now = rows[pid][2] if pid in rows and rows[pid][1] == start else 0.0
            cpu[pid, start] = max(cpu.get((pid, start), 0.0), now)
        if time.monotonic() - began >= limit:
            break
    held = time.monotonic() - began
    job = os.environ.get("XPC_SERVICE_NAME", "0")
    job = "no launchd job" if job == "0" else job
    line = (f"ended {what} (job: {job}). It held the machine lock for {held / 60:.0f} min, limit "
            f"{limit / 60:.0f} min, and used at least {100 * sum(cpu.values()) / held:.0f}% of one core.")
    print(f"verify.sh: COLLISION, not a failed check: {line} Nothing was checked. Commit again.",
          file=sys.stderr, flush=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {line}\n")
    send(victims, signal.SIGTERM)
    ended(root, GRACE_S)
    send(last(victims, table()), signal.SIGKILL)  # a TERM handler may have started something since
    return 0


if __name__ == "__main__":
    sys.exit(main())
