#!/usr/bin/env python3
"""Paused on purpose: detectors stay quiet for a recorded pause, loud for the rest (ASK-592).

WHY. With the fleet key paused for credit (ASK-6687), four tickets could not stay
closed: the DoR drafter reopened ASK-278 every run, launchd-health-check and
triage-liveness refiled ASK-2923 and ASK-7069 for alert-triage, and the GitHub
heartbeat check kept #1026 open, which fleet-health mirrored as ASK-6591. A job
recorded in ~/.config/kipi/launchd-paused.txt now raises nothing in each detector.

Every test pairs RED (not recorded paused: it files, the behaviour origin/main
had for every job) with GREEN (recorded paused: quiet). The RED half is what keeps
real outages loud.

Hermetic: HOME points at tmp_path, so the pause ledger, the heartbeat ledger and
the fleet key state are fixtures. No test runs gh or touches Linear.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
TABLE = {"jobs": {
    "linear-dor": {"period_hours": 24, "since": "2026-11-08",
                   "producer": "x", "launchd": "com.kipi.linear-dor"},
    "linear-route-decide": {"period_hours": 24, "since": "2026-11-09",
                            "producer": "x", "launchd": "com.kipi.linear-route-decide"},
}}


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A fake HOME with an empty pause ledger. pause(label) records one."""
    monkeypatch.setenv("HOME", str(tmp_path))
    kipi = tmp_path / ".config" / "kipi"
    kipi.mkdir(parents=True)
    ledger = kipi / "launchd-paused.txt"
    ledger.write_text("com.kipi.unrelated  # paused for another reason\n")

    def pause(label):
        with ledger.open("a") as fh:
            fh.write(f"{label}  # paused 2026-12-14: resume when the fleet key returns\n")
    pause.home = tmp_path
    return pause


# --------------------------------------------------------------- heartbeat.py
def _stale_rows(hb):
    old = hb._iso(NOW - timedelta(hours=60))
    return {j: {"job": j, "at": old, "in": 0, "done": 0, "queue": 0, "starved_streak": 0}
            for j in TABLE["jobs"]}


def test_heartbeat_paused_label_reaches_github_and_silences_missing(home):
    hb = _load("hb_t", "heartbeat.py")
    rows = _stale_rows(hb)
    # RED: neither job recorded paused -> both are missing.
    published = []
    fake = lambda argv, **kw: (published.append(argv),  # noqa: E731
                               subprocess.CompletedProcess(argv, 0, "", ""))[1]
    os.environ["KIPI_HEARTBEAT_GH"] = "gh-fake"
    try:
        hb.publish_paused(TABLE, hb.paused_labels(), run=fake, now=NOW)
        home("com.kipi.linear-dor")
        hb.publish_paused(TABLE, hb.paused_labels(), run=fake, now=NOW)
    finally:
        os.environ.pop("KIPI_HEARTBEAT_GH")
    before = {hb.PAUSED_VAR: published[0][published[0].index("--body") + 1]}
    after = {hb.PAUSED_VAR: published[1][published[1].index("--body") + 1]}
    red = hb.evaluate(rows, TABLE, NOW, hb.paused_from_vars(before, NOW))
    assert {(v["job"], v["kind"]) for v in red} == {
        ("linear-dor", "missing"), ("linear-route-decide", "missing")}
    # GREEN: linear-dor recorded paused -> quiet; route-decide, not paused, still loud.
    green = hb.evaluate(rows, TABLE, NOW, hb.paused_from_vars(after, NOW))
    assert [(v["job"], v["kind"]) for v in green] == [("linear-route-decide", "missing")]
    assert published[1][:3] == ["gh-fake", "variable", "set"]
    assert hb.PAUSED_VAR not in hb.rows_from_vars(after)[0]
    assert not hb.rows_from_vars(after)[1], "the pause variable must not read as a bad row"


