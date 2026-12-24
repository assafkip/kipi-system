#!/usr/bin/env python3
"""launchd_stamps.py: a job that failed or did not start is started once, then it is one line in
launchd-health's output, never a ticket (ASK-7109). No test reaches launchd, Linear or the real job records."""
import datetime as dt
import importlib.util
import json
import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


st = _load("launchd_stamps_t", "launchd_stamps.py")
wd = _load("launchd_health_t", "launchd-health-check.py")

LABEL = "io.askconsulting.ask-substack-chat-hook"


@pytest.fixture(autouse=True)
def no_real_launchctl(monkeypatch):
    """No test reaches launchd, even when the guard in _start is broken: the label is a real job."""
    def refuse(cmd, *a, **k):
        raise AssertionError(f"a test reached a real command: {cmd[:2]}")
    monkeypatch.setattr(subprocess, "run", refuse)

TUESDAYS = [{"Weekday": 2, "Hour": h, "Minute": 40} for h in (8, 10, 12)]
#: Tuesday 2026-12-29, 9:30 in the machine's own time: the watchdog's first check of the day.
NOW = dt.datetime(2026, 12, 29, 9, 30).astimezone()
WEEK_AGO = NOW - dt.timedelta(days=7)
#: Copied from run-control.json on 2026-12-23. By NOW it has also missed a start, and that is said first.
FAILED_ROW = {"last_status": "failed", "last_run_at": "2026-12-22T20:41:03Z", "paused": False}


def stamp(at, status="ok", **more):
    return {"last_status": status, "last_run_at": at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "paused": False, **more}


class Machine:
    """One installed job, its record, and a launchd that notes what it was told to start."""

    def __init__(self, tmp, row, plist=None, printed="state = not running\n", installed=WEEK_AGO):
        self.agents, self.store, self.memory = tmp / "agents", tmp / "store.json", tmp / "started.json"
        self.agents.mkdir()
        p = self.agents / f"{LABEL}.plist"
        p.write_bytes(plistlib.dumps(plist or {"StartCalendarInterval": TUESDAYS}))
        os.utime(p, (installed.timestamp(),) * 2)
        self.printed, self.started, self.now, self.accepts = printed, [], NOW, True
        self.record(row)

    def record(self, row):
        self.store.write_text(json.dumps({"jobs": {"hook": row} if row is not None else {}}))

    def check(self, skip=(), dry=False, verdict=None):
        """What each line says, without its time."""
        return [ln.split(" stamps: ", 1)[1] for ln in self.lines(skip, dry, verdict)]

    def lines(self, skip=(), dry=False, verdict=None):
        return st.sweep(set(skip), dry, verdict=verdict, jobs={LABEL: (self.store, "hook")}, now=self.now,
                        start=lambda label: self.started.append(label) or self.accepts, started_file=self.memory,
                        printed=lambda label: self.printed, agents=self.agents)


def test_a_failed_record_starts_the_job_once_and_never_twice(tmp_path):
    m = Machine(tmp_path, stamp(NOW - dt.timedelta(minutes=49), "failed"))
    assert m.check() == [f"started {LABEL} once: {st.FAILED}"] and m.started == [LABEL]
    m.now += dt.timedelta(hours=12)
    m.record(stamp(NOW + dt.timedelta(hours=4), "failed"))
    assert m.check() == [f"STILL {LABEL}: {st.FAILED}; it was already started once"]
    assert m.started == [LABEL], "one start, not one per check"


@pytest.mark.parametrize("calendar,starts", [
    ({"Weekday": 2, "Hour": 10}, False),
    ([{"Weekday": 2, "Hour": 10}, {"Weekday": 3, "Hour": 10}], True),
    ({"Hour": 10}, True),
    ({"Day": 29, "Hour": 10}, False),
    ({"Day": 30, "Month": 12, "Hour": 10}, True),
    ({"Day": 30, "Month": 11, "Hour": 10}, False),
])
def test_a_job_is_started_only_on_a_day_its_schedule_names(tmp_path, calendar, starts):
    """Review of PR 1635: the Tuesday hook, started on a Thursday, finds nothing to do and stamps
    `ok` over the failure. That was the only trace of it."""
    m = Machine(tmp_path, stamp(NOW - dt.timedelta(minutes=49), "failed"), plist={"StartCalendarInterval": calendar})
    m.now += dt.timedelta(days=1)  # Wednesday, December 30
    m.record(stamp(m.now - dt.timedelta(minutes=49), "failed"))
    if starts:
        assert m.check() == [f"started {LABEL} once: {st.FAILED}"] and m.started == [LABEL]
        return
    said = f"NOT started {LABEL}: {st.FAILED}; its schedule does not name today"
    assert m.check(dry=True) == m.check() == m.check() == [said] and m.started == []
    # Not remembered as started: on its own day it still gets its one start.
    assert not m.memory.exists() or LABEL not in json.loads(m.memory.read_text())


