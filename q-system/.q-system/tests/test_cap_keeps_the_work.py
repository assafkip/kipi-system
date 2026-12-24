"""The review cap scripts, run at their tracked paths under pytest (road-08b).

WHY THIS FILE. The suites below are plain scripts that print PASS or FAIL.
issue_runner.py verify reads a failing test by name only from pytest or unittest
output, so a mutant those scripts caught was recorded as "no test failed", and a script
listed as a required check was refused: "printed no count this could read". One
pytest test per script gives each failure a name the runner can read. The checks
themselves stay in the scripts.

The scripts run side by side, four at a time: one after the other took 446 s, and verify
needs five passes inside 1200 s. Each script builds its own temp world and shares nothing.
test_cap_ladder_review_caps.py was the whole wait on a busy machine (211 of 211 s), so it
runs in parts; test_review_caps adds the case counts up, so a dropped part is red.
"""
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1] / "scripts" / "test"

# Only the scripts this issue owns. test_cap_ladder.py and test_cap_ladder_dry_run.py
# cover the whole ladder; the CI run has them, each under its own manifest entry.
SCRIPTS = {
    "test_no_same_head": [sys.executable, "test_cap_ladder_no_same_head.py"],
    "test_reviewer_round_cap": ["bash", "test-review-round-cap.sh"],
    "test_closing_rung_is_named": [sys.executable, "test_cap_ladder_cap_rate.py"],
    "test_killed_step": [sys.executable, "test_cap_ladder_killed_step.py"],
    "test_closed_ticket_pr": [sys.executable, "test_cap_ladder_closed_ticket_pr.py"],
}
PARTS = 4
PART_RUNS = {f"test_review_caps {k}": [sys.executable, "test_cap_ladder_review_caps.py", "--part", f"{k}/{PARTS}"]
             for k in range(1, PARTS + 1)}


def _start(argv):
    return subprocess.run([argv[0], str(TESTS / argv[1]), *argv[2:]], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)


@pytest.fixture(scope="module")
def runs(request):
    asked = {item.name for item in request.session.items if item.module is request.module}
    # The whole scripts start first: they are the long ones, the parts fill the gaps.
    with ThreadPoolExecutor(max_workers=4) as pool:
        yield {name: pool.submit(_start, argv) for name, argv in {**SCRIPTS, **PART_RUNS}.items()
               if name.split()[0] in asked}


def _check(runs, name):
    r = runs[name].result()
    lines = (r.stdout + r.stderr).splitlines()
    red = [l.strip() for l in lines if "FAIL" in l] or lines[-15:]
    assert r.returncode == 0, "\n".join(red)[:4000]


def test_review_caps(runs):
    ran = total = 0
    for name in PART_RUNS:
        _check(runs, name)
        n, total = map(int, re.search(r"cases: (\d+) of (\d+)", runs[name].result().stdout).groups())
        ran += n
    assert ran == total > 0, f"the parts ran {ran} of {total} cases"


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
