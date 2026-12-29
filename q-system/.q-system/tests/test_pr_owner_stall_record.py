#!/usr/bin/env python3
"""An aged PR pr-owner acts on is an action in stall-check's ledger (ASK-8115)."""

from __future__ import annotations

import importlib.util
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "scripts"
SUBJECT = Path(os.environ.get("KIPI_PR_OWNER_PATH") or SCRIPTS / "pr-owner.py")
ITEM = "assafkip/kipi-system#1514"
HEAD = "a" * 40
BASE_TIP = "b" * 40


@pytest.fixture(autouse=True)
def no_pause_of_this_mac(tmp_path, monkeypatch):
    """pr-owner.py asks for the pause file under HOME, and this Mac has a real one (ASK-3829)."""
    monkeypatch.setenv("HOME", str(tmp_path))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_aged_pr_action_is_recorded_and_clears_stall_check(tmp_path, monkeypatch, capsys):
    now_text = "2026-12-25T12:00:00Z"
    now = int(datetime.fromisoformat(now_text.replace("Z", "+00:00")).timestamp())
    monkeypatch.setenv("KIPI_PR_OWNER_STATE", str(tmp_path / "pr-owner-state.json"))
    monkeypatch.setenv("KIPI_STALL_CHECK_STATE", str(tmp_path / "stall-state"))
    monkeypatch.setenv("KIPI_PR_OWNER_NOW", str(now))
    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", now_text)

    po = _load("pr_owner_for_stall_record", SUBJECT)
    sc = _load("stall_check_for_pr_owner_record", SCRIPTS / "stall-check.py")
    real_run = po.run
    recorded = []

    def fake_run(argv, timeout=120, env=None, cwd=None):
        argv = [str(a) for a in argv]
        if len(argv) > 2 and argv[1].endswith("stall-check.py") and argv[2] == "record":
            recorded.append(argv)
            return real_run(argv, timeout=timeout, env=env, cwd=cwd)
        return 1, "", "unexpected subprocess: " + " ".join(argv)

    monkeypatch.setattr(po, "run", fake_run)
    monkeypatch.setattr(po, "run_logged", lambda *a, **k: (0, ""))
    monkeypatch.setattr(po, "read_ticket", lambda ident: None)

    old = now - 49 * 3600
    pr = {
        "slug": "assafkip/kipi-system", "repo": "kipi-system",
        "path": str(tmp_path), "number": 1514, "title": "aged fixture",
        "url": "https://github.com/assafkip/kipi-system/pull/1514",
        "branch": "feat/aged-fixture", "head": "a" * 40, "base": "main",
        "created": old, "pushed": old, "draft": False, "mergeable": "MERGEABLE",
        "merge_state": "CLEAN", "ci": "green", "ci_names": [],
        "touches_ledger": False, "provenance": "same-repo",
        "reviewer": ("unreviewed", ""), "ladder": "",
    }
    decision = po.decide(pr, now, {}, lambda ident: None, 1)
    assert decision["action"] == "review", decision
    ok, what, _write = po.act(pr, decision, {}, now)
    assert ok, what
    assert "stall-check record failed" not in capsys.readouterr().err

    assert len(recorded) == 1, recorded
    argv = recorded[0]
    assert argv[argv.index("--item") + 1] == ITEM, argv
    row = sc.read_actions().get(ITEM)
    assert row and row["action"] == "review", row
    assert row["consumer"] == sc.CONSUMER_PR, row

    merged = [{"createdAt": _iso(now - 10 * 3600),
               "mergedAt": _iso(now - 9 * 3600)} for _ in range(3)]
    opened = [{"number": 1514, "createdAt": _iso(old), "headRefName": "feat/aged-fixture",
               "mergeable": "MERGEABLE", "isDraft": False,
               "commits": [{"committedDate": _iso(old)}]}]
    stalled, bars = sc.decide({"assafkip/kipi-system": (merged, opened)},
                              [], sc.read_actions(), sc._now(), {})
    assert bars["assafkip/kipi-system"] == 1.0, bars
    assert ITEM not in {r["item"] for r in stalled}, stalled

    recorded.clear()
    ok_wait, _what, _write = po.act(pr, {"action": "wait", "reason": "no write"}, {}, now)
    assert ok_wait
    assert recorded == [], recorded


