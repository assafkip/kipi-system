"""A start that meets a running job is not lost (ASK-7973).

launchctl is a stand-in that behaves as launchd did when measured on 2026-12-24: a start while a
run is going answers 0 and runs nothing, and `runs` counts every run from its start. `mute` makes
print fail, `deaf` makes a start of an idle job answer 0 and run nothing. The script, its waiting
part and its files are real.
"""
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT = SCRIPTS / "start_after_run.py"
STAND_IN = """#!/bin/bash
read -r going count < "$PLAY/job"
case "$1" in
  print) [ ! -e "$PLAY/mute" ] || exit 113
         [ "$going" = no ] || printf '\\tstate = running\\n\\tpid = 4711\\n'
         printf '\\truns = %s\\n' "$count" ;;
  kickstart) [ "$going" = yes ] || [ -e "$PLAY/deaf" ] || {
               echo "$2" >> "$PLAY/started"; echo "no $((count + 1))" > "$PLAY/job"; } ;;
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
    job_is(tmp_path, "no", 10)
    return tmp_path


def ask(why="refused"):
    # capture_output waits for the pipe's end, so a waiting part that held it would show here
    return subprocess.run([sys.executable, str(SCRIPT), "com.x.job", "--why", why],
                          capture_output=True, text=True, timeout=20)


def job_is(job, going, runs):
    # replaced in one step: the stand-in never reads a half-written file
    (job / "new").write_text(f"{going} {runs}\n")
    os.replace(job / "new", job / "job")


def started(job):
    return len((job / "started").read_text().splitlines()) if (job / "started").exists() else 0


def log_has(job, text, times=1, looks=400):
    log = job / "state/start-after-run/log"
    for _ in range(looks):
        if log.exists() and log.read_text().count(text) >= times:
            return True
        time.sleep(0.05)
    return False


def test_an_idle_job_starts_now(job):
    assert ask().returncode == 0
    assert log_has(job, "started com.x.job, run 11: refused")
    assert started(job) == 1


def test_no_answer_from_launchd_is_not_an_idle_job(job):
    # the finding of the second read: one failed print ended the wait with a dropped start
    job_is(job, "yes", 11)
    ask()
    (job / "mute").touch()
    time.sleep(0.3)
    (job / "mute").unlink()
    time.sleep(0.3)
    assert started(job) == 0 and not log_has(job, "started com.x.job", looks=1)
    job_is(job, "no", 11)
    assert log_has(job, "started com.x.job, run 12: refused")
    assert started(job) == 1


def test_a_request_that_cannot_read_the_job_waits_for_an_answer(job):
    job_is(job, "yes", 11)
    (job / "mute").touch()
    ask()
    time.sleep(0.3)
    (job / "mute").unlink()
    time.sleep(0.3)
    job_is(job, "no", 11)
    assert log_has(job, "started com.x.job, run 12: refused")


def test_a_job_installed_anew_during_the_wait_starts_once(job):
    job_is(job, "yes", 11)
    ask()
    job_is(job, "no", 0)  # launchd counts from 0 again
    assert log_has(job, "started com.x.job, run 1: refused")
    time.sleep(0.3)
    assert started(job) == 1


@pytest.mark.parametrize("fault", ["mute", "deaf"])
def test_a_job_that_never_starts_is_said_so(job, fault):
    (job / fault).touch()
    ask()
    assert log_has(job, "could not start com.x.job, 60 looks without a new run: refused")
    assert not log_has(job, "started com.x.job", looks=1)


def test_a_job_installed_anew_that_has_run_is_not_started_again(job):
    job_is(job, "yes", 11)
    ask()
    job_is(job, "no", 1)
    assert log_has(job, "run 1 of com.x.job began after the request")
    assert started(job) == 0


def test_a_look_without_an_answer_asks_for_no_start(job):
    job_is(job, "yes", 11)
    ask()
    (job / "mute").touch()
    time.sleep(0.3)
    job_is(job, "yes", 12)   # launchd's own clock began it
    (job / "mute").unlink()
    assert log_has(job, "run 12 of com.x.job began after the request")
    assert not log_has(job, "started com.x.job", looks=1)


def test_a_start_that_meets_a_run_waits_for_its_end(job):
    job_is(job, "yes", 11)
    assert "starts again when that run has ended" in ask().stdout
    time.sleep(0.5)
    assert started(job) == 0
    job_is(job, "no", 11)
    assert log_has(job, "started com.x.job, run 12: refused")
    assert started(job) == 1


# the second case: that later run was so short that no look saw it going
@pytest.mark.parametrize("going", ["yes", "no"])
def test_a_run_that_began_after_the_request_is_enough(job, going):
    job_is(job, "yes", 11)
    ask()
    job_is(job, going, 12)
    assert log_has(job, "run 12 of com.x.job began after the request")
    assert started(job) == 0


def test_a_run_of_many_hours_does_not_end_the_wait(job, monkeypatch):
    # the finding of 1702's first read: an hour limit dropped the start of a long ladder pass
    spec = importlib.util.spec_from_file_location("start_after_run", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    hours = iter(range(9))
    clock = {"now": 0}

    def an_hour(_seconds):
        clock["now"] += 3600
        if next(hours) == 7:
            job_is(job, "no", 11)

    monkeypatch.setattr(script.time, "sleep", an_hour)
    monkeypatch.setattr(script.time, "monotonic", lambda: clock["now"])
    job_is(job, "yes", 11)
    assert script.wait("gui/1/com.x.job", job, "com.x.job", "refused", 11) == 0
    assert started(job) == 1


def test_several_requests_during_one_run_are_one_start(job):
    job_is(job, "yes", 11)
    for n in range(3):
        ask(f"request {n}")
    assert log_has(job, "waits for run 11 already", times=2)
    job_is(job, "no", 11)
    assert log_has(job, "started com.x.job")
    time.sleep(0.5)
    assert started(job) == 1


def test_a_fixture_never_reaches_a_live_job(job, monkeypatch):
    # launchctl on the PATH is the stand-in, so a missing guard shows and still starts nothing real
    monkeypatch.delenv("KIPI_LAUNCHCTL")
    monkeypatch.setenv("PATH", f"{job}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(job))
    assert "not started" in ask().stdout
    assert started(job) == 0


def test_the_reviewer_starts_no_job_past_this_script():
    text = (SCRIPTS / "pr-review-agent.sh").read_text()
    assert "launchctl kickstart" not in text
    assert text.count('python3 "$SCRIPT_DIR/start_after_run.py" com.kipi.') == 2
