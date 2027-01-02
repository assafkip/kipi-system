"""linear-sync.py done refuses a learned-lesson ticket for every caller (ASK-7734).

WHY: the refusal sat in one caller, the worker's lesson_held_check.py, while
`linear-sync.py done` is the one writer of a verified no-op close. Any other
caller (a session, a script) closed a lesson on any non-empty text. The writer
now reads Linear's own title and labels and refuses, with the line that names
the three PR endings.

The fixtures are the real board records: ASK-7734's own title and labels, and
the ASK-7759 title from test_lesson_held_check.py for a non-lesson. Linear is a
stub on the module's graphql; nothing reaches the network.

REF HATCH: LINEAR_SYNC_UNDER_TEST=<path> runs these against another copy (the
pre-fix one, to see the reproducer red).
"""
import argparse
import importlib.util
import os
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SYNC = Path(os.environ.get("LINEAR_SYNC_UNDER_TEST") or HERE.parents[0] / "scripts" / "linear-sync.py")
HELD = HERE.parents[0] / "scripts" / "lesson_held_check.py"

T_7734 = ("Lesson: Batching a large ticket into about 4 big PRs instead of many small ones cut its rev... "
          "[learned-lesson:7495409e]")
L_7734 = ["owner:sana", "learned-lesson", "needs-live-check"]
T_OTHER = "Restack resolves a union-ledger conflict; pr-owner counts a conflict as not done (ASK-7759)"


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeLinear:
    def __init__(self, title, labels, stype="started"):
        self.issue = {"id": "uuid-1", "identifier": "ASK-9001", "title": title,
                      "state": {"name": "In Progress", "type": stype}, "team": {"id": "team-1"},
                      "labels": {"nodes": [{"name": n} for n in labels]}}
        self.writes = []

    def __call__(self, query, variables):
        if "issueUpdate" in query or "commentCreate" in query:
            self.writes.append(query.split("(")[0].strip())
            key = "issueUpdate" if "issueUpdate" in query else "commentCreate"
            return {key: {"success": True}}
        if "team(" in query:
            return {"team": {"states": {"nodes": [{"id": "s-done", "type": "completed", "name": "Done", "position": 1}]}}}
        return {"issue": self.issue}


def _done(tmp_path, monkeypatch, title, labels, stype="started"):
    mod = _load(SYNC, "linear_sync_under_test")
    fake = FakeLinear(title, labels, stype)
    monkeypatch.setattr(mod, "graphql", fake)
    ev = tmp_path / "ev.txt"
    ev.write_text("won't-fix: already held by test_alert_to_linear.py, nothing to build.")
    rc = mod.cmd_done(argparse.Namespace(issue="ASK-9001", evidence_file=str(ev), agent="test"))
    return rc, fake.writes


@pytest.mark.parametrize("title,labels", [
    (T_7734, L_7734),                              # the real record: title mark and label
    (T_7734, ["owner:sana"]),                      # label lost, title keeps the key
    ("Lesson: a truncated title", L_7734),         # key cut off, label holds
    (T_7734.upper(), ["owner:sana"]),              # case is not a way out, title
    ("Lesson: a truncated title", ["Learned-Lesson "]),  # nor in the label
])
def test_a_lesson_never_closes_for_any_caller(tmp_path, monkeypatch, capsys, title, labels):
    rc, writes = _done(tmp_path, monkeypatch, title, labels)
    assert rc != 0
    assert writes == [], "nothing is written: no comment, no move"
    err = capsys.readouterr().err
    assert "ASK-9001: .sana-already-done refused, a learned-lesson ticket never closes" in err, err
    for words in ("Open one small PR", "(1) build:", "(2) held:", "(3) refused:", "prose_accepted: <date>"):
        assert words in err, words


def test_a_lesson_already_done_still_refuses(tmp_path, monkeypatch, capsys):
    rc, writes = _done(tmp_path, monkeypatch, T_7734, L_7734, stype="completed")
    assert rc != 0 and writes == []


def test_a_non_lesson_still_closes(tmp_path, monkeypatch, capsys):
    rc, writes = _done(tmp_path, monkeypatch, T_OTHER, ["owner:sana"])
    assert rc == 0, capsys.readouterr()
    assert writes == ["mutation", "mutation"], writes  # the evidence comment, then the move


def test_the_writer_and_the_worker_check_say_the_same_line():
    assert _load(SYNC, "linear_sync_line").LESSON_ENDINGS == _load(HELD, "lesson_held_line").ENDINGS
