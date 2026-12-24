"""linear-sync.py back-in-progress: a Done ticket with an open PR that holds work.

NO NETWORK, NO REAL LOCK. `graphql` is a fake board that records every write, and
KIPI_LOCK_DIR points the per-issue lock at tmp_path.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"
COMMENT = ("Back to In Progress: PR #912 is still open and holds work that main does not have. "
           "Linear sets a ticket to Done when any pull request that names it merges. "
           "Merge or close PR #912 first; then Done holds.")
STATES = [
    {"id": "st-backlog", "type": "backlog", "name": "Backlog", "position": 0},
    {"id": "st-doing", "type": "started", "name": "In Progress", "position": 1},
    {"id": "st-done", "type": "completed", "name": "Done", "position": 2},
    {"id": "st-cancel", "type": "canceled", "name": "Canceled", "position": 3},
]


def load(name="ls_back_in_progress_test"):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / "linear-sync.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class Board:
    """One issue. Reads answer the current state; writes are recorded in order."""

    def __init__(self, state="completed", comments=(), update_ok=True, comments_ok=True):
        self.state = state
        self.comments = list(comments)
        self.update_ok = update_ok
        self.comments_ok = comments_ok
        self.calls = []
        self.mod = None

    def __call__(self, query, variables):
        if "issueUpdate" in query:
            self.calls.append(("update", variables["input"]["stateId"]))
            if self.update_ok:
                self.state = next(s["type"] for s in STATES
                                  if s["id"] == variables["input"]["stateId"])
            return {"issueUpdate": {"success": self.update_ok}}
        if "commentCreate" in query:
            body = variables["input"]["body"]
            self.calls.append(("comment", body))
            self.comments.append(body)
            return {"commentCreate": {"success": True, "comment": {"id": "c1"}}}
        if "comments(" in query:
            if not self.comments_ok:
                raise self.mod.LinearAPIError("comments unavailable")
            return {"issue": {"comments": {"nodes": [
                {"body": body} for body in self.comments]}}}
        name = next(s["name"] for s in STATES if s["type"] == self.state)
        return {"issue": {"id": "uuid-1", "identifier": "ASK-1",
                          "state": {"type": self.state, "name": name},
                          "team": {"id": "team-1", "states": {"nodes": STATES}},
                          "labels": {"nodes": []}}}


@pytest.fixture
def ls(monkeypatch, tmp_path):
    monkeypatch.setenv("KIPI_LOCK_DIR", str(tmp_path / "locks"))
    return load()


def run(ls, monkeypatch, board, pr=912):
    board.mod = ls
    monkeypatch.setattr(ls, "graphql", board)
    return ls.cmd_back_in_progress(
        types.SimpleNamespace(issue="ASK-1", pr=pr, agent="sana"))


def kinds(board):
    return [call[0] for call in board.calls]


def test_completed_moves_to_in_progress_and_comments_once(ls, monkeypatch):
    board = Board()
    assert run(ls, monkeypatch, board) == ls.EXIT_OK
    assert kinds(board) == ["update", "comment"]
    assert board.calls[0][1] == "st-doing"
    assert board.calls[1][1] == COMMENT
    assert board.state == "started"


def test_second_time_moves_again_without_a_second_comment(ls, monkeypatch):
    board = Board()
    assert run(ls, monkeypatch, board) == ls.EXIT_OK
    board.state = "completed"  # another PR naming the ticket merged
    assert run(ls, monkeypatch, board) == ls.EXIT_OK
    assert kinds(board) == ["update", "comment", "update"]
    assert board.comments == [COMMENT]
    assert board.state == "started"


@pytest.mark.parametrize("state", ["started", "canceled"])
def test_other_states_write_nothing(ls, monkeypatch, state):
    board = Board(state=state)
    assert run(ls, monkeypatch, board) == ls.EXIT_OK
    assert board.calls == []


def test_refused_state_update_exits_nonzero_and_writes_no_comment(ls, monkeypatch):
    board = Board(update_ok=False)
    assert run(ls, monkeypatch, board) != ls.EXIT_OK
    assert kinds(board) == ["update"]
    assert board.comments == []


def test_unreadable_comments_still_moves_and_writes_the_comment(ls, monkeypatch):
    board = Board(comments_ok=False)
    assert run(ls, monkeypatch, board) == ls.EXIT_OK
    assert kinds(board) == ["update", "comment"]
    assert board.comments == [COMMENT]