def test_a_job_that_missed_its_time_is_started_and_a_good_run_forgets_it(tmp_path):
    m = Machine(tmp_path, stamp(WEEK_AGO))
    assert m.check() == [f"started {LABEL} once: {st.LATE}"] and m.started == [LABEL]
    m.record(stamp(NOW + dt.timedelta(minutes=1)))
    m.now += dt.timedelta(minutes=30)
    assert m.check() == [] and json.loads(m.memory.read_text()) == {}
    # A week later the same thing is a first time again.
    m.now += dt.timedelta(days=7)
    m.check()
    assert m.started == [LABEL, LABEL]


@pytest.mark.parametrize("row,more", [
    (stamp(NOW - dt.timedelta(minutes=49)), {}),
    ({**stamp(WEEK_AGO, "failed"), "paused": True}, {}),
    (stamp(WEEK_AGO, "failed"), {"printed": "\tstate = running\n\tpid = 4711\n"}),
    (stamp(WEEK_AGO, "failed"), {"printed": ""}),
    (stamp(WEEK_AGO), {"installed": NOW - dt.timedelta(minutes=20)}),
    (stamp(WEEK_AGO), {"plist": {"StartCalendarInterval": {"Weekday": 2, "Hour": 9, "Minute": 10}}}),
    (stamp(WEEK_AGO), {"plist": {"StartCalendarInterval": {"Day": 1, "Hour": 9}}}),
], ids=["ran on time", "paused", "running now", "not loaded", "installed after its time", "inside the grace",
        "a day of the month is not judged"])
def test_what_is_left_alone(tmp_path, row, more):
    m = Machine(tmp_path, row, **more)
    assert m.check() == [] and m.started == []


def test_a_job_that_never_wrote_a_record_did_not_start(tmp_path):
    m = Machine(tmp_path, None)
    m.check()
    assert m.started == [LABEL]


def test_a_start_launchd_refuses_is_said(tmp_path):
    m = Machine(tmp_path, FAILED_ROW)
    m.accepts = False
    assert m.check() == [f"COULD NOT start {LABEL} once: {st.LATE}"]


@pytest.mark.parametrize("minutes,late", [(100, False), (200, True)])
def test_an_interval_job_is_late_after_three_intervals(tmp_path, minutes, late):
    m = Machine(tmp_path, stamp(NOW - dt.timedelta(minutes=minutes)), plist={"StartInterval": 3600})
    m.check()
    assert bool(m.started) is late


def test_a_declared_verdict_exit_is_an_answer_not_a_failure(tmp_path):
    row = stamp(NOW - dt.timedelta(minutes=49), "failed", last_error="pipeline.sameness exited 1; report x")
    m = Machine(tmp_path, row)
    asked = []
    assert m.check(verdict=lambda label, code: asked.append((label, code)) or "its answer") == []
    assert m.started == [] and asked == [(LABEL, "1")]
    m.check(verdict=lambda label, code: None)
    assert m.started == [LABEL]


def test_a_dry_run_and_a_label_already_named_start_nothing(tmp_path):
    m = Machine(tmp_path, FAILED_ROW)
    assert m.check(dry=True) == [f"would start {LABEL} once: {st.LATE}"]
    # A dry run that remembered would leave the first real check with no start.
    assert m.started == [] and not m.memory.exists()
    assert m.check(skip=[LABEL]) == [] and m.started == []


def test_an_unreadable_record_is_said_and_keeps_what_was_known(tmp_path):
    m = Machine(tmp_path, stamp(WEEK_AGO, "failed"))
    m.check()
    m.store.write_text("{")
    assert m.check() == ["UNREAD store.json: JSONDecodeError"]
    assert LABEL in json.loads(m.memory.read_text())