def _clock(tmp_path, monkeypatch, now):
    monkeypatch.setenv("KIPI_PR_OWNER_STATE", str(tmp_path / "pr-owner-state.json"))
    monkeypatch.setenv("KIPI_STALL_CHECK_STATE", str(tmp_path / "stall-state"))
    monkeypatch.setenv("KIPI_PR_OWNER_NOW", str(now))
    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", _iso(now))


def _sync_pr(tmp_path):
    return {
        "slug": "assafkip/kipi-system", "repo": "kipi-system",
        "path": str(tmp_path), "number": 1514, "title": "red skeleton carry",
        "url": "https://github.com/assafkip/kipi-system/pull/1514",
        "branch": "kipi-sync/main", "head": HEAD, "base": "main",
    }


def test_deduped_sync_red_does_not_refresh_stall_ledger(tmp_path, monkeypatch):
    now = int(datetime.fromisoformat("2026-12-25T00:00:00+00:00").timestamp())
    _clock(tmp_path, monkeypatch, now)
    po = _load("pr_owner_for_sync_noop", SUBJECT)
    real_run = po.run
    alerts = []

    def fake_run(argv, timeout=120, env=None, cwd=None):
        argv = [str(a) for a in argv]
        if len(argv) > 2 and argv[1].endswith("stall-check.py") and argv[2] == "record":
            return real_run(argv, timeout=timeout, env=env, cwd=cwd)
        if len(argv) > 1 and argv[1].endswith("slack-notify.sh"):
            alerts.append(argv)
            return 0, "alert-to-linear: filed ASK-9001", ""
        return 1, "", "unexpected subprocess: " + " ".join(argv)

    monkeypatch.setattr(po, "run", fake_run)
    pr = _sync_pr(tmp_path)
    state = {}
    decision = {"action": "sync-red", "reason": "the carried skeleton is red"}
    for hour in range(11):
        monkeypatch.setenv("KIPI_STALL_CHECK_NOW", _iso(now + hour * 3600))
        ok, what, _write = po.act(pr, decision, state, now + hour * 3600)
        assert ok, what

    sc = _load("stall_check_for_sync_noop", SCRIPTS / "stall-check.py")
    rows = (sc.state_dir() / "actions.jsonl").read_text().splitlines()
    assert len(rows) == 1, rows
    assert json.loads(rows[0])["at"] == _iso(now), rows
    assert len(alerts) == 1, alerts

    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", _iso(now + 10 * 3600))
    merged = [{"createdAt": _iso(now - 10 * 3600),
               "mergedAt": _iso(now - 9 * 3600)} for _ in range(3)]
    opened = [{"number": 1514, "createdAt": _iso(now - 49 * 3600),
               "headRefName": "kipi-sync/main", "mergeable": "MERGEABLE", "isDraft": False,
               "commits": [{"committedDate": _iso(now - 49 * 3600)}]}]
    stalled, bars = sc.decide({"assafkip/kipi-system": (merged, opened)},
                              [], sc.read_actions(), sc._now(), {})
    assert bars["assafkip/kipi-system"] == 1.0, bars
    assert ITEM in {r["item"] for r in stalled}, stalled


