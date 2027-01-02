#!/usr/bin/env python3
"""ASK-6862. lessons-daily.sh skips the kipi-update.sh fan-out when the fleet is
already synced to the current origin/main SHA.

Measured 2026-12-11: a rerun at 08:24 PT, after the 08:00 run had synced all 14
instances to one SHA, printed "OK (already up to date)" for every instance and
still took about 60 minutes. The only step it needed was distill/persist.

The signal is the updater's own sweep ledger (fleet-sweep-history.jsonl, ASK-776),
not a new tracker. Every fixture lives in tmp_path: a bare git repo stands in for
origin, a clone for the skeleton, a JSONL file for the ledger, and the fan-out is
a stub that drops a marker file. Nothing here reads the live ledger or registry.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
JOB = SCRIPTS / "lessons-daily.sh"
HELPER = SCRIPTS / "fleet_sweep_current.py"
SUMMARY = json.dumps({"published": ["a-lesson"], "held": []})


def _git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def skel(tmp_path):
    """A skeleton clone whose HEAD equals its origin's main."""
    origin = tmp_path / "origin.git"
    _git("init", "-q", "--bare", "-b", "main", str(origin))
    work = tmp_path / "skel"
    _git("clone", "-q", str(origin), str(work))
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty",
         "-m", "c1", cwd=work)
    _git("push", "-q", "origin", "HEAD:main", cwd=work)
    return work


def _row(sha, **over):
    row = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "mode": "real", "skeleton_sha": sha, "updated": 14, "failed": 0,
           "skipped": 0, "only": "", "failed_names": [], "gate_failed": [], "outcome": 0}
    row.update(over)
    return row


def _write_history(tmp_path, rows):
    hist = tmp_path / "sweep-history.jsonl"
    hist.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return hist


def _run(tmp_path, skel_repo, hist):
    marker = tmp_path / "fanout-ran"
    env = dict(os.environ,
               KIPI_CLAUDE_BIN="/usr/bin/true",
               KIPI_DISTILL_CMD=f"printf '%s' '{SUMMARY}'",
               KIPI_PERSIST_CMD="true",
               KIPI_PROPAGATE_CMD=f"touch '{marker}'",
               KIPI_NOTIFY_CMD=f"echo \"$1\" >> '{tmp_path / 'notify.log'}'",
               KIPI_LESSONS_LOG=str(tmp_path / "lessons-daily.log"),
               KIPI_STREAK_FILE=str(tmp_path / "streak.json"),
               KIPI_ESCALATIONS_FILE=str(tmp_path / "escalations.jsonl"),
               KIPI_FANOUT_REPO=str(skel_repo))
    env.pop("KIPI_FLEET_SWEEP_HISTORY", None)
    if hist is not None:
        env["KIPI_FLEET_SWEEP_HISTORY"] = str(hist)
    r = subprocess.run(["/bin/bash", str(JOB)], capture_output=True, text=True, env=env)
    return r, marker.exists(), (tmp_path / "lessons-daily.log").read_text()


def test_fanout_is_skipped_when_every_instance_is_current(tmp_path, skel):
    """The reproducer: fails on main, where the fan-out always runs."""
    head = _git("rev-parse", "HEAD", cwd=skel)
    hist = _write_history(tmp_path, [_row("0" * 40, failed=2), _row(head)])
    r, ran, log = _run(tmp_path, skel, hist)
    assert not ran, "fleet already at origin/main: the fan-out must not run\n" + log
    assert r.returncode == 0, r.stderr + log
    lines = [l for l in log.splitlines() if "fan-out skipped" in l]
    assert len(lines) == 1 and head[:10] in lines[0], log
    assert '"a-lesson"' in log, "the distill step still ran"
    assert json.loads((tmp_path / "streak.json").read_text())["streak"] == 0


def _older_ts():
    return (datetime.now(timezone.utc) - timedelta(hours=30)).strftime("%Y-%m-%dT%H:%M:%SZ")


BEHIND = {
    "one instance failed (still on its previous skeleton)": dict(failed=1, failed_names=["inst-a"]),
    "fleet synced to an older SHA": dict(skeleton_sha="1" * 40),
    "capability gate red": dict(gate_failed=["inst-a"]),
    "row predates the gate_failed field": dict(gate_failed=None),
    "one instance skipped": dict(skipped=1),
    "the run was partial, with nothing failed or skipped": dict(outcome=3),
    "row predates the outcome field": dict(outcome=None),
    "last row older than the age bound": dict(ts=None),
}


