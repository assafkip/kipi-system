"""critical-stall-alarm's own stalled population reads `duplicate` as closed (ASK-7845).

Review of PR #1609: open_alert was fixed to use alert-to-linear's closed set, but
the alarm's own population (OPEN_EXCLUDE plus the Q/Q_TAIL server filters) still
counted a duplicate-state critical ticket as open. That ticket was alerted, raised
to Urgent and handed to the fleet every 15 minutes, and open_alert's fix never ran
on this path. The Linear read is replaced at read_board(); stalled(), both query
filters and main()'s no-row path are the real script, and the alert, escalation and
fleet writers are spies.
"""
from __future__ import annotations

import datetime
import importlib.util
import pathlib
import re
import sys

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"
ALARM = SCRIPTS / "critical-stall-alarm.py"
A2L = SCRIPTS / "alert-to-linear.py"
NOW = datetime.datetime(2026, 12, 23, 12, 0, tzinfo=datetime.timezone.utc)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _node(state_type):
    return {
        "id": "uuid-ASK-9999",
        "identifier": "ASK-9999",
        "title": "closed as duplicate in Linear",
        "createdAt": "2026-12-23T00:00:00Z",
        "description": "A closed ticket nobody may touch.",
        "labels": {"nodes": []},
        "state": {"type": state_type},
        "history": {"nodes": []},
        "comments": {"nodes": []},
        "attachments": {"nodes": []},
    }


def test_the_closed_definition_is_the_dedupes_definition():
    a2l = _load("a2l_stalled_state", A2L)
    csa = _load("csa_stalled_state", ALARM)
    assert tuple(csa.CLOSED_STATE_TYPES) == tuple(a2l.CLOSED_STATE_TYPES)


@pytest.mark.parametrize("state_type", ["completed", "canceled", "duplicate"])
def test_a_closed_ticket_is_not_in_the_stalled_population(state_type):
    csa = _load("csa_stalled_state", ALARM)
    assert csa.stalled([_node(state_type)], NOW) == []


@pytest.mark.parametrize("state_type", ["triage", "backlog", "unstarted", "started"])
def test_an_open_ticket_is_still_in_the_stalled_population(state_type):
    csa = _load("csa_stalled_state", ALARM)
    rows = csa.stalled([_node(state_type)], NOW)
    assert [r["id"] for r in rows] == ["ASK-9999"]
    assert rows[0]["idle_min"] == 720


@pytest.mark.parametrize("name", ["Q", "Q_TAIL"])
def test_the_board_queries_filter_the_same_closed_states(name):
    a2l = _load("a2l_stalled_state", A2L)
    csa = _load("csa_stalled_state", ALARM)
    query = getattr(csa, name)
    for state_type in a2l.CLOSED_STATE_TYPES:
        assert f'"{state_type}"' in query
    assert "duplicate" in query


@pytest.mark.parametrize("name", ["Q", "Q_TAIL"])
def test_the_generated_board_queries_close_the_filter_before_arguments(name):
    """ASK-7845: filter interpolation omitted a brace; transport stubs accepted it."""
    csa = _load("csa_stalled_state", ALARM)
    query = re.sub(r'"(?:\\.|[^"\\])*"', '""', getattr(csa, name))
    stack = []
    pairs = {"}": "{", ")": "(", "]": "["}
    for char in query:
        if char in "{([":
            stack.append(char)
        elif char in pairs:
            assert stack and stack.pop() == pairs[char], query
    assert stack == [], query


def test_a_duplicate_ticket_gets_no_alert_escalation_or_fleet_handoff(
        tmp_path, monkeypatch, capsys):
    csa = _load("csa_stalled_state", ALARM)
    calls = []
    monkeypatch.setenv("KIPI_CRITICAL_STALL_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("KIPI_CRITICAL_STALL_NOW", "2026-12-23T12:00:00Z")
    monkeypatch.setattr(csa, "critical_ids", lambda path: ["ASK-9999"])
    monkeypatch.setattr(csa, "read_board", lambda ids: [_node("duplicate")])
    monkeypatch.setattr(csa, "live_lane_ids", lambda now: set())
    monkeypatch.setattr(csa, "hand_to_fleet",
                        lambda row, lanes: calls.append(("fleet", row["id"])) or "ready")
    monkeypatch.setattr(csa, "file_alert",
                        lambda row: calls.append(("alert", row["id"])) or 0)
    monkeypatch.setattr(
        csa, "escalate",
        lambda ticket, action, source, why: calls.append((action, ticket)) or "escalated")

    assert csa.main(["--apply"]) == 0

    out = capsys.readouterr().out
    assert "STALLED" not in out
    assert "1 critical ticket(s), none idle 60+ min" in out
    assert calls == []
