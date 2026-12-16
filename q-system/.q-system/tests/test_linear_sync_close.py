"""linear-sync.py close / reopen: the reversible verdict close (ASK-6627).

The ASK-6627 verdict review judged every open owner:sana ticket against its code. Spillover
tickets close through spillover-linear-check.py; every other ticket closes through this verb.
What it must never do: close work in flight (by state, label or open PR), close silently,
leave a comment that lies about the state, or undo another writer's cancel.

NO NETWORK, NO REAL LOCK. The module's `graphql` is replaced by a fake board that records
every call in order, and KIPI_LOCK_DIR points the per-issue lock at tmp_path.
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
    {"id": "st-backlog", "type": "backlog", "name": "Backlog", "position": 0},
    {"id": "st-todo", "type": "unstarted", "name": "Todo", "position": 1},
    {"id": "st-doing", "type": "started", "name": "In Progress", "position": 2},
    {"id": "st-done", "type": "completed", "name": "Done", "position": 3},
    {"id": "st-dup", "type": "canceled", "name": "Duplicate", "position": 4},
    {"id": "st-cancel", "type": "canceled", "name": "Canceled", "position": 5},
]
VERDICT = "<!-- kipi-verdict-close -->"


class Board:
    """One issue; answers every read, records every mutation in order."""

    def __init__(self, state="backlog", labels=(), comment_ok=True, update_ok=True, prs=(),
                 pr_error=False, comments=(), moves_after_comment=None, reopen_comment_ok=True):
        self.state, self.labels = state, list(labels)
        self.comment_ok, self.update_ok, self.reopen_comment_ok = comment_ok, update_ok, reopen_comment_ok
        self.prs, self.pr_error = list(prs), pr_error
        self.comments = list(comments)
        self.moves_after_comment = moves_after_comment
        self.calls = []

    def __call__(self, query, variables):
        if "issueUpdate" in query:
            self.calls.append(("update", variables["input"]["stateId"]))
            if self.update_ok:
                self.state = next(s["type"] for s in STATES if s["id"] == variables["input"]["stateId"])
            return {"issueUpdate": {"success": self.update_ok}}
        if "commentCreate" in query:
            body = variables["input"]["body"]
            self.calls.append(("comment", body))
            ok = self.reopen_comment_ok if body.startswith("Reopened") else self.comment_ok
            if ok:
                self.comments.append(body)
            if self.moves_after_comment:
                self.state, self.moves_after_comment = self.moves_after_comment, None
            return {"commentCreate": {"success": ok}}
        if "attachments" in query:
            if self.pr_error:
                raise self.mod.LinearAPIError("boom")
            return {"issue": {"attachments": {"nodes": [
                {"url": u, "metadata": {"status": "open", "branch": "b"}} for u in self.prs]}}}
        if "comments(" in query:
            return {"issue": {"comments": {"nodes": [{"body": b} for b in self.comments]}}}
        return {"issue": {"id": "uuid-1", "identifier": "ASK-1",
                          "state": {"type": self.state, "name": self.state},
                          "team": {"id": "team-1", "states": {"nodes": STATES}},
                          "labels": {"nodes": [{"name": n} for n in self.labels]}}}


@pytest.fixture
def ls(monkeypatch, tmp_path):
    monkeypatch.setenv("KIPI_LOCK_DIR", str(tmp_path / "locks"))
    return load()


def _run(ls, monkeypatch, board, verb="close", apply=True, reason="gone: the script was deleted in abc123"):
    board.mod = ls
    monkeypatch.setattr(ls, "graphql", board)
    if verb == "close":
        return ls.cmd_close(types.SimpleNamespace(issue="ASK-1", reason=reason,
                                                  source="the ASK-6627 verdict review", apply=apply))
    return ls.cmd_reopen(types.SimpleNamespace(issue="ASK-1", reason="", apply=apply))


def kinds(board):
    return [c[0] for c in board.calls]


def test_close_comments_first_then_cancels_into_canceled_not_duplicate(ls, monkeypatch):
    b = Board()
    assert _run(ls, monkeypatch, b) == ls.EXIT_OK
    assert kinds(b) == ["comment", "update"]
    assert b.calls[1][1] == "st-cancel", "a Duplicate state sorted first must not take the close"
    body = b.calls[0][1]
    assert "gone: the script was deleted" in body and "reopen ASK-1" in body
    assert VERDICT in body and ls.ROUTE_CLOSE_RECORD in body


def test_close_is_dry_without_apply(ls, monkeypatch):
    b = Board()
    assert _run(ls, monkeypatch, b, apply=False) == ls.EXIT_OK
    assert b.calls == []


def test_close_refuses_work_in_flight(ls, monkeypatch):
    b = Board(state="started")
    assert _run(ls, monkeypatch, b) == ls.EXIT_REFUSED
    assert b.calls == []


def test_close_refuses_an_open_pr(ls, monkeypatch):
    b = Board(prs=["https://github.com/o/r/pull/7"])
    assert _run(ls, monkeypatch, b) == ls.EXIT_REFUSED
    assert b.calls == []


def test_close_holds_when_its_prs_cannot_be_read(ls, monkeypatch):
    b = Board(pr_error=True)
    assert _run(ls, monkeypatch, b) == ls.EXIT_USAGE
    assert b.calls == []


@pytest.mark.parametrize("label", ["frozen", "security", "data-loss", "ready"])
def test_close_refuses_protected_labels(ls, monkeypatch, label):
    b = Board(labels=["owner:sana", label])
    assert _run(ls, monkeypatch, b) == ls.EXIT_REFUSED
    assert b.calls == []


def test_close_of_a_closed_issue_is_a_noop(ls, monkeypatch):
    b = Board(state="completed")
    assert _run(ls, monkeypatch, b) == ls.EXIT_NOOP
    assert b.calls == []


def test_an_empty_reason_is_refused(ls, monkeypatch):
    b = Board()
    assert _run(ls, monkeypatch, b, reason="   ") == ls.EXIT_USAGE
    assert b.calls == []


def test_no_comment_means_no_close(ls, monkeypatch):
    b = Board(comment_ok=False)
    assert _run(ls, monkeypatch, b) == ls.EXIT_USAGE
    assert kinds(b) == ["comment"] and b.state == "backlog"


def test_a_ticket_picked_up_during_the_close_is_not_canceled(ls, monkeypatch):
    """The re-read after the comment: work that started in the window is left alone, and a
    follow-up keeps the close comment true."""
    b = Board(moves_after_comment="started")
    assert _run(ls, monkeypatch, b) == ls.EXIT_REFUSED
    assert "update" not in kinds(b) and b.state == "started"
    assert b.calls[-1][0] == "comment" and b.calls[-1][1].startswith("Not closed after all")


def test_a_failed_cancel_leaves_a_true_follow_up(ls, monkeypatch):
    b = Board(update_ok=False)
    assert _run(ls, monkeypatch, b) == ls.EXIT_USAGE
    assert kinds(b) == ["comment", "update", "comment"]
    assert b.calls[-1][1].startswith("Not closed after all") and b.state == "backlog"


def test_a_lock_that_cannot_be_made_refuses(ls, monkeypatch, tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setenv("KIPI_LOCK_DIR", str(blocker))
    b = Board()
    assert _run(ls, monkeypatch, b) == ls.EXIT_USAGE
    assert b.calls == []


def test_reopen_returns_a_verdict_close_to_backlog(ls, monkeypatch):
    b = Board(state="canceled", comments=[f"Closing...\n{VERDICT}"])
    assert _run(ls, monkeypatch, b, verb="reopen") == ls.EXIT_OK
    assert ("update", "st-backlog") in b.calls and b.state == "backlog"


def test_reopen_leaves_another_writers_cancel_alone(ls, monkeypatch):
    b = Board(state="canceled", comments=["canceled by a human, on purpose"])
    assert _run(ls, monkeypatch, b, verb="reopen") == ls.EXIT_NOOP
    assert b.calls == []


def test_reopen_never_moves_an_open_issue(ls, monkeypatch):
    b = Board(state="started", comments=[VERDICT])
    assert _run(ls, monkeypatch, b, verb="reopen") == ls.EXIT_NOOP
    assert b.calls == []


def test_reopen_without_its_comment_is_not_reported_done(ls, monkeypatch):
    b = Board(state="canceled", comments=[VERDICT], reopen_comment_ok=False)
    assert _run(ls, monkeypatch, b, verb="reopen") == ls.EXIT_USAGE
    assert b.state == "backlog"


def test_close_then_reopen_round_trip(ls, monkeypatch):
    b = Board()
    assert _run(ls, monkeypatch, b) == ls.EXIT_OK and b.state == "canceled"
    assert _run(ls, monkeypatch, b, verb="reopen") == ls.EXIT_OK and b.state == "backlog"


def test_the_route_record_is_what_route_decide_reads(ls):
    """The record must match linear-route-decide.py's RECORD_RE, or a reopened verdict
    close is re-canceled the same night (PR #1032 review)."""
    rd = load_route()
    assert rd.RECORD_RE.search(ls.ROUTE_CLOSE_RECORD).group(1) == "CLOSE"


def load_route():
    spec = importlib.util.spec_from_file_location("lrd_close_test", SCRIPTS / "linear-route-decide.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["lrd_close_test"] = mod
    spec.loader.exec_module(mod)
    return mod