def test_not_rerun_restack_does_not_refresh_stall_ledger(tmp_path, monkeypatch):
    now = int(datetime.fromisoformat("2026-12-25T00:00:00+00:00").timestamp())
    _clock(tmp_path, monkeypatch, now)
    po = _load("pr_owner_for_restack_repeat", SUBJECT)
    real_run = po.run
    recorded = []

    def fake_run(argv, timeout=120, env=None, cwd=None):
        argv = [str(a) for a in argv]
        if len(argv) > 2 and argv[1].endswith("stall-check.py") and argv[2] == "record":
            recorded.append(argv)
            return real_run(argv, timeout=timeout, env=env, cwd=cwd)
        return 1, "", "unexpected subprocess: " + " ".join(argv)

    runs = []

    def fake_restack(argv, log, timeout=900, cwd=None):
        runs.append(argv)
        return 0, ("examined 1 of 1 open PR(s): restacked 1 (0 needed the capability fix, "
                   "0 a plugin version, 0 a union ledger), current 0, conflicted 0, failed 0")

    monkeypatch.setattr(po, "run", fake_run)
    monkeypatch.setattr(po, "remote_tip", lambda path, branch: BASE_TIP)
    monkeypatch.setattr(po, "run_logged", fake_restack)
    pr = _sync_pr(tmp_path)
    state = {}

    ok, what, _write = po.act(pr, {"action": "restack", "reason": "conflicting"}, state, now)
    assert ok, what
    assert len(recorded) == 1, recorded
    assert len(runs) == 1, runs

    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", _iso(now + 3600))
    ok, what, _write = po.act(pr, {"action": "restack", "reason": "conflicting"}, state, now + 3600)
    assert ok, what
    assert "not run again" in what, what
    assert len(runs) == 1, runs
    assert len(recorded) == 1, recorded

    sc = _load("stall_check_for_restack_repeat", SCRIPTS / "stall-check.py")
    rows = (sc.state_dir() / "actions.jsonl").read_text().splitlines()
    assert len(rows) == 1, rows
    assert json.loads(rows[0])["at"] == _iso(now), rows


@pytest.mark.parametrize("prior,tip,want", [
    ({"head": HEAD, "main": BASE_TIP, "at": 0, "outcome": "ran"}, BASE_TIP, "not run again"),
    ({"head": "c" * 40, "main": BASE_TIP, "at": 0, "outcome": "refused",
      "refusals": 2, "why": "protected branch"}, BASE_TIP, "not run again"),
    ({"head": HEAD, "main": BASE_TIP, "at": 0, "outcome": "crashed"}, BASE_TIP, "not run"),
])
def test_not_run_restack_paths_do_not_refresh_stall_ledger(tmp_path, monkeypatch, prior, tip, want):
    now = int(datetime.fromisoformat("2026-12-25T00:00:00+00:00").timestamp())
    prior = {**prior, "at": now - 3600}
    _clock(tmp_path, monkeypatch, now)
    po = _load("pr_owner_for_restack_noop", SUBJECT)
    pr = _sync_pr(tmp_path)

    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", _iso(now - 7200))
    po.record_stall_action(pr, "restack")
    recorded = []

    def fake_run(argv, timeout=120, env=None, cwd=None):
        argv = [str(a) for a in argv]
        if len(argv) > 2 and argv[1].endswith("stall-check.py") and argv[2] == "record":
            recorded.append(argv)
            return 0, "recorded", ""
        return 1, "", "unexpected subprocess: " + " ".join(argv)

    monkeypatch.setattr(po, "run", fake_run)
    monkeypatch.setattr(po, "remote_tip", lambda path, branch: tip)

    def must_not_run(*args, **kwargs):
        raise AssertionError("a not-run restack invoked pr-restack.py")

    monkeypatch.setattr(po, "run_logged", must_not_run)
    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", _iso(now))
    ok, what, _write = po.act(pr, {"action": "restack", "reason": "conflicting"},
                              {"restacks": {ITEM: prior}}, now)
    assert ok, what
    assert want in what, what
    assert recorded == [], recorded

    sc = _load("stall_check_for_restack_noop", SCRIPTS / "stall-check.py")
    rows = (sc.state_dir() / "actions.jsonl").read_text().splitlines()
    assert len(rows) == 1, rows
    assert json.loads(rows[0])["at"] == _iso(now - 7200), rows


def _aged_pr(tmp_path, **kw):
    pr = {
        "slug": "assafkip/kipi-system", "repo": "kipi-system",
        "path": str(tmp_path), "number": 1432, "title": "Ergo build edits (ASK-7701)",
        "url": "https://github.com/assafkip/kipi-system/pull/1432",
        "branch": "sana/ask-7701", "head": HEAD, "base": "main",
        "created": 1, "pushed": 1, "draft": False, "mergeable": "CONFLICTING",
        "merge_state": "DIRTY", "ci": "red", "ci_names": ["validate"],
        "touches_ledger": False, "provenance": "same-repo",
        "reviewer": ("rejected", "REQUEST CHANGES"), "ladder": "",
    }
    pr.update(kw)
    return pr


