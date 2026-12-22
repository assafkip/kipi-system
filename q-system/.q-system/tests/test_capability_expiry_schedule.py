"""The capability re-test runs every 6h, not once at 04:20 (founder ruling 2026-12-21, ASK-7444).

Founder ruling 2026-11-27, repeated 2026-12-21: remove time-of-day waits that do not
help. A probe that starts passing at 04:21 waited a day for its label to come off.
The 04:20 run on 2026-12-21 read 51 parked, 4 still blocked, 47 unprobeable
(capability-expiry.out), and took about 2 minutes (04:20 start, file written 04:22),
so 4 runs a day are cheap. Reads the tracked template only.
"""
import os
import plistlib
import re

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PLIST = os.path.join(HERE, "..", "scripts", "com.kipi.capability-expiry.plist")


def test_no_calendar_slot_and_every_six_hours():
    with open(PLIST, "rb") as fh:
        job = plistlib.load(fh)
    assert "StartCalendarInterval" not in job, "the re-test still waits for 04:20"
    assert int(job.get("StartInterval", 0)) == 21600


SCRIPTS = os.path.join(HERE, "..", "scripts")


@pytest.mark.parametrize("label", ["com.kipi.linear-dor", "com.kipi.linear-alert-triage",
                                   "com.kipi.owner-assaf-route"])
def test_the_nightly_lanes_do_not_wait_for_the_night(label):
    """A ticket with no plan waited for 03:00 and an alert for 02:30 (2026-12-22): every 2h now."""
    with open(os.path.join(SCRIPTS, label + ".plist"), "rb") as fh:
        job = plistlib.load(fh)
    assert "StartCalendarInterval" not in job, f"{label} waits for a time of day again"
    assert int(job.get("StartInterval", 0)) == 7200


@pytest.mark.parametrize("label", ["com.kipi.linear-dor", "com.kipi.linear-alert-triage",
                                   "com.kipi.capability-expiry"])
def test_job_cadence_is_the_plists(label):
    """stall-check's copy of a cadence is a clock too: it said 24h and 15 days after the job moved."""
    with open(os.path.join(SCRIPTS, label + ".plist"), "rb") as fh:
        want = int(plistlib.load(fh)["StartInterval"]) // 3600
    with open(os.path.join(SCRIPTS, "stall-check.py"), encoding="utf-8") as fh:
        got = re.search(r'"%s": (\d+)' % re.escape(label), fh.read())
    assert got and int(got.group(1)) == 2 * want, "the bar is two runs of the job"
