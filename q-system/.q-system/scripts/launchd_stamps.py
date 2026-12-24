#!/usr/bin/env python3
"""What a job says about itself, read by launchd-health-check.py (ASK-7109).

launchd answers one question, the last exit code, and forgets it at every reload. Measured
2026-12-24: ask-trigger-watch, ask-sameness and ask-crm-morning-refresh had all failed at their last
run and launchd showed 0 for each. It never says that a job did not start at its time. The jobs in
launchd-stamps.json write their last run and its result to a store of their own, and the reader of
that store was retired on 2026-09-11, so the Substack hook stood on `failed` with nobody reading it.

First check that finds a job failed or not started: start it once, on a day its own schedule names;
on another day it is a line. That run also gives launchd a fresh exit code, so one that fails again is
seen by the watchdog's own check. Still wrong at the next check with no exit code to show for it: a
line, and no second start. No ticket and no message, ever.
The lines are in launchd-health's output (~/.config/kipi/launchd-health.out);
queue-throughput-watch.py reads them every hour as problem class C24. Only jobs named in the map are
started: a job that publishes and must never run twice stays out of it.
"""
import datetime as dt
import json
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

MAP_FILE = Path(__file__).resolve().parent.parent / "launchd-stamps.json"
STARTED_FILE = Path.home() / ".config" / "kipi" / "launchd-stamps-started.json"
LAUNCH_AGENTS = Path.home() / "Library" / "LaunchAgents"
FAILED = "launchd shows no error, the job's own record says its last run failed"
LATE = "it did not start at its time"
#: A start is late after this long. An interval job is late after three intervals, never sooner.
GRACE = dt.timedelta(minutes=30)


def load_map(path=None) -> dict:
    """{label: (store path, name in the store)}. Raises on an unreadable map: a map that reads as
    empty would look like a machine where every job is fine."""
    data = json.loads(Path(path or MAP_FILE).read_text(encoding="utf-8"))
    return {label: (Path(data["stores"][row["store"]]).expanduser(), row["job"])
            for label, row in data["jobs"].items()}


