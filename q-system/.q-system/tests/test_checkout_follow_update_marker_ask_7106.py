"""ASK-7106: checkout-follow must not move the skeleton while kipi-update.sh holds it.

The scar. 2026-12-16 00:51Z an approved `kipi-update.sh --only <instance>` aborted with
"the propagation leak gate did not report a verdict": the gate raised
ContainmentScopeBlocked because checkout-follow fast-forwarded the skeleton in the same
second. The run marker existed, but it was written only at the per-instance apply, after
the gates. Each aborted run spends the founder's single-use approval.

Every check runs on a fake origin and a temp repo, never a live checkout.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from test_checkout_follow_ask_7062 import REPO, git, world  # noqa: F401  (world is a fixture)

UPDATER = REPO / "kipi-update.sh"
SKELETON_MARKER = "kipi-update.skeleton.run"


def _stamp(age_s=0):
    t = datetime.now(timezone.utc) - timedelta(seconds=age_s)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def _marker(world, name, pid, age_s=0):
    common = Path(git(world["run"], "rev-parse", "--path-format=absolute", "--git-common-dir"))
    (common / name).write_text(f"{pid} {_stamp(age_s)}\n")
    return common / name


@pytest.mark.parametrize("name", [SKELETON_MARKER, "kipi-update.run"])
def test_live_marker_keeps_the_checkout_still(world, name):
    world["gain_commit"]("v2")
    head = git(world["run"], "rev-parse", "HEAD")
    _marker(world, name, os.getpid())
    out = world["tick"]()
    assert git(world["run"], "rev-parse", "HEAD") == head, out
    assert world["paged"]() == []  # busy is not a page inside the bound


@pytest.mark.parametrize("name", [SKELETON_MARKER, "kipi-update.run"])
def test_dead_pid_marker_is_ignored(world, name):
    # Control for the test above: same marker, owner gone, so the same tick moves.
    world["gain_commit"]("v2")
    _marker(world, name, _dead_pid())
    out = world["tick"]()
    assert world["behind"]() == 0, out


def test_marker_past_the_bound_is_ignored(world):
    world["gain_commit"]("v2")
    _marker(world, SKELETON_MARKER, os.getpid(), age_s=7200 + 60)
    out = world["tick"]()
    assert world["behind"]() == 0, out


def _updater_marker_block():
    src = UPDATER.read_text()
    start = src.index("SKELETON_MARKER=\"\"")
    end = src.index("trap clear_skeleton_marker EXIT")
    return src[start:end]


def _run_block(repo, script):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["bash", "-c", f'SCRIPT_DIR="{repo}"\n{_updater_marker_block()}\n{script}'],
        env=env, capture_output=True, text=True)


def test_updater_writes_blocks_a_second_run_and_clears_only_its_own(tmp_path):
    repo = tmp_path / "skel"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    marker = repo / ".git" / SKELETON_MARKER
    r = _run_block(repo, 'write_skeleton_marker; echo "wrote:$SKELETON_MARKER"; '
                         'cat "$SKELETON_MARKER"; clear_skeleton_marker')
    assert r.returncode == 0, r.stderr
    assert re.search(r"wrote:.*" + SKELETON_MARKER, r.stdout)
    assert re.search(r"^\d+ \d{4}-\d\d-\d\dT[\d:]+Z$", r.stdout, re.M), r.stdout
    assert not marker.exists()  # cleared on exit

    # A live foreign holder (this test process) refuses a second run and survives it.
    marker.write_text(f"{os.getpid()} {_stamp()}\n")
    r = _run_block(repo, "write_skeleton_marker; echo rc=$?; clear_skeleton_marker")
    assert "rc=1" in r.stdout and "another kipi-update.sh run" in r.stderr, r.stdout + r.stderr
    assert marker.exists()

    # A dead holder is a crashed run's leftover: replaced, then cleared.
    marker.write_text(f"{_dead_pid()} {_stamp()}\n")
    r = _run_block(repo, "write_skeleton_marker; echo rc=$?; clear_skeleton_marker")
    assert "rc=0" in r.stdout, r.stdout + r.stderr
    assert not marker.exists()


def test_marker_is_taken_before_the_first_gate_and_cleared_by_the_final_trap():
    src = UPDATER.read_text()
    take = src.index("write_skeleton_marker || exit 1")
    assert take < src.index('LEAK_GATE="$SCRIPT_DIR'), "marker must precede the leak gate"
    assert take < src.index("SYNC_CHECK"), "marker must precede the settings sync check"
    cleanup = src[src.index("cleanup_updater_temps() {"):]
    cleanup = cleanup[:cleanup.index("\n}\n")]
    assert "clear_skeleton_marker" in cleanup  # the later trap replaces the early one


def test_clear_never_removes_a_marker_another_pid_wrote(tmp_path):
    # A marker rewritten by a second run between our write and our exit is that run's
    # protection; stripping it would reopen the window for the first run.
    repo = tmp_path / "skel"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    marker = repo / ".git" / SKELETON_MARKER
    marker.write_text(f"{os.getpid()} {_stamp()}\n")
    r = _run_block(repo, f'SKELETON_MARKER="{marker}"; clear_skeleton_marker')
    assert r.returncode == 0, r.stderr
    assert marker.exists()
