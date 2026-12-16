#!/usr/bin/env python3
"""Pins where sycophancy-monthly-check.py keeps its month stamp (ASK-7128).

The stamp was the TRACKED file q-system/memory/.sycophancy-monthly-stamp, so the
SessionStart hook dirtied every checkout a session opened. That one path has now
produced three separate incidents:

  - 2026-10-04: a cloud session's Stop hook committed it onto the lessons branch
    and it reached PR #515 on this PUBLIC repo. lessons-push-guard.py exists
    because of that commit.
  - PR #551 round 4: the reviewer runs claude inside the lessons worktree, so a
    plain `git worktree remove` refused every clean publish. lessons-daily.sh
    still carries `--force` and a comment naming this stamp.
  - 2026-12-15 ~02:30Z: the reaper kept 24 of 40 trees as "has uncommitted or
    untracked files", several for this path alone, some since 2026-11-10. Free
    disk fell to 3.9 GB and blocked agent launches (ASK-7043/7045/7055).

`separate-worktrees.md`: a job writes its state under ~/.config/kipi or
~/.local/state/kipi, never into tracked files of a checkout. The property every
case below pins is exactly that: a run of this hook leaves the checkout
unchanged. The harness it shells (`sycophancy-harness.py --standalone`) only
reads canonical/decisions.md and prints, so the end-to-end case writes nothing
of its own into the repo either.
"""
import importlib.util
import os
import shutil
import subprocess
import sys
from datetime import datetime

import pytest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
CHECK = os.path.join(SCRIPTS, "sycophancy-monthly-check.py")
QROOT = os.path.normpath(os.path.join(SCRIPTS, "..", ".."))
LEGACY = os.path.join(QROOT, "memory", ".sycophancy-monthly-stamp")
MONTH = datetime.now().strftime("%Y-%m")


def _read(path):
    try:
        with open(path) as fh:
            return fh.read()
    except OSError:
        return None