def test_the_real_map_reads_and_names_no_job_that_publishes():
    jobs = st.load_map()
    assert jobs[LABEL][1] == "substack-chat-hook"
    assert not [j for j in jobs if "podcast" in j or "content-engine" in j or "runner-update" in j]


def test_a_start_is_refused_inside_a_test():
    with pytest.raises(RuntimeError):
        st._start(LABEL)


def test_a_start_never_kills_a_run_in_progress(monkeypatch):
    ran = []
    monkeypatch.setattr(st, "sys", type("S", (), {"modules": {}}))
    monkeypatch.delenv("KIPI_TEST", raising=False)
    monkeypatch.setattr(st.subprocess, "run", lambda cmd, **k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    assert st._start(LABEL) is True
    assert ran == [["launchctl", "kickstart", f"gui/{os.getuid()}/{LABEL}"]]


# ---- the watchdog calls it, and the hourly watch counts its lines -------------------------

def test_the_watchdog_calls_the_reader_and_files_nothing_for_it(monkeypatch):
    got, filed = [], []
    monkeypatch.setattr(wd, "discover_problems", lambda: [("a.b", "failing", "exit 1")])
    monkeypatch.setattr(wd, "read_stamps", lambda problems, dry: got.append((list(problems), dry)))
    monkeypatch.setattr(wd, "file_linear_findings", lambda problems, apply=True: filed.extend(problems) or {})
    for name in ("run_intent_check", "publish_heartbeat_pauses", "close_recovered_tickets", "record_pings",
                 "write_state", "send_ping"):
        monkeypatch.setattr(wd, name, lambda *a, **k: None)
    monkeypatch.setattr(wd, "load_state", lambda: {})
    monkeypatch.setattr(wd, "linear_report_line", lambda *a: "")
    monkeypatch.setattr(wd, "unfiled_count", lambda *a: 0)
    wd.run(False)
    assert got == [([("a.b", "failing", "exit 1")], False)] and filed == [("a.b", "failing", "exit 1")]


def test_the_watchdog_skips_named_and_stopped_jobs_and_outlives_a_broken_reader(monkeypatch, capsys):
    got = {}

    class Reader:
        @staticmethod
        def sweep(skip, dry_run, verdict=None):
            got.update(skip=skip, dry=dry_run, verdict=verdict(LABEL, "7"))
    monkeypatch.setattr(wd, "_stamps", lambda: Reader)
    monkeypatch.setattr(wd, "load_stopped_labels", lambda: {"stopped.job"})
    wd.read_stamps([("a.b", "failing", "exit 1")], True)
    assert got == {"skip": {"a.b", "stopped.job"}, "dry": True, "verdict": None}
    monkeypatch.setattr(wd, "_stamps", lambda: 1 / 0)
    wd.read_stamps([], False)
    line = capsys.readouterr().out.strip().splitlines()[-1]
    assert "stamps: UNREAD the check could not run: ZeroDivisionError" in line
    # The hourly reader has to see this one most of all.
    pc = _load("problem_classes_t", "problem_classes.py")
    c24, = [c for c in json.loads(pc.LEDGER.read_text())["classes"] if c["id"] == "C24"]
    assert re.search(c24["symptom"][0]["re"], line) and pc.TS_RE.search(line[:90])


def test_the_hourly_watch_counts_every_real_line_and_no_dry_one(tmp_path):
    """queue-throughput-watch.py reads these lines through problem-classes.json, class C24."""
    pc = _load("problem_classes_t", "problem_classes.py")
    c24, = [c for c in json.loads(pc.LEDGER.read_text())["classes"] if c["id"] == "C24"]
    symptom, = c24["symptom"]
    assert symptom["log"] == ".config/kipi/launchd-health.out"
    m = Machine(tmp_path, FAILED_ROW)
    dry, started, still = m.lines(dry=True), m.lines(), m.lines()
    m.now += dt.timedelta(days=1)
    m.memory.write_text("{}")
    another_day = m.lines()
    m.now -= dt.timedelta(days=1)
    m.store.write_text("{")
    assert "NOT started" in another_day[0] and re.search(symptom["re"], another_day[0])
    for line, counts in ((dry, False), (started, True), (still, True), (m.lines(), True)):
        assert bool(re.search(symptom["re"], line[0])) is counts, line
        assert pc.TS_RE.search(line[0]).group(1) == "2026-12-29T" + NOW.astimezone(dt.timezone.utc).strftime("%H:%M:%S")


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
