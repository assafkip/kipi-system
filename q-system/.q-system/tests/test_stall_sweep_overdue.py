#!/usr/bin/env python3
"""A ticket 72h past its first start is overdue until it moves (founder, 2026-12-24).

NEVER A LIVE PATH. The pure overdue half of stall-sweep.py, a tmp_path worker log,
and the worker's own pick_order_key cut out of linear-worker.sh by text slicing.
No Linear, no GitHub, no network.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import sys
from datetime import datetime, timedelta, timezone

HERE = pathlib.Path(__file__).resolve().parent
QDIR = HERE.parent
SCRIPTS = QDIR / "scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sweep = _load("stall_sweep_overdue_under_test", SCRIPTS / "stall-sweep.py")
HOLD = json.loads((QDIR / "hold-label-consumers.json").read_text())["labels"]
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
DOR = "## Definition of Ready\n\n* **Outcome:** x.\n"


def ago(hours):
    return (NOW - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def ticket(ident="ASK-1", *, started=100, updated=1, labels=("owner:sana",), project="kipi-system",
           state="unstarted", desc=DOR):
    return {"id": f"uuid-{ident}", "identifier": ident, "title": "t", "description": desc,
            "updatedAt": ago(updated),
            "startedAt": ago(started) if started is not None else None,
            "state": {"type": state}, "project": {"name": project} if project else None,
            "labels": {"nodes": [{"name": n} for n in labels]}}


def ctx(**over):
    base = {"rows": HOLD, "fleet": {"kipi-system", "brag"}, "home": "kipi-system",
            "refusal": {"brag": ""}, "refused_hours": {}, "started": {}, "lanes": {},
            "alert_refusal": None, "archived": set(), "owners": {}, "fixers": {},
            "reviews": None, "pr_owned": set(), "excluded": {}}
    base.update(over)
    return base


def pr(number=7, *, repo="assafkip/kipi-system", hours=100, head="sana/ask-1", title=""):
    return {"repo": repo, "number": number, "url": f"https://github.com/{repo}/pull/{number}",
            "headRefName": head, "title": title, "createdAt": ago(hours), "commits": [],
            "reviews": [], "statusCheckRollup": [], "isCrossRepository": False}


# ---------------------------------------------------------------- first start

def test_a_ticket_started_100h_ago_is_overdue_even_when_it_changed_an_hour_ago(tmp_path):
    log = tmp_path / "linear-worker.log"
    log.write_bytes((f"{ago(100)} start ASK-1 on sana/ask-1 in /t (attempt 1/3)\n"
                     f"{ago(50)} start ASK-1 on sana/ask-1 in /t (attempt 2/3)\n").encode())
    t = ticket(started=None, updated=1)
    starts = sweep.first_starts(log, {}, [t], [])
    assert starts["ASK-1"] == ago(100)
    rows = sweep.overdue([t], [], starts, ctx(), NOW)
    assert [r["issue"] for r in rows] == ["ASK-1"]
    assert rows[0]["hours"] == 100 and rows[0]["kind"] == "ticket"


def test_a_start_71h_ago_is_not_overdue(tmp_path):
    t = ticket(started=71)
    starts = sweep.first_starts(tmp_path / "missing.log", {}, [t], [])
    assert starts["ASK-1"] == ago(71)
    assert sweep.overdue([t], [], starts, ctx(), NOW) == []


def test_the_saved_first_start_wins_when_the_log_lost_it(tmp_path):
    log = tmp_path / "linear-worker.log"
    log.write_bytes(f"{ago(100)} start ASK-1 on sana/ask-1 in /t (attempt 1/3)\n".encode())
    saved = {"ASK-1": ago(200)}
    t = ticket(started=50)
    starts = sweep.first_starts(log, saved, [t], [])
    assert starts["ASK-1"] == saved["ASK-1"]


def test_a_pr_created_at_is_a_first_start_for_its_ticket(tmp_path):
    t = ticket(started=None)
    p = pr(hours=90)
    starts = sweep.first_starts(tmp_path / "missing.log", {}, [t], [p])
    assert starts["ASK-1"] == ago(90)
    assert [r["issue"] for r in sweep.overdue([t], [p], starts, ctx(), NOW)] == ["ASK-1"]


def test_an_unidentified_pr_counts_by_its_own_created_at_and_rows_sort_oldest_first(tmp_path):
    young = pr(number=8, repo="assafkip/unknown", hours=80, head="feature", title="")
    old = pr(number=9, repo="assafkip/unknown", hours=500, head="feature", title="")
    rows = sweep.overdue([], [young, old], {}, ctx(), NOW)
    assert [(r["issue"], r["hours"], r["prs"]) for r in rows] == [
        ("", 500, ["assafkip/unknown#9"]), ("", 80, ["assafkip/unknown#8"])]


# ---------------------------------------------------------------- next step

def test_next_step_founder_label_wins_before_everything():
    t = ticket(labels=("owner:assaf",))
    assert sweep.next_step("ASK-1", t, [], ctx(owners={"ASK-1": "lane: live"}), NOW) == (
        "founder-held", "owner:assaf: left alone")


def test_next_step_live_lane_is_in_hand():
    t = ticket()
    assert sweep.next_step("ASK-1", t, [], ctx(owners={"ASK-1": "lane: sana"}), NOW) == (
        "in-hand", "lane: sana")


def test_next_step_approved_pr_waits_on_github(monkeypatch):
    p = pr(hours=1)
    monkeypatch.setattr(sweep, "waits_on_github", lambda pr, reviews: "PR #7 waits on GitHub: CI")
    kind, text = sweep.next_step("ASK-1", ticket(), [p], ctx(), NOW)
    assert kind == "merge"
    assert text == "pr-owner.py merges or names the wait: PR #7 waits on GitHub: CI"


def test_next_step_fixer_takes_the_pr(monkeypatch):
    p = pr(hours=1)
    monkeypatch.setattr(sweep, "waits_on_github", lambda pr, reviews: "")
    key = sweep.pr_key(p)
    kind, text = sweep.next_step("ASK-1", ticket(), [p], ctx(fixers={key: "review-redrive.py selects it"}), NOW)
    assert (kind, text) == ("repair", "review-redrive.py selects it")


def test_next_step_pr_owner_repo(monkeypatch):
    p = pr(hours=1)
    monkeypatch.setattr(sweep, "waits_on_github", lambda pr, reviews: "")
    kind, text = sweep.next_step("ASK-1", ticket(), [p], ctx(pr_owned={"assafkip/kipi-system"}), NOW)
    assert (kind, text) == ("pr-owner", "pr-owner.py (com.kipi.pr-owner, hourly)")


def test_next_step_unknown_repo_has_no_script(monkeypatch):
    p = pr(number=8, repo="assafkip/unknown", hours=1)
    monkeypatch.setattr(sweep, "waits_on_github", lambda pr, reviews: "")
    assert sweep.next_step("ASK-1", ticket(), [p], ctx(), NOW) == (
        "no-script", "no script takes PR assafkip/unknown#8")


def test_next_step_ticket_without_pr_uses_classify_ticket():
    t = ticket()
    kind, text = sweep.next_step("ASK-1", t, [], ctx(), NOW)
    assert kind == "ticket" and "linear-worker.sh ready()" in text
    outside = ticket(project="nowhere")
    assert sweep.next_step("ASK-1", outside, [], ctx(), NOW) == ("no-script", "outside-fleet-project")
    blip = ticket(project="acme")
    kind, text = sweep.next_step(
        "ASK-1", blip, [],
        ctx(fleet={"kipi-system", "acme"}, refusal={"acme": "preflight refuses"},
            refused_hours={"acme": 2}), NOW)
    assert kind == "outside" and "refused under 24h" in text


# ---------------------------------------------------------------- pick order

def pick_order_key(tmp_path, overdue):
    src = (SCRIPTS / "linear-worker.sh").read_text()
    start = src.index("PRIORITY_RANK = {")
    end = src.index("pool.sort(key=pick_order_key)", start)
    state = tmp_path / "worker-state"
    state.mkdir()
    (state / "stall-overdue.json").write_text(json.dumps({"ts": "now", "overdue": overdue}))
    ns = {"json": json, "os": os, "state_dir": str(state),
          "is_critical": lambda i: bool(i.get("critical")),
          "expired_park": lambda i: bool(i.get("expired"))}
    exec(src[start:end], ns)
    return ns["pick_order_key"]


def test_pick_order_critical_then_overdue_then_fresh_urgent_expired_last(tmp_path):
    key = pick_order_key(tmp_path, {"ASK-O": 100, "ASK-P": 500})
    items = [
        {"identifier": "ASK-P", "priority": 1, "createdAt": "2026-12-20T00:00:00Z", "expired": True},
        {"identifier": "ASK-F", "priority": 1, "createdAt": "2026-12-24T00:00:00Z"},
        {"identifier": "ASK-O", "priority": 4, "createdAt": "2026-12-20T00:00:00Z"},
        {"identifier": "ASK-C", "priority": 4, "createdAt": "2026-12-20T00:00:00Z", "critical": True},
    ]
    assert [i["identifier"] for i in sorted(items, key=key)] == ["ASK-C", "ASK-O", "ASK-F", "ASK-P"]
