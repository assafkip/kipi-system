"""The three readers of linear-worker.log hold one line at a time, not the file (ASK-7562).

Measured 2026-12-23: the log was 191 MB and stall-check's read of it peaked at 1,901 MB,
22 MB when it went line by line, with the same result. The Mac ran out of memory and made
swap files until the disk was under its 5 GB floor.

Each test gives a reader a log far larger than its limit and checks both the memory peak
and the answer, so a reader that saves memory by skipping lines is red too.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import tracemalloc
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
NOW = dt.datetime(2026, 12, 11, 18, 0, tzinfo=dt.timezone.utc)
FILLER = "output of a runner that carries no time and matches no pattern\n" * 1000
FILLER_BLOCKS = 200                 # about 12 MB
LIMIT = 2 * 1024 * 1024
WARN = ("2026-12-11T17:{m:02d}:00Z WARN: ASK-{n}: the commit of the runner's edits was refused "
        "(see {log}); edits left in /tmp/ASK-{n}\n")


def _load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_") + "_mem", SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def log(tmp_path):
    path = tmp_path / "linear-worker.log"
    with open(path, "w", encoding="utf-8") as fh:
        # The first and the last rows sit on either side of the filler: both must be read.
        fh.write("🥊 linear-identity: refusing the commit\n" + WARN.format(m=1, n=8001, log=path))
        for _ in range(FILLER_BLOCKS):
            fh.write(FILLER)
        # A form feed ends a line for str.splitlines and not for open(): same answer as before.
        fh.write("tail of a page\f🥊 verify: refusing the commit\n" + WARN.format(m=2, n=8002, log=path))
        fh.write("2026-12-11T17:03:00Z run-result ASK-8001 session=none pr=none\n")
        fh.write("2026-12-11T17:04:00Z 7 issue(s) held at needs-scope: ASK-8001\n")
    assert path.stat().st_size > 5 * LIMIT
    return path


def _peak(call):
    tracemalloc.start()
    try:
        out = call()
        return out, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_stall_check_reads_line_by_line(log, tmp_path):
    mod = _load("stall-check")
    results = tmp_path / "linear-worker-results.log"
    with open(results, "w", encoding="utf-8") as fh:
        # The private file carries the worker's own result and refusal rows.
        # The console holds the same refusal text, but a build can print it
        # there, so only the private copy is read.
        fh.write("🥊 linear-identity: refusing the commit\n" + WARN.format(m=1, n=8001, log=log))
        for _ in range(FILLER_BLOCKS):
            fh.write(FILLER)
        fh.write("tail of a page\f🥊 verify: refusing the commit\n" + WARN.format(m=2, n=8002, log=log))
        fh.write("2026-12-11T17:03:00Z run-result ASK-8001 session=none pr=none\n")
    assert results.stat().st_size > 5 * LIMIT
    out, peak = _peak(lambda: mod.read_worker_outcomes(log, NOW, results))
    assert out == {"runs": 1, "pr_none": 1, "refusals": 2, "checks": {"linear-identity": 1, "verify": 1}}
    assert peak < LIMIT, f"peak {peak} bytes"


def test_cap_ladder_reads_line_by_line(log):
    mod = _load("cap-ladder")
    (causes, counts, tests), peak = _peak(lambda: mod.worker_refusal_scan(log, NOW))
    assert causes == {"ASK-8001": "linear-identity", "ASK-8002": "verify"}
    assert counts == {"ASK-8001": 1, "ASK-8002": 1} and tests is not None
    assert peak < LIMIT, f"peak {peak} bytes"


def test_daily_digest_reads_line_by_line(log, tmp_path, monkeypatch):
    mod = _load("daily-linear-digest")
    dispatch = tmp_path / "dispatch.log"
    dispatch.write_text("2026-12-11T17:05:00Z 9 issue(s) held at needs-scope: later file wins\n")
    monkeypatch.setattr(mod, "WORKER_LOG", log)
    monkeypatch.setattr(mod, "BLOCKED_SOURCES", (log, dispatch))
    (rows, error), peak = _peak(lambda: mod.blocked_today((NOW - dt.timedelta(hours=4), NOW)))
    assert error is None and rows == ["9 issue(s) held at needs-scope: later file wins"]
    assert peak < LIMIT, f"peak {peak} bytes"


def test_a_missing_log_is_still_reported_as_unread(tmp_path):
    gone = tmp_path / "gone.log"
    assert _load("cap-ladder").worker_refusal_scan(gone, NOW) == ({}, {}, None)
    assert _load("stall-check").read_worker_outcomes(gone, NOW)["runs"] == 0
