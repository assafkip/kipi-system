"""The capability re-test runs every 6h, not once at 04:20 (founder ruling 2026-12-21, ASK-7444).

Founder ruling 2026-11-27, repeated 2026-12-21: remove time-of-day waits that do not
help. A probe that starts passing at 04:21 waited a day for its label to come off.
The 04:20 run on 2026-12-21 read 51 parked, 4 still blocked, 47 unprobeable
(capability-expiry.out), and took about 2 minutes (04:20 start, file written 04:22),
so 4 runs a day are cheap. Reads the tracked template only.
"""
import os
import plistlib

HERE = os.path.dirname(os.path.abspath(__file__))
PLIST = os.path.join(HERE, "..", "scripts", "com.kipi.capability-expiry.plist")


def test_no_calendar_slot_and_every_six_hours():
    with open(PLIST, "rb") as fh:
        job = plistlib.load(fh)
    assert "StartCalendarInterval" not in job, "the re-test still waits for 04:20"
    assert int(job.get("StartInterval", 0)) == 21600