def test_heartbeat_stale_pause_record_goes_loud():
    """A dead writer must not silence a job forever."""
    hb = _load("hb_t2", "heartbeat.py")
    old = {hb.PAUSED_VAR: json.dumps({"at": hb._iso(NOW - timedelta(hours=80)),
                                      "jobs": ["linear-dor"]})}
    assert hb.paused_from_vars(old, NOW) == set()
    assert hb.paused_from_vars({hb.PAUSED_VAR: "not json"}, NOW) == set()


def test_heartbeat_paused_issue_closes_as_paused_not_green():
    hb = _load("hb_t3", "heartbeat.py")
    calls = []

    def fake(argv, **kw):
        calls.append(argv)
        out = json.dumps([{"number": 1026, "title": "heartbeat-red: linear-dor starved"}])
        return subprocess.CompletedProcess(argv, 0, out if "list" in argv else "", "")
    os.environ["KIPI_HEARTBEAT_GH"] = "gh-fake"
    try:
        assert hb.file_issues([], TABLE, run=fake, now=NOW, paused={"linear-dor"}) == 0
    finally:
        os.environ.pop("KIPI_HEARTBEAT_GH")
    close = [c for c in calls if "close" in c][0]
    assert "paused on purpose" in close[close.index("--comment") + 1]
    assert not [c for c in calls if "create" in c]


def test_fleet_key_paused_row_is_not_starved():
    hb = _load("hb_t4", "heartbeat.py")
    assert hb.is_starved(8, 0, "fleet-key-paused", 3) is False
    # RED half: the same night with any other error, or none, is starved.
    assert hb.is_starved(8, 0, "linear-unreachable", 3) is True
    assert hb.is_starved(8, 0, None, 3) is True


# --------------------------------------------------------- triage-liveness.py
def _liveness(home_dir):
    hbdir = home_dir / "hb"
    hbdir.mkdir(exist_ok=True)
    row = {"at": "2026-12-14T10:30:06Z", "done": 0, "in": 11,
           "job": "linear-alert-triage", "queue": 0, "starved_streak": 9}
    (hbdir / "linear-alert-triage.jsonl").write_text(json.dumps(row) + "\n")
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    env.update(HOME=str(home_dir), KIPI_HEARTBEAT_DIR=str(hbdir),
               KIPI_LIVENESS_NOW="2026-12-14T11:30:00Z")
    return subprocess.run([sys.executable, str(SCRIPTS / "triage-liveness.py")],
                          capture_output=True, text=True, env=env, timeout=60)


def test_triage_liveness_quiet_when_paused(home):
    red = _liveness(home.home)
    assert red.returncode == 1 and "starved" in red.stdout, red.stdout + red.stderr
    home("com.kipi.linear-alert-triage")
    green = _liveness(home.home)
    assert green.returncode == 0 and "paused on purpose" in green.stdout, green.stdout


# ------------------------------------------------------ linear-dor-drafter.py
class _NoLinear:
    def __init__(self):
        self.touched = 0

    def fetch_remote_state(self, *a, **k):
        self.touched += 1
        raise RuntimeError("Linear reached")

    def read_ledger(self):
        self.touched += 1
        return {}


def test_dor_drafter_does_not_file_or_reopen_when_paused(home, capsys):
    dor = _load("dor_t", "linear-dor-drafter.py")
    fails = ["ASK-1: STOPPED, runner refused: the fleet key door refused the run"]
    ls = _NoLinear()
    # RED: not paused -> the reporter goes to Linear (create, comment or reopen).
    dor.report_failures(ls, fails)
    assert ls.touched >= 1
    home("com.kipi.linear-dor")
    ls = _NoLinear()
    assert dor.report_failures(ls, fails) == "paused"
    assert ls.touched == 0, "a paused job must not reach Linear"


