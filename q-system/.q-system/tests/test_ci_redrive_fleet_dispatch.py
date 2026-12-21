#!/usr/bin/env python3
"""A worker PR is the fleet's, not a hand lane, once the dispatcher ran it (ASK-7115).

The worker bumps `count` in the attempts ledger only on a failed run, so a run
that opened its PR left fleet_ran() False, and lane_live() held the worker's own
red PR as a human lane for 24h. ci-redrive and review-redrive both skipped it:
144 distinct PRs by 2026-12-21, #1322 and #1330 among them.
"""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)
ISSUE = "ASK-9115"


def _load():
    spec = importlib.util.spec_from_file_location("ci_redrive_fleet_dispatch", SCRIPTS / "ci-redrive.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _iso(at):
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Every path the lane rule reads, inside tmp_path. Nothing reads ~/.config/kipi."""
    lanes = tmp_path / "lanes"
    lanes.mkdir()
    ledger = tmp_path / "attempts.json"
    ledger.write_text(json.dumps({ISSUE: {"env_halt": True}}))  # a flag, not a run
    tickets = tmp_path / "tickets.json"
    tickets.write_text(json.dumps({ISSUE: {"state": "started",
                                           "startedAt": _iso(NOW - timedelta(hours=9))}}))
    log = tmp_path / "dispatch.log"
    monkeypatch.setenv("KIPI_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("KIPI_LANES_DIR", str(lanes))
    monkeypatch.setenv("KIPI_ATTEMPTS", str(ledger))
    monkeypatch.setenv("KIPI_LANE_TICKETS", str(tickets))
    monkeypatch.setenv("KIPI_DISPATCH_LOG", str(log))
    return {"log": log, "ledger": ledger}


def _dispatched(log, at, issue=ISSUE):
    with open(log, "a") as fh:
        fh.write(f"{_iso(at)} dispatching {issue} (live=1 cap=10 rounds=3)\n")
        fh.write(f"{_iso(at)} dispatched {issue} (confirmed running)\n")


def test_no_dispatch_is_still_a_hand_lane(env):
    ci = _load()
    why = ci.lane_live(ISSUE, str(env["ledger"]), now=NOW)
    assert "no fleet run on record" in why


def test_a_fleet_dispatch_at_the_start_is_the_fleets_run(env):
    ci = _load()
    _dispatched(env["log"], NOW - timedelta(hours=9, seconds=5))
    assert ci.lane_live(ISSUE, str(env["ledger"]), now=NOW) == ""


def test_a_dispatch_before_someone_started_it_is_not_enough(env):
    """Started 2h after the fleet's run: that start may be a person's."""
    ci = _load()
    _dispatched(env["log"], NOW - timedelta(hours=11))
    assert "no fleet run on record" in ci.lane_live(ISSUE, str(env["ledger"]), now=NOW)


def test_another_tickets_dispatch_does_not_count(env):
    ci = _load()
    _dispatched(env["log"], NOW - timedelta(hours=9), issue="ASK-91150")
    _dispatched(env["log"], NOW - timedelta(hours=9), issue="ASK-1")
    assert "no fleet run on record" in ci.lane_live(ISSUE, str(env["ledger"]), now=NOW)


def test_a_lane_marker_still_wins(env, tmp_path):
    """A person who marks the lane holds it, whatever the dispatcher did."""
    ci = _load()
    _dispatched(env["log"], NOW - timedelta(hours=9))
    (tmp_path / "lanes" / f"{ISSUE}.json").write_text(json.dumps({
        "issue": ISSUE, "agent": "session-sana", "since": _iso(NOW - timedelta(hours=1)),
        "pr": "-", "worktree": str(tmp_path), "until": _iso(NOW + timedelta(hours=3))}))
    assert "session-sana" in ci.lane_live(ISSUE, str(env["ledger"]), now=NOW)


def test_the_fixture_never_reads_the_live_log(monkeypatch, tmp_path):
    ci = _load()
    monkeypatch.delenv("KIPI_DISPATCH_LOG", raising=False)
    monkeypatch.setenv("KIPI_LANE_TICKETS", str(tmp_path / "t.json"))
    assert ci.dispatch_log_path() is None


def test_a_worker_that_starts_the_ticket_late_is_still_the_fleets_run(env):
    """Measured 2026-12-21 over 39 dispatches: the worker marks the ticket started
    148s to 2843s after the dispatcher confirms the run (ASK-7323: 669s). A 600s
    slack missed 12 of 32, so the worker's own PR read as a hand lane again."""
    ci = _load()
    _dispatched(env["log"], NOW - timedelta(hours=9, seconds=2843))
    assert ci.lane_live(ISSUE, str(env["ledger"]), now=NOW) == ""
