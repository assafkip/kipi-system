#!/usr/bin/env python3
"""ASK-7322: a blocked:capability park whose PR already merged is cleared on the next run.

THE SCAR. Two Chief tickets were parked `capability-probe: none` because the focus
gate refused the worker's `gh pr create`. Their PRs merged anyway: chief #586 with an
APPROVE, chief #603 with REQUEST CHANGES and 2 majors. A none probe has nothing to
re-test, so both waited for the 14-day route, the approved work unclosed and the 2
majors unworked.

RED FIRST: on main there is no merged-PR check, no route_merged, no `complete` verb,
and ROUTE_AFTER_DAYS is 14.

NEVER A LIVE PATH: Linear is the test_capability_route LoopLinear loopback (the REAL
linear-sync.py talks to it), gh is a fake on PATH, the review records are tmp files.
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
COPY = ("capability_block_expiry.py", "attempts-ledger.py", "linear-sync.py", "linear_registry.py",
        "exec_ticket_gate.py", "repo-slug-lib.sh")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A copy of the scripts, a loopback Linear, an attempts ledger, all under tmp_path."""
    for f in COPY:
        shutil.copy(SCRIPTS / f, tmp_path / f)
    argv = sys.argv
    sys.argv = ["x"]
    tcr = _load("tcr_merged", SCRIPTS / "test" / "test_capability_route.py")
    sys.argv = argv
    loop = tcr.LoopLinear()
    monkeypatch.setenv("KIPI_LINEAR_API_URL", loop.url)
    monkeypatch.setenv("KIPI_LINEAR_API_KEY", "fixture-key-not-a-secret")
    monkeypatch.setenv("KIPI_LOCK_DIR", str(tmp_path / "locks"))
    monkeypatch.setenv("KIPI_ATTEMPTS", str(tmp_path / "attempts.json"))
    mod = _load("cbe_merged", tmp_path / "capability_block_expiry.py")
    yield mod, loop
    loop.srv.shutdown()


def test_the_unprobeable_wait_is_one_day():
    mod = _load("cbe_days", SCRIPTS / "capability_block_expiry.py")
    assert mod.ROUTE_AFTER_DAYS == 1


def test_merged_and_approved_is_cleared_and_done(world):
    mod, loop = world
    out, outcome = mod.route_merged("ASK-1", {"url": "https://github.com/o/r/pull/1", "head": "a" * 40,
                                            "files": ["src/x.py"], "verdict": "APPROVE"}, True)
    assert outcome == "cleared", out
    assert out.startswith("merged + APPROVE at aaaaaaaa: cleared"), out
    assert loop.removals.get("ASK-1") == 1
    assert loop.issues["ASK-1"]["state"] == "completed"
    assert any("-> Done" in c for c in loop.comments["ASK-1"])


def test_merged_with_changes_requested_goes_back_to_the_pool_with_findings(world):
    mod, loop = world
    out, outcome = mod.route_merged("ASK-2", {"url": "https://github.com/o/r/pull/2", "head": "b" * 40,
                                            "verdict": "REQUEST CHANGES", "review": "/r.md",
                                            "findings": ["major: the assertion passes only on samples (t.py:203)"]}, True)
    assert outcome == "cleared", out
    assert "back to the pool" in out, out
    assert loop.removals.get("ASK-2") == 1
    assert loop.issues["ASK-2"]["state"] == "backlog", loop.issues["ASK-2"]
    assert any("Back to Backlog" in c for c in loop.comments["ASK-2"])
    assert "the assertion passes only on samples" in loop.comments["ASK-2"][-1]


def test_a_dry_run_writes_nothing(world):
    mod, loop = world
    out, outcome = mod.route_merged("ASK-3", {"url": "u", "head": "c" * 40, "verdict": "APPROVE"}, False)
    assert outcome == "dry", out
    assert "WOULD clear the block and move it to Done" in out
    assert not loop.removals and not loop.comments


