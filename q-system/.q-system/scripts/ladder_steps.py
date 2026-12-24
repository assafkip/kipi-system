"""Locks, notes and starts for cap-ladder.py's steps that run side by side (ASK-7786).

On 2026-12-24 one lock covered a whole ladder run, reviews included. Each run held it for 12 to
14 minutes and the PRs behind it stood in line. Now a pass reads, decides and starts; the long
step of a ticket runs in its own process, and at most STEPS of them at once.

TWO LOCKS GO WITH A STEP: its ticket's and a slot's. The pass takes both and hands the open files
to the process it starts, so nothing lies between "starting" and "running". The kernel frees them
when that process ends, however it ends: no pid to compare and no age to guess.

A NOTE MEANS: the ladder owes this ticket a look. It is written before a look and removed by one
that was not turned away. Its first word says who asks again:
  wake  something ended (a run, a lane, a review at its cap): the next pass takes it
  slot  all steps were taken: the end of a step starts the next pass
  back  a live run or lane turned the look away: its end calls `cap-ladder.py --wake`
"""
from __future__ import annotations

import fcntl
import os
import pwd
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

STEPS = 3                       # steps at once; each is one review or one model call
FULL_EVERY_S = 110 * 60         # just under the job's two hours: its clock start is always a full pass
LABEL = "com.kipi.cap-ladder"
ISSUE = re.compile(r"[A-Za-z][A-Za-z0-9]*-[0-9]+")
ASKED = ("wake", "slot")


def _lock(path: Path) -> int | None:
    """An open file that holds the lock, or None when another process holds it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except OSError:
        os.close(fd)
        return None


class Steps:
    def __init__(self, base: Path):
        self.locks, self.notes = base / "steps", base / "wake"
        self.full = self.locks / "last-full"
        self.seen: dict = {}            # issue -> the note's stamp when this process last wrote or read it
        self.asked_at_start: list = []

    # --- locks: a lock file is never removed, or two processes could hold "the same" one
    def ticket(self, issue: str) -> int | None:
        return _lock(self.locks / f"{issue}.lock")

    def slot(self) -> int | None:
        return next((fd for i in range(STEPS) if (fd := _lock(self.locks / f"slot-{i}")) is not None), None)

    def busy(self, issue: str) -> bool:
        path = self.locks / f"{issue}.lock"
        if not path.exists():
            return False
        fd = _lock(path)
        if fd is not None:
            os.close(fd)
        return fd is None

    # --- notes
    def _stamp(self, path: Path) -> int | None:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return None

    def owe(self, issue: str, kind: str, why: str) -> None:
        if not ISSUE.fullmatch(issue):
            return
        self.notes.mkdir(parents=True, exist_ok=True)
        tmp = self.notes / f".{issue}.{os.getpid()}"
        tmp.write_text(f"{kind} {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} {why[:200]}\n")
        stamp = self._stamp(tmp)
        os.replace(tmp, self.notes / issue)
        self.seen[issue] = stamp

    def owed(self) -> dict:
        """{issue: kind} of every note."""
        out = {}
        for p in sorted(self.notes.glob("*")) if self.notes.is_dir() else []:
            if not ISSUE.fullmatch(p.name):
                continue                # a note that another process is writing or taking right now
            try:
                out[p.name] = (p.read_text().split() or ["wake"])[0]
            except OSError:
                pass                    # taken away since the listing
        return out

    def begin(self, issue: str) -> None:
        """Before a look. A run that ends while the look goes on finds a note to call back on."""
        self.seen[issue] = self._stamp(self.notes / issue)
        if self.seen[issue] is None:
            self.owe(issue, "back", "the ladder is looking at it now")

    def left(self, issue: str) -> None:
        """Another process has this ticket: its note stays, and that process answers it."""
        self.seen[issue] = self._stamp(self.notes / issue)

    def drop_all_but(self, issues) -> None:
        for i in self.asked_at_start:
            if i not in issues and not self.busy(i):
                self._mine(i)

    def _mine(self, issue: str) -> bool:
        """Take the note away if nobody wrote it since this process did; put a newer one back."""
        note, taken = self.notes / issue, self.notes / f".{issue}.{os.getpid()}.taken"
        try:
            os.rename(note, taken)
        except OSError:
            return False
        if self._stamp(taken) == self.seen.get(issue):
            taken.unlink()
            return True
        if not note.exists():           # a note written in between is as good as this one
            os.rename(taken, note)
        return False

    def looked(self, issue: str) -> None:
        self._mine(issue)

    def turned_away(self, issue: str, kind: str, why: str) -> None:
        if self._mine(issue):
            self.owe(issue, kind, why)

    def unanswered(self) -> list:
        """Notes that ask for a pass and came, or came again, after this pass read them."""
        return [i for i, k in self.owed().items()
                if k in ASKED and self._stamp(self.notes / i) != self.seen.get(i)]

    # --- which tickets a pass looks at
    def scope(self) -> set | None:
        """The noted tickets when something asked and a full pass is recent; None = all of them."""
        owed = self.owed()
        for i in owed:
            self.left(i)
        self.asked_at_start = list(owed)
        try:
            age = datetime.now().timestamp() - self.full.stat().st_mtime
        except OSError:
            return None
        return set(owed) if age < FULL_EVERY_S and any(k in ASKED for k in owed.values()) else None

    def full_pass(self) -> None:
        self.locks.mkdir(parents=True, exist_ok=True)
        self.full.touch()

    # --- starts
    def start(self, argv: list, fds: tuple) -> None:
        """Its own session: launchd ends a job's process group when the job ends."""
        try:
            subprocess.Popen([*argv, "--step-locks", ",".join(map(str, fds))], pass_fds=fds,
                             stdin=subprocess.DEVNULL, start_new_session=True)
        finally:
            for fd in fds:
                os.close(fd)


def adopt(spec: str) -> list:
    """The lock files a pass handed over. Kept out of every program this step starts, or a
    reviewer's leftover sleep would hold the ticket after the step."""
    fds = [int(x) for x in spec.split(",") if x]
    for fd in fds:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)      # raises when it is not the lock's own file
        os.set_inheritable(fd, False)
    return fds


def kick() -> str:
    """Ask launchd for a pass. A start that meets a running pass is kept and runs right after it."""
    custom = os.environ.get("KIPI_CAP_LADDER_KICK")
    if custom:
        argv = shlex.split(custom)
    elif sys.platform != "darwin" or os.environ.get("HOME") != pwd.getpwuid(os.getuid()).pw_dir:
        return "no ladder job here"     # a test world, or a machine without launchd
    else:
        argv = ["launchctl", "kickstart", f"gui/{os.getuid()}/{LABEL}"]  # portability-lint-skip: guarded above
    try:
        rc = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=20).returncode
    except (OSError, subprocess.TimeoutExpired):
        rc = 1
    return "asked for a pass" if rc == 0 else f"could not start {LABEL}; its clock run takes the note"
