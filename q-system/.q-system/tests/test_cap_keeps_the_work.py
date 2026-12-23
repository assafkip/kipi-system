"""The review cap scripts, run at their tracked paths under pytest (road-08b).

WHY THIS FILE. The suites below are plain scripts that print PASS or FAIL.
issue_runner.py verify reads a failing test by name only from pytest or unittest
output, so a mutant those scripts caught was recorded as "no test failed", and a script
listed as a required check was refused: "printed no count this could read". One
pytest test per script gives each failure a name the runner can read. The checks
themselves stay in the scripts.
"""
import os
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1] / "scripts" / "test"


def _run(*argv, **env):
    r = subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       env=dict(os.environ, **env))
    lines = (r.stdout + r.stderr).splitlines()
    red = [l.strip() for l in lines if "FAIL" in l] or lines[-15:]
    assert r.returncode == 0, "\n".join(red)[:4000]


def test_review_caps():
    _run(sys.executable, str(TESTS / "test_cap_ladder_review_caps.py"))


def test_no_same_head():
    _run(sys.executable, str(TESTS / "test_cap_ladder_no_same_head.py"))


def test_closing_rung_is_named():
    _run(sys.executable, str(TESTS / "test_cap_ladder_cap_rate.py"))


def test_reviewer_round_cap():
    _run("bash", str(TESTS / "test-review-round-cap.sh"))


def test_ladder():
    # The file's 120 s wall bound guards its threading, and its own manifest entry runs
    # it alone. Here it shares the cores with eight other suites: 228 s, no defect.
    _run(sys.executable, str(TESTS / "test_cap_ladder.py"), CAP_LADDER_RUNTIME_BOUND_S="600")


def test_ladder_dry_run():
    _run(sys.executable, str(TESTS / "test_cap_ladder_dry_run.py"))


def test_dor_files_line():
    _run(sys.executable, str(TESTS / "test-dor-files-line.py"))


def test_killed_step():
    _run(sys.executable, str(TESTS / "test_cap_ladder_killed_step.py"))


def test_closed_ticket_pr():
    _run(sys.executable, str(TESTS / "test_cap_ladder_closed_ticket_pr.py"))


def test_worker_next_actor():
    _run("bash", str(TESTS / "test-worker-next-actor.sh"))
