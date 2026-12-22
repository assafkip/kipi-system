"""fanout_failure_reason.py: one alert per instance, the same key every day.

Why (ASK-7491): the consulting instance failed the daily fan-out on 12-18, 12-19,
12-20 and 12-21 with one cause. The summary alert hashed as two shapes in
alert-to-linear.py (ASK-7359, then ASK-7491, because "(streak N, ...)" appears
from day 3) and the text shipped in #1419 was a third. The fixtures are those
four days' sections of lessons-daily.log, cut to the instance's section and the
summary, with file lists that name people dropped.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
FIXTURES = SCRIPTS / "test" / "fixtures"
DAYS = ["2026-12-18", "2026-12-19", "2026-12-20", "2026-12-21"]
# The label slack-notify.sh puts on a launchd run of lessons-daily.sh, measured
# on the 12-20 and 12-21 state rows (fingerprint 6219599b04f0ef3e -> ASK-7491).
LABEL = "[unknown-project] "


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ffr = _load("fanout_failure_reason", SCRIPTS / "fanout_failure_reason.py")


@pytest.fixture(scope="module")
def intake():
    return _load("alert_to_linear_for_fp", SCRIPTS / "alert-to-linear.py")


def day(d: str) -> str:
    return (FIXTURES / f"fanout-failure-{d}.log").read_text(encoding="utf-8")


def test_four_real_days_key_as_one_alert(intake):
    keys = set()
    for d in DAYS:
        rows = ffr.alert_lines(day(d))
        assert len(rows) == 1, (d, rows)
        keys.add(intake.fingerprint(LABEL + rows[0]))
    assert len(keys) == 1, keys


def test_the_line_names_the_updater_the_instance_and_the_error():
    row = ffr.alert_lines(day("2026-12-21"))[0]
    assert row.startswith(
        "lessons-daily fan-out: kipi-update.sh did not update instance ASK_AI_consultant: "
        "ERROR: could not commit q-system sync; "
        "verify.sh FAILED (1/5): pytest:q-consult (3 selected); failing tests: "
        "pipeline/tests/test_whatsapp_alert.py::test_delivered_is_ok_and_the_argv_is_chiefs_enqueue "
    ), row
    # The real section lists 8 failures, each twice (the run and its short summary).
    tests = row.split("failing tests: ", 1)[1].split(" ")
    assert len(tests) == 3 and len(set(tests)) == 3, tests


def test_another_error_is_another_alert(intake):
    real = day("2026-12-21")
    other = real.replace("ERROR: could not commit q-system sync",
                         "ERROR: could not push the sync branch")
    a = intake.fingerprint(LABEL + ffr.alert_lines(real)[0])
    b = intake.fingerprint(LABEL + ffr.alert_lines(other)[0])
    assert a != b


SUMMARY_TWO = """--- inst_a (subtree) ---
  \x1b[31mERROR: could not commit q-system sync\x1b[0m
  BLOCKED by the instance hook
  BLOCKED by the instance hook
--- inst_b (subtree) ---
  nothing went wrong here that the log says
verify.sh FAILED (2/5): pytest:x
verify.sh FAILED (2/5): pytest:x
=== Summary ===
  ERROR: a summary line belongs to no instance
  Failed:  2
  NOT UPDATED (still on their previous skeleton version):
    - inst_a (/x/a)
    - inst_b (/x/b)
  Skipped: 0
    - inst_c (/x/c)
"""


def test_each_instance_gets_its_own_section_and_nothing_after_the_list():
    rows = ffr.alert_lines(SUMMARY_TWO)
    assert rows == [
        f"{ffr.HEAD} inst_a: ERROR: could not commit q-system sync; BLOCKED by the instance hook",
        f"{ffr.HEAD} inst_b: verify.sh FAILED (2/5): pytest:x",
    ], rows


def test_an_instance_with_no_error_line_says_so():
    text = "--- inst_a (subtree) ---\n  fine\n=== Summary ===\n  NOT UPDATED (x):\n    - inst_a (/a)\n"
    assert ffr.alert_lines(text) == [f"{ffr.HEAD} inst_a: its section of the log has no ERROR line"]


def test_an_instance_missing_from_the_sections_still_gets_a_line():
    text = "=== Summary ===\n  NOT UPDATED (x):\n    - ghost (/g)\n"
    assert ffr.alert_lines(text) == [f"{ffr.HEAD} ghost: its section of the log has no ERROR line"]


def test_tests_only_and_at_most_three():
    # pytest prints a failing id twice (the run, then its short summary).
    body = "  FAILED t/a.py::t0\n" + "".join(f"  FAILED t/a.py::t{i}\n" for i in range(5))
    text = f"--- i (s) ---\n{body}=== Summary ===\n  NOT UPDATED (x):\n    - i (/i)\n"
    assert ffr.alert_lines(text) == [f"{ffr.HEAD} i: failing tests: t/a.py::t0 t/a.py::t1 t/a.py::t2"]


def test_no_list_falls_back_to_the_first_top_level_abort():
    text = "noise\n  ABORT: the skeleton is not on main\nERROR: later\n"
    assert ffr.alert_lines(text) == [
        "lessons-daily fan-out: kipi-update.sh stopped before any instance: ABORT: the skeleton is not on main"]
    assert ffr.alert_lines("  ERROR: x\n") == [
        "lessons-daily fan-out: kipi-update.sh stopped before any instance: ERROR: x"]


def test_nothing_found_prints_nothing():
    assert ffr.alert_lines("Updated: 13\nFailed:  0\n") == []
    out = subprocess.run([sys.executable, str(SCRIPTS / "fanout_failure_reason.py")],
                         input="Updated: 13\n", capture_output=True, text=True, check=True)
    assert out.stdout == ""


def test_a_long_line_is_cut_at_the_cap():
    text = f"--- i (s) ---\n  ERROR: {'x' * 900}\n=== Summary ===\n  NOT UPDATED (x):\n    - i (/i)\n"
    row = ffr.alert_lines(text)[0]
    assert len(row) == ffr.MAX_CHARS == 700


def test_cli_prints_one_line_per_instance():
    out = subprocess.run([sys.executable, str(SCRIPTS / "fanout_failure_reason.py")],
                         input=SUMMARY_TWO, capture_output=True, text=True, check=True)
    assert out.stdout.splitlines() == ffr.alert_lines(SUMMARY_TWO)
