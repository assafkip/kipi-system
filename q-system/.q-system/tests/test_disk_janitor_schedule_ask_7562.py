"""The full disk cleanup runs every 2 hours, at minute 30 of every even hour (ASK-7562).

Measured 2026-12-24: a run takes about 3 minutes, and temp folders grew by
gigabytes between the old daily 04:30 runs. The 04:30 run stays, with 11 more.
"""
import plistlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PLIST = ROOT / "q-system/.q-system/scripts/com.kipi.disk-janitor.plist"
JANITOR = ROOT / "q-system/.q-system/scripts/disk_janitor.py"


def test_the_full_cleanup_runs_every_even_hour_at_half_past():
    job = plistlib.loads(PLIST.read_bytes())
    assert job["StartCalendarInterval"] == [
        {"Hour": hour, "Minute": 30} for hour in range(0, 24, 2)]


def test_the_plist_comment_records_why_the_cadence_changed():
    comment = PLIST.read_text().split("-->", 1)[0]
    assert "every 2 hours" in comment
    assert "2026-12-24" in comment
    assert "ASK-7562" in comment
    assert "The 04:30 run stays" in comment


def test_the_janitor_docstring_names_the_two_hour_cadence():
    docstring = JANITOR.read_text().split('"""', 2)[1]
    assert "every 2 hours at minute 30" in docstring
    assert "daily 04:30" not in docstring