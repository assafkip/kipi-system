"""job_effect.py + fleet-health's job-effect-red detector (ASK-7791).

Fixture receipts live in a tmp dir via KIPI_JOB_EFFECT_DIR, never the live state dir.
Numbers are the reaper's from 2026-12-21 (rca-worktree-reaper-silent-noop): planned 13,
done 1, then planned 13, done 0.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
from datetime import datetime, timedelta, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


je = _load("job_effect", ROOT / "scripts" / "job_effect.py")
NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)
JOB = {"interval_s": 7200, "wired_at": "2026-12-21T00:00:00Z", "receipt": {"kind": "jsonl"},
       "red_when_done_zero_and_planned_gt": 0, "red_when_done_below_fraction": 0.5}


@pytest.fixture(autouse=True)
def tmp_state(tmp_path, monkeypatch):
    monkeypatch.setenv(je.STATE_ENV, str(tmp_path / "job-effect"))
    return tmp_path


def rows(*pairs, hours_ago=1.0):
    return [{"planned": p, "done": d, "failed": p - d, "_ts": NOW - timedelta(hours=hours_ago)}
            for p, d in pairs]


def verdict(*pairs, **kw):
    return je.evaluate("com.kipi.x", JOB, rows(*pairs, **kw), now=NOW)[0]


def test_planned_13_done_1_twice_is_red():
    assert verdict((13, 1), (13, 1)) == "RED"


def test_planned_13_done_0_twice_is_red():
    assert verdict((13, 0), (13, 0)) == "RED"


def test_planned_0_done_0_is_green():
    assert verdict((0, 0), (0, 0)) == "GREEN"


def test_planned_10_done_9_is_green():
    assert verdict((10, 9), (10, 9)) == "GREEN"


def test_one_short_run_alone_is_not_red():
    assert verdict((10, 10), (13, 1)) == "GREEN"


def test_stale_receipt_is_red():
    assert verdict((10, 10), (10, 10), hours_ago=7) == "RED"   # 3 x 2h = 6h


def test_no_receipt_is_pending_inside_grace_then_red():
    assert je.evaluate("com.kipi.x", JOB, [], now=datetime(2026, 12, 21, 2, tzinfo=timezone.utc))[0] == "PENDING"
    assert je.evaluate("com.kipi.x", JOB, [], now=NOW)[0] == "RED"


def test_record_is_the_writer_and_receipts_read_it_back(tmp_state):
    assert je.record("com.kipi.x", 13, 1, 12)
    assert je.record("com.kipi.x", 13, 0, 13)
    got = je.receipts("com.kipi.x", JOB)
    assert [(r["planned"], r["done"], r["failed"]) for r in got] == [(13, 1, 12), (13, 0, 13)]
    assert (tmp_state / "job-effect" / "com.kipi.x.jsonl").is_file()


def test_record_never_raises_on_a_bad_label():
    assert je.record("../etc/passwd", 1, 1) is False


def test_log_line_receipt_reads_the_reaper_line(tmp_state):
    log = tmp_state / "reaper.out"
    log.write_text("kept: /x (idle)\nworktree-reaper: planned=13 done=1\n"
                   "noise\nworktree-reaper: planned=13 done=0\n")
    job = dict(JOB, receipt={"kind": "log_line", "path": str(log),
                             "pattern": r"^worktree-reaper: planned=(?P<planned>\d+) done=(?P<done>\d+)$"})
    got = je.receipts("com.kipi.worktree-reaper", job)
    assert [(r["planned"], r["done"]) for r in got] == [(13, 1), (13, 0)]
    assert je.evaluate("com.kipi.worktree-reaper", job, got)[0] == "RED"


def test_shipped_config_lists_the_four_wired_jobs():
    jobs = je.load_config()["jobs"]
    assert set(jobs) == {"com.kipi.worktree-reaper", "com.kipi.spillover-linear-check",
                         "com.kipi.cap-ladder", "com.kipi.linear-dor"}
    for job in jobs.values():
        assert int(job["interval_s"]) > 0 and job.get("wired_at")


# --- the detector in fleet-health-daily.py ---------------------------------

fh = _load("fh_job_effect", ROOT / "scripts" / "fleet-health-daily.py")


def test_detector_is_registered_with_action_and_lesson():
    d = next(d for d in fh.DETECTORS if d["id"] == "job-effect-red")
    assert d["action"] == "file_issue"
    assert d["lesson"] == "an-output-nobody-reads-is-the-same-as-no-output"
    assert fh.validate_detectors([d]) == []


def test_replay_reaper_night_writes_one_red_not_two(tmp_state):
    cfg = {"jobs": {"com.kipi.reaper-fixture": JOB}}
    keys = set()
    findings_per_run = []
    for planned, done in ((13, 1), (13, 0)):
        je.record("com.kipi.reaper-fixture", planned, done, planned - done)
        found = fh.job_effect_findings(cfg, now=datetime.now(timezone.utc))
        findings_per_run.append(len(found))
        keys |= {fh.finding_key("job-effect-red", f["subject"]) for f in found}
    # 13/1 alone is one short run: no RED. 13/0 makes two in a row: one RED.
    assert findings_per_run == [0, 1]
    # A third short run is the SAME finding (same key), so file_findings refreshes, never files twice.
    je.record("com.kipi.reaper-fixture", 13, 0, 13)
    again = fh.job_effect_findings(cfg, now=datetime.now(timezone.utc))
    assert {fh.finding_key("job-effect-red", f["subject"]) for f in again} == keys
    assert len(keys) == 1
    # The changing numbers live outside the hash, so the refresh does not churn the issue.
    assert fh.finding_hash(again[0]) == fh.finding_hash(
        fh.job_effect_findings(cfg, now=datetime.now(timezone.utc))[0])


def test_green_job_files_nothing(tmp_state):
    cfg = {"jobs": {"com.kipi.ok-fixture": JOB}}
    je.record("com.kipi.ok-fixture", 10, 9, 1)
    je.record("com.kipi.ok-fixture", 10, 10, 0)
    assert fh.job_effect_findings(cfg, now=datetime.now(timezone.utc)) == []


def test_every_jsonl_job_has_a_producer_calling_record_with_its_label():
    """A receipt with no producer is a detector that goes RED for nothing; a producer
    whose label drifts from the config writes a file nothing reads."""
    scripts = ROOT / "scripts"
    producers = {"com.kipi.spillover-linear-check": "spillover-linear-check.py",
                 "com.kipi.cap-ladder": "cap-ladder.py",
                 "com.kipi.linear-dor": "linear-dor-drafter.py"}
    jobs = je.load_config()["jobs"]
    jsonl = {k for k, v in jobs.items() if (v.get("receipt") or {}).get("kind", "jsonl") == "jsonl"}
    assert jsonl == set(producers)
    for label, script in producers.items():
        assert f'record("{label}"' in (scripts / script).read_text(), script


def test_record_refuses_the_live_dir_under_test(monkeypatch):
    monkeypatch.delenv(je.STATE_ENV, raising=False)
    assert je.record("com.kipi.x", 1, 1) is False


def test_noise_after_a_stopped_receipt_line_does_not_refresh_it(tmp_state):
    """PR #1331 round 1, major: the log's mtime dated the newest planned/done line, so
    any later output (ALARM, reconcile) kept a receipt the job stopped printing GREEN."""
    log = tmp_state / "reaper.out"
    log.write_text("worktree-reaper: planned=10 done=10\nworktree-reaper: planned=10 done=10\n")
    old = datetime.now(timezone.utc) - timedelta(hours=7)
    os.utime(log, (old.timestamp(), old.timestamp()))
    job = dict(JOB, receipt={"kind": "log_line", "path": str(log),
                             "pattern": r"^worktree-reaper: planned=(?P<planned>\d+) done=(?P<done>\d+)$"})
    label = "com.kipi.reaper-noise"
    assert je.evaluate(label, job, je.receipts(label, job))[0] == "RED"
    with open(log, "a") as fh:
        fh.write("worktree-reaper: ALARM free=5.1GB floor=10GB\n")   # mtime is now fresh
    assert je.evaluate(label, job, je.receipts(label, job))[0] == "RED"
    with open(log, "a") as fh:
        fh.write("worktree-reaper: planned=10 done=10\n")             # a real new run
    assert je.evaluate(label, job, je.receipts(label, job))[0] == "GREEN"