@pytest.mark.parametrize("case", sorted(BEHIND))
def test_fanout_runs_when_any_instance_is_behind(tmp_path, skel, case):
    head = _git("rev-parse", "HEAD", cwd=skel)
    over = dict(BEHIND[case])
    if over.get("ts", 1) is None:
        over["ts"] = _older_ts()
    row = _row(head, **over)
    if over.get("gate_failed", 1) is None:
        del row["gate_failed"]
    r, ran, log = _run(tmp_path, skel, _write_history(tmp_path, [row]))
    assert ran, f"{case}: the fan-out must run\n{log}"
    assert "fan-out skipped" not in log
    assert r.returncode == 0


def test_only_and_dry_rows_never_prove_the_whole_fleet(tmp_path, skel):
    """A newer --only or dry row is ignored; the newest FULL real row decides."""
    head = _git("rev-parse", "HEAD", cwd=skel)
    rows = [_row(head, failed=1, failed_names=["inst-a"]),
            _row(head, only="inst-b"), _row(head, mode="dry")]
    _, ran, _ = _run(tmp_path, skel, _write_history(tmp_path, rows))
    assert ran


def test_fanout_runs_when_skeleton_head_is_behind_origin(tmp_path, skel):
    old = _git("rev-parse", "HEAD", cwd=skel)
    other = tmp_path / "other"
    _git("clone", "-q", str(tmp_path / "origin.git"), str(other))
    _git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty",
         "-m", "c2", cwd=other)
    _git("push", "-q", "origin", "HEAD:main", cwd=other)
    _, ran, log = _run(tmp_path, skel, _write_history(tmp_path, [_row(old)]))
    assert ran, "origin/main moved past the synced SHA\n" + log
    # The ledger names origin's new SHA, but this checkout never fast-forwarded:
    # the updater would refuse, and that refusal is the alert, so it must run.
    new = _git("rev-parse", "HEAD", cwd=other)
    _, ran, log = _run(tmp_path, skel, _write_history(tmp_path, [_row(new)]))
    assert ran, "skeleton HEAD is not origin/main\n" + log
    assert "is not origin/main" in log


def test_fanout_runs_with_no_ledger_or_no_origin(tmp_path, skel):
    head = _git("rev-parse", "HEAD", cwd=skel)
    _, ran, _ = _run(tmp_path, skel, tmp_path / "missing.jsonl")
    assert ran, "no ledger is unknown, not current"
    _git("remote", "remove", "origin", cwd=skel)
    _, ran, _ = _run(tmp_path, skel, _write_history(tmp_path, [_row(head)]))
    assert ran, "no origin means no current SHA to compare"


def test_a_stubbed_fanout_without_a_ledger_seam_never_reads_the_live_ledger(tmp_path, skel):
    """Existing suites stub KIPI_PROPAGATE_CMD and set no ledger path. They must
    keep running the fan-out, never consult ~/.config/kipi."""
    _, ran, log = _run(tmp_path, skel, None)
    assert ran and "fan-out skipped" not in log


def test_helper_cli_exit_codes(tmp_path, skel):
    head = _git("rev-parse", "HEAD", cwd=skel)
    good = _write_history(tmp_path, [_row(head)])
    r = subprocess.run(["python3", str(HELPER), "--repo", str(skel), "--history", str(good)],
                       capture_output=True, text=True)
    assert r.returncode == 0 and head[:10] in r.stdout, r.stdout + r.stderr
    (tmp_path / "bad.jsonl").write_text("{not json\n")
    r = subprocess.run(["python3", str(HELPER), "--repo", str(skel),
                        "--history", str(tmp_path / "bad.jsonl")], capture_output=True, text=True)
    assert r.returncode == 1 and r.stdout.strip(), "an unreadable ledger says why it is not current"


@pytest.mark.parametrize("population, current", [
    (["a", "local-only"], True),
    (["a"], False),   # a partial sweep: main's registry copy lacks the machine-local row
    (None, False),    # a row from before the field existed cannot prove who it covered
])
def test_a_sweep_that_missed_an_instance_is_not_current(tmp_path, skel, population, current):
    """ASK-7953. A run that fell back to main's registry left failed=0, skipped=0 in the
    ledger, so a same-day rerun with the registry repaired read "every instance synced" and
    skipped the instances the first run never reached."""
    head = _git("rev-parse", "HEAD", cwd=skel)
    row = _row(head) if population is None else _row(head, population=population)
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"instances": [{"name": "local-only"}, {"name": "a"}]}))
    r = subprocess.run(["python3", str(HELPER), "--repo", str(skel), "--registry", str(registry),
                        "--history", str(_write_history(tmp_path, [row]))], capture_output=True, text=True)
    assert r.returncode == (0 if current else 1), r.stdout + r.stderr
    assert current or "local-only" in r.stdout, r.stdout + r.stderr
