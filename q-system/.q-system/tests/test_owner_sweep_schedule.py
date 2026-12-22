"""The owner sweep runs hourly, not once at 02:00 (founder ruling 2026-12-21, ASK-7444).

Founder ruling 2026-11-27, repeated 2026-12-21: remove time-of-day waits that do not
help. The sweep only labels existing tickets owner:sana (it files none), so a ticket
filed at 02:01 waited a full day to become visible to ready(). The 02:00 run on
2026-12-21 wrote three labels (linear-owner-sweep.out.log: "WROTE ASK-7778:
commented, labelled owner:sana", ASK-7507, ASK-7506). Reads the tracked template only.
"""
import os
import plistlib

HERE = os.path.dirname(os.path.abspath(__file__))
PLIST = os.path.join(HERE, "..", "scripts", "com.kipi.linear-owner-sweep.plist")


def test_no_calendar_slot_and_hourly():
    with open(PLIST, "rb") as fh:
        job = plistlib.load(fh)
    assert "StartCalendarInterval" not in job, "the sweep still waits for 02:00"
    assert int(job.get("StartInterval", 0)) == 3600
