"""converge.sh's receipt lock is not held by a later process with the same number, nor is a
review's .live marker (ASK-7562)."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def take(lock, here=SCRIPTS):
    """The real functions out of converge.sh, with three tries."""
    text = (SCRIPTS / "converge.sh").read_text()
    start = text.index("receipt_owner_gone() {")
    code = text[start:text.index("\n# Only ever removes a lock", start)]
    run = subprocess.run(["bash", "-c", 'set -uo pipefail; say() { echo "$*"; }; SCRIPT_DIR="$2"; RECEIPT_LOCK_TRIES=3\n'
                          + code + '\nreceipt_lock_take "$1"', "_", str(lock), str(here)],
                         capture_output=True, text=True, timeout=60)
    return run.returncode, run.stdout + run.stderr


@pytest.mark.parametrize("age,here,rc", [
    ("older than the process", SCRIPTS, 0),
    ("younger than the process", SCRIPTS, 1),
    ("older than the process", Path("/nonexistent"), 1),   # no answer: the lock stands
])
def test_who_holds_the_receipt_lock(tmp_path, age, here, rc):
    lock = tmp_path / "receipt.lock"
    lock.write_text("%d:0:0\n" % os.getpid())    # this test's own process, running
    if age.startswith("older"):
        os.utime(lock, (1577836800, 1577836800))
    got, said = take(lock, here)
    assert got == rc, said
    assert (lock.read_text() == "%d:0:0\n" % os.getpid()) is bool(rc)


def test_a_dead_owner_is_still_no_owner(tmp_path):
    lock = tmp_path / "receipt.lock"
    lock.write_text("2147483647:0:0\n")
    assert take(lock)[0] == 0


def test_a_word_for_a_number_proves_nothing(tmp_path):
    assert subprocess.run(["python3", str(SCRIPTS / "linear-claim.py"), "started-after", "x", str(tmp_path)],
                          capture_output=True).returncode == 1


def test_a_review_marker_older_than_the_process_with_its_number_is_not_live(tmp_path):
    spec = importlib.util.spec_from_file_location("stall_sweep_marker", SCRIPTS / "stall-sweep.py")
    sweep = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = sweep
    spec.loader.exec_module(sweep)
    review = tmp_path / "r.md"
    marker = tmp_path / ("r.md" + sweep.LIVE_SUFFIX)
    marker.write_text("%d\n" % os.getpid())
    assert sweep.review_run_live(review)
    os.utime(marker, (1577836800, 1577836800))
    assert not sweep.review_run_live(review)
