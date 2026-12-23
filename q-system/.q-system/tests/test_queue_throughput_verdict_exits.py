"""queue-throughput-watch.py's RED exit is a verdict; an incomplete read is a fault (ASK-7755).

PR #1319 opus re-review major 1: `run --apply` exits 1 on RED and 9 on an incomplete
read, and neither was declared in launchd-verdict-exits.json, so both launchd health
consumers filed a failing-job ticket on every stall. PR #1515 review major 1 then drew
the line: RED is the job's answer, but exit 9 means it could not read its inputs and
deliberately filed nothing. That one must remain a launchd failure.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import subprocess
import sys

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_red_is_a_declared_verdict_but_incomplete_stays_a_launchd_failure():
    wd = _load("wd", "launchd-health-check.py")
    qtw = _load("qtw", "queue-throughput-watch.py")
    assert wd.verdict_reason("com.kipi.queue-throughput", qtw.EXIT_RED)
    assert wd.verdict_reason("com.kipi.queue-throughput", qtw.EXIT_INCOMPLETE) is None
    assert wd.verdict_reason("com.kipi.queue-throughput", qtw.EXIT_USAGE) is None


def test_an_incomplete_read_still_surfaces_to_the_launchd_watchdog():
    # PR #1515 review major 1: suppressing exit 9 also let close_recovered_launchd
    # treat the job as healthy and close its existing ticket.
    wd = _load("wd", "launchd-health-check.py")
    qtw = _load("qtw", "queue-throughput-watch.py")
    wd.job_status = lambda label: ("failing", qtw.EXIT_INCOMPLETE)
    assert wd.status_problem("com.kipi.queue-throughput", set(), set()) == (
        "com.kipi.queue-throughput", "failing", f"exit {qtw.EXIT_INCOMPLETE}")


def test_the_watch_declares_exactly_its_red_exit():
    wd = _load("wd", "launchd-health-check.py")
    qtw = _load("qtw", "queue-throughput-watch.py")
    assert set(wd.load_verdict_exits()["com.kipi.queue-throughput"]) == {qtw.EXIT_RED}


def test_an_unexpected_exception_stays_a_launchd_failure(tmp_path):
    qtw = _load("qtw", "queue-throughput-watch.py")
    dispatch = tmp_path / "dispatch.log"
    dispatch.write_text("")
    worker = tmp_path / "worker.log"
    worker.write_text("")
    merges = tmp_path / "merges.json"
    merges.write_text("not json")
    env = dict(os.environ,
               KIPI_DISPATCH_LOG=str(dispatch),
               KIPI_WORKER_LOG=str(worker),
               KIPI_THROUGHPUT_STATE_DIR=str(tmp_path / "state"))
    env.pop("PYTEST_CURRENT_TEST", None)
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "queue-throughput-watch.py"), "run", "--merges", str(merges)],
        capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode == qtw.EXIT_INCOMPLETE, proc.stdout + proc.stderr
    assert "Traceback (most recent call last)" in proc.stderr
    wd = _load("wd", "launchd-health-check.py")
    wd.job_status = lambda label: ("failing", proc.returncode)
    assert wd.status_problem("com.kipi.queue-throughput", set(), set()) == (
        "com.kipi.queue-throughput", "failing", f"exit {qtw.EXIT_INCOMPLETE}")


if __name__ == "__main__":
    import sys
    import pytest
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