def _run_one_pr(tmp_path, monkeypatch, pr, state, now):
    monkeypatch.setenv("KIPI_PR_OWNER_STATE", str(tmp_path / "pr-owner-state.json"))
    monkeypatch.setenv("KIPI_STALL_CHECK_STATE", str(tmp_path / "stall-state"))
    monkeypatch.setenv("KIPI_STATE_DIR", str(tmp_path / "worker"))
    monkeypatch.setenv("KIPI_PR_OWNER_NOW", str(now))
    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", _iso(now))
    guard = tmp_path / "ps-archive-deny.sh"
    guard.write_text("")
    po = _load("pr_owner_handoff_run", SUBJECT)
    monkeypatch.setattr(po, "archive_guard", lambda: guard)
    monkeypatch.setattr(po, "floor_desc", lambda: "APPROVE")
    monkeypatch.setattr(po, "archived", lambda *a: False)
    monkeypatch.setattr(po, "fleet_repos", lambda root=None: ([("fx", str(tmp_path), "")], ""))
    monkeypatch.setattr(po, "sync_repos", lambda *a: [])
    monkeypatch.setattr(po, "slug_for", lambda *a: pr["slug"])
    monkeypatch.setattr(po, "ladder_check", lambda p: p.get("ladder") or "")
    monkeypatch.setattr(po, "read_ticket", lambda ident: {
        "id": ident, "state_type": "backlog", "state_name": "Backlog"})
    monkeypatch.setattr(po, "normalize", lambda *a, **k: dict(pr))
    monkeypatch.setattr(po, "gh_json", lambda argv: [{"number": pr["number"]}]
                        if argv[:2] == ["pr", "list"] else {})
    real_run = po.run

    def fake_run(argv, timeout=120, env=None, cwd=None):
        argv = [str(a) for a in argv]
        if len(argv) > 2 and argv[1].endswith("stall-check.py") and argv[2] == "record":
            return real_run(argv, timeout=timeout, env=env, cwd=cwd)
        if argv[-1] == "close-overdue": return 0, "", ""   # no hatch is open
        return 1, "", "unexpected subprocess: " + " ".join(argv)

    monkeypatch.setattr(po, "run", fake_run)
    po.state_path().write_text(json.dumps(state))
    assert po._run(["--apply"]) == 0
    return po


def test_ladder_owned_pr_is_recorded_once_per_head(tmp_path, monkeypatch):
    now = int(datetime.fromisoformat("2026-12-25T12:00:00+00:00").timestamp())
    pr = _aged_pr(tmp_path, ladder="cap-ladder owns it: ASK-7701 holds reviewcap")
    key = "assafkip/kipi-system#1432"
    po = _run_one_pr(tmp_path, monkeypatch, pr, {}, now)
    sc = _load("stall_check_for_ladder", SCRIPTS / "stall-check.py")
    row = sc.read_actions().get(key)
    assert row and row["action"] == "ladder", row
    assert row["consumer"] == sc.CONSUMER_PR, row

    state = json.loads(po.state_path().read_text())
    _run_one_pr(tmp_path, monkeypatch, pr, state, now + 5 * 3600)
    rows = (sc.state_dir() / "actions.jsonl").read_text().splitlines()
    assert len(rows) == 1, rows
    assert json.loads(rows[0])["at"] == _iso(now), rows

    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", _iso(now + 10 * 3600))
    merged = [{"createdAt": _iso(now - 10 * 3600),
               "mergedAt": _iso(now - 9 * 3600)} for _ in range(3)]
    opened = [{"number": 1432, "createdAt": _iso(now - 49 * 3600),
               "headRefName": pr["branch"], "mergeable": "CONFLICTING", "isDraft": False,
               "commits": [{"committedDate": _iso(now - 49 * 3600)}]}]
    stalled, bars = sc.decide({"assafkip/kipi-system": (merged, opened)},
                              [], sc.read_actions(), sc._now(), {})
    assert bars["assafkip/kipi-system"] == 1.0, bars
    assert key in {r["item"] for r in stalled}, stalled


