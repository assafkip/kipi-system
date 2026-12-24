#!/usr/bin/env python3
"""No free-disk level files a ticket (founder ruling 2026-12-21, ASK-7790).

Verbatim: "the 5 gigabyte stop shouldn't open a ticket. That's a useless
ticket. Never open a ticket on that stop." PR #1329 had routed the reaper's
[disk-floor] ALARM and dispatch's disk hold to Sana; their tickets (ASK-7803,
ASK-7850) asked for disk that was macOS swap, which no ticket builder frees.
The emitters now log only. This file pins the chokepoint behind them: a copy
not yet advanced that still sends one of these lines is refused as disk-low.

The messages are copied byte for byte from noise.log and kipi-dispatch.sh.
On origin/main before this change the first test files a ticket.
"""
from __future__ import annotations

import importlib.util
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from alert_door_double import every_alert_files  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


a2l = _load("alert_to_linear_disk", os.path.join(SCRIPTS, "alert-to-linear.py"))
FakeLinear = _load("t_a2l_disk", os.path.join(HERE, "test_alert_to_linear.py")).FakeLinear

# noise.log, 2026-12-21, the reaper's ALARM.
REAPER = ("[disk-floor] Free disk space on this Mac is under the 10 GB floor after the worktree "
          "reaper ran. Numbers and the kept worktrees are in ~/.config/kipi/worktree-reaper.out")
# kipi-dispatch.sh page_once disk-floor, as slack-notify.sh prefixed it.
DISPATCH = ("[kipi-system] kipi dispatch: free disk is under the worktree floor even after the "
            "worktree reaper ran. Dispatch is holding: no ticket is touched, it measures again "
            "every 15 min, and it resumes by itself once space is back. Do: free disk space. The "
            "numbers are in ~/.config/kipi/dispatch.log, and what the reaper kept is in "
            "~/.config/kipi/worktree-reaper.out.")
# disk_janitor.py exhausted_message and hard-floor page, noise.log 2026-12-21 shape.
JANITOR = ("[unknown-project] disk-janitor: internal disk still at 8.5 GB free after cleanup "
           "(floor 20 GB); junk rules are exhausted")
JANITOR_PAGE = ("disk-janitor: PAGE internal disk at 1.50 GB free after cleanup, under the 2 GB "
                "hard floor; jobs that write to disk will fail.")


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(a2l, "_state_dir", lambda: str(tmp_path))
    monkeypatch.setenv("KIPI_LINEAR_QUEUE", str(tmp_path / "linear-queue.jsonl"))
    f = FakeLinear()
    monkeypatch.setattr(a2l, "_load_linear", lambda: f)
    return f


@pytest.mark.parametrize("msg", [
    REAPER,
    REAPER + " Kept 2 worktrees, 1.2 GB in all. Largest first: 1.2 GB wt/ask-1 (dirty) idle 2d.",
    DISPATCH, JANITOR, JANITOR_PAGE, "[kipi-system] disk full on the fleet host",
], ids=["reaper", "reaper-with-kept-list", "dispatch", "janitor", "janitor-page", "disk-full"])
def test_a_free_disk_level_files_no_ticket(msg, fake):
    code, line = a2l.file_alert(msg, now=1000.0)
    assert fake.created == 0 and "no consumer" in line, line


def test_a_janitor_delete_error_still_files(fake, monkeypatch):
    every_alert_files(monkeypatch, a2l)
    """The control: a script defect a builder can fix still reaches Sana."""
    code, line = a2l.file_alert("[kipi-system] disk-janitor: 2 delete errors on run ab12cd34; "
                                "see ~/.config/kipi/disk-janitor.log", now=1000.0)
    assert fake.created == 1, line
