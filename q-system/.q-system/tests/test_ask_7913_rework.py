"""ASK-7913 rework: the quiet clock fails closed, lesson paths survive instance
sync, and the design notes name controls that exist.

The quiet case is the review reproducer: a ticket the fleet ran once, started
again by someone else 25h ago, with the Linear updatedAt read failing. Before
the fix the old fleet row plus a day of age turned the failed read into exactly
STARTED_ABANDONED_QUIET_HOURS and started_hold_reason released the ticket.

RED-FIRST against the pre-fix scripts:
- the 25h quiet case returns "" instead of the read failure;
- the lesson path case finds "this ticket's repo" in linear-sync.py;
- the design-note case finds MAX_CONCURRENT and a removed WIP ceiling.

REF HATCH: LINEAR_SYNC_UNDER_TEST=<path> runs the Python cases against another
copy of linear-sync.py (the unfixed one, to see the reproducer red).
"""
import importlib.util
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
SYNC = Path(os.environ.get("LINEAR_SYNC_UNDER_TEST") or SCRIPTS / "linear-sync.py")
NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _iso(at):
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.mark.parametrize("age", [23, 25])
def test_an_unreadable_updated_at_holds_a_fleet_run_tickets_later_start(tmp_path, monkeypatch, age):
    ls = _load(SYNC, f"linear_sync_ask7913_{age}")
    lanes = tmp_path / "lanes"
    lanes.mkdir()
    monkeypatch.setenv("KIPI_LANES_DIR", str(lanes))
    state = tmp_path / "state"
    (state / "worktrees").mkdir(parents=True)
    (state / "linear-worker-attempts.json").write_text(json.dumps({"ASK-1": {"rounds": 1}}))
    (state / "dispatch.log").write_text("")

    def graphql(query, variables):
        if query == ls.ISSUE_UPDATED_Q:
            raise RuntimeError("temporary Linear read failure")
        if query == ls.ISSUE_PRS_Q:
            return {"issue": {"attachments": {"nodes": []}}}
        raise AssertionError(query)

    monkeypatch.setattr(ls, "graphql", graphql)
    issue = {"id": "ASK-1", "identifier": "ASK-1", "state": {"type": "started"},
             "startedAt": _iso(NOW - timedelta(hours=age))}
    got = ls.started_hold_reason(issue, NOW, str(state))
    assert "could not be read" in got, got


def test_the_lesson_ending_keeps_the_instance_lesson_path():
    sync = _load(SYNC, "linear_sync_lesson_path")
    held = _load(SCRIPTS / "lesson_held_check.py", "lesson_held_path")
    path = "q-system/lessons/ of kipi-system, or docs/lessons/ of any other repo"
    assert path in sync.LESSON_ENDINGS
    assert path in held.ENDINGS
    assert sync.LESSON_ENDINGS == held.ENDINGS


def test_the_design_notes_name_controls_that_exist():
    ci = (SCRIPTS / "ci-redrive.py").read_text()
    sync = (SCRIPTS / "linear-sync.py").read_text()
    assert "MAX_CONCURRENT" not in ci
    assert "the WIP ceiling and the lanes" not in sync
    assert "the lane count" in ci
    assert "memory, disk and the lanes" in sync
