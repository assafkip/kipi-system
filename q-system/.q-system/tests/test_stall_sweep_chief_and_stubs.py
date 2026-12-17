#!/usr/bin/env python3
"""ASK-7321: the stall net reaches Chief, and a killed review's stub is read.

THE SCAR. chief PR #597 (ASK-7191) sat untouched about 21 hours on 2026-12-16/17.
Two holes, both measured on the ticket:
  * stall-sweep.py skipped every Chief ticket and the assafkip/chief repo ("the
    chief rebuild owns it (audit C6)", 2026-11-08). Chief now carries fleet
    tickets, so the exclusion hid the one PR that was stuck.
  * the round-5 review of #597 was killed mid-run. It left a review .md holding
    only its fleet_api_key billing line. pr-review-agent.sh renames a verdict-less
    file to .no-verdict only when the run reaches that line, so a killed run's
    stub was read by nothing. December: 34 such stubs, 4 of them chief.

RED FIRST: on main the Chief cases come back "skip" / unlisted, and stall-sweep.py
has no killed_review_stubs, so every stub case fails.

NEVER A LIVE PATH: every reviews directory is a tmp_path, the notifier is a fake.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sweep = _load("stall_sweep_chief_under_test", SCRIPTS / "stall-sweep.py")
HOLD = json.loads((HERE.parent / "hold-label-consumers.json").read_text())["labels"]

NOW = datetime(2026, 12, 17, 21, 0, tzinfo=timezone.utc)
DOR = "## Definition of Ready\n\n* **Outcome:** x.\n"
BILLING = ("fleet_api_key: critical ticket ASK-7191 -- this run bills the PLAN, not the "
           "API credit (founder 2026-11-24)\n")


def ago(hours):
    return (NOW - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def ticket(ident="ASK-7191", *, hours=25, state="started", project="Chief"):
    return {"id": f"uuid-{ident}", "identifier": ident, "title": "t", "description": DOR,
            "updatedAt": ago(hours), "startedAt": ago(hours), "state": {"type": state},
            "project": {"name": project},
            "labels": {"nodes": [{"name": "owner:sana"}]}}


def ctx(**over):
    base = {"rows": HOLD, "fleet": {"kipi-system", "Chief"}, "home": "kipi-system",
            "refusal": {"Chief": ""}, "refused_hours": {}, "started": {},
            "alert_refusal": None}
    base.update(over)
    return base


def chief_pr(hours=30):
    return {"repo": "assafkip/chief", "number": 597, "url": "https://github.com/assafkip/chief/pull/597",
            "title": "ASK-7191", "headRefName": "sana/ask-7191-agent-writes-every-post",
            "isCrossRepository": False, "createdAt": ago(200),
            "commits": [{"committedDate": ago(hours)}], "reviews": [], "statusCheckRollup": []}


# ------------------------------------------------------------------ Chief, tickets

def test_an_idle_started_chief_ticket_is_reported_not_skipped():
    """On main: ("skip", "Chief: the chief rebuild owns it (audit C6)")."""
    c = ctx(started={"ASK-7191": ("history", "")})
    kind, val = sweep.classify_ticket(ticket(), c)
    assert kind == "gap" and val["reason"] == "started-no-history"
    p = sweep.plan([ticket()], [], c, NOW)
    assert p["status"] == "red" and p["skipped"] == 0
    assert p["gaps"]["started-no-history"]["refs"] == ["ticket ASK-7191"]


def test_a_started_chief_ticket_with_a_live_claim_names_it():
    # Negative control: Chief is swept like any repo, so a held ticket is green.
    c = ctx(started={"ASK-7191": ("claim", "tree ask-7191")})
    assert sweep.classify_ticket(ticket(), c)[0] == "consumer"


def test_board_projects_carry_the_private_overlay_rows():
    """Chief is a dispatch target only through ~/.config/kipi/dispatch-targets.json,
    the overlay kipi-dispatch.sh fleet_candidates reads. Without it Chief reads as
    outside-fleet-project: 'no fleet worker reaches it', which is false."""
    reg = {"skeleton": {"name": "kipi-system", "path": "/k"}, "instances": []}
    facts = {"local_repos": [{"project": "Chief", "path": "/c", "remote": "r"}]}
    assert sweep.board_projects(reg, facts) == {"kipi-system", "Chief"}
    assert sweep.board_projects(reg, {"local_repos": []}) == {"kipi-system"}


# ------------------------------------------------------------------ Chief, PRs

def test_fleet_repos_lists_chief():
    class R:
        def __call__(self, cmd, **kw):
            raise AssertionError("pinned remotes need no git call")
    facts = {"local_repos": [{"project": "brag", "path": "/x", "remote": "https://github.com/assafkip/brag.git"},
                             {"project": "Chief", "path": "/y", "remote": "https://github.com/assafkip/chief.git"}]}
    assert sweep.fleet_repos(facts, run=R()) == (["assafkip/brag", "assafkip/chief"], [])


def test_owner_search_keeps_chief():
    class R:
        def __call__(self, cmd, **kw):
            class P:
                returncode = 0
                stdout = json.dumps([{"repository": {"nameWithOwner": "assafkip/chief"}}])
                stderr = ""
            return P()
    assert sweep.owner_repos({"assafkip"}, set(), run=R()) == ["assafkip/chief"]


def test_an_idle_chief_pr_gets_its_line_and_is_closable():
    d = sweep.plan_pr_lines([chief_pr()], {}, {"owners": {}, "fixers": {}, "closable": {"assafkip/chief"},
                                               "repos_read": {"assafkip/chief"}}, NOW)
    assert [sweep.pr_key(p) for p, _ in d["file"]] == ["assafkip/chief#597"]
    # Negative control: under 24h it is fresh, never lined.
    d = sweep.plan_pr_lines([chief_pr(hours=10)], {}, {"owners": {}, "fixers": {},
                                                       "closable": set(), "repos_read": set()}, NOW)
    assert d["file"] == [] and d["fresh"] == 1


def test_no_chief_exclusion_is_left_in_the_sweep():
    src = (SCRIPTS / "stall-sweep.py").read_text()
    assert "CHIEF_REPO" not in src and "CHIEF_PROJECT" not in src and "audit C6" not in src


# ------------------------------------------------------------------ killed review stubs

def _review(d, name, body, hours_old):
    p = d / name
    p.write_text(body)
    t = (NOW - timedelta(hours=hours_old)).timestamp()
    os.utime(p, (t, t))
    return p


REAL = BILLING + "## Review\n\nFINDINGS:\nmajor|x|a.py:1\nEND FINDINGS\n\nVERDICT: REQUEST CHANGES\n"


def test_a_zero_byte_and_a_billing_only_file_are_stubs(tmp_path):
    zero = _review(tmp_path, "assafkip_chief__pr-600-20261216-160713.md", "", 29)
    bill = _review(tmp_path, "assafkip_chief__pr-597-20261216-160648.md", BILLING, 29)
    warn = _review(tmp_path, "assafkip_x__pr-132-20261211-122758.md",
                   "Warning: claude.ai MCP servers blocked by enterprise policy\n", 29)
    _review(tmp_path, "assafkip_chief__pr-597-20261216-155644.md", REAL, 29)
    got = sweep.killed_review_stubs([tmp_path], NOW)
    assert sorted(p.name for p in got) == sorted([zero.name, bill.name, warn.name])


def test_a_stub_younger_than_the_review_timeout_is_a_live_run(tmp_path):
    _review(tmp_path, "assafkip_chief__pr-597-20261217-200000.md", BILLING, 1)
    assert sweep.killed_review_stubs([tmp_path], NOW) == []


def test_old_stubs_past_the_window_are_left_alone(tmp_path):
    _review(tmp_path, "assafkip_chief__pr-597-20261201-100000.md", BILLING, 24 * 10)
    assert sweep.killed_review_stubs([tmp_path], NOW) == []


def test_the_review_its_verdict_record_names_is_not_a_stub(tmp_path):
    """REVIEW_UNUSABLE keeps an unusable .md and records UNSTATED: that run finished
    and its status was posted, so it is not a killed run."""
    f = _review(tmp_path, "assafkip_chief__pr-597-20261216-160648.md", BILLING, 29)
    (tmp_path / "assafkip_chief__pr-597.verdict.json").write_text(json.dumps({"review": str(f)}))
    assert sweep.killed_review_stubs([tmp_path], NOW) == []


def test_renamed_and_other_files_are_not_rounds(tmp_path):
    _review(tmp_path, "assafkip_chief__pr-597-20261216-142531.md.no-verdict", "", 29)
    _review(tmp_path, "assafkip_chief__pr-597-20261216-142531.md.codex-failed", "", 29)
    _review(tmp_path, "assafkip_chief__pr-597.verdict.json", "{}", 29)
    assert sweep.killed_review_stubs([tmp_path], NOW) == []


def test_apply_alerts_then_renames_the_way_the_review_does(tmp_path):
    bill = _review(tmp_path, "assafkip_chief__pr-597-20261216-160648.md", BILLING, 29)
    sent = []

    def notify(text):
        sent.append(text)
        return "ASK-9999"

    report, failed = sweep.retire_review_stubs([bill], notify)
    assert failed == [] and len(sent) == 1
    assert "assafkip/chief PR #597" in sent[0] and "review produced no verdict" in sent[0]
    assert not bill.exists() and (tmp_path / (bill.name + ".no-verdict")).exists()
    # Renamed, so the next run neither re-alerts nor counts it as a round.
    assert sweep.killed_review_stubs([tmp_path], NOW) == []


def test_a_failed_alert_keeps_the_stub_for_the_next_run(tmp_path):
    bill = _review(tmp_path, "assafkip_chief__pr-597-20261216-160648.md", BILLING, 29)
    report, failed = sweep.retire_review_stubs([bill], lambda text: "")
    assert bill.exists() and len(failed) == 1


def test_the_rename_suffix_is_the_reviews_own():
    """One suffix, two writers that never run on the same file at once: the review
    renames its own output, this sweep renames only files older than any review run."""
    agent = (SCRIPTS / "pr-review-agent.sh").read_text()
    assert f'mv -f "$REVIEW" "$REVIEW{sweep.NO_VERDICT_SUFFIX}"' in agent
