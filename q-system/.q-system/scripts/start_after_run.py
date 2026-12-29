#!/usr/bin/env python3
"""Start a launchd job now, or as soon as the run it meets has ended (ASK-7973).

    start_after_run.py com.kipi.dispatch --why "PR 12 was refused"

WHY: launchd drops a start of a job that is running. It answers 0 and runs nothing, then or
later. Measured 2026-12-24 with a job of its own (one run for two starts) and on the live
dispatcher, which ran 247 of 416 minutes that day: most starts at a refusal were lost while
the log said "started".

Returns at once. The waiting part has its own session, so it outlives a caller that launchd or
a review's clean-up ends. It waits as long as that run lasts: a pass of the cap ladder may take
hours. If launchd counted another run since, nothing is started: that run began after the
request. Requests that meet the same run lead to one start.
KIPI_LAUNCHCTL replaces launchctl in a test; without it a HOME that is not the account's own
starts nothing, so a fixture never reaches a live job.
"""
import argparse
import datetime
import fcntl
import os
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

LOOKS = 60  # looks in a row at a job that has no run going and gets none, before the wait gives up
UNREAD = -1  # the request could not read which run it met


def launchctl(*args):
    cmd = shlex.split(os.environ.get("KIPI_LAUNCHCTL", "launchctl"))
    return subprocess.run([*cmd, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)


def look(service):
    """(is a run going, how many runs launchd has started so far), or None without an answer."""
    text = launchctl("print", service).stdout
    count = re.search(r"^\s*runs = (\d+)", text, re.M)
    return (bool(re.search(r"^\s*pid = \d+", text, re.M)), int(count[1])) if count else None


def say(state, text):
    line = f"{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ} {text}"
    with open(state / "log", "a") as log:
        log.write(line + "\n")


def wait(service, state, label, why, met):
    """Only the counter ends this. Two reviews of PR 1702 each found a way to lose a start, one
    while the log said "started": kickstart's 0 proves nothing, a higher counter does."""
    with open(state / f"{label}.{met}", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            say(state, f"a start of {label} waits for run {met} already: {why}")
            return 0
        asked, stuck = False, 0
        while stuck < LOOKS:
            going, runs = look(service) or (None, None)
            if runs is not None and met == UNREAD:
                met = runs
            elif runs is not None and runs < met:
                met = 0   # installed anew and counted from 0: any run it has is newer than the request
            if runs is not None and runs > met:
                say(state, f"started {label}, run {runs}: {why}" if asked
                    else f"run {runs} of {label} began after the request, nothing to start: {why}")
                break
            # No answer is not "idle": it asked on every look, and a run that launchd's own clock
            # began was then logged as started here (second read of PR 1702).
            if going is False:
                asked = launchctl("kickstart", service).returncode == 0 or asked
            stuck = 0 if going else stuck + 1
            time.sleep(float(os.environ.get("KIPI_START_POLL", "5")))
        else:
            say(state, f"could not start {label}, {LOOKS} looks without a new run: {why}")
        os.unlink(lock.name)
        return int(stuck >= LOOKS)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("label")
    ap.add_argument("--why", default="no reason given")
    ap.add_argument("--met", type=int, help=argparse.SUPPRESS)  # the waiting part: the run the request met
    a = ap.parse_args()
    account = pwd.getpwuid(os.getuid()).pw_dir
    if not os.environ.get("KIPI_LAUNCHCTL"):
        if os.environ.get("HOME") != account:
            print(f"  not started: HOME is not the account's, so {a.label} is not this world's job")
            return 0
        if not shutil.which("launchctl"):
            print(f"  no launchd on this machine; nothing starts {a.label}")
            return 0
    service = f"gui/{os.getuid()}/{a.label}"
    state = Path(os.environ.get("KIPI_STATE_DIR") or Path.home() / ".local/state/kipi") / "start-after-run"
    state.mkdir(parents=True, exist_ok=True)
    if a.met is not None:
        return wait(service, state, a.label, a.why, a.met)
    going, met = look(service) or (None, UNREAD)
    say(state, f"asked for {a.label} at run {met}{', which is going' if going else ''}: {a.why}")
    subprocess.Popen([sys.executable, os.path.abspath(__file__), a.label, "--why", a.why, "--met", str(met)],
                     cwd="/", start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"  {a.label} is running; it starts again when that run has ended" if going
          else f"  {a.label} is asked to start; {state / 'log'} says when it did")
    return 0


if __name__ == "__main__":
    sys.exit(main())
