"""A start that meets a running job is not lost (ASK-7973).

launchctl is a stand-in that behaves as launchd did when measured on 2026-12-24: a start while a
run is going answers 0 and runs nothing. The script, its waiting part and its files are real.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT = SCRIPTS / "start_after_run.py"
STAND_IN = """#!/bin/bash
now="$(cat "$PLAY/pid" 2>/dev/null)"
case "$1" in
  print) [ -z "$now" ] || printf '\\tstate = running\\n\\tpid = %s\\n' "$now" ;;
  kickstart) [ -n "$now" ] || echo "$2" >> "$PLAY/runs" ;;
esac
"""


@pytest.fixture
def job(tmp_path, monkeypatch):
    fake = tmp_path / "launchctl"
    fake.write_text(STAND_IN)
    fake.chmod(0o755)
    monkeypatch.setenv("PLAY", str(tmp_path))
    monkeypatch.setenv("KIPI_LAUNCHCTL", str(fake))
    monkeypatch.setenv("KIPI_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("KIPI_START_POLL", "0.05")
    return tmp_path


def ask(why="refused"):
    # capture_output waits for the pipe's end, so a waiting part that held it would show here
    return subprocess.run([sys.executable, str(SCRIPT), "com.x.job", "--why", why],
                          capture_output=True, text=True, timeout=20)


def run_is(job, pid):
    # replaced in one step: the stand-in never reads a half-written file as "no run"
    (job / "new").write_text(pid)
    os.replace(job / "new", job / "pid")


def runs(job):
    return len((job / "runs").read_text().splitlines()) if (job / "runs").exists() else 0


def log_has(job, text, times=1):
    log = job / "state/start-after-run/log"
    for _ in range(200):
        if log.exists() and log.read_text().count(text) >= times:
            return True
        time.sleep(0.05)
    return False


def test_an_idle_job_starts_now(job):
    assert ask().returncode == 0
    assert runs(job) == 1


def test_a_start_that_meets_a_run_waits_for_its_end(job):
    run_is(job, "11")
    assert "starts again when that run has ended" in ask().stdout
    time.sleep(0.5)
    assert runs(job) == 0
    run_is(job, "")
    assert log_has(job, "started com.x.job: refused")
    assert runs(job) == 1


def test_a_run_that_began_after_the_request_is_enough(job):
    run_is(job, "11")
    ask()
    run_is(job, "22")
    assert log_has(job, "run 22 of com.x.job began after the request")
    run_is(job, "")
    time.sleep(0.5)
    assert runs(job) == 0


def test_several_requests_during_one_run_are_one_start(job):
    run_is(job, "11")
    for n in range(3):
        ask(f"request {n}")
    assert log_has(job, "waits for run 11 already", times=2)
    run_is(job, "")
    assert log_has(job, "started com.x.job")
    time.sleep(0.5)
    assert runs(job) == 1


def test_a_fixture_never_reaches_a_live_job(job, monkeypatch):
    # launchctl on the PATH is the stand-in, so a missing guard shows and still starts nothing real
    monkeypatch.delenv("KIPI_LAUNCHCTL")
    monkeypatch.setenv("PATH", f"{job}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(job))
    assert "not started" in ask().stdout
    assert runs(job) == 0


def test_the_reviewer_starts_no_job_past_this_script():
    text = (SCRIPTS / "pr-review-agent.sh").read_text()
    assert "launchctl kickstart" not in text
    assert text.count('python3 "$SCRIPT_DIR/start_after_run.py" com.kipi.') == 2