def test_the_merged_check_runs_before_the_probe(tmp_path, monkeypatch):
    """_main routes a parked ticket with a merged PR attachment and never probes it."""
    mod = _load("cbe_main", SCRIPTS / "capability_block_expiry.py")

    class LS:
        class LinearAPIError(Exception):
            pass
        EXIT_NOOP = 4

        def graphql(self, q, v):
            assert "attachments" in q, q
            return {"issue": {"attachments": {"nodes": [
                {"url": "https://github.com/o/r/pull/9", "metadata": {"status": "merged"}}]}}}

    monkeypatch.setattr(mod, "_load_linear_sync", lambda: LS())
    monkeypatch.setattr(mod, "blocked_issues", lambda ls, team, proj: [
        {"identifier": "ASK-9", "labels": {"nodes": [{"id": "l", "name": mod.BLOCK_LABEL}]}}])
    monkeypatch.setattr(mod, "pr_facts", lambda url: {"url": url, "head": "d" * 40, "verdict": "APPROVE"})
    monkeypatch.setattr(mod, "run_probe", lambda spec: pytest.fail("probed a merged park"))
    seen = []
    monkeypatch.setattr(mod, "route_merged",
                        lambda i, f, a: seen.append((i, f["url"], a)) or ("routed", "cleared"))
    assert mod._main(["--repo-project", "P"]) == 0
    assert seen == [("ASK-9", "https://github.com/o/r/pull/9", False)]


