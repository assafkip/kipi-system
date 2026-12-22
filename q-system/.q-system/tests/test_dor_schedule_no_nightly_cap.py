"""The DoR drafter is not capped at a number a night (founder ruling 2026-12-21, ASK-7444).

Founder, 2026-12-21, by voice: "we also have these caps that I'm not familiar with,
like 8 a night ... we don't need these caps." The plist ran `kipi dor --limit 8` once,
at 03:00. The real line from ~/.config/kipi/linear-dor.out that night:

    dor-drafter: drafted 8, 0 failed (none), 122 still queued: 122 lacking a
    Definition of Ready, 0 needs-scope redrive (DoR present, being rewritten)

At 8 a day that backlog takes 16 days to clear. --limit stays, as a bound on ONE run
(each draft is a model call, about 15 s measured on that run), not a count per day.
This test reads the tracked template only; it never loads or touches the live plist.
"""
import os
import plistlib
import re

HERE = os.path.dirname(os.path.abspath(__file__))
PLIST = os.path.join(HERE, "..", "scripts", "com.kipi.linear-dor.plist")
REAL_QUEUE = 122  # "122 still queued", linear-dor.out, 2026-12-21 03:02 PT


def _job():
    with open(PLIST, "rb") as fh:
        job = plistlib.load(fh)
    cmd = " ".join(job["ProgramArguments"])
    m = re.search(r"--limit\s+(\d+)", cmd)
    return job, (int(m.group(1)) if m else None)


def test_no_once_a_night_calendar_slot():
    job, _ = _job()
    assert "StartCalendarInterval" not in job, (
        "the drafter still runs once a night at a calendar slot; the ruling removed it")
    assert int(job.get("StartInterval", 0)) > 0


def test_a_day_of_runs_clears_the_real_queue():
    job, limit = _job()
    assert limit is not None, "the run must stay bounded by --limit"
    runs_a_day = 86400 // int(job.get("StartInterval") or 86400)
    assert limit * runs_a_day >= REAL_QUEUE, (
        f"{limit} x {runs_a_day} runs a day = {limit * runs_a_day} < the real queue of {REAL_QUEUE}")


def test_one_run_stays_bounded():
    # A run is a batch of model calls; an unbounded run would draft the whole board in
    # one launchd job and overlap the next interval. 40 at about 15 s is about 10 min.
    _, limit = _job()
    assert limit is not None and limit <= 60
