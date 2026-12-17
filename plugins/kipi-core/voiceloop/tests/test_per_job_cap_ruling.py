"""RULE-2026-12-16-KEEPCAP: the per-job critic cap stays. Its size may change; it may not go.

Founder, 2026-12-16, verbatim, asked whether the 400-a-day per-job cap should exist after
RULE-2026-12-04-A removed the fleet-wide one: "It should exist. Yes" (ASK-7279).

why this file: RULE-2026-12-04-A set FLEET_DEFAULT = None, and the next reader of that line
could take "no cap" as the house style and do the same to PER_JOB_DEFAULT. The range test in
test_model_gate.py pins today's number, which the ruling does not; this file pins only that a
finite, positive per-job cap is on by default and that check() enforces it.
Every ledger and alert sink here is a temp path.
"""
import datetime as dt
import json
import os
import sys

import pytest

PKG = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PKG)

from voiceloop import model_gate  # noqa: E402

RULING = "It should exist. Yes"
AFTER_ENFORCE = dt.datetime(2026, 12, 16, 12, tzinfo=dt.timezone.utc)


@pytest.fixture
def gate(tmp_path, monkeypatch):
    stub = tmp_path / "notify.sh"
    stub.write_text("#!/bin/bash\nexit 0\n")
    for k in ("KIPI_MODEL_GATE_MODE", "KIPI_MODEL_GATE_PER_JOB", "KIPI_MODEL_GATE_FLEET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("KIPI_MODEL_GATE_DIR", str(tmp_path / "gate"))
    monkeypatch.setenv("KIPI_MODEL_GATE_MARKER_DIR", str(tmp_path))
    monkeypatch.setenv("KIPI_NOTIFY", str(stub))
    return tmp_path / "gate"


def test_the_per_job_default_exists_and_is_a_positive_count():
    # RULE-2026-12-16-KEEPCAP, founder: "It should exist. Yes".
    assert hasattr(model_gate, "PER_JOB_DEFAULT"), RULING
    cap = model_gate.PER_JOB_DEFAULT
    # bool is an int subclass; True would be a cap of 1 by accident, not by ruling.
    assert isinstance(cap, int) and not isinstance(cap, bool), (RULING, cap)
    assert cap > 0, (RULING, cap)


def test_with_no_env_override_a_job_is_refused_at_the_default(gate):
    # The constant alone is not the cap: a check() that skipped per_job when it is unset
    # would keep the number and drop the bound. Seed the day's ledger at the default, then
    # the next call from that job must be refused, with nothing set in the environment.
    assert "KIPI_MODEL_GATE_PER_JOB" not in os.environ
    cap = model_gate.PER_JOB_DEFAULT
    gate.mkdir(parents=True)
    rows = [{"kind": "call", "job": "critic.judge()", "item": None, "ts": "t"}] * cap
    (gate / "2026-12-16.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    row = model_gate.check("critic.judge()", now=AFTER_ENFORCE)
    assert row["mode"] == "enforce"
    assert row["admit"] is False, (RULING, row)
    assert row["reason"] == f"job critic.judge() at {cap}/{cap} calls today"
    # Bounded per job, not fleet-wide: another job still runs (RULE-2026-12-04-A).
    assert model_gate.check("other.job", now=AFTER_ENFORCE)["admit"] is True