def test_a_verdict_counts_only_at_the_merged_head(tmp_path, monkeypatch):
    mod = _load("cbe_facts", SCRIPTS / "capability_block_expiry.py")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    gh = bin_ / "gh"
    gh.write_text("#!/bin/sh\necho '{\"headRefOid\": \"" + "e" * 40 + "\", \"files\": [{\"path\": \"a.py\"}]}'\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    reviews = tmp_path / "reviews"
    reviews.mkdir()
    monkeypatch.setattr(mod, "REVIEWS_DIR", str(reviews))
    review = reviews / "o_r__pr-5-x.md"
    review.write_text("## VERDICT: REQUEST CHANGES\nmajor|the thing is wrong|f.py:3\n")
    rec = reviews / "o_r__pr-5.verdict.json"
    url = "https://github.com/o/r/pull/5"

    rec.write_text(json.dumps({"verdict": "REQUEST CHANGES", "head_sha": "e" * 40, "review": str(review)}))
    got = mod.pr_facts(url)
    assert got["verdict"] == "REQUEST CHANGES" and got["files"] == ["a.py"]
    assert got["findings"] == ["major: the thing is wrong (f.py:3)"]

    rec.write_text(json.dumps({"verdict": "APPROVE", "head_sha": "f" * 40, "review": str(review)}))
    stale = mod.pr_facts(url)
    assert stale["verdict"] is None   # an approval of an older head did not read the merge
    assert stale.get("error"), stale
    assert stale["findings"] == [], stale


def test_an_approved_merge_with_unchecked_done_items_is_not_moved_to_done(world):
    """complete keeps the closeout gate: exec_ticket_gate.done_refusal still decides."""
    mod, loop = world
    plain = loop.issue
    loop.issue = lambda ident: dict(plain(ident), description="## Definition of done\n\n- [ ] a test shows it\n")
    out, outcome = mod.route_merged("ASK-4", {"url": "https://github.com/o/r/pull/4", "head": "a" * 40,
                                            "files": ["src/x.py"], "verdict": "APPROVE"}, True)
    assert loop.removals.get("ASK-4") == 1
    assert loop.issues["ASK-4"]["state"] == "backlog", loop.issues["ASK-4"]
    assert "complete comment REJECTED" in out and "unchecked" in out, out
    assert any("Back to Backlog" in c for c in loop.comments["ASK-4"])


def test_approve_with_nits_is_an_approval(world):
    mod, loop = world
    out, outcome = mod.route_merged("ASK-5", {"url": "https://github.com/o/r/pull/5", "head": "a" * 40,
                                            "files": ["src/x.py"], "verdict": "APPROVE WITH NITS"}, True)
    assert loop.issues["ASK-5"]["state"] == "completed", out


@pytest.mark.parametrize("verdict", ["APPROVE", "REQUEST CHANGES"])
def test_a_failed_merged_unblock_is_not_reported_as_a_recovery(world, monkeypatch, capsys, verdict):
    """PR #1274 round 1: the ticket stays parked, so the run must say so and exit partial."""
    mod, _loop = world

    class LS:
        class LinearAPIError(Exception):
            pass
        EXIT_NOOP = 4

    monkeypatch.setattr(mod, "_load_linear_sync", lambda: LS())
    monkeypatch.setattr(mod, "blocked_issues", lambda *a: [
        {"identifier": "ASK-6", "state": {"type": "backlog"},
         "labels": {"nodes": [{"id": "l", "name": mod.BLOCK_LABEL}]}}])
    monkeypatch.setattr(mod, "merged_pr", lambda ls, ident: "https://github.com/o/r/pull/6")
    monkeypatch.setattr(mod, "pr_facts", lambda url: {
        "url": url, "head": "a" * 40, "files": ["src/x.py"], "verdict": verdict,
        "findings": ["major: the assertion passes only on samples (t.py:203)"]})
    monkeypatch.setattr(mod, "_sync", lambda *a: (1, "Linear refused issueRemoveLabel"))

    rc = mod._main(["--repo-project", "P", "--apply"])
    out = capsys.readouterr().out

    assert rc == mod.EXIT_PARTIAL, out
    assert '"unblock_failed": 1' in out, out
    assert "still parked" in out, out
    assert "back to the pool" not in out, out


def test_a_closed_ticket_with_a_merged_pr_is_not_routed(monkeypatch):
    mod = _load("cbe_closed", SCRIPTS / "capability_block_expiry.py")

    class LS:
        class LinearAPIError(Exception):
            pass
        EXIT_NOOP = 4

        def graphql(self, q, v):
            return {"issue": {"attachments": {"nodes": [
                {"url": "https://github.com/o/r/pull/9", "metadata": {"status": "merged"}}]}}}

    monkeypatch.setattr(mod, "_load_linear_sync", lambda: LS())
    monkeypatch.setattr(mod, "blocked_issues", lambda ls, team, proj: [
        {"identifier": "ASK-9", "state": {"type": "canceled"},
         "labels": {"nodes": [{"id": "l", "name": mod.BLOCK_LABEL}]}}])
    monkeypatch.setattr(mod, "pr_facts", lambda url: pytest.fail("routed a canceled ticket"))
    monkeypatch.setattr(mod, "run_probe", lambda spec: pytest.fail("probed a canceled merged park"))
    assert mod._main(["--repo-project", "P"]) == 0

def test_a_failed_requeue_is_not_reported_as_back_to_the_pool(world, monkeypatch):
    mod, loop = world
    real_sync = mod._sync

    def sync(*args):
        if args[0] == "requeue":
            return 1, "Linear refused issueUpdate"
        return real_sync(*args)

    monkeypatch.setattr(mod, "_sync", sync)
    out, outcome = mod.route_merged("ASK-2R", {"url": "https://github.com/o/r/pull/2", "head": "b" * 40,
                                               "verdict": "REQUEST CHANGES", "review": "/r.md",
                                               "findings": ["major: x (f.py:1)"]}, True)
    assert outcome == "failed", out
    assert "still parked" in out and "next sweep retries" in out, out
    assert loop.removals.get("ASK-2R") == 1
    assert "blocked:capability" in loop.issues["ASK-2R"]["labels"], loop.issues["ASK-2R"]
    assert loop.issues["ASK-2R"]["state"] == "started", loop.issues["ASK-2R"]
    assert not any("goes back to the pool" in c for c in loop.comments.get("ASK-2R", []))


def test_unavailable_pr_facts_leave_the_ticket_parked(world):
    mod, loop = world
    out, outcome = mod.route_merged("ASK-7U", {
        "url": "https://github.com/o/r/pull/7", "head": "", "error": "gh pr view exited 1"}, True)
    assert outcome == "unavailable", out
    assert "left parked" in out, out
    assert not loop.removals and not loop.comments


def test_no_verdict_at_the_merged_head_is_not_a_changes_requested_route(world):
    mod, loop = world
    out, outcome = mod.route_merged("ASK-7N", {
        "url": "https://github.com/o/r/pull/7", "head": "a" * 40, "verdict": None}, True)
    assert outcome == "unavailable", out
    assert "left parked" in out, out
    assert not loop.removals and not loop.comments


def test_a_missing_reviewer_record_is_an_error_not_a_negative_verdict(tmp_path, monkeypatch):
    mod = _load("cbe_missing_rec", SCRIPTS / "capability_block_expiry.py")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    gh = bin_ / "gh"
    gh.write_text("#!/bin/sh\necho '{\"headRefOid\": \"" + "e" * 40 + "\", \"files\": []}'\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    monkeypatch.setattr(mod, "REVIEWS_DIR", str(tmp_path / "reviews"))
    facts = mod.pr_facts("https://github.com/o/r/pull/5")
    assert facts["verdict"] is None
    assert facts.get("error"), facts


def test_a_failed_requeue_exits_partial(monkeypatch, capsys):
    mod = _load("cbe_requeue_main", SCRIPTS / "capability_block_expiry.py")

    class LS:
        class LinearAPIError(Exception):
            pass
        EXIT_NOOP = 4

    monkeypatch.setattr(mod, "_load_linear_sync", lambda: LS())
    monkeypatch.setattr(mod, "blocked_issues", lambda *a: [
        {"identifier": "ASK-6R", "state": {"type": "started"},
         "labels": {"nodes": [{"id": "l", "name": mod.BLOCK_LABEL}]}}])
    monkeypatch.setattr(mod, "merged_pr", lambda ls, ident: "https://github.com/o/r/pull/6")
    monkeypatch.setattr(mod, "pr_facts", lambda url: {
        "url": url, "head": "a" * 40, "verdict": "REQUEST CHANGES",
        "findings": ["major: x (f.py:1)"]})

    def sync(*args):
        if args[0] == "unblock":
            return 0, "removed"
        if args[0] == "requeue":
            return 1, "Linear refused issueUpdate"
        return 0, "ok"

    monkeypatch.setattr(mod, "_sync", sync)
    rc = mod._main(["--repo-project", "P", "--apply"])
    out = capsys.readouterr().out

    assert rc == mod.EXIT_PARTIAL, out
    assert '"unblock_failed": 1' in out, out
    assert '"merged_route_incomplete": 0' in out, out
    assert "still parked" in out, out


def test_the_sweep_fails_closed_when_gh_is_unavailable(tmp_path, monkeypatch, capsys):
    mod = _load("cbe_gh_down", SCRIPTS / "capability_block_expiry.py")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    gh = bin_ / "gh"
    gh.write_text("#!/bin/sh\necho 'gh: network down' >&2\nexit 1\n")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    monkeypatch.setattr(mod, "REVIEWS_DIR", str(tmp_path / "reviews"))

    class LS:
        class LinearAPIError(Exception):
            pass
        EXIT_NOOP = 4

    monkeypatch.setattr(mod, "_load_linear_sync", lambda: LS())
    monkeypatch.setattr(mod, "blocked_issues", lambda *a: [
        {"identifier": "ASK-8U", "state": {"type": "backlog"},
         "labels": {"nodes": [{"id": "l", "name": mod.BLOCK_LABEL}]}}])
    monkeypatch.setattr(mod, "merged_pr", lambda ls, ident: "https://github.com/o/r/pull/8")
    calls = []
    monkeypatch.setattr(mod, "_sync", lambda *a: calls.append(a) or (0, "ok"))

    rc = mod._main(["--repo-project", "P", "--apply"])
    out = capsys.readouterr().out

    assert rc == mod.EXIT_PARTIAL, out
    assert '"merged_route_unavailable": 1' in out, out
    assert "left parked" in out, out
    assert calls == [], calls


def _stub_main(mod, monkeypatch, identifier, verdict, complete=None, progress=None, requeue=None,
               label=None):
    """Drive _main through one merged issue, with the named linear-sync verbs failing."""
    class LS:
        class LinearAPIError(Exception):
            pass
        EXIT_NOOP = 4

    monkeypatch.setattr(mod, "_load_linear_sync", lambda: LS())
    monkeypatch.setattr(mod, "blocked_issues", lambda *a: [
        {"identifier": identifier, "state": {"type": "started"},
         "labels": {"nodes": [{"id": "l", "name": mod.BLOCK_LABEL}]}}])
    monkeypatch.setattr(mod, "merged_pr", lambda ls, ident: "https://github.com/o/r/pull/6")
    monkeypatch.setattr(mod, "pr_facts", lambda url: {
        "url": url, "head": "a" * 40, "files": ["src/x.py"], "verdict": verdict,
        "findings": ["major: the merged code is wrong (src/x.py:10)"]})
    calls = []

    def sync(*args):
        calls.append(args)
        verb = args[0]
        if verb == "unblock":
            return 0, "removed"
        if verb == "complete" and complete:
            return complete
        if verb == "progress" and progress:
            return progress
        if verb == "requeue" and requeue:
            return requeue
        if verb == "label" and label:
            return label
        return 0, "ok"

    monkeypatch.setattr(mod, "_sync", sync)
    return calls


def test_an_operational_complete_failure_restores_the_block_and_exits_partial(monkeypatch, capsys):
    """PR #1306 round 3: approved work that missed Done must not look like a healthy sweep."""
    mod = _load("cbe_complete_fail", SCRIPTS / "capability_block_expiry.py")
    calls = _stub_main(mod, monkeypatch, "ASK-6C", "APPROVE",
                       complete=(1, "BLOCK: ASK-6C: Linear did not move it to Done. Raw: {}"))

    rc = mod._main(["--repo-project", "P", "--apply"])
    out = capsys.readouterr().out

    assert rc == mod.EXIT_PARTIAL, out
    assert '"unblock_failed": 1' in out, out
    assert "block label was restored" in out, out
    assert "still parked" in out and "next sweep retries" in out, out
    assert ("label", "ASK-6C", mod.BLOCK_LABEL) in calls, calls


def test_a_failed_findings_post_restores_the_block_and_exits_partial(monkeypatch, capsys):
    """PR #1306 round 3: a requeued ticket that lost its findings must be retried."""
    mod = _load("cbe_findings_fail", SCRIPTS / "capability_block_expiry.py")
    calls = _stub_main(mod, monkeypatch, "ASK-6F", "REQUEST CHANGES",
                       progress=(1, "Linear refused commentCreate"))

    rc = mod._main(["--repo-project", "P", "--apply"])
    out = capsys.readouterr().out

    assert rc == mod.EXIT_PARTIAL, out
    assert '"unblock_failed": 1' in out, out
    assert "block label restored" in out, out
    assert "still parked" in out and "next sweep retries" in out, out
    assert ("label", "ASK-6F", mod.BLOCK_LABEL) in calls, calls


def test_an_intentional_done_gate_refusal_is_not_a_failed_route(monkeypatch, capsys):
    """The closeout gate's refusal is the designed requeue path, not an outage."""
    mod = _load("cbe_gate_refusal", SCRIPTS / "capability_block_expiry.py")
    calls = _stub_main(mod, monkeypatch, "ASK-6G", "APPROVE",
                       complete=(5, "REFUSED: ASK-6G: not moved to Done: "
                                    "1 Done-when item(s) are unchecked, first: 'a test shows it'"))

    rc = mod._main(["--repo-project", "P", "--apply"])
    out = capsys.readouterr().out

    assert rc == mod.EXIT_OK, out
    assert '"unblock_failed": 0' in out, out
    assert '"merged_route_incomplete": 0' in out, out
    assert "requeued to the pool" in out, out
    assert not any(a[0] == "label" for a in calls), calls


def test_a_failed_findings_post_with_a_failed_restore_has_no_automatic_retry(monkeypatch, capsys):
    """If the block cannot be put back, the run must say the findings are unrecoverable."""
    mod = _load("cbe_restore_fail", SCRIPTS / "capability_block_expiry.py")
    calls = _stub_main(mod, monkeypatch, "ASK-6X", "REQUEST CHANGES",
                       progress=(1, "Linear refused commentCreate"),
                       label=(1, "Linear refused issueAddLabel"))

    rc = mod._main(["--repo-project", "P", "--apply"])
    out = capsys.readouterr().out

    assert rc == mod.EXIT_PARTIAL, out
    assert '"merged_route_incomplete": 1' in out, out
    assert "could NOT be restored" in out, out
    assert "no automatic retry" in out, out
    assert ("label", "ASK-6X", mod.BLOCK_LABEL) in calls, calls


def test_a_done_move_whose_comment_failed_does_not_restore_the_block(monkeypatch, capsys):
    """complete reached Done; the block must not go back onto a completed ticket."""
    mod = _load("cbe_done_comment_fail", SCRIPTS / "capability_block_expiry.py")
    calls = _stub_main(mod, monkeypatch, "ASK-6D", "APPROVE",
                       complete=(1, "BLOCK: ASK-6D: moved to Done, but the comment did not post"))

    rc = mod._main(["--repo-project", "P", "--apply"])
    out = capsys.readouterr().out

    assert rc == mod.EXIT_PARTIAL, out
    assert '"merged_route_incomplete": 1' in out, out
    assert "moved to Done" in out and "comment did NOT post" in out, out
    assert "block label restored" not in out, out
    assert not any(a[0] == "label" for a in calls), calls