def test_ladder_handoff_is_recorded_again_when_the_head_moves(tmp_path, monkeypatch):
    now = int(datetime.fromisoformat("2026-12-25T12:00:00+00:00").timestamp())
    pr = _aged_pr(tmp_path, ladder="cap-ladder owns it: ASK-7701 holds reviewcap")
    po = _run_one_pr(tmp_path, monkeypatch, pr, {}, now)
    state = json.loads(po.state_path().read_text())

    pr["head"] = "b" * 40
    _run_one_pr(tmp_path, monkeypatch, pr, state, now + 5 * 3600)
    sc = _load("stall_check_for_ladder_new_head", SCRIPTS / "stall-check.py")
    rows = (sc.state_dir() / "actions.jsonl").read_text().splitlines()
    assert len(rows) == 2, rows
    assert [json.loads(r)["at"] for r in rows] == [_iso(now), _iso(now + 5 * 3600)], rows


def test_failed_handoff_record_is_retried(tmp_path, monkeypatch):
    now = int(datetime.fromisoformat("2026-12-25T12:00:00+00:00").timestamp())
    _clock(tmp_path, monkeypatch, now)
    po = _load("pr_owner_handoff_retry", SUBJECT)
    pr = _aged_pr(tmp_path, ladder="cap-ladder owns it: ASK-7701 holds reviewcap")
    calls = []

    def record(pr, action):
        calls.append(action)
        return (1, "", "disk full") if len(calls) == 1 else (0, "recorded", "")

    monkeypatch.setattr(po, "record_stall_action", record)
    state = {}
    decision = {"action": "ladder", "reason": pr["ladder"]}
    ok, _what, _write = po.act(pr, decision, state, now)
    assert ok
    assert not state.get("stall_handoffs"), state

    ok, _what, _write = po.act(pr, decision, state, now + 3600)
    assert ok
    assert calls == ["ladder", "ladder"], calls
    assert state["stall_handoffs"]["assafkip/kipi-system#1432"]["mark"] == f"ladder:{HEAD}", state


def test_outside_filed_pr_is_recorded_once_per_head(tmp_path, monkeypatch):
    now = int(datetime.fromisoformat("2026-12-25T12:00:00+00:00").timestamp())
    pr = _aged_pr(tmp_path, number=1090, branch="add-floo-integration",
                  title="Add Floo as an optional MCP server", provenance="fork")
    key = "assafkip/kipi-system#1090"
    state = {"outside": {key: {"head": HEAD, "at": now - 3600, "ticket": "ASK-7162"}}}
    po = _run_one_pr(tmp_path, monkeypatch, pr, state, now)
    sc = _load("stall_check_for_outside", SCRIPTS / "stall-check.py")
    row = sc.read_actions().get(key)
    assert row and row["action"] == "outside-filed", row
    assert row["consumer"] == sc.CONSUMER_PR, row

    state = json.loads(po.state_path().read_text())
    _run_one_pr(tmp_path, monkeypatch, pr, state, now + 5 * 3600)
    rows = (sc.state_dir() / "actions.jsonl").read_text().splitlines()
    assert len(rows) == 1, rows
    assert json.loads(rows[0])["at"] == _iso(now), rows

    monkeypatch.setenv("KIPI_STALL_CHECK_NOW", _iso(now + 10 * 3600))
    merged = [{"createdAt": _iso(now - 10 * 3600),
               "mergedAt": _iso(now - 9 * 3600)} for _ in range(3)]
    opened = [{"number": 1090, "createdAt": _iso(now - 49 * 3600),
               "headRefName": pr["branch"], "mergeable": "CONFLICTING", "isDraft": False,
               "commits": [{"committedDate": _iso(now - 49 * 3600)}]}]
    stalled, bars = sc.decide({"assafkip/kipi-system": (merged, opened)},
                              [], sc.read_actions(), sc._now(), {})
    assert bars["assafkip/kipi-system"] == 1.0, bars
    assert key in {r["item"] for r in stalled}, stalled