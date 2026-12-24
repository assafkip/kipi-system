"""critical-stall-alarm.open_alert reads 'open' through alert-to-linear (ASK-7845).

Re-review of PR #1344: open_alert kept its own completed/canceled denylist, so a
ticket Linear holds as `duplicate` was still escalated by stall-check after the
dedupe had called it closed. The real fingerprint and state file are used; only
the Linear transport is stubbed.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
import types

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"
ALARM = SCRIPTS / "critical-stall-alarm.py"
A2L = SCRIPTS / "alert-to-linear.py"
LABEL = "critical-stall"
MESSAGE = ("critical-stall (ASK-7452): critical ticket ASK-9999 \"a stalled thing\" "
           "has had no state change, comment or linked PR for 73 min. Work it now "
           "in the session or start its fleet run.")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _open_alert(tmp_path, monkeypatch, issue):
    a2l = _load("a2l_open_alert_state", A2L)
    csa = _load("csa_open_alert_state", ALARM)
    state = tmp_path / "alert-state"
    state.mkdir()
    monkeypatch.setenv("KIPI_ALERT_STATE_DIR", str(state))
    fp = a2l.fingerprint(f"[{LABEL}] {MESSAGE}")
    (state / f"{fp}.json").write_text(json.dumps({
        "identifier": "ASK-1", "issue_id": "uuid-ask-1",
        "last_at": "2026-12-23T00:00:00Z"}))
    real_load = csa._load

    def fake_load(name, path):
        if pathlib.Path(path).name == "linear-sync.py":
            stub = types.ModuleType("linear_sync_stub")
            stub.graphql = lambda q, v=None: {"issue": issue}
            return stub
        return real_load(name, path)

    monkeypatch.setattr(csa, "_load", fake_load)
    return csa.open_alert(MESSAGE, LABEL)


def _issue(state_type):
    return {"id": "uuid-ask-1", "identifier": "ASK-1",
            "url": "https://linear.app/x/issue/ASK-1",
            "state": {"type": state_type}}


@pytest.mark.parametrize("state_type", ["completed", "canceled", "duplicate"])
def test_a_closed_held_ticket_is_not_escalated(tmp_path, monkeypatch, state_type):
    assert _open_alert(tmp_path, monkeypatch, _issue(state_type)) == ""


@pytest.mark.parametrize("state_type", ["triage", "backlog", "unstarted", "started"])
def test_an_open_held_ticket_is_escalated(tmp_path, monkeypatch, state_type):
    assert _open_alert(tmp_path, monkeypatch, _issue(state_type)) == "ASK-1"