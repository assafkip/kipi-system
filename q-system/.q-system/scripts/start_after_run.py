#!/usr/bin/env python3
"""Start a launchd job now, or as soon as the run it meets has ended (ASK-7973).

    start_after_run.py com.kipi.dispatch --why "PR 12 was refused"

WHY: launchd drops a start of a job that is running. It answers 0 and runs nothing, then or
later. Measured 2026-12-24 with a job of its own (one run for two starts) and on the live
dispatcher, which ran 247 of 416 minutes that day: most starts at a refusal were lost while
the log said "started".

Returns at once. The waiting part has its own session, so it outlives a caller that launchd or
a review's clean-up ends. If another run is going when the first one has ended, nothing is
started: that run began after the request. Requests that meet the same run lead to one start.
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

LONGEST = 3600  # seconds; the longest dispatcher round of 2026-12-24 was 39 minutes


def launchctl(*args):
    cmd = shlex.split(os.environ.get("KIPI_LAUNCHCTL", "launchctl"))
    return subprocess.run([*cmd, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)


def running(service):
    """The pid of the job's run, or "" when none is going."""
    found = re.search(r"^\s*pid = (\d+)", launchctl("print", service).stdout, re.M)
    return found[1] if found else ""


def say(state, text):
    line = f"{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%dT%H:%M:%SZ} {text}"
    with open(state / "log", "a") as log:
        log.write(line + "\n")


def start(service, state, label, why):
    done = launchctl("kickstart", service)
    say(state, f"started {label}: {why}" if done.returncode == 0
        else f"could not start {label} (rc {done.returncode}): {why}")
    return done.returncode


def wait(service, state, label, why, met):
    with open(state / f"{label}.{met}", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            say(state, f"a start of {label} waits for run {met} already: {why}")
            return 0
        end = time.monotonic() + LONGEST
        while (now := running(service)) == met and time.monotonic() < end:
            time.sleep(float(os.environ.get("KIPI_START_POLL", "5")))
        os.unlink(lock.name)
        if not now:
            return start(service, state, label, why)
        say(state, f"run {met} of {label} did not end in an hour, nothing started: {why}" if now == met
            else f"run {now} of {label} began after the request, nothing to start: {why}")
        return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("label")
    ap.add_argument("--why", default="no reason given")
    ap.add_argument("--met", help=argparse.SUPPRESS)  # the waiting part: the run the request met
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
    if a.met:
        return wait(service, state, a.label, a.why, a.met)
    met = running(service)
    if not met:
        rc = start(service, state, a.label, a.why)
        print(f"  {a.label} started" if rc == 0 else f"  WARN: could not start {a.label}; its own clock takes it")
        return rc
    say(state, f"run {met} of {a.label} is going, the start waits for its end: {a.why}")
    subprocess.Popen([sys.executable, os.path.abspath(__file__), a.label, "--why", a.why, "--met", met],
                     cwd="/", start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"  {a.label} is running; it starts again when that run has ended")
    return 0


if __name__ == "__main__":
    sys.exit(main())
