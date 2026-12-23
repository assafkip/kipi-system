"""The review cap scripts, run at their tracked paths under pytest (road-08b).

WHY THIS FILE. The suites below are plain scripts that print PASS or FAIL.
issue_runner.py verify reads a failing test by name only from pytest or unittest
output, so a mutant those scripts caught was recorded as "no test failed", and a script
listed as a required check was refused: "printed no count this could read". One
pytest test per script gives each failure a name the runner can read. The checks
themselves stay in the scripts.

The scripts run side by side, four at a time: one after the other took 446 s, and verify
needs five passes inside 1200 s. Each script builds its own temp world and shares nothing.
"""
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1] / "scripts" / "test"

# Only the scripts this issue owns. test_cap_ladder.py and test_cap_ladder_dry_run.py
# cover the whole ladder; the CI run has them, each under its own manifest entry.
SCRIPTS = {
    "test_review_caps": [sys.executable, "test_cap_ladder_review_caps.py"],
    "test_no_same_head": [sys.executable, "test_cap_ladder_no_same_head.py"],
    "test_reviewer_round_cap": ["bash", "test-review-round-cap.sh"],
    "test_closing_rung_is_named": [sys.executable, "test_cap_ladder_cap_rate.py"],
    "test_killed_step": [sys.executable, "test_cap_ladder_killed_step.py"],
    "test_closed_ticket_pr": [sys.executable, "test_cap_ladder_closed_ticket_pr.py"],
}


def _start(argv):
    return subprocess.run([argv[0], str(TESTS / argv[1])], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)


@pytest.fixture(scope="module")
def runs(request):
    asked = {item.name for item in request.session.items if item.module is request.module}
    with ThreadPoolExecutor(max_workers=4) as pool:
        yield {name: pool.submit(_start, argv) for name, argv in SCRIPTS.items() if name in asked}


def _check(runs, name):
    r = runs[name].result()
    lines = (r.stdout + r.stderr).splitlines()
    red = [l.strip() for l in lines if "FAIL" in l] or lines[-15:]
    assert r.returncode == 0, "\n".join(red)[:4000]


def test_review_caps(runs):
    _check(runs, "test_review_caps")


def test_no_same_head(runs):
    _check(runs, "test_no_same_head")


def test_closing_rung_is_named(runs):
    _check(runs, "test_closing_rung_is_named")


def test_reviewer_round_cap(runs):
    _check(runs, "test_reviewer_round_cap")


def test_killed_step(runs):
    _check(runs, "test_killed_step")


def test_closed_ticket_pr(runs):
    _check(runs, "test_closed_ticket_pr")
