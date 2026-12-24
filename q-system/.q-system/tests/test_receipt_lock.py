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


@pytest.mark.parametrize("answer", ["_pid_alive", "started_after"])
def test_a_guard_that_changed_hands_during_the_question_stays(tmp_path, monkeypatch, answer):
    """Two waiters ask about one old guard. The first takes it; the second leaves it alone."""
    monkeypatch.setenv("KIPI_LINEAR_CLAIMS", str(tmp_path / "claims.json"))
    spec = importlib.util.spec_from_file_location("linear_claim_guard", SCRIPTS / "linear-claim.py")
    claim = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = claim
    spec.loader.exec_module(claim)
    waiter = claim._CriticalSection(timeout=0)
    guard = Path(waiter.guard)
    guard.write_text("2147483647:0")
    asked = []

    def ask(name, usual):
        def answered(*_args):
            if name != answer or asked:
                return usual
            asked.append(name)
            guard.write_text("%d:first" % os.getpid())
            return not usual
        return answered

    monkeypatch.setattr(claim, "_pid_alive", ask("_pid_alive", True))
    monkeypatch.setattr(claim, "started_after", ask("started_after", False))
    with pytest.raises(claim.CorruptLock):
        waiter.__enter__()
    assert asked and guard.read_text() == "%d:first" % os.getpid()


def load_claim(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_LINEAR_CLAIMS", str(tmp_path / "claims.json"))
    spec = importlib.util.spec_from_file_location("linear_claim_kernel_lock", SCRIPTS / "linear-claim.py")
    claim = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = claim
    spec.loader.exec_module(claim)
    return claim


def test_no_second_waiter_fits_between_the_look_and_the_removal(tmp_path, monkeypatch):
    """The review's own reproducer: the second waiter comes as the first removes the old guard."""
    claim = load_claim(tmp_path, monkeypatch)
    first, second = claim._CriticalSection(timeout=0), claim._CriticalSection(timeout=0)
    guard = Path(first.guard)
    guard.write_text("2147483647:0")
    remove, tried = os.remove, []

    def remove_late(path):
        if not tried:
            tried.append(path)
            with pytest.raises(claim.CorruptLock):
                second.__enter__()
        remove(path)

    monkeypatch.setattr(claim.os, "remove", remove_late)
    with first:
        assert tried and guard.read_text() == first.token
    with second:      # free again, once the first is out
        assert guard.read_text() == second.token
    assert not list(tmp_path.iterdir())          # nothing stays in the tree


def test_a_refused_waiter_and_a_killed_holder_leave_no_lock(tmp_path, monkeypatch):
    claim = load_claim(tmp_path, monkeypatch)
    waiter = claim._CriticalSection(timeout=0)
    guard = Path(waiter.guard)
    guard.write_text("%d:0" % os.getpid())       # an older copy of the script is inside
    with pytest.raises(claim.CorruptLock):
        waiter.__enter__()
    guard.unlink()
    code = ("import importlib.util, os, signal, sys; "
            "s = importlib.util.spec_from_file_location('c', sys.argv[1]); "
            "c = importlib.util.module_from_spec(s); sys.modules['c'] = c; s.loader.exec_module(c); "
            "c._CriticalSection().__enter__(); os.kill(os.getpid(), signal.SIGKILL)")
    assert subprocess.run([sys.executable, "-c", code, str(SCRIPTS / "linear-claim.py")]).returncode == -9
    assert guard.exists()
    with claim._CriticalSection(timeout=0) as after:
        assert guard.read_text() == after.token