def _when(text):
    """An aware time, or None. python 3.9 (the watchdog's) does not read a trailing Z."""
    try:
        got = dt.datetime.fromisoformat(str(text or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return got if got.tzinfo else got.replace(tzinfo=dt.timezone.utc)


def last_due(calendar, now):
    """The newest time before `now` a StartCalendarInterval names, or None when it names a day of
    the month or a month, which this does not judge."""
    local, best = now.astimezone(), None
    for entry in calendar if isinstance(calendar, list) else [calendar]:
        if set(entry) - {"Weekday", "Hour", "Minute"}:
            return None
        for back in range(8):
            day = local - dt.timedelta(days=back)
            if "Weekday" in entry and (day.weekday() + 1) % 7 != entry["Weekday"] % 7:
                continue
            for hour in [entry["Hour"]] if "Hour" in entry else range(24):
                at = day.replace(hour=hour, minute=entry.get("Minute", 0), second=0, microsecond=0)
                if at <= local and (best is None or at > best):
                    best = at
    return best


def runs_today(label: str, now, agents=None) -> bool:
    """Whether its own schedule names this day. On another day a weekly job finds nothing to do and
    stamps `ok` over the failure, which was the only trace of it (review of PR 1635)."""
    calendar = plistlib.loads((Path(agents or LAUNCH_AGENTS) / f"{label}.plist").read_bytes()).get(
        "StartCalendarInterval")
    if not calendar:
        return True
    day = now.astimezone()
    today = {"Weekday": (day.weekday() + 1) % 7, "Day": day.day, "Month": day.month}
    return any(all(entry.get(key, value) % (7 if key == "Weekday" else 99) == value
                   for key, value in today.items())
               for entry in (calendar if isinstance(calendar, list) else [calendar]))


def judge(plist: dict, installed, row: dict, now):
    """FAILED, LATE or None for one job. `installed` is when its plist was written: a time that
    passed before that is not one it could have started at."""
    if row.get("paused"):
        return None
    ran = _when(row.get("last_run_at"))
    every, calendar = plist.get("StartInterval"), plist.get("StartCalendarInterval")
    due = None
    if every:
        due = now - max(dt.timedelta(seconds=3 * every), GRACE)
    elif calendar:
        due = last_due(calendar, now - GRACE)
    if due is not None and installed < due and (ran is None or ran < due):
        return LATE
    return FAILED if row.get("last_status") == "failed" else None


def _launchctl(label: str):
    """`launchctl print` of a loaded job, or "" when it cannot be read."""
    try:
        got = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{label}"],
                             capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return got.stdout if got.returncode == 0 else ""


def _start(label: str) -> bool:
    """Start it now. Never `-k`: a run in progress is left alone."""
    if "pytest" in sys.modules or os.environ.get("KIPI_TEST") == "1":
        raise RuntimeError("a test must inject `start`")
    try:
        return subprocess.run(["launchctl", "kickstart", f"gui/{os.getuid()}/{label}"],
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def problem(label: str, now=None, jobs=None, printed=None, agents=None, verdict=None):
    """FAILED, LATE or None for one label, from its plist, its record and launchd. None for a label
    the map does not name, one that is running, and one launchd does not have loaded (that is the
    watchdog's own `not_loaded`)."""
    jobs = load_map() if jobs is None else jobs
    if label not in jobs:
        return None
    plist = Path(agents or LAUNCH_AGENTS) / f"{label}.plist"
    if not plist.exists():
        return None
    shown = (printed or _launchctl)(label)
    if not shown or re.search(r"^\s*pid = \d+", shown, re.M):
        return None
    store, name = jobs[label]
    row = json.loads(store.read_text(encoding="utf-8"))["jobs"].get(name) or {}
    installed = dt.datetime.fromtimestamp(plist.stat().st_mtime, dt.timezone.utc)
    got = judge(plistlib.loads(plist.read_bytes()), installed, row, now or dt.datetime.now(dt.timezone.utc))
    code = re.search(r"\bexited (\d+)", str(row.get("last_error") or ""))
    if got == FAILED and verdict and code and verdict(label, code.group(1)):
        return None  # the exit is the job's answer (launchd-verdict-exits.json)
    return got


def sweep(skip, dry_run, verdict=None, jobs=None, start=None, started_file=None, now=None, **kw) -> list:
    """Look at every job in the map and print one line for each that is wrong. Returns the lines.
    `skip` holds the labels the watchdog already names and the paused ones."""
    now = now or dt.datetime.now(dt.timezone.utc)
    lines = []

    def say(text):
        # The time is on the line: problem_classes.py counts a line only when it can date it.
        lines.append(f"{now.astimezone(dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ} stamps: {text}")
        print(lines[-1])

    path = Path(started_file or STARTED_FILE)
    try:
        jobs = load_map() if jobs is None else jobs
    except (OSError, ValueError, KeyError, TypeError) as exc:
        say(f"UNREAD the map: {type(exc).__name__}")
        return lines
    try:
        before = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = {}
    after, unread = {}, set()
    for label in sorted(set(jobs) - set(skip)):
        try:
            what = problem(label, now=now, jobs=jobs, verdict=verdict, **kw)
            its_day = what is None or runs_today(label, now, kw.get("agents"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            unread.add(f"{jobs[label][0].name}: {type(exc).__name__}")
            if label in before:
                after[label] = before[label]
            continue
        if what is None:
            continue
        if label not in before and not its_day:
            say(f"NOT started {label}: {what}; its schedule does not name today")
            continue
        after[label] = what
        if label in before:
            say(f"STILL {label}: {what}; it was already started once")
        elif dry_run:
            say(f"would start {label} once: {what}")
        else:
            say(f"{'started' if (start or _start)(label) else 'COULD NOT start'} {label} once: {what}")
    for why in sorted(unread):
        say(f"UNREAD {why}")
    if not dry_run and after != before:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(after, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    return lines
