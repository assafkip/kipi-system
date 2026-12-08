"""linear-sync.py close / reopen: the reversible verdict close (ASK-6627).

The ASK-6627 verdict review judged every open owner:sana ticket against its code. Spillover
tickets close through spillover-linear-check.py; every other ticket closes through this verb.
What it must never do: close work in flight, close a protected ticket, or close silently.

NO NETWORK. The module's `graphql` is replaced by a fake board, so every Linear call is
recorded here and none leaves the machine.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"


def load(name="ls_close_test"):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / "linear-sync.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


STATES = [
    {"id": "st-backlog", "type": "backlog", "position": 0},
    {"id": "st-todo", "type": "unstarted", "position": 1},
    {"id": "st-doing", "type": "started", "position": 2},
    {"id": "st-done", "type": "completed", "position": 3},
    {"id": "st-cancel", "type": "canceled", "position": 4},
]


class Board:
    """One issue; answers the read, records every mutation in order."""

    def __init__(self, state="backlog", labels=(), comment_ok=True, update_ok=True):
        self.state, self.labels = state, list(labels)
        self.comment_ok, self.update_ok = comment_ok, update_ok
        self.calls = []

    def __call__(self, query, variables):
        if "issueUpdate" in query:
            self.calls.append(("update", variables["input"]["stateId"]))
            if self.update_ok:
                self.state = next(s["type"] for s in STATES if s["id"] == variables["input"]["stateId"])
            return {"issueUpdate": {"success": self.update_ok}}
        if "commentCreate" in query:
            self.calls.append(("comment", variables["input"]["body"]))
            return {"commentCreate": {"success": self.comment_ok}}
        return {"issue": {"id": "uuid-1", "identifier": "ASK-1",
                          "state": {"type": self.state, "name": self.state},
                          "team": {"id": "team-1", "states": {"nodes": STATES}},
                          "labels": {"nodes": [{"name": n} for n in self.labels]}}}


@pytest.fixture
def ls(monkeypatch):
    mod = load()
    return mod


def _close(ls, monkeypatch, board, apply=True):
    monkeypatch.setattr(ls, "graphql", board)
    return ls.cmd_close(types.SimpleNamespace(issue="ASK-1", reason="gone: the script was deleted in abc123",
                                              source="the ASK-6627 verdict review", apply=apply))


def _reopen(ls, monkeypatch, board, apply=True):
    monkeypatch.setattr(ls, "graphql", board)
    return ls.cmd_reopen(types.SimpleNamespace(issue="ASK-1", reason="", apply=apply))


def test_close_comments_first_then_cancels(ls, monkeypatch):
    b = Board()
    assert _close(ls, monkeypatch, b) == ls.EXIT_OK
    assert [c[0] for c in b.calls] == ["comment", "update"]
    assert b.calls[1][1] == "st-cancel"
    body = b.calls[0][1]
    assert "gone: the script was deleted" in body and "reopen ASK-1" in body
    assert ls.VERDICT_CLOSE_MARKER in body


def test_close_is_dry_without_apply(ls, monkeypatch):
    b = Board()
    assert _close(ls, monkeypatch, b, apply=False) == ls.EXIT_OK
    assert b.calls == []


@pytest.mark.parametrize("state", ["started"])
def test_close_refuses_work_in_flight(ls, monkeypatch, state):
    b = Board(state=state)
    assert _close(ls, monkeypatch, b) == ls.EXIT_REFUSED
    assert b.calls == []


@pytest.mark.parametrize("label", ["frozen", "security", "data-loss", "ready"])
def test_close_refuses_protected_labels(ls, monkeypatch, label):
    b = Board(labels=["owner:sana", label])
    assert _close(ls, monkeypatch, b) == ls.EXIT_REFUSED
    assert b.calls == []


def test_close_of_a_closed_issue_is_a_noop(ls, monkeypatch):
    b = Board(state="completed")
    assert _close(ls, monkeypatch, b) == ls.EXIT_NOOP
    assert b.calls == []


def test_no_comment_means_no_close(ls, monkeypatch):
    """A close whose reason did not land would be silent: the state change is refused."""
    b = Board(comment_ok=False)
    assert _close(ls, monkeypatch, b) == ls.EXIT_USAGE
    assert [c[0] for c in b.calls] == ["comment"]
    assert b.state == "backlog"


def test_reopen_returns_to_backlog_not_todo(ls, monkeypatch):
    b = Board(state="canceled")
    assert _reopen(ls, monkeypatch, b) == ls.EXIT_OK
    assert ("update", "st-backlog") in b.calls and b.state == "backlog"


def test_reopen_never_moves_an_open_issue(ls, monkeypatch):
    b = Board(state="started")
    assert _reopen(ls, monkeypatch, b) == ls.EXIT_NOOP
    assert b.calls == []


def test_close_then_reopen_round_trip(ls, monkeypatch):
    b = Board()
    assert _close(ls, monkeypatch, b) == ls.EXIT_OK and b.state == "canceled"
    assert _reopen(ls, monkeypatch, b) == ls.EXIT_OK and b.state == "backlog"
