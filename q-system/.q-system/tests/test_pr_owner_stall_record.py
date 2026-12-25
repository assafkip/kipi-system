#!/usr/bin/env python3
"""An aged PR pr-owner acts on is an action in stall-check's ledger (ASK-8115)."""

from __future__ import annotations

import importlib.util
import os
from datetime import datetime, timezone
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "scripts"
SUBJECT = Path(os.environ.get("KIPI_PR_OWNER_PATH") or SCRIPTS / "pr-owner.py")
ITEM = "assafkip/kipi-system#1514"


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