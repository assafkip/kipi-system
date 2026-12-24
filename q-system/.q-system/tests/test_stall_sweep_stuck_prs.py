#!/usr/bin/env python3
"""A PR idle 24h with no owner gets one Linear line; 72h after the line it closes (ASK-6798).

RED FIRST. On main stall-sweep.py named "pr-owner.py" as the consumer of every PR in
pr-owner's repo set, and never read claudemy at all, so the fixtures below (real
`gh pr view --json` output of kipi-system #1059, #1073 and claudemy #13, captured
2026-12-10) produced no line: plan_pr_lines did not exist. claudemy #13's one commit
author (an outside contributor) is redacted; every other field is as captured.

MUTANTS this file kills: skip the age check, skip the 72h close (both directions),
drop the state read, and close outside the close scope.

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

import pytest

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
    assert "never closes" in why["assafkip/claudemy#13"]
    text = sweep.pr_line_text(PR_1073, why["assafkip/kipi-system#1073"], "refabc")
    assert "kipi-system PR #1073" in text and "72h" in text and "refabc" in text


def test_under_24h_is_not_lined():
    # Mutant "skip the age check" files this one.
    d = sweep.plan_pr_lines([PR_1073], {}, ctx(), LAST_1073 + timedelta(hours=23))
    assert d["file"] == [] and d["fresh"] == 1


def test_a_live_lane_owns_it_and_no_line_is_filed():
    d = sweep.plan_pr_lines([PR_1073], {}, ctx(owners={"ASK-6627": "lane: sana"}), NOW)
    assert d["file"] == [] and keys(d["owned"]) == ["assafkip/kipi-system#1073"]


# ---------------------------------------------------------------- the 72h close

def test_close_at_73h_after_the_line_with_no_push():
    now = LAST_1073 + timedelta(hours=100)
    d = sweep.plan_pr_lines([PR_1073], {"assafkip/kipi-system#1073": entry(73, now=now)}, ctx(), now)
    assert keys(d["close"]) == ["assafkip/kipi-system#1073"] and d["file"] == []



# ---------------------------------------------------------------- approved waits (ASK-3866)
# A PR approved at its CURRENT head, with no conflict and CI pending or green, waits on
# GitHub; idle age is no reason to close it. RED ON MAIN: the sweep never read approval
# and closed it 72h after its line. The verdict file sits under tmp_path, never the live
# ~/.config/kipi/pr-reviews.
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
    d = sweep.plan_pr_lines([pr], {"assafkip/kipi-system#1073": entry(73, now=now)}, ctx(reviews=tmp_path), now)
    assert d["close"] == []
    assert [(k, w.split(":")[0]) for k, w in d["keep"]] == [("assafkip/kipi-system#1073", "PR #1073 waits on GitHub")]
    assert "approved at its head dddddddd" in d["keep"][0][1]


def test_approved_but_ci_red_or_conflicting_or_older_head_still_closes(tmp_path):
    now = LAST_1073 + timedelta(hours=100)
    for kw in ({"ci": "FAILURE"}, {"mergeable": "CONFLICTING"}, {"head": "e" * 40}):
        pr = approved_1073(tmp_path, **kw)
        d = sweep.plan_pr_lines([pr], {"assafkip/kipi-system#1073": entry(73, now=now)}, ctx(reviews=tmp_path), now)
        assert keys(d["close"]) == ["assafkip/kipi-system#1073"], kw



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
    assert out["close"] == [] and out["keep"][0].startswith("assafkip/kipi-system#1073: PR #1073 waits on GitHub")

def test_the_sweep_asks_for_the_fields_the_wait_reads():
    for field in ("headRefOid", "mergeable", "isDraft", "statusCheckRollup"):
        assert field in sweep.PR_FIELDS.split(",")

def test_no_close_at_71h():
    now = LAST_1073 + timedelta(hours=100)
    d = sweep.plan_pr_lines([PR_1073], {"assafkip/kipi-system#1073": entry(71, now=now)}, ctx(), now)
    assert d["close"] == [] and keys(d["keep"]) == ["assafkip/kipi-system#1073"]


def test_a_push_after_the_line_clears_it():
    now = LAST_1073 + timedelta(hours=100)
    pushed = json.loads(json.dumps(PR_1073))
    pushed["commits"][-1]["committedDate"] = (now - timedelta(hours=1)).isoformat()
    d = sweep.plan_pr_lines([pushed], {"assafkip/kipi-system#1073": entry(80, now=now)}, ctx(), now)
    assert d["close"] == [] and keys(d["clear"]) == ["assafkip/kipi-system#1073"]


def test_outside_the_close_scope_is_reported_never_closed():
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    d = sweep.plan_pr_lines([PR_C13], {"assafkip/claudemy#13": entry(90, PR_C13, now)}, ctx(), now)
    assert d["close"] == [] and keys(d["keep"]) == ["assafkip/claudemy#13"]


def test_a_fork_pr_is_never_closed_even_in_scope():
    # PR #1085 review, major 2. claudemy #13 is a real fork PR (isCrossRepository
    # true); put its repo in the close scope and it still only keeps its line.
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    d = sweep.plan_pr_lines([PR_C13], {"assafkip/claudemy#13": entry(90, PR_C13, now)},
                            ctx(closable={"assafkip/claudemy"}), now)
    assert d["close"] == [] and keys(d["keep"]) == ["assafkip/claudemy#13"]
    assert "not a branch of this repo" in sweep.stuck_why(PR_C13, 30, ctx(closable={"assafkip/claudemy"}))


def test_a_close_refused_three_times_stops_retrying():
    # PR #1085 review, major 3: a permanent refusal must not exit red every hour.
    now = LAST_1073 + timedelta(hours=100)
    e = dict(entry(80, now=now), close_failures=3)
    d = sweep.plan_pr_lines([PR_1073], {"assafkip/kipi-system#1073": e}, ctx(), now)
    assert d["close"] == [] and keys(d["keep"]) == ["assafkip/kipi-system#1073"]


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
    assert d["close"] == [] and keys(d["clear"]) == ["assafkip/kipi-system#1073"]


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


def test_the_close_reads_the_stored_line_time(tmp_path, monkeypatch):
    # Mutant "drop the state read": with no stored line, the PR reads as new and is
    # lined again instead of closed.
    state = tmp_path / "pr-lines.json"
    now = LAST_1073 + timedelta(hours=100)
    state.write_text(json.dumps({"assafkip/kipi-system#1073": entry(73, now=now)}))
    monkeypatch.setattr(sweep, "PR_LINES_PATH", state)
    monkeypatch.setattr(sweep, "pr_fixers", lambda *a, **k: {})
    out = sweep.stuck_prs(FakeSync(), {"prs": [PR_1073], "extra": {}, "excluded": {},
                                       "paths": {"assafkip/kipi-system": "/nonexistent"},
                                       "read": {"assafkip/kipi-system"}},
                          str(tmp_path), now, False, [])
    assert [l.split(":")[0] for l in out["close"]] == ["assafkip/kipi-system#1073"]
    assert out["file"] == []


def test_apply_files_records_then_closes_and_comments(tmp_path, monkeypatch):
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
    assert state2 == {} and failed2 == []
    close = [a for a in argvs if a[:3] == ["gh", "pr", "close"]]
    assert close and "--delete-branch" not in close[0] and "ASK-7001" in close[0][-1]
    assert any("ASK-6627" == v.get("id") for v in sync.calls)


@pytest.mark.parametrize("state, holds, closes", [
    ("completed", True, False), ("completed", False, True), ("started", True, True), (None, True, False)])
def test_a_done_tickets_pr_with_unmerged_work_is_kept(tmp_path, monkeypatch, state, holds, closes):
    """The sweep asks the module the release pass asks (ASK-4947). None: Linear cannot be read."""
    git = lambda *a: subprocess.run(["git", "-C", str(tmp_path / "r"), "-c", "user.name=t", "-c", "user.email=t@t",
                                     *a], check=True, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "o.git")], check=True)
    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    git("remote", "add", "origin", str(tmp_path / "o.git"))
    git("commit", "-q", "--allow-empty", "-m", "seed")
    git("push", "-q", "origin", "HEAD:refs/heads/main")
    if holds:
        (tmp_path / "r/work").write_text("x")
        git("add", "work")
        git("commit", "-q", "-m", "work")
    git("push", "-q", "origin", "HEAD:refs/pull/1073/head")
    pr = dict(PR_1073, baseRefName="main", headRefOid=git("rev-parse", "HEAD"))

    class Sync(FakeSync):
        def graphql(self, query, variables):
            if state is None:
                raise RuntimeError("Linear is down")
            out = super().graphql(query, variables)
            if "issue" in out:
                out["issue"]["state"] = {"type": state}
            return out

    argvs = []
    run = lambda argv, **kw: argvs.append(argv) or subprocess.CompletedProcess(argv, 0, "", "")
    before = {"assafkip/kipi-system#1073": entry(73)}
    after, report, failed = sweep.apply_pr_lines(
        Sync(), {"file": [], "clear": [], "close": [(pr, "idle")]}, before, NOW, run=run,
        paths={"assafkip/kipi-system": str(tmp_path / "r")})
    assert any(a[:3] == ["gh", "pr", "close"] for a in argvs) is closes, report
    assert (after == {}) is closes and failed == [], report
