#!/usr/bin/env python3
"""The two low-disk alarms file a ticket for Sana (ASK-7790).

RULE-2026-12-13-CONSUMER refused every disk-low alert as "no consumer", on the
ruling that no code change frees a disk. On 2026-12-21 that sent both alarms
below to ~/.cache/kipi/alert-to-linear/noise.log while free space fell from
22 GB to 5.1 GB and the reaper removed nothing. The founder's ASK-7790 names
the consumer (Sana) and the action (free the kept worktrees the alarm lists by
size). The route lives in ticket-producers.json, so the ruling is in a file the
code reads. The other disk-low shapes (a lane's "Disk low" note, the janitor's
page) keep the 2026-12-13 refusal.

The two messages are copied byte for byte from noise.log and kipi-dispatch.sh.
On origin/main before this change the first two tests file nothing.
"""
from __future__ import annotations

import importlib.util
import os

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


a2l = _load("alert_to_linear_disk", os.path.join(SCRIPTS, "alert-to-linear.py"))
FakeLinear = _load("t_a2l_disk", os.path.join(HERE, "test_alert_to_linear.py")).FakeLinear

# noise.log, 2026-12-21, the reaper's ALARM as it was refused.
REAPER = ("[disk-floor] Free disk space on this Mac is under the 10 GB floor after the worktree "
          "reaper ran. Numbers and the kept worktrees are in ~/.config/kipi/worktree-reaper.out")
# kipi-dispatch.sh page_once disk-floor, as slack-notify.sh prefixes it.
DISPATCH = ("[kipi-system] kipi dispatch: free disk is under the worktree floor even after the "
            "worktree reaper ran. Dispatch is holding: no ticket is touched, it measures again "
            "every 15 min, and it resumes by itself once space is back. Do: free disk space. The "
            "numbers are in ~/.config/kipi/dispatch.log, and what the reaper kept is in "
            "~/.config/kipi/worktree-reaper.out.")


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(a2l, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    f = FakeLinear()
    monkeypatch.setattr(a2l, "_load_linear", lambda: f)
    return f


@pytest.mark.parametrize("msg", [REAPER, DISPATCH], ids=["reaper", "dispatch"])
def test_a_disk_alarm_files_one_ticket_for_sana(msg, fake, tmp_path):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert code == a2l.EXIT_OK and fake.created == 1, line
    body = fake.create_input["description"]
    assert "Consumer: sana" in body and "Action: " in body
    assert not (tmp_path / "noise.log").exists(), "the alarm still went to noise.log"


def test_a_repeat_with_a_new_kept_list_counts_on_the_same_ticket(fake):
    """The reaper puts the kept trees by size into the alarm. Sizes and names
    change run to run; the condition does not, so it stays one ticket."""
    first = REAPER + " Kept by size: 1.2 GB ask-1 (has uncommitted or untracked files)"
    again = REAPER + " Kept by size: 0.9 GB ask-7 (a review run holds its lock); 0.1 GB ask-2 (x)"
    assert a2l.fingerprint(first) == a2l.fingerprint(again) == a2l.fingerprint(REAPER)
    a2l.file_alert(first, now=1000.0)
    a2l.file_alert(again, now=2000.0)
    assert fake.created == 1


@pytest.mark.parametrize("msg", [
    "[consulting] Disk low on the fleet host: 3992 MB free and falling during the lanes",
    "disk-janitor: PAGE internal disk at 3.10 GB free after cleanup, under the 5 GB floor",
])
def test_other_disk_low_shapes_keep_the_refusal(msg, fake):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert fake.created == 0 and "no consumer" in line
