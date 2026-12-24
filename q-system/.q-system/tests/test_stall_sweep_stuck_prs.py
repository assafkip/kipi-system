#!/usr/bin/env python3
"""A PR idle 24h with no owner gets one Linear line; the sweep never closes it (ASK-6798).

RED FIRST. On main stall-sweep.py named "pr-owner.py" as the consumer of every PR in
pr-owner's repo set, and never read claudemy at all, so the fixtures below (real
`gh pr view --json` output of kipi-system #1059, #1073 and claudemy #13, captured
2026-12-10) produced no line: plan_pr_lines did not exist. claudemy #13's one commit
author (an outside contributor) is redacted; every other field is as captured.

MUTANTS this file kills: skip the age check, drop the state read, and any attempt to
close a PR by age. Founder rule RULE-2026-12-23-NOPRCOUNT: a PR never closes by age.

NEVER A LIVE PATH. Pure functions, a fake sync and a fake `run`; the state file is a
tmp_path copy. No Linear, no GitHub.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess
import sys
from datetime import datetime, timedelta, timezone

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
FIX = HERE / "fixtures" / "stall-sweep-prs"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sweep = _load("stall_sweep_stuck_under_test", SCRIPTS / "stall-sweep.py")


def fixture(name, repo):
    pr = json.loads((FIX / f"{name}.json").read_text())
    pr["repo"] = repo
    return pr


PR_1059 = fixture("kipi-system-1059", "assafkip/kipi-system")
PR_1073 = fixture("kipi-system-1073", "assafkip/kipi-system")
PR_C13 = fixture("claudemy-13", "assafkip/claudemy")
# #1073's newest signal is validate completing at 2026-12-09T17:45:13Z.
LAST_1073 = datetime(2026, 12, 9, 17, 45, 13, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 10, 19, 0, tzinfo=timezone.utc)
SCOPE = {"assafkip/kipi-system"}


def ctx(**kw):
    base = {"owners": {}, "fixers": {}, "closable": SCOPE,
            "repos_read": {"assafkip/kipi-system", "assafkip/claudemy"}}
    base.update(kw)
    return base


def entry(hours_ago, pr=PR_1073, now=NOW):
    return {"repo": pr["repo"], "pr": pr["number"], "issue": sweep.pr_issue(pr),
            "line_at": (now - timedelta(hours=hours_ago)).isoformat(), "linear": "ASK-9999"}


def keys(pairs):
    return [sweep.pr_key(a) if isinstance(a, dict) else a for a, _ in pairs]


# ---------------------------------------------------------------- the 24h line

def test_real_stuck_prs_each_get_one_line_naming_why():
    d = sweep.plan_pr_lines([PR_1059, PR_1073, PR_C13], {}, ctx(
        fixers={"assafkip/kipi-system#1073": "review-redrive.py selects it (re-review: drift)"}), NOW)
    assert keys(d["file"]) == ["assafkip/kipi-system#1059", "assafkip/kipi-system#1073",
                               "assafkip/claudemy#13"]
    why = dict((sweep.pr_key(p), w) for p, w in d["file"])
    assert "ASK-6650" in why["assafkip/kipi-system#1059"]
    assert "neither review-redrive.py nor cap-ladder.py" in why["assafkip/kipi-system#1059"]
    assert "review-redrive.py selects it" in why["assafkip/kipi-system#1073"]
    assert "neither review-redrive.py nor cap-ladder.py" in why["assafkip/claudemy#13"]
    text = sweep.pr_line_text(PR_1073, why["assafkip/kipi-system#1073"], "refabc")
    assert "kipi-system PR #1073" in text and "stays open" in text and "next step" in text
    assert "every hour" in text and "refabc" in text


def test_under_24h_is_not_lined():
    # Mutant "skip the age check" files this one.
    d = sweep.plan_pr_lines([PR_1073], {}, ctx(), LAST_1073 + timedelta(hours=23))
    assert d["file"] == [] and d["fresh"] == 1


def test_a_live_lane_owns_it_and_no_line_is_filed():
    d = sweep.plan_pr_lines([PR_1073], {}, ctx(owners={"ASK-6627": "lane: sana"}), NOW)
    assert d["file"] == [] and keys(d["owned"]) == ["assafkip/kipi-system#1073"]


# ---------------------------------------------------------------- no close by age

def test_73_80_and_500h_after_the_line_all_keep_and_never_close():
    for hours in (73, 80, 500):
        now = LAST_1073 + timedelta(hours=hours + 10)
        d = sweep.plan_pr_lines([PR_1073], {"assafkip/kipi-system#1073": entry(hours, now=now)},
                                ctx(), now)
        assert "close" not in d
        assert keys(d["keep"]) == ["assafkip/kipi-system#1073"]
        assert d["keep"][0][1] == "line ASK-9999 stands, nothing moved the PR since"
        assert d["file"] == []


# ---------------------------------------------------------------- approved waits (ASK-3866)
# A PR approved at its CURRENT head, with no conflict and CI pending or green, waits on
# GitHub; idle age is no reason to close it. The verdict file sits under tmp_path, never
# the live ~/.config/kipi/pr-reviews.
HEAD_1073 = "d" * 40


def approved_1073(tmp_path, ci="SUCCESS", mergeable="MERGEABLE", head=HEAD_1073):
    pr = json.loads(json.dumps(PR_1073))
    pr.update(headRefOid=HEAD_1073, mergeable=mergeable, isDraft=False)
    for c in pr["statusCheckRollup"]:
        if c.get("name") == "validate":
            c["conclusion"] = ci
    (tmp_path / "assafkip_kipi-system__pr-1073.verdict.json").write_text(json.dumps(
        {"verdict": "APPROVE", "usable": True, "head_sha": head}))
    return pr


def test_an_approved_pr_waiting_on_github_is_kept_not_closed(tmp_path):
    now = LAST_1073 + timedelta(hours=100)
    pr = approved_1073(tmp_path)
    d = sweep.plan_pr_lines([pr], {"assafkip/kipi-system#1073": entry(73, now=now)},
                            ctx(reviews=tmp_path), now)
    assert "close" not in d
    assert [(k, w.split(":")[0]) for k, w in d["keep"]] == [
        ("assafkip/kipi-system#1073", "line ASK-9999 stands, nothing moved the PR since; PR #1073 waits on GitHub")]
    assert "approved at its head dddddddd" in d["keep"][0][1]


def test_approved_but_ci_red_or_conflicting_or_older_head_is_still_kept(tmp_path):
    now = LAST_1073 + timedelta(hours=100)
    for kw in ({"ci": "FAILURE"}, {"mergeable": "CONFLICTING"}, {"head": "e" * 40}):
        pr = approved_1073(tmp_path, **kw)
        d = sweep.plan_pr_lines([pr], {"assafkip/kipi-system#1073": entry(73, now=now)},
                                ctx(reviews=tmp_path), now)
        assert "close" not in d, kw
        assert keys(d["keep"]) == ["assafkip/kipi-system#1073"], kw


def test_the_run_hands_the_verdict_dir_to_the_decision(tmp_path, monkeypatch):
    """stuck_prs() is what the job runs: it must pass REVIEWS_DIR, or the wait is never read."""
    now = LAST_1073 + timedelta(hours=100)
    pr = approved_1073(tmp_path)
    lines = tmp_path / "pr-lines.json"
    lines.write_text(json.dumps({"assafkip/kipi-system#1073": entry(73, now=now)}))
    monkeypatch.setattr(sweep, "PR_LINES_PATH", lines)
    monkeypatch.setattr(sweep, "REVIEWS_DIR", tmp_path)
    monkeypatch.setattr(sweep, "pr_owners", lambda *a, **k: {})
    monkeypatch.setattr(sweep, "pr_fixers", lambda *a, **k: {})
    seen = {"excluded": {}, "prs": [pr], "extra": {}, "paths": {"assafkip/kipi-system": str(tmp_path)},
            "read": {"assafkip/kipi-system"}}
    out = sweep.stuck_prs(None, seen, str(tmp_path), now, False, [])
    assert "close" not in out
    assert out["keep"][0].startswith(
        "assafkip/kipi-system#1073: line ASK-9999 stands, nothing moved the PR since; "
        "PR #1073 waits on GitHub")


def test_the_sweep_asks_for_the_fields_the_wait_reads():
    for field in ("headRefOid", "mergeable", "isDraft", "statusCheckRollup"):
        assert field in sweep.PR_FIELDS.split(",")


def test_no_close_at_71h():
    now = LAST_1073 + timedelta(hours=100)
    d = sweep.plan_pr_lines([PR_1073], {"assafkip/kipi-system#1073": entry(71, now=now)}, ctx(), now)
    assert "close" not in d and keys(d["keep"]) == ["assafkip/kipi-system#1073"]


def test_a_push_after_the_line_clears_it():
    now = LAST_1073 + timedelta(hours=100)
    pushed = json.loads(json.dumps(PR_1073))
    pushed["commits"][-1]["committedDate"] = (now - timedelta(hours=1)).isoformat()
    d = sweep.plan_pr_lines([pushed], {"assafkip/kipi-system#1073": entry(80, now=now)}, ctx(), now)
    assert "close" not in d and keys(d["clear"]) == ["assafkip/kipi-system#1073"]


def test_a_failed_review_redrive_read_is_not_written_as_none():
    why = sweep.stuck_why(PR_1073, 30, ctx(fixers_unread={"assafkip/kipi-system"}))
    assert "could not be read" in why and "neither" not in why


def test_a_torn_lane_marker_owns_the_pr(tmp_path, monkeypatch):
    # PR #1085 review, major 1, with the REAL reader: lane_marker fails closed on a
    # marker it cannot parse, and that answer must hold the PR, not close it.
    lanes = tmp_path / "lanes"
    lanes.mkdir()
    (lanes / "ASK-6627.json").write_text('{"agent": "lane", "until": "2099-')
    monkeypatch.setenv("KIPI_LANES_DIR", str(lanes))
    real = _load("linear_sync_for_stuck_test", SCRIPTS / "linear-sync.py")

    class Sync(FakeSync):
        def lane_marker(self, ident):
            return real.lane_marker(ident)

    owners = sweep.pr_owners(Sync(), ["ASK-6627"], str(tmp_path))
    assert "ASK-6627" in owners
    now = LAST_1073 + timedelta(hours=100)
    d = sweep.plan_pr_lines([PR_1073], {"assafkip/kipi-system#1073": entry(80, now=now)},
                            ctx(owners=owners), now)
    assert "close" not in d and keys(d["clear"]) == ["assafkip/kipi-system#1073"]


class FakeSync:
    def __init__(self):
        self.calls = []

    def lane_marker(self, ident):
        return ""

    def live_claim(self, wt, ident):
        return ""

    def graphql(self, query, variables):
        self.calls.append(variables)
        if "issue(id" in query:
            return {"issue": {"id": "uuid-x", "identifier": variables["id"]}}
        return {"commentCreate": {"success": True}}


def test_the_keep_reads_the_stored_line_time(tmp_path, monkeypatch):
    # Mutant "drop the state read": with no stored line, the PR reads as new and is
    # lined again instead of kept.
    state = tmp_path / "pr-lines.json"
    now = LAST_1073 + timedelta(hours=100)
    state.write_text(json.dumps({"assafkip/kipi-system#1073": entry(73, now=now)}))
    monkeypatch.setattr(sweep, "PR_LINES_PATH", state)
    monkeypatch.setattr(sweep, "pr_fixers", lambda *a, **k: {})
    out = sweep.stuck_prs(FakeSync(), {"prs": [PR_1073], "extra": {}, "excluded": {},
                                       "paths": {"assafkip/kipi-system": "/nonexistent"},
                                       "read": {"assafkip/kipi-system"}},
                          str(tmp_path), now, False, [])
    assert [l.split(":")[0] for l in out["keep"]] == ["assafkip/kipi-system#1073"]
    assert "close" not in out and out["file"] == []


def test_apply_files_records_and_never_calls_gh_pr_close(tmp_path, monkeypatch):
    monkeypatch.setenv("KIPI_NOTIFY", str(tmp_path / "notify.sh"))
    argvs = []

    def run(argv, **kw):
        argvs.append(argv)
        out = "alert-to-linear: filed ASK-7001 (new)\n" if argv[0] == "bash" else ""
        return subprocess.CompletedProcess(argv, 0, out, "")

    sync = FakeSync()
    d = sweep.plan_pr_lines([PR_1073], {}, ctx(), NOW)
    state, report, failed = sweep.apply_pr_lines(sync, d, {}, NOW, run=run)
    assert failed == [] and state["assafkip/kipi-system#1073"]["linear"] == "ASK-7001"
    later = NOW + timedelta(hours=73)
    d2 = sweep.plan_pr_lines([PR_1073], state, ctx(), later)
    state2, report2, failed2 = sweep.apply_pr_lines(sync, d2, state, later, run=run)
    assert state2 == state and failed2 == []
    assert not any("close" in line for line in report2)
    assert not [a for a in argvs if a[:3] == ["gh", "pr", "close"]]