# ----------------------------------------------------- linear-alert-triage.py
@pytest.fixture
def lat(monkeypatch):
    mod = _load("lat_t", "linear-alert-triage.py")
    issue = {"identifier": "ASK-9", "title": "t", "description": "d", "createdAt": "1"}
    monkeypatch.setattr(mod, "lane_pools", lambda ls: ([issue], [], []))
    monkeypatch.setattr(mod, "run_prepass", lambda ls, pool, apply, pr: (pool, Counter()))
    monkeypatch.setattr(mod, "run_reentry", lambda ls, held, apply: ([], Counter()))
    monkeypatch.setattr(mod, "write_run_evidence", lambda line: None)
    monkeypatch.setattr(mod, "claude_binary", lambda: "/bin/true")
    refused = subprocess.CompletedProcess(
        [], 4, "", "fleet_api_key: paused (both credits read as exhausted)\n")
    monkeypatch.setattr(mod.fleet_door, "run", lambda *a, **k: refused)
    beats = []
    monkeypatch.setattr(mod, "heartbeat",
                        lambda n_in, n_done, queue=None, error=None:
                        beats.append((n_in, n_done, queue, error)))
    mod.beats = beats
    return mod


def _door(monkeypatch, lat, rc, line):
    res = subprocess.CompletedProcess([], rc, "", f"fleet_api_key: {line}\n")
    monkeypatch.setattr(lat.fleet_door, "run", lambda *a, **k: res)


# The helper's real sentences (fleet_api_key.py cmd_exec). Both money stops:
# state["paused"], and the reserve-floor stop that never sets it (PR #1189 r1).
@pytest.mark.parametrize("rc, line", [
    (4, "paused (both credits read as exhausted); the next budget day re-probes"),
    (5, "every known key's cycle credit is spent; no run. Nothing here buys credit."),
])
def test_alert_triage_door_refused_for_money_is_quiet(lat, monkeypatch, rc, line):
    _door(monkeypatch, lat, rc, line)
    assert lat.run_triage(None, 5, apply=True, beat=True) == 0
    assert lat.beats[-1][3] == "fleet-key-paused"


def test_alert_triage_config_refusal_stays_loud(lat, monkeypatch):
    """RED half: the door refused, but not for money (no key) -> exit 1, starved row."""
    _door(monkeypatch, lat, 4, "no key for slot 2; refusing to fall back to the plan")
    assert lat.run_triage(None, 5, apply=True, beat=True) == 1
    assert lat.beats[-1][3] is None


def test_alert_triage_model_outage_stays_loud(lat, monkeypatch):
    """Not a door refusal (the model ran and failed): loud."""
    monkeypatch.setattr(lat.fleet_door, "run",
                        lambda *a, **k: subprocess.CompletedProcess([], 1, "", "boom"))
    assert lat.run_triage(None, 5, apply=True, beat=True) == 1
    assert lat.beats[-1][3] is None


def test_money_phrases_are_door_refusal_phrases(lat):
    """A reworded helper sentence turns test_fleet_door red; this keeps the subset honest."""
    for p in lat.MONEY_PHRASES:
        assert any(p in r for r in lat.fleet_door.REFUSAL_PHRASES), p


# --------------------------------------------------- launchd-health-check.py
def test_health_check_publishes_the_paused_heartbeat_jobs(home, capsys):
    wd = _load("wd_t", "launchd-health-check.py")
    calls = []
    fake = lambda argv, **kw: (calls.append(argv),  # noqa: E731
                               subprocess.CompletedProcess(argv, 0, "", ""))[1]
    home("com.kipi.linear-dor")
    home("com.kipi.linear-route-decide")
    os.environ["KIPI_HEARTBEAT_GH"] = "gh-fake"
    try:
        wd.publish_heartbeat_pauses(False, run_cmd=fake)
        wd.publish_heartbeat_pauses(True, run_cmd=fake)
    finally:
        os.environ.pop("KIPI_HEARTBEAT_GH")
    assert len(calls) == 1, "dry run must not publish"
    body = json.loads(calls[0][calls[0].index("--body") + 1])
    assert body["jobs"] == ["linear-dor", "linear-route-decide"]
