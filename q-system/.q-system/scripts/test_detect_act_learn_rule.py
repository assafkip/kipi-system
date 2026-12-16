#!/usr/bin/env python3
"""Holds the memory note feedback_detect_act_learn: every detector DETECTS, ACTS and LEARNS.

Founder, 2026-07-26: "detection without a path to action is useless... When we
detect, we should not only alert or fix or both, the system should learn."
fleet-health-daily.py's validate_detectors() is the code form of that ruling. This
file pins the three legs on the REAL shipped registry and on one broken detector per
leg, so a validator that stopped refusing any leg goes red here.

WHY A SEPARATE FILE (PR #1245): citing the note inside fleet-health-daily.py itself
pulled test-severity-floor.sh (which reads that script) into the PR's CI selection,
and that test timed out at 600s twice. A docstring in the code under test is the
wrong place for a back-reference anyway; the test that checks the rule is the right one.

Loads the module from this directory; reads no live state and runs no detector.
"""
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("fh_rule", HERE / "fleet-health-daily.py")
fh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fh)

OK = {"id": "x", "description": "d", "detect": lambda _c: [],
      "action": "file_issue", "lesson": "some-lesson"}


def _refused(detector, needle):
    return any(needle in p for p in fh.validate_detectors([detector]))


def test_the_shipped_registry_satisfies_the_triad():
    assert fh.DETECTORS, "an empty registry passes every rule vacuously"
    assert fh.validate_detectors() == []


def test_a_well_formed_detector_passes():
    assert fh.validate_detectors([OK]) == []


def test_detect_leg_a_detector_with_nothing_to_run_is_refused():
    assert _refused({**OK, "detect": None}, "detect is not callable")


def test_act_leg_alert_only_is_refused():
    for action in (None, "notify_founder", "slack"):
        assert _refused({**OK, "action": action}, "action must be"), action


def test_act_leg_an_auto_fix_claim_needs_a_fix():
    assert _refused({**OK, "action": "auto_fix"}, "no fix() is wired")


def test_learn_leg_a_detector_that_cannot_learn_is_refused():
    d = {k: v for k, v in OK.items() if k != "lesson"}
    assert _refused(d, "lesson")
    assert not _refused({**d, "lesson_waived": "cannot recur: one-shot migration"}, "lesson")


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
    print(f"ok: {n} tests")