def _load(state_dir):
    """Import a fresh copy: STATE_DIR is read at import, the way the hook reads it."""
    os.environ["KIPI_STATE_DIR"] = str(state_dir)
    spec = importlib.util.spec_from_file_location("sycophancy_monthly_check", CHECK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def mod(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_STATE_DIR", str(tmp_path / "state"))
    return _load(tmp_path / "state")


def test_the_stamp_is_written_under_the_state_dir_and_not_into_the_checkout(mod, tmp_path):
    before = _read(LEGACY)
    assert mod.main() == 0
    assert mod.read_stamp() == MONTH
    assert mod.STAMP_PATH.startswith(str(tmp_path / "state"))
    assert _read(LEGACY) == before   # the checkout is untouched


def test_the_stamp_path_is_in_no_checkout(mod):
    """The regression in one line: not under a repo, and not under the old name."""
    assert QROOT not in os.path.realpath(mod.STAMP_PATH)
    assert os.path.basename(mod.STAMP_PATH) != ".sycophancy-monthly-stamp"


def test_a_legacy_in_repo_stamp_still_answers_for_this_month(mod, tmp_path):
    """Migration, read-only: a checkout that already holds this month's stamp must
    not make the harness run again just because the stamp moved."""
    legacy = tmp_path / "legacy"
    legacy.write_text(MONTH)
    mod.LEGACY_STAMP_PATH = str(legacy)
    assert mod.read_stamp() == MONTH
    assert mod.main() == 0
    assert legacy.read_text() == MONTH    # never rewritten
    assert _read(mod.STAMP_PATH) is None  # nothing ran, so nothing was stamped


def _fake_instance(root, name):
    """A minimal instance: <root>/<name>/q-system/{canonical,.q-system/scripts}.
    Enough for the hook to resolve QROOT, find the harness and shell it."""
    qroot = root / name / "q-system"
    (qroot / ".q-system" / "scripts").mkdir(parents=True)
    (qroot / "canonical").mkdir()
    (qroot / "canonical" / "decisions.md").write_text(
        "- thing [CLAUDE-RECOMMENDED -> APPROVED]\n")
    shutil.copy2(CHECK, qroot / ".q-system" / "scripts" / os.path.basename(CHECK))
    shutil.copy2(os.path.join(SCRIPTS, "..", "sycophancy-harness.py"),
                 qroot / ".q-system" / "sycophancy-harness.py")
    return qroot


def _run_hook(qroot, state_dir):
    hook = qroot / ".q-system" / "scripts" / os.path.basename(CHECK)
    return subprocess.run([sys.executable, str(hook)], capture_output=True, text=True,
                          timeout=60, env=dict(os.environ, KIPI_STATE_DIR=str(state_dir)))


def test_each_instance_runs_its_own_monthly_audit(tmp_path):
    """PR #1220 finding 2. One machine-wide stamp meant the FIRST instance to open
    a session each month wrote it and the other 6 registered instances read it,
    returned 0 and printed nothing -- indistinguishable from a clean run. Each
    instance audits its own canonical/decisions.md, so one audit covers one."""
    state = tmp_path / "state"
    first = _run_hook(_fake_instance(tmp_path, "alpha"), state)
    second = _run_hook(_fake_instance(tmp_path, "beta"), state)
    for r in (first, second):
        assert r.returncode == 0, r.stderr
        assert f"first session of {MONTH}" in r.stdout, r.stdout


def test_a_second_session_in_the_same_instance_stays_silent(tmp_path):
    """The other half: the stamp still suppresses a repeat within one instance."""
    state, qroot = tmp_path / "state", _fake_instance(tmp_path, "alpha")
    assert f"first session of {MONTH}" in _run_hook(qroot, state).stdout
    again = _run_hook(qroot, state)
    assert again.returncode == 0 and again.stdout == "", again.stdout


def test_two_instances_whose_paths_end_the_same_get_different_keys(mod, tmp_path):
    """`.../a/q-system` and `.../b/q-system` share both trailing components, so the
    readable part of the key is identical and only the path hash separates them."""
    a, b = mod.instance_key(str(tmp_path / "a" / "q-system")), \
        mod.instance_key(str(tmp_path / "b" / "q-system"))
    assert a != b
    assert a == mod.instance_key(str(tmp_path / "a" / "q-system"))   # stable
    assert "/" not in a and os.path.basename(a) == a                 # one path element


def test_an_unwritable_state_dir_never_breaks_session_start(tmp_path, monkeypatch):
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    blocked.chmod(0o500)
    monkeypatch.setenv("KIPI_STATE_DIR", str(blocked / "kipi"))
    m = _load(blocked / "kipi")
    try:
        assert m.main() == 0
    finally:
        blocked.chmod(0o700)


def test_a_real_run_leaves_the_tracked_stamp_UNCHANGED_in_git(tmp_path):
    """End to end, the way SessionStart invokes it: run the file, then ask git.
    This is the check lessons-push-guard.py and lessons-daily.sh each had to work
    around while the stamp lived in the checkout.

    UNCHANGED, not clean (PR #1220 finding 3). Asserting the path is clean asserts
    something about the CHECKOUT, not about this run: any tree the old in-repo hook
    already dirtied fails it with nothing to fix, and a red test on its own
    population is a test that gets deleted. The property this run owns is that it
    does not move the needle either way."""
    def tracked_status():
        st = subprocess.run(["git", "-C", QROOT, "status", "--porcelain", "--", LEGACY],
                            capture_output=True, text=True, timeout=60)
        return st.stdout

    before = tracked_status()
    env = dict(os.environ, KIPI_STATE_DIR=str(tmp_path / "state"))
    r = subprocess.run([sys.executable, CHECK], capture_output=True, text=True,
                       timeout=60, env=env)
    assert r.returncode == 0, r.stderr
    assert tracked_status() == before, f"before={before!r} after={tracked_status()!r}"
