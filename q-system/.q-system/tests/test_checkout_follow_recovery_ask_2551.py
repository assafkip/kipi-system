"""ASK-2551: checkout-follow reports recovery for the pages it delivered.

outcome() is driven directly with a stub notify script that logs every argument,
so nothing here can reach Linear. Red/green: a held state pages once, the return
to ok sends --recovered with the SAME text the page carried and the evidence; a
state that never paged sends no recovery; a failed recovery keeps the state.
"""
import importlib.util
import json
import os
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "checkout-follow.py"


@pytest.fixture
def cf(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("cf_recovery", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    calls = tmp_path / "calls.log"
    rc_file = tmp_path / "rc"
    rc_file.write_text("0")
    stub = tmp_path / "notify.sh"
    stub.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> CALLS\nexit "$(cat RC)"\n'
                    .replace("CALLS", f'"{calls}"').replace("RC", f'"{rc_file}"'))
    monkeypatch.setattr(mod, "NOTIFY", str(stub))
    monkeypatch.setattr(mod, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(mod, "log", lambda m: None)
    mod._calls = lambda: calls.read_text().splitlines() if calls.exists() else []
    mod._set_rc = lambda n: rc_file.write_text(str(n))
    return mod


TARGET = {"name": "live", "path": "/example/live", "page": True}


def test_recovery_after_a_page_names_the_same_alert_with_evidence(cf):
    cf.outcome(TARGET, "dirty", "3 files overlap")
    first = cf._calls()
    assert len(first) == 1 and not first[0].startswith("--recovered")
    cf.outcome(TARGET, "dirty", "5 files overlap")        # held: no second page
    assert len(cf._calls()) == 1
    cf.outcome(TARGET, "ok", "merged 1 commits")
    calls = cf._calls()
    assert len(calls) == 2
    assert calls[1].startswith("--recovered checkout-follow dirty for live (/example/live): 3 files overlap ")
    assert "live is ok again" in calls[1]


def test_a_state_that_never_paged_sends_no_recovery(cf):
    cf.outcome(TARGET, "busy", "an update is running")    # busy never pages
    cf.outcome(TARGET, "ok", "fast-forwarded 1 commits")
    assert cf._calls() == []


def test_recovery_is_sent_once_not_every_ok_tick(cf):
    cf.outcome(TARGET, "dirty", "x")
    cf.outcome(TARGET, "ok", "merged 1 commits")
    cf.outcome(TARGET, "ok", "merged 1 commits")
    assert sum(c.startswith("--recovered") for c in cf._calls()) == 1


def test_a_failed_recovery_keeps_the_state_so_the_next_tick_retries(cf, tmp_path):
    cf.outcome(TARGET, "dirty", "x")
    cf._set_rc(1)
    kept = cf.outcome(TARGET, "ok", "merged 1 commits")
    assert kept == "dirty"
    cf._set_rc(0)
    assert cf.outcome(TARGET, "ok", "merged 1 commits") == "ok"
    assert sum(c.startswith("--recovered") for c in cf._calls()) == 2   # 1 failed + 1 sent
    saved = json.loads((tmp_path / "state" / "live.json").read_text())
    assert saved["paged"] == [] and saved["paged_msgs"] == {}
