"""linear-sync.py back-in-progress: a Done ticket with open PRs that hold work.

NO NETWORK, NO REAL LOCK. `graphql` is a fake board that records every write, and
KIPI_LOCK_DIR points the per-issue lock at tmp_path.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"
STATES = [
    {"id": "st-backlog", "type": "backlog", "name": "Backlog", "position": 0},
    {"id": "st-doing", "type": "started", "name": "In Progress", "position": 1},
    {"id": "st-done", "type": "completed", "name": "Done", "position": 2},
    {"id": "st-cancel", "type": "canceled", "name": "Canceled", "position": 3},
]
LOOK = "**sana** · 2026-12-24 10:00 UTC\n\nVerified with no repo change: the evidence holds"


def comment(*prs):
    numbers = ", ".join(f"#{pr}" for pr in prs)
    return (f"Back to In Progress: PR {numbers} still open. Merging would change main, "
            "and Linear sets a ticket to Done when any pull request that names it merges.\n"
            "Look at each one: when main already has the same result from later work, close "
            "that PR with the reason. Otherwise finish it. Then Done holds.")


def at(body, created):
    return {"body": body, "createdAt": created}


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
            self.comments.append(at(body, "2026-12-24T12:00:00Z"))
            return {"commentCreate": {"success": True, "comment": {"id": "c1"}}}
        if "comments(" in query:
            if not self.comments_ok:
                raise self.mod.LinearAPIError("comments unavailable")
            return {"issue": {"comments": {"nodes": list(self.comments)}}}
        name = next(s["name"] for s in STATES if s["type"] == self.state)
        return {"issue": {"id": "uuid-1", "identifier": "ASK-1",
                          "state": {"type": self.state, "name": name},
                          "team": {"id": "team-1", "states": {"nodes": STATES}},
                          "labels": {"nodes": []}}}


@pytest.fixture
def ls(monkeypatch, tmp_path):
    monkeypatch.setenv("KIPI_LOCK_DIR", str(tmp_path / "locks"))
    return load()


def run(ls, monkeypatch, board, prs=(912,)):
    board.mod = ls
    monkeypatch.setattr(ls, "graphql", board)
    if isinstance(prs, int):
        prs = [prs]
    return ls.cmd_back_in_progress(
        types.SimpleNamespace(issue="ASK-1", pr=list(prs), agent="sana"))


def kinds(board):
    return [call[0] for call in board.calls]


def bodies(board):
    return [c["body"] for c in board.comments]


def test_two_prs_give_one_comment_that_names_both(ls, monkeypatch):
    board = Board()
    assert run(ls, monkeypatch, board, (1570, 1571)) == ls.EXIT_OK
    assert kinds(board) == ["update", "comment"]
    assert board.calls[0][1] == "st-doing"
    assert board.calls[1][1] == comment(1570, 1571)
    assert board.state == "started"


def test_second_pass_writes_no_comment_and_a_new_pr_writes_one(ls, monkeypatch):
    board = Board()
    assert run(ls, monkeypatch, board, (1570, 1571)) == ls.EXIT_OK
    board.state = "completed"  # another PR naming the ticket merged
    assert run(ls, monkeypatch, board, (1570, 1571)) == ls.EXIT_OK
    assert kinds(board) == ["update", "comment", "update"]
    assert bodies(board) == [comment(1570, 1571)]
    board.state = "completed"
    assert run(ls, monkeypatch, board, (1570, 1571, 1626)) == ls.EXIT_OK
    assert kinds(board) == ["update", "comment", "update", "update", "comment"]
    assert bodies(board) == [comment(1570, 1571), comment(1570, 1571, 1626)]
    assert board.state == "started"


def test_look_mark_after_the_put_back_is_the_end(ls, monkeypatch):
    board = Board(comments=[
        at(comment(912, 1570), "2026-12-24T10:00:00Z"),
        at(LOOK, "2026-12-24T11:00:00Z"),
    ])
    assert run(ls, monkeypatch, board, (912, 1570)) == ls.EXIT_LOOKED
    assert board.calls == []
    assert board.state == "completed"


def test_look_mark_before_the_put_back_does_not_count(ls, monkeypatch):
    board = Board(comments=[
        at(LOOK, "2026-12-24T10:00:00Z"),
        at(comment(912, 1570), "2026-12-24T11:00:00Z"),
    ])
    assert run(ls, monkeypatch, board, (912, 1570)) == ls.EXIT_OK
    assert kinds(board) == ["update"]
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
    assert bodies(board) == [comment(912)]