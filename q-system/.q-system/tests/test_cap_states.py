"""test_cap_states.py: every cap-ladder state row is real, and the table is whole.

Driven through the real CLI with the fixture worlds in
scripts/test/test_cap_ladder.py. All state is in tmp dirs.
"""
from __future__ import annotations

import ast
import contextlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


T = _load("test_cap_ladder_cases", SCRIPTS / "test/test_cap_ladder.py")
RC = _load("test_cap_ladder_review_caps_cases", SCRIPTS / "test/test_cap_ladder_review_caps.py")
CS = _load("cap_states", SCRIPTS / "cap_states.py")
LADDER = SCRIPTS / "cap-ladder.py"
HEAD = "a" * 40


def world(tmp_path) -> dict:
    return RC.world(str(tmp_path))


def state(env: dict) -> dict:
    p = Path(env["CAP_LADDER_STATE"])
    return json.loads(p.read_text()) if p.exists() else {}


def put_row(env: dict, issue: str, **fields) -> dict:
    p = Path(env["CAP_LADDER_STATE"])
    p.parent.mkdir(parents=True, exist_ok=True)
    st = state(env)
    row = st.get(issue) or {}
    row.update(fields)
    st[issue] = row
    p.write_text(json.dumps(st))
    return row


def rewrite_row(env: dict, issue: str, row: dict) -> None:
    p = Path(env["CAP_LADDER_STATE"])
    st = state(env)
    st[issue] = row
    p.write_text(json.dumps(st))


def report(env: dict) -> list:
    p = Path(env["CAP_LADDER_REPORT"])
    return (json.loads(p.read_text()).get("rows") or []) if p.exists() else []


def capout(env: dict, issue: str = "ASK-1") -> None:
    T.led(env, "record-capout", issue, "capped")

def ledger_row(env: dict, issue: str = "ASK-1") -> dict:
    p = Path(env["CAP_LADDER_ATTEMPTS"])
    return (json.loads(p.read_text()).get(issue) or {}) if p.exists() else {}




def pr_state(env: dict, number: int = 10) -> str:
    w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
    return next((p.get("state") for p in w.get("o/r", []) if int(p.get("number")) == number), "")


def rung(env: dict, issue: str = "ASK-1") -> int:
    return int((state(env).get(issue) or {}).get("rung", 0) or 0)


def run_case(env: dict, state_id: str, *, issue: str = "ASK-1", pr: int | None = 10,
             pr_open: bool | None = True, review_delta: int = 0, model_delta: int = 0,
             rung_before: int | None = None, rung_after: int | None = None,
             exhausted: bool | None = None, ladder_args: tuple = ()):
    before_reviews = len(T.log(env, "reviewer"))
    before_models = len(T.log(env, "fable"))
    before_rung = rung(env, issue) if rung_before is None else rung_before
    out = T.ladder(env, "--apply", *ladder_args)
    rows = [r for r in report(env) if r.get("issue") == issue and r.get("state") == state_id]
    assert rows, (state_id, out, report(env))
    row = rows[-1]
    assert len(T.log(env, "reviewer")) - before_reviews == review_delta, (state_id, out)
    assert len(T.log(env, "fable")) - before_models == model_delta, (state_id, out)
    if pr_open is not None:
        assert (pr_state(env, pr) == "OPEN") is pr_open, (state_id, out, pr_state(env, pr))
    if rung_after is None:
        assert rung(env, issue) == before_rung, (state_id, out, state(env).get(issue))
    else:
        assert rung(env, issue) == rung_after, (state_id, out, state(env).get(issue))
    if exhausted is not None:
        assert bool(row.get("exhausted")) is exhausted, (state_id, row)
        if exhausted:
            assert row.get("red") is True
    return out, row


def mark_read(env: dict, issue: str = "ASK-1", pr: int = 10, head: str = HEAD) -> None:
    RC.mark_read(env, issue, pr, head)


def run_record(env: dict, *, issue: str = "ASK-1", slug: str = "o/r", pr: int = 10,
               branch: str = "sana/ask-1", head: str = HEAD, outcome: str = "ran",
               at: str = "", run_id: str = "run-1", kind: str = "rework") -> None:
    argv = [sys.executable, str(LADDER), "run-record", "--slug", slug, "--pr", str(pr),
            "--branch", branch, "--head-before", head, "--head-after", head,
            "--run-id", run_id, "--kind", kind, "--outcome", outcome]
    if at:
        argv += ["--at", at]
    subprocess.run(argv, env=env, capture_output=True, text=True, check=True)


CAP_AT = "2026-11-09T00:00:00Z"


def rearm_cap(env: dict, issue: str = "ASK-1", *, attempts: bool = False) -> None:
    """Write the same cap event again, as when a rung's clear did not land."""
    p = Path(env["CAP_LADDER_ATTEMPTS"])
    data = json.loads(p.read_text()) if p.exists() else {}
    entry = data.get(issue) or {}
    if attempts:
        for key in ("capout", "capout_at", "capout_why", "capout_noticed"):
            entry.pop(key, None)
        entry.update(count=3, last=CAP_AT)
    else:
        for key in ("count", "stuck_paged", "conflict_paged"):
            entry.pop(key, None)
        entry.pop("capout_noticed", None)
        entry.update(capout=True, capout_at=CAP_AT, capout_why="capped")
    data[issue] = entry
    p.write_text(json.dumps(data))


def dispute_world(env: dict, claims: list, head: str = HEAD) -> Path:
    p = Path(env["CAP_LADDER_REVIEWS"]) / "o_r__pr-10.dispute.json"
    p.write_text(json.dumps({"head": head, "slug": "o/r", "pr": 10, "issue": "ASK-1",
                             "review": "r.md", "claims": claims}))
    return p


def fake_settler(tmp_path: Path, env: dict, outcome: str = "true") -> None:
    script = tmp_path / "settler.py"
    script.write_text("import json,sys\n"
                      f"print(json.dumps({{'results': [{{'outcome': {outcome!r}, 'why': 'test'}}]}}))\n")
    env["CAP_LADDER_REVIEW_DISPUTE"] = f"{sys.executable} {script}"


def test_facts_unreadable(tmp_path):
    env = world(tmp_path)
    capout(env)
    fx = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
    rows = json.loads(fx.read_text())
    rows.pop("ASK-1")
    fx.write_text(json.dumps(rows))
    for i in range(4):
        out, row = run_case(env, "facts_unreadable", review_delta=0, model_delta=0,
                            rung_before=0, rung_after=0, exhausted=(i == 3))
        if i < 3:
            assert not row.get("exhausted")


def test_bad_verdict_record_is_facts_unreadable(tmp_path):
    env = world(tmp_path)
    capout(env)
    p = Path(env["CAP_LADDER_REVIEWS"]) / "o_r__pr-10.verdict.json"
    p.write_text("{not json")
    out, row = run_case(env, "facts_unreadable", review_delta=0, model_delta=0,
                        rung_before=0, rung_after=0, pr_open=True)
    assert "does not parse" in (row.get("waiting_on") or ""), (out, row)
    assert not T.log(env, "reviewer")
    assert not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))


def test_ticket_closed_no_pr(tmp_path):
    env = world(tmp_path)
    T.world(env, **{"o/r": []})
    capout(env, "ASK-3")
    env["KIPI_JOB_EFFECT_DIR"] = str(tmp_path / "job-effect")
    for _ in range(2):
        out = T.ladder(env, "--apply")
        rows = [r for r in report(env) if r.get("issue") == "ASK-3"
                and r.get("state") == "ticket_closed_no_pr"]
        assert rows, (out, report(env))
        assert not rows[-1].get("exhausted")
        assert "ASK-3" not in state(env), state(env).get("ASK-3")
    receipts = (tmp_path / "job-effect" / "com.kipi.cap-ladder.jsonl").read_text().splitlines()
    rows = [json.loads(line) for line in receipts]
    assert len(rows) == 2
    assert [(r["planned"], r["failed"]) for r in rows] == [(0, 0), (0, 0)], rows


def test_no_target(tmp_path):
    env = world(tmp_path)
    T.world(env, **{"o/r": []})
    for _ in range(3):
        T.led(env, "bump-attempt", "ASK-4", "no PR opened")
    for i in range(4):
        run_case(env, "no_target", issue="ASK-4", pr=None, pr_open=None,
                 review_delta=0, model_delta=0, rung_before=0, rung_after=0,
                 exhausted=(i == 3))


def test_lane_held(tmp_path):
    env = world(tmp_path)
    capout(env)
    T.lane(env, "ASK-1", "2026-11-10T04:40:00Z")
    run_case(env, "lane_held", review_delta=0, model_delta=0, rung_before=0, rung_after=0)


def test_step_running(tmp_path):
    env = world(tmp_path)
    capout(env)
    lock = Path(env["CAP_LADDER_STATE"]).parent / "steps/ASK-1.lock"
    lock.parent.mkdir(parents=True)
    with open(lock, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run_case(env, "step_running", review_delta=0, model_delta=0, rung_before=0, rung_after=0)


def test_run_live(tmp_path):
    env = world(tmp_path)
    capout(env)
    (Path(env["W"]) / "ps.txt").write_text("999999 python3 /x/cap-ladder.py --issue ASK-1\n")
    run_case(env, "run_live", review_delta=0, model_delta=0, rung_before=0, rung_after=0)


def test_approved_waits(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_UNREAD"] = "1"
    pr = {"number": 10, "headRefName": "sana/ask-1", "headRefOid": HEAD,
          "title": "fix (ASK-1)", "baseRefName": "main", "url": "u/10", "state": "OPEN",
          "statusCheckRollup": RC.GREEN, "mergeable": "MERGEABLE", "isDraft": False,
          "autoMergeRequest": {"mergeMethod": "SQUASH"}}
    T.world(env, **{"o/r": [pr]})
    RC.record(env, 10, 2, "APPROVE", HEAD)
    capout(env)
    run_case(env, "approved_waits", review_delta=0, model_delta=0,
             rung_before=0, rung_after=0)


def test_superseded(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="canceled")
    T.world(env, branches={"sana/ask-1": 2},
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s1"})
    capout(env)
    run_case(env, "superseded", review_delta=0, model_delta=0,
             rung_before=0, rung_after=0, pr_open=False)
    assert "ASK-1" not in state(env), state(env).get("ASK-1")


def test_superseded_tries(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="canceled")
    T.world(env, branches={"sana/ask-1": 2}, close_fails=True,
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s1"})
    capout(env)
    for i in range(4):
        run_case(env, "superseded", review_delta=0, model_delta=0,
                 rung_before=0, rung_after=0, pr_open=True, exhausted=(i == 3))


def test_ticket_canceled(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="canceled")
    T.world(env, branches={"sana/ask-1": 2},
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
    capout(env)
    run_case(env, "ticket_canceled", review_delta=0, model_delta=0,
             rung_before=0, rung_after=0, pr_open=False)
    assert "ASK-1" not in state(env), state(env).get("ASK-1")


def duplicate_world(tmp_path, survivor: str = "ASK-2", *, close_fails: bool = False):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="duplicate",
                  relations={"nodes": [{"type": "duplicate",
                                       "relatedIssue": {"identifier": survivor}}]})
    T.world(env, branches={"sana/ask-1": 2}, close_fails=close_fails,
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
    capout(env)
    return env


def test_duplicate_comments_survivor_once_before_close(tmp_path):
    env = duplicate_world(tmp_path, close_fails=True)
    out = T.ladder(env, "--apply")
    assert pr_state(env, 10) == "OPEN", out
    T.world(env, close_fails=False)
    out = T.ladder(env, "--apply")
    assert pr_state(env, 10) == "CLOSED", (out, T.log(env, "gh"))
    notes = [c for c in T.log(env, "sync") if c[:2] == ["progress", "ASK-2"]]
    assert len(notes) == 1, notes
    assert all(x in notes[0][2] for x in ("PR #10", "sana/ask-1", HEAD)), notes
    assert any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))


def test_duplicate_without_readable_survivor_stays_open(tmp_path):
    env = duplicate_world(tmp_path, survivor="ASK-404")
    out = T.ladder(env, "--apply")
    assert pr_state(env, 10) == "OPEN", (out, T.log(env, "gh"))
    assert not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))


def test_ticket_canceled_fresh_read_failure_is_facts_unreadable(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="canceled")
    T.world(env, branches={"sana/ask-1": 2}, drop_linear_at_head_read=True,
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
    capout(env)
    out = T.ladder(env, "--apply")
    assert pr_state(env, 10) == "OPEN", (out, T.log(env, "gh"))
    assert not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))
    assert any(r.get("state") == "facts_unreadable" for r in report(env)), report(env)


def test_ticket_canceled_tries(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="canceled")
    T.world(env, branches={"sana/ask-1": 2}, close_fails=True,
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
    capout(env)
    for i in range(4):
        run_case(env, "ticket_canceled", review_delta=0, model_delta=0,
                 rung_before=0, rung_after=0, pr_open=True, exhausted=(i == 3))


def done_world(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="completed")
    T.world(env, branches={"sana/ask-1": 2},
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
    capout(env)
    put_row(env, "ASK-1", rung=3, history=[{"rung": r, "name": "x", "at": "2026-11-09T00:00:00+00:00",
                                            "pr": 10, "branch": "sana/ask-1", "head": "0" * 40}
                                           for r in (1, 2, 3)])
    return env


def test_canceled_head_mark_reopens_instead_of_closing(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="canceled")
    T.world(env, branches={"sana/ask-1": 2},
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
    capout(env)
    put_row(env, "ASK-1", rung=5, canceled_head="b" * 40,
            history=[{"rung": 5, "name": "decide", "at": "2026-11-09T00:00:00+00:00",
                      "pr": 10, "branch": "sana/ask-1", "head": "b" * 40}])
    T.finish_ran(env, "ASK-1", 10, "sana/ask-1", HEAD)
    out = T.ladder(env, "--apply")
    assert pr_state(env, 10) == "OPEN", (out, T.log(env, "gh"))
    assert {"op": "state", "issue": "ASK-1", "type": "backlog"} in T.writes(env), T.writes(env)
    notes = [c for c in T.log(env, "sync")
             if c[:2] == ["progress", "ASK-1"] and "not on main" in c[2]]
    assert len(notes) == 1 and "PR #10" in notes[0][2], notes
    assert not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))
    assert rung(env) == 4, state(env)
    assert any(r.get("state") == "done_not_landed" for r in report(env)), report(env)


def test_reopen_comment_is_retried_before_finish(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="backlog")
    T.world(env, branches={"sana/ask-1": 2},
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
    capout(env)
    put_row(env, "ASK-1", rung=3, finish_reopen={
        "key": f"10:{HEAD}", "pr": 10, "head": HEAD, "commented": False,
        "reason": "its work is not on main"})
    out = T.ladder(env, "--apply")
    notes = [c for c in T.log(env, "sync")
             if c[:2] == ["progress", "ASK-1"] and "Reopened by" in c[2]]
    assert len(notes) == 1 and "PR #10" in notes[0][2], (out, T.log(env, "sync"))
    assert rung(env) == 4, (out, state(env))
    assert "finish_reopen" not in state(env)["ASK-1"]


def test_done_not_landed(tmp_path):
    env = done_world(tmp_path)
    env["KIPI_JOB_EFFECT_DIR"] = str(tmp_path / "job-effect")
    out = T.ladder(env, "--apply")
    rows = [r for r in report(env) if r.get("issue") == "ASK-1" and r.get("state") == "done_not_landed"]
    assert rows, (out, report(env))
    assert {"op": "state", "issue": "ASK-1", "type": "backlog"} in T.writes(env), T.writes(env)
    notes = [c for c in T.log(env, "sync")
             if c[:2] == ["progress", "ASK-1"] and "not on main" in c[2]]
    assert len(notes) == 1 and "PR #10" in notes[0][2], notes
    assert rung(env) == 4, state(env)
    assert pr_state(env, 10) == "OPEN"
    assert any(r.get("state") == "finish_due" for r in report(env)), report(env)
    assert not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))


def test_done_not_landed_refusal_counts_and_exhausts(tmp_path):
    env = done_world(tmp_path)
    env["CAP_LADDER_LINEAR_FAIL"] = "state"
    env["KIPI_JOB_EFFECT_DIR"] = str(tmp_path / "job-effect")
    for i in range(4):
        out = T.ladder(env, "--apply")
        rows = [r for r in report(env) if r.get("issue") == "ASK-1"
                and r.get("state") == "done_not_landed"]
        assert rows, (i, out, report(env))
        assert rung(env) == 3, state(env)
        assert pr_state(env, 10) == "OPEN"
        assert bool(rows[-1].get("exhausted")) is (i == 3), rows[-1]
    receipts = [json.loads(x) for x in
                (tmp_path / "job-effect" / "com.kipi.cap-ladder.jsonl").read_text().splitlines()]
    assert receipts[-1]["planned"] == 1 and receipts[-1]["failed"] == 1, receipts


def test_dispute_open(tmp_path):
    env = world(tmp_path)
    capout(env)
    fake_settler(tmp_path, env, "true")
    for i in range(2):
        dispute_world(env, [{"finding": f"claim {i}"}])
        run_case(env, "dispute_open", review_delta=0, model_delta=0,
                 rung_before=0, rung_after=0, pr_open=True, exhausted=(i == 1))


def judge_world(tmp_path):
    env = world(tmp_path)
    capout(env)
    RC.use_judge_reviewer(env, str(tmp_path), "exit1")
    path = dispute_world(env, [{"finding": "unsettled"}])
    checksum = __import__("hashlib").sha256(path.read_bytes()).hexdigest()
    key = f"{HEAD}:{checksum}"
    put_row(env, "ASK-1", disputes={key: {"head": HEAD, "results": [
        {"finding": 1, "outcome": "unsettled"}]}})
    return env


def test_judge_due(tmp_path):
    env = judge_world(tmp_path)
    env["CAP_TEST_NO_REWORK"] = "1"
    for i in range(4):
        if i:
            row = state(env)["ASK-1"]
            for key in ("handled", "last_at", "handled_head"):
                row.pop(key, None)
            rewrite_row(env, "ASK-1", row)
            capout(env)
        out = T.ladder(env, "--apply")
        rows = [r for r in report(env) if r.get("state") == "judge_due"]
        assert rows, (i, out, report(env))
        assert pr_state(env, 10) == "OPEN"
        if i == 3:
            assert rows[-1].get("exhausted") is True
            assert len(T.log(env, "reviewer")) == 3
        else:
            assert not rows[-1].get("exhausted")
            assert len(T.log(env, "reviewer")) == i + 1


def test_approved_then_moved(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_UNREAD"] = "1"
    RC.record(env, 10, 3, "APPROVE", "c" * 40)
    for i in range(4):
        run_case(env, "approved_then_moved", review_delta=(1 if i < 3 else 0),
                 model_delta=0, rung_before=0, rung_after=0, pr_open=True,
                 exhausted=(i == 3))


def refusal_record(env: dict, reason: str = "cap reached", actor: str = "the worker") -> None:
    p = Path(env["CAP_LADDER_REVIEWS"]) / "o_r__pr-10.refused.json"
    p.write_text(json.dumps({"pr": 10, "slug": "o/r", "head_sha": HEAD,
                             "reason": reason, "next_actor": actor,
                             "at": "2026-11-09T04:40:00+00:00"}))


def test_review_refused(tmp_path):
    env = world(tmp_path)
    capout(env)
    refusal_record(env)
    for i in range(4):
        run_case(env, "review_refused", review_delta=0, model_delta=0,
                 rung_before=0, rung_after=0, pr_open=True, exhausted=(i == 3))


def checkout(env, tmp_path) -> None:
    """The repo's checkout: a read of an unread head needs one."""
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": str(tmp_path)}])


def test_unread_head(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_UNREAD"] = "1"
    checkout(env, tmp_path)
    capout(env)
    # The stub reviewer leaves no verdict. While no reviewer answers on any PR that is an outage:
    # four tries, more than the three that count, and still no step (ASK-7786).
    for i in range(4):
        run_case(env, "unread_head", review_delta=1, model_delta=0, rung_before=0, rung_after=0, pr_open=True)
    # Another PR gets its verdict: from here two more failed tries wait, and the third counts to three.
    (Path(env["CAP_LADDER_REVIEWS"]) / "o_other__pr-77.verdict.json").write_text(json.dumps(
        {"pr": 77, "verdict": "APPROVE", "usable": True, "head_sha": "7" * 40, "ts": "2026-11-09T05:00:00Z",
         "reviewed_by": "claude-opus-5"}))
    for i in range(2):
        run_case(env, "unread_head", review_delta=1, model_delta=0, rung_before=0, rung_after=0, pr_open=True)
    run_case(env, "read_and_capped", review_delta=0, model_delta=1, rung_before=0, rung_after=1, pr_open=True)


def test_ci_running(tmp_path):
    env = world(tmp_path)
    pr = {"number": 10, "headRefName": "sana/ask-1", "headRefOid": HEAD,
          "title": "fix (ASK-1)", "baseRefName": "main", "url": "u/10", "state": "OPEN",
          "statusCheckRollup": RC.PENDING}
    T.world(env, **{"o/r": [pr]})
    capout(env)
    for i in range(7):
        run_case(env, "ci_running", review_delta=0, model_delta=0,
                 rung_before=0, rung_after=0, pr_open=True, exhausted=(i == 6))


def test_fleet_refusal(tmp_path):
    env = T.fleet_refusal_world(tmp_path, [("ASK-1", "linear-identity"),
                                           ("ASK-2", "linear-identity"),
                                           ("ASK-3", "linear-identity")])
    out = T.ladder(env, "--fixture", "--apply")
    rows = [r for r in report(env) if r.get("state") == "fleet_refusal"]
    assert {r["issue"] for r in rows} == {"ASK-1", "ASK-2", "ASK-3"}, (out, report(env))
    assert pr_state(env, 10) == "OPEN"
    assert not T.log(env, "reviewer") and not T.log(env, "fable")


def test_over_limit(tmp_path):
    env = world(tmp_path)
    RC.add_issue(env, "ASK-2")
    T.world(env, **{"o/r": [
        {"number": 10, "headRefName": "sana/ask-1", "headRefOid": HEAD,
         "title": "fix (ASK-1)", "baseRefName": "main", "url": "u/10", "state": "OPEN"},
        {"number": 20, "headRefName": "sana/ask-2", "headRefOid": "b" * 40,
         "title": "fix (ASK-2)", "baseRefName": "main", "url": "u/20", "state": "OPEN"},
    ]})
    capout(env, "ASK-1")
    capout(env, "ASK-2")
    out, _ = run_case(env, "over_limit", issue="ASK-2", pr=20, review_delta=0,
                      model_delta=1, rung_before=0, rung_after=0,
                      ladder_args=("--limit", "1"))
    assert "over the limit" in out


def test_close_interrupted(tmp_path):
    env = world(tmp_path)
    capout(env)
    put_row(env, "ASK-1", rung=4,
            history=[{"rung": 4, "name": "finish", "at": "2026-11-09T00:00:00+00:00",
                      "pr": 10, "branch": "sana/ask-1", "head": "0" * 40}],
            pending_close={"kind": "CLOSE", "evidence": "e", "rca": "r"},
            pending_close_head=HEAD)
    T.finish_ran(env, "ASK-1", 10, "sana/ask-1", HEAD)
    env["CAP_LADDER_LINEAR_FAIL"] = "state"
    for i in range(4):
        run_case(env, "close_interrupted", review_delta=0, model_delta=0,
                 rung_before=4, rung_after=4, pr_open=True, exhausted=(i == 3))


def test_close_interrupted_closes(tmp_path):
    env = world(tmp_path)
    capout(env)
    put_row(env, "ASK-1", rung=4,
            history=[{"rung": 4, "name": "finish", "at": "2026-11-09T00:00:00+00:00",
                      "pr": 10, "branch": "sana/ask-1", "head": "0" * 40}],
            pending_close={"kind": "CLOSE", "evidence": "e", "rca": "r"},
            pending_close_head=HEAD)
    T.finish_ran(env, "ASK-1", 10, "sana/ask-1", HEAD)
    run_case(env, "close_interrupted", review_delta=0, model_delta=0,
             rung_before=4, rung_after=5, pr_open=False)


def decide_world(tmp_path, answers, state_tries: int | None = None):
    env = world(tmp_path)
    capout(env)
    put_row(env, "ASK-1", rung=4,
            history=[{"rung": 4, "name": "finish", "at": "2026-11-09T00:00:00+00:00",
                      "pr": 10, "branch": "sana/ask-1", "head": "0" * 40}])
    if state_tries is not None:
        key = f"o/r#10@{HEAD}:decide_due"
        put_row(env, "ASK-1", states={key: state_tries})
    T.finish_ran(env, "ASK-1", 10, "sana/ask-1", HEAD)
    T.world(env, fable={"ASK-1": list(answers)})
    return env


def test_decide_due(tmp_path):
    env = decide_world(tmp_path, [T.CLOSE_ANSWER])
    run_case(env, "decide_due", review_delta=0, model_delta=1,
             rung_before=4, rung_after=5, pr_open=False)


def test_decide_due_exhausted(tmp_path):
    env = decide_world(tmp_path, [], state_tries=1)
    run_case(env, "decide_due", review_delta=0, model_delta=0,
             rung_before=4, rung_after=4, pr_open=True, exhausted=True)


def test_decide_unusable(tmp_path):
    env = world(tmp_path)
    capout(env)
    put_row(env, "ASK-1", rung=4,
            history=[{"rung": 4, "name": "finish", "at": "2026-11-09T00:00:00+00:00",
                      "pr": 10, "branch": "sana/ask-1", "head": "0" * 40}])
    T.finish_ran(env, "ASK-1", 10, "sana/ask-1", HEAD)
    T.world(env, fable={"ASK-1": [T.SPLIT_ANSWER, T.SPLIT_ANSWER]})
    run_case(env, "decide_unusable", review_delta=0, model_delta=2,
             rung_before=4, rung_after=4, pr_open=True)
    # The same head is not asked again once its one decide_unusable try is used.
    put_row(env, "ASK-1", handled=[], last_at="2026-11-01T00:00:00+00:00")
    run_case(env, "decide_unusable", review_delta=0, model_delta=0,
             rung_before=4, rung_after=4, pr_open=True, exhausted=True)


def test_already_built(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", labels=["owner:sana", "step0:already-built"])
    capout(env)
    for i in range(4):
        run_case(env, "already_built", review_delta=0, model_delta=0,
                 rung_before=0, rung_after=0, pr_open=True, exhausted=(i == 3))


def rework_world(tmp_path, head: str = HEAD):
    env = world(tmp_path)
    capout(env)
    put_row(env, "ASK-1", rung=1, history=[{"rung": 1, "name": "rca",
                                            "at": "2026-11-09T00:00:00+00:00",
                                            "pr": 10, "branch": "sana/ask-1", "head": head}])
    return env


def test_waits_for_rework(tmp_path):
    env = rework_world(tmp_path)
    run_case(env, "waits_for_rework", review_delta=0, model_delta=0,
             rung_before=1, rung_after=1, pr_open=True)


def test_waits_for_rework_head_moved(tmp_path):
    env = rework_world(tmp_path, head="0" * 40)
    run_case(env, "read_and_capped", review_delta=0, model_delta=1,
             rung_before=1, rung_after=2, pr_open=True)


def test_waits_for_rework_run_ended_at_same_head(tmp_path):
    env = rework_world(tmp_path)
    run_record(env, at="2026-11-09T01:00:00+00:00")
    run_case(env, "read_and_capped", review_delta=0, model_delta=1,
             rung_before=1, rung_after=2, pr_open=True)


def test_waits_for_rework_old_run_waits(tmp_path):
    env = rework_world(tmp_path)
    run_record(env, at="2026-11-08T01:00:00+00:00")
    run_case(env, "waits_for_rework", review_delta=0, model_delta=0,
             rung_before=1, rung_after=1, pr_open=True)


def test_waits_for_rework_tries_used_is_failed_effect(tmp_path):
    env = rework_world(tmp_path)
    put_row(env, "ASK-1", states={f"o/r#10@{HEAD}:waits_for_rework": 12})
    env["KIPI_JOB_EFFECT_DIR"] = str(tmp_path / "job-effect")
    out = T.ladder(env, "--apply")
    rows = [r for r in report(env) if r.get("state") == "waits_for_rework"]
    assert rows and rows[-1].get("exhausted") is True and rows[-1].get("red") is True, (out, report(env))
    assert rung(env) == 1 and pr_state(env, 10) == "OPEN"
    receipts = [json.loads(x) for x in
                (tmp_path / "job-effect" / "com.kipi.cap-ladder.jsonl").read_text().splitlines()]
    assert receipts[-1]["planned"] == 1 and receipts[-1]["failed"] == 1, receipts


def test_reviewer_cap_refusal_is_the_ladders_turn(tmp_path):
    """The reviewer names cap-ladder.py in every refusal it writes, so the ladder acts."""
    env = world(tmp_path)
    capout(env)
    refusal_record(env, "review cap reached (3)", actor="cap-ladder.py")
    run_case(env, "read_and_capped", review_delta=0, model_delta=1,
             rung_before=0, rung_after=1, pr_open=True)


def test_reviewer_cap_refusal_at_an_unread_head_buys_one_review(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_UNREAD"] = "1"
    checkout(env, tmp_path)
    capout(env)
    refusal_record(env, "review cap reached (3)", actor="cap-ladder.py")
    run_case(env, "unread_head", review_delta=1, model_delta=0,
             rung_before=0, rung_after=0, pr_open=True)


def test_suffix_branch_after_a_rung_goes_to_finish(tmp_path):
    """No worker run serves this branch, so nothing would end a wait for rework."""
    env = world(tmp_path)
    prs = json.loads((Path(env["W"]) / "gh-world.json").read_text())["o/r"]
    T.world(env, **{"o/r": [dict(p, headRefName="sana/ask-1-suffix") if p["number"] == 10 else p
                            for p in prs]})
    capout(env)
    run_case(env, "read_and_capped", model_delta=1, rung_before=0, rung_after=1, pr_open=True)
    rearm_cap(env)
    # A hand run names the step the ladder takes, so the wrong name is refused.
    wrong = T.ladder(env, "--issue", "ASK-1", "--rung", "runner")
    assert "refused: the next rung is finish, not runner" in wrong, wrong
    run_case(env, "finish_due", model_delta=1, rung_before=1, rung_after=4, pr_open=True)
    assert state(env)["ASK-1"]["finish"]["branch"] == "sana/ask-1-suffix"


def test_suffix_branch_whose_round_went_to_this_head_goes_to_finish(tmp_path):
    """Rung 1 was taken on an older PR and its round read this head."""
    env = world(tmp_path)
    prs = json.loads((Path(env["W"]) / "gh-world.json").read_text())["o/r"]
    T.world(env, **{"o/r": [dict(p, headRefName="sana/ask-1-suffix") if p["number"] == 10 else p
                            for p in prs]})
    capout(env)
    Path(env["CAP_LADDER_STATE"]).parent.mkdir(parents=True, exist_ok=True)
    rewrite_row(env, "ASK-1", {"rung": 1, "history": [{
        "rung": 1, "head": "c" * 40, "pr": 9, "branch": "sana/ask-1-suffix",
        "at": "2026-11-08T00:00:00+00:00", "round_pr": 10, "round_head": HEAD,
        "sigs": ["reviewcap:o/r#9"]}]})
    run_case(env, "finish_due", model_delta=1, rung_before=1, rung_after=4, pr_open=True)


def test_read_and_capped(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_NO_REWORK"] = "1"
    capout(env)
    for i in range(4):
        if i:
            row = state(env)["ASK-1"]
            row["rung"] = 0
            row["history"] = []
            for key in ("handled", "last_at", "handled_head", "decision"):
                row.pop(key, None)
            rewrite_row(env, "ASK-1", row)
            capout(env)
        run_case(env, "read_and_capped", review_delta=0, model_delta=(1 if i < 3 else 0),
                 rung_before=0, rung_after=(1 if i < 3 else 0), pr_open=True,
                 exhausted=(i == 3))


def test_finish_due(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_NO_REWORK"] = "1"
    capout(env)
    put_row(env, "ASK-1", rung=3, history=[{"rung": r, "name": "x",
                                            "at": "2026-11-09T00:00:00+00:00",
                                            "pr": 10, "branch": "sana/ask-1", "head": "0" * 40}
                                           for r in (1, 2, 3)])
    for i in range(4):
        if i:
            row = state(env)["ASK-1"]
            for key in ("handled", "last_at", "handled_head"):
                row.pop(key, None)
            row["history"][-1]["head"] = "0" * 40
            rewrite_row(env, "ASK-1", row)
            capout(env)
        if i < 3:
            run_case(env, "finish_due", review_delta=0, model_delta=1,
                     rung_before=(3 if i == 0 else 4), rung_after=4, pr_open=True)
        else:       # three finishes asked for, none ran: decide is next, and the PR waits no longer
            run_case(env, "decide_unusable", review_delta=0, model_delta=2,
                     rung_before=4, rung_after=4, pr_open=True)


# ---- table-wide checks -----------------------------------------------------

CASE_IDS = {
    "facts_unreadable", "ticket_closed_no_pr", "no_target",
    "lane_held", "run_live", "approved_waits", "superseded", "ticket_canceled",
    "done_not_landed", "dispute_open", "judge_due", "approved_then_moved",
    "review_refused", "unread_head", "ci_running", "fleet_refusal", "over_limit",
    "close_interrupted", "decide_unusable", "already_built", "waits_for_rework",
    "read_and_capped", "finish_due", "decide_due", "second_seat_due", "step_running",
}
PENDING = set()


def test_ids_cases_and_enter_calls_match():
    table_ids = {r["id"] for r in CS.load()["states"]}
    assert PENDING == set()
    assert table_ids == CASE_IDS | PENDING
    tree = ast.parse(LADDER.read_text())
    called = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "enter" and len(node.args) >= 3
                and isinstance(node.args[2], ast.Constant)
                and isinstance(node.args[2].value, str)):
            called.add(node.args[2].value)
    assert called == CASE_IDS, table_ids ^ called
    assert not (PENDING & called)


def test_every_main_loop_exit_has_enter():
    tree = ast.parse(LADDER.read_text())
    loop = None
    for node in ast.walk(tree):
        if (isinstance(node, ast.For) and isinstance(node.iter, ast.Call)
                and isinstance(node.iter.func, ast.Name) and node.iter.func.id == "turns"):
            loop = node
    assert loop is not None
    inner = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}

    def call_enter(stmt) -> bool:
        return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                   and n.func.id in ("enter", "step_runs", "start_step", "read_siblings", "delta_step") for n in ast.walk(stmt))

    def walk(body, entered: bool) -> bool:
        for stmt in body:
            if isinstance(stmt, ast.If):
                yes = walk(stmt.body, entered)
                no = walk(stmt.orelse, entered) if stmt.orelse else entered
                entered = yes and no
                continue
            if isinstance(stmt, (ast.For, ast.While)):
                entered = walk(stmt.body, entered)
                continue
            if isinstance(stmt, (ast.Continue, ast.Return)):
                assert entered, f"{type(stmt).__name__} at line {stmt.lineno} has no enter"
                return entered
            if call_enter(stmt):
                entered = True
        return entered

    walk(loop.body, False)
    assert walk(inner["step_runs"].body, False) and walk(inner["start_step"].body, False)
    busy = next(n for n in ast.walk(inner["turns"]) if isinstance(n, ast.If) and "fd is None" in ast.unparse(n.test))
    walk(busy.body, False)

    climb = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "climb")
    walk(climb.body, False)


def test_every_row_has_actor_exit_and_limit():
    for row in CS.load()["states"]:
        assert row.get("actor") and row.get("exit"), row["id"]
        assert row.get("tries") is not None or row.get("bounded_by"), row["id"]




def test_close_rules_need_each_fact():
    base = {"decide_due": {"gate_ok": True, "live_head": "h", "decided_head": "h",
                           "finish_over": True, "compared_head": "",
                           "remote_head": "h"},
            "close_interrupted": {"gate_ok": True, "live_head": "h", "decided_head": "h",
                                  "finish_over": True, "compared_head": "",
                                  "remote_head": "h"},
            "superseded": {"gate_ok": False, "live_head": "h", "decided_head": "",
                           "finish_over": False, "compared_head": "h",
                           "remote_head": "h"},
            "ticket_canceled": {"gate_ok": False, "live_head": "h", "decided_head": "",
                                "finish_over": False, "compared_head": "",
                                "remote_head": "h"}}
    needed = {"decide_due": ("gate_ok", "live_head", "decided_head", "finish_over",
                             "remote_head"),
              "close_interrupted": ("gate_ok", "live_head", "decided_head", "finish_over",
                                    "remote_head"),
              "superseded": ("live_head", "compared_head", "remote_head"),
              "ticket_canceled": ("live_head", "remote_head")}
    for state_id, facts in base.items():
        assert CS.may_close(state_id, facts) is True, state_id
        for key in needed[state_id]:
            dropped = dict(facts)
            dropped[key] = "" if key in ("live_head", "decided_head", "compared_head", "remote_head") else False
            assert CS.may_close(state_id, dropped) is False, (state_id, key)
        moved = dict(facts, remote_head="other")
        assert CS.may_close(state_id, moved) is False, (state_id, "remote_head moved")


def test_finish_asked_without_run_does_not_reach_decide(tmp_path):
    env = world(tmp_path)
    capout(env)
    put_row(env, "ASK-1", rung=4,
            history=[{"rung": 4, "name": "finish", "at": "2026-11-09T00:00:00+00:00",
                      "pr": 10, "branch": "sana/ask-1", "head": "0" * 40}])
    # No finish-runs.jsonl row: the history is only a request.
    run_case(env, "finish_due", review_delta=0, model_delta=1,
             rung_before=4, rung_after=4, pr_open=True)
    assert not any(r.get("state") == "decide_due" for r in report(env))


def test_covers_all_findings_and_reopens():
    covered = {c for row in CS.load()["states"] for c in row.get("covers") or []}
    wanted = {f"finding-{n}" for n in range(8, 18)} | {f"reopen-{n}" for n in range(1, 5)}
    assert wanted <= covered, wanted - covered


def test_finish_ran_requires_run_id(tmp_path):
    p = tmp_path / "finish-runs.jsonl"
    p.write_text(json.dumps({"slug": "o/r", "pr": 10, "outcome": "ran"}) + "\n")
    assert CS.finish_ran(p, "o/r", 10) is False
    CS.record_finish(p, {"slug": "o/r", "pr": 10, "outcome": "ran", "run_id": "r1"})
    assert CS.finish_ran(p, "o/r", 10) is True
    CS.record_finish(p, {"slug": "o/r", "pr": 10, "outcome": "asked", "run_id": "r2"})
    assert CS.finish_ran(p, "o/r", 10) is True


def test_finish_ran_skips_torn_lines(tmp_path):
    p = tmp_path / "finish-runs.jsonl"
    good = {"slug": "o/r", "pr": 10, "outcome": "ran", "run_id": "r1"}
    p.write_text("{not json\n" + json.dumps(good) + "\n")
    assert CS.finish_ran(p, "o/r", 10) is True


def test_run_ended_reads_one_writer_and_skips_torn_lines(tmp_path):
    p = tmp_path / "runs.jsonl"
    CS.record_run(p, {"at": "2026-11-09T01:00:00+00:00", "run_id": "r1", "kind": "rework",
                      "slug": "o/r", "pr": 10, "branch": "sana/ask-1",
                      "head_before": HEAD, "head_after": HEAD, "outcome": "ran"})
    with p.open("a") as fh:
        fh.write("{torn\n")
    assert CS.run_ended("o/r", 10, HEAD, "2026-11-09T00:00:00+00:00", p) is True
    CS.record_run(p, {"at": "2026-11-09T02:00:00+00:00", "run_id": "r2", "kind": "rework",
                      "slug": "o/r", "pr": 10, "branch": "sana/ask-1",
                      "head_before": HEAD, "head_after": HEAD, "outcome": "refused"})
    assert CS.run_ended("o/r", 10, HEAD, "2026-11-09T01:30:00+00:00", p) is False
    assert CS.run_ended("o/r", 10, HEAD, "2026-11-09T03:00:00+00:00", p) is False
    d = tmp_path / "runs-dir"
    d.mkdir()
    assert CS.run_ended("o/r", 10, HEAD, "", d) is None

@pytest.mark.parametrize("ps_line", [
    '999999 bash -c "python3 cap-ladder.py --issue ASK-1"\n',
    "999999 grep cap-ladder.py --issue ASK-1 /tmp/log\n",
    "999999 zsh -c 'cap-ladder.py --issue ASK-1'\n",
])
def test_live_rejects_shells_and_grep(tmp_path, ps_line):
    env = world(tmp_path)
    capout(env)
    (Path(env["W"]) / "ps.txt").write_text(ps_line)
    out, _ = run_case(env, "read_and_capped", review_delta=0, model_delta=1,
                      rung_before=0, rung_after=1, pr_open=True)
    assert "a run is live" not in out


def test_counted_rounds_takes_the_larger_engine_not_the_sum(tmp_path):
    ladder = _load("cap_ladder_for_counts", LADDER)
    reviews = tmp_path / "reviews"
    codex = reviews / "codex"
    codex.mkdir(parents=True)
    md = ("VERDICT: REQUEST CHANGES\nFINDINGS:\nseverity|file|line|what\n"
          "major|a.py|1|x\nEND FINDINGS\n")
    for directory, names in ((reviews, ["a"]), (codex, ["b", "c"])):
        rows = []
        for name in names:
            filename = f"o_r__pr-10-{name}.md"
            (directory / filename).write_text(md)
            rows.append({"slug": "o/r", "pr": 10, "issue": "ASK-1",
                         "branch": "sana/ask-1", "review": filename,
                         "head": HEAD, "tools": True})
        (directory / ".work-rounds.jsonl").write_text(
            "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    assert ladder.counted_rounds("o/r", 10, reviews, "sana/ask-1", "ASK-1") == 2

def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    assert proc.returncode == 0, (args, proc.stdout, proc.stderr)
    return proc.stdout.strip()


def _git_world(tmp_path: Path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(remote)], capture_output=True, text=True, check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", str(remote), str(work)], capture_output=True, text=True, check=True)
    _git(work, "config", "user.email", "test@example.com")
    _git(work, "config", "user.name", "Test")
    _git(work, "checkout", "-b", "main")
    (work / "a.txt").write_text("one\ntwo\n")
    (work / "b.txt").write_text("base\n")
    _git(work, "add", "a.txt", "b.txt")
    _git(work, "commit", "-m", "base")
    _git(work, "push", "-u", "origin", "main")
    target = tmp_path / "target"
    subprocess.run(["git", "clone", str(remote), str(target)], capture_output=True, text=True, check=True)
    return remote, work, target


@contextlib.contextmanager
def _real_git_ladder(tmp_path: Path, env: dict, target: Path, head: str, name: str):
    T.world(env, **{"o/r": [{"number": 1, "headRefName": "feature", "headRefOid": head,
                             "title": "work (ASK-1)", "baseRefName": "main", "url": "u/1",
                             "state": "OPEN"}]})
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "p", "path": str(target)}])
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        yield _load(name, LADDER)
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_superseded_real_git_same_files(tmp_path):
    _, work, target = _git_world(tmp_path)
    _git(work, "checkout", "-b", "feature")
    (work / "a.txt").write_text("same\n")
    _git(work, "commit", "-am", "feature")
    head = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-u", "origin", "feature")
    _git(work, "checkout", "main")
    (work / "a.txt").write_text("same\n")
    _git(work, "commit", "-am", "main same")
    _git(work, "push", "origin", "main")
    (tmp_path / "fake").mkdir()
    env = T.make_world(tmp_path / "fake")
    T.world(env, branches={"feature": 1}, branch_files=["a.txt"],
            contents={f"{head}:a.txt": "same", "main:a.txt": "same"})
    with _real_git_ladder(tmp_path, env, target, head, "cap_ladder_git_same") as mod:
        assert mod.pr_diff_on_main("o/r", {"number": 1, "headRefName": "feature", "headRefOid": head}) is True


def test_superseded_real_git_patch_on_main_after_main_moved(tmp_path):
    _, work, target = _git_world(tmp_path)
    _git(work, "checkout", "-b", "feature")
    (work / "a.txt").write_text("one\nfeature\n")
    _git(work, "commit", "-am", "feature patch")
    head = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-u", "origin", "feature")
    _git(work, "checkout", "main")
    (work / "a.txt").write_text("one\nfeature\n")
    _git(work, "commit", "-am", "same patch")
    (work / "a.txt").write_text("zero\none\nfeature\n")
    _git(work, "commit", "-am", "main moves on")
    _git(work, "push", "origin", "main")
    (tmp_path / "fake").mkdir()
    env = T.make_world(tmp_path / "fake")
    T.world(env, branches={"feature": 1}, branch_files=["a.txt"],
            contents={f"{head}:a.txt": "one-feature", "main:a.txt": "zero-one-feature"})
    with _real_git_ladder(tmp_path, env, target, head, "cap_ladder_git_patch") as mod:
        assert mod.pr_diff_on_main("o/r", {"number": 1, "headRefName": "feature", "headRefOid": head}) is True


def test_superseded_real_git_reverted_patch_is_not_on_main(tmp_path):
    _, work, target = _git_world(tmp_path)
    _git(work, "checkout", "-b", "feature")
    (work / "a.txt").write_text("one\nfeature\n")
    _git(work, "commit", "-am", "feature patch")
    head = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-u", "origin", "feature")
    _git(work, "checkout", "main")
    (work / "b.txt").write_text("main moves\n")
    _git(work, "add", "b.txt")
    _git(work, "commit", "-m", "main moves on")
    _git(work, "cherry-pick", head)
    _git(work, "revert", "--no-edit", "HEAD")
    _git(work, "push", "origin", "main")
    (tmp_path / "fake").mkdir()
    env = T.make_world(tmp_path / "fake")
    T.world(env, branches={"feature": 1}, branch_files=["a.txt"],
            contents={f"{head}:a.txt": "one-feature", "main:a.txt": "one"})
    with _real_git_ladder(tmp_path, env, target, head, "cap_ladder_git_revert") as mod:
        assert mod.pr_diff_on_main("o/r", {"number": 1, "headRefName": "feature", "headRefOid": head}) is False


def test_superseded_real_git_two_patches_one_missing(tmp_path):
    _, work, target = _git_world(tmp_path)
    _git(work, "checkout", "-b", "feature")
    (work / "a.txt").write_text("one\nfeature\n")
    _git(work, "commit", "-am", "first patch")
    (work / "b.txt").write_text("second\n")
    _git(work, "commit", "-am", "second patch")
    head = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-u", "origin", "feature")
    _git(work, "checkout", "main")
    (work / "a.txt").write_text("one\nfeature\n")
    _git(work, "commit", "-am", "first patch only")
    _git(work, "push", "origin", "main")
    (tmp_path / "fake").mkdir()
    env = T.make_world(tmp_path / "fake")
    T.world(env, branches={"feature": 2}, branch_files=["a.txt", "b.txt"],
            contents={f"{head}:a.txt": "same", "main:a.txt": "same",
                      f"{head}:b.txt": "second", "main:b.txt": "base"})
    with _real_git_ladder(tmp_path, env, target, head, "cap_ladder_git_missing") as mod:
        assert mod.pr_diff_on_main("o/r", {"number": 1, "headRefName": "feature", "headRefOid": head}) is False


def test_superseded_failed_fetch_stays_open(tmp_path):
    _, work, target = _git_world(tmp_path)
    _git(work, "checkout", "-b", "feature")
    (work / "a.txt").write_text("one\nfeature\n")
    _git(work, "commit", "-am", "feature patch")
    head = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-u", "origin", "feature")
    _git(target, "remote", "set-url", "origin", str(tmp_path / "missing-remote.git"))
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="completed", title="done work (ASK-1)")
    T.world(env, **{"o/r": [{"number": 10, "headRefName": "sana/ask-1", "headRefOid": head,
                             "title": "done work (ASK-1)", "baseRefName": "main", "url": "u/10",
                             "state": "OPEN"}]},
            branches={"sana/ask-1": 1}, branch_files=["a.txt"],
            contents={f"{head}:a.txt": "feature", "main:a.txt": "base"})
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "p", "path": str(target)}])
    capout(env)
    out = T.ladder(env, "--apply")
    assert pr_state(env, 10) == "OPEN", (out, T.log(env, "gh"))
    assert not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))

def test_same_cap_open_pr_reclears_without_a_new_rung(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_NO_REWORK"] = "1"
    for i in range(5):
        rearm_cap(env)
        out = T.ladder(env, "--apply")
        assert rung(env) == 1, (i, out, state(env))
        assert len(T.log(env, "fable")) == 1, (i, out, T.log(env, "fable"))
        assert not (ledger_row(env) or {}).get("capout"), (i, ledger_row(env))
        if i:
            rows = [r for r in report(env) if r.get("issue") == "ASK-1"
                    and r.get("state") == "waits_for_rework"]
            assert rows and "rung 1 answered this cap; the clear is run again" in (
                rows[-1].get("waiting_on") or ""), (i, out, report(env))
    rearm_cap(env)
    run_record(env, at="2026-11-09T05:00:00+00:00", run_id="newer-run")
    out = T.ladder(env, "--apply")
    assert rung(env) == 2, (out, state(env))
    assert len(T.log(env, "fable")) == 2, (out, T.log(env, "fable"))


def test_same_cap_no_pr_reclears_without_a_new_rung(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_NO_REWORK"] = "1"
    T.world(env, **{"o/r": []}, branches={"sana/ask-1": 0})
    for i in range(5):
        rearm_cap(env)
        out = T.ladder(env, "--apply")
        assert rung(env) == 1, (i, out, state(env))
        assert len(T.log(env, "fable")) == 1, (i, out, T.log(env, "fable"))
        assert not (ledger_row(env) or {}).get("capout"), (i, ledger_row(env))
        if i:
            rows = [r for r in report(env) if r.get("issue") == "ASK-1"
                    and r.get("state") == "waits_for_rework"]
            assert rows and "rung 1 answered this cap; the clear is run again" in (
                rows[-1].get("waiting_on") or ""), (i, out, report(env))


def test_same_attempts_cap_reclears_without_a_new_rung(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_NO_REWORK"] = "1"
    for i in range(3):
        rearm_cap(env, attempts=True)
        out = T.ladder(env, "--apply")
        assert rung(env) == 1, (i, out, state(env))
        assert len(T.log(env, "fable")) == 1, (i, out, T.log(env, "fable"))
        assert not (ledger_row(env) or {}).get("count"), (i, ledger_row(env))
        if i:
            rows = [r for r in report(env) if r.get("issue") == "ASK-1"
                    and r.get("state") == "waits_for_rework"]
            assert rows and "rung 1 answered this cap; the clear is run again" in (
                rows[-1].get("waiting_on") or ""), (i, out, report(env))
    rearm_cap(env, attempts=True)
    p = Path(env["CAP_LADDER_ATTEMPTS"])
    data = json.loads(p.read_text())
    data["ASK-1"]["last"] = "2026-11-09T06:00:00Z"
    p.write_text(json.dumps(data))
    out = T.ladder(env, "--apply")
    assert rung(env) == 2, (out, state(env))
    assert len(T.log(env, "fable")) == 2, (out, T.log(env, "fable"))


def test_same_cap_dry_run_prints_and_clears_nothing(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_NO_REWORK"] = "1"
    rearm_cap(env)
    T.ladder(env, "--apply")
    rearm_cap(env)
    out = T.ladder(env)
    assert "rung 1 answered this cap; the clear is run again" in out, out
    assert rung(env) == 1 and len(T.log(env, "fable")) == 1
    assert (ledger_row(env) or {}).get("capout") is True, ledger_row(env)


def test_duplicate_reads_only_its_own_relation(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="duplicate",
                  relations={"nodes": [{"type": "duplicate",
                                       "relatedIssue": {"identifier": "ASK-50"}}]},
                  inverseRelations={"nodes": [{"type": "duplicate",
                                              "issue": {"identifier": "ASK-2"}}]})
    T.world(env, branches={"sana/ask-1": 2},
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
    capout(env)
    out = T.ladder(env, "--apply")
    assert pr_state(env, 10) == "CLOSED", (out, T.log(env, "gh"))
    assert len([c for c in T.log(env, "sync") if c[:2] == ["progress", "ASK-50"]]) == 1
    assert not [c for c in T.log(env, "sync") if c[:2] == ["progress", "ASK-2"]]


def test_duplicate_inverse_relation_has_no_survivor(tmp_path):
    env = world(tmp_path)
    T.edit_ticket(env, "ASK-1", state_type="duplicate",
                  relations={"nodes": []},
                  inverseRelations={"nodes": [{"type": "duplicate",
                                              "issue": {"identifier": "ASK-2"}}]})
    T.world(env, branches={"sana/ask-1": 2},
            contents={f"{HEAD}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
    capout(env)
    out = T.ladder(env, "--apply")
    assert pr_state(env, 10) == "OPEN", (out, T.log(env, "gh"))
    assert not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))
    assert not [c for c in T.log(env, "sync") if c[:2] == ["progress", "ASK-2"]]


def test_merge_commit_change_is_not_proof_for_patches_on_main(tmp_path):
    _, work, target = _git_world(tmp_path)
    _git(work, "checkout", "-b", "feature")
    (work / "a.txt").write_text("mainA\n")
    _git(work, "commit", "-am", "A")
    _git(work, "checkout", "-b", "side")
    (work / "b.txt").write_text("mainB\n")
    _git(work, "commit", "-am", "B")
    _git(work, "checkout", "main")
    (work / "a.txt").write_text("mainA\n")
    _git(work, "commit", "-am", "A on main")
    (work / "b.txt").write_text("mainB\n")
    _git(work, "commit", "-am", "B on main")
    _git(work, "push", "origin", "main")
    _git(work, "checkout", "feature")
    _git(work, "merge", "--no-commit", "--no-ff", "side")
    (work / "c.txt").write_text("extra\n")
    _git(work, "add", "c.txt")
    _git(work, "commit", "-m", "merge with extra")
    head = _git(work, "rev-parse", "HEAD")
    _git(work, "push", "-u", "origin", "feature")
    (tmp_path / "fake").mkdir()
    env = T.make_world(tmp_path / "fake")
    T.edit_ticket(env, "ASK-1", state_type="completed", title="done work (ASK-1)")
    T.world(env, **{"o/r": [{"number": 10, "headRefName": "sana/ask-1", "headRefOid": head,
                             "title": "done work (ASK-1)", "baseRefName": "main", "url": "u/10",
                             "state": "OPEN"}]},
            branches={"sana/ask-1": 1}, branch_files=["c.txt"],
            contents={f"{head}:c.txt": "extra"})
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "p", "path": str(target)}])
    capout(env)
    out = T.ladder(env, "--apply")
    assert pr_state(env, 10) == "OPEN", (out, T.log(env, "gh"))
    assert not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))


def test_failed_cancel_removes_canceled_head_before_a_later_person_cancel(tmp_path):
    td, env = T.decision_world([T.CLOSE_ANSWER])
    try:
        env["CAP_LADDER_LINEAR_FAIL"] = "state"
        out = T.ladder(env, "--apply")
        row = state(env).get("ASK-1") or {}
        assert "canceled_head" not in row, (out, row)
        assert (row.get("pending_close") or {}).get("kind") == "CLOSE", (out, row)
        env.pop("CAP_LADDER_LINEAR_FAIL")
        new_head = "e" * 40
        w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
        w["o/r"][0]["headRefOid"] = new_head
        (Path(env["W"]) / "gh-world.json").write_text(json.dumps(w))
        T.world(env, branch_files=["q-system/a.py"],
                contents={f"{new_head}:q-system/a.py": "new", "main:q-system/a.py": "base"})
        T.edit_ticket(env, "ASK-1", state_type="canceled")
        out = T.ladder(env, "--apply")
        rows = [r for r in report(env) if r.get("issue") == "ASK-1"]
        assert any(r.get("state") == "ticket_canceled" for r in rows), (out, rows)
        assert not any(r.get("state") == "done_not_landed" for r in rows), (out, rows)
        assert not any(x.get("op") == "state" and x.get("issue") == "ASK-1"
                       and x.get("type") == "backlog" for x in T.writes(env)), T.writes(env)
        assert pr_state(env, 10) == "CLOSED", (out, T.log(env, "gh"))
    finally:
        td.cleanup()


def test_held_ticket_with_a_cap_waits_without_a_rung_or_model(tmp_path):
    env = world(tmp_path)
    capout(env)
    put_row(env, "ASK-1", rung=5, held=True,
            decision={"kind": "BLOCKED-ON", "target": "ASK-2", "target_kind": "ticket"},
            snapshot={"branch": "sana/ask-1"}, history=[])
    out = T.ladder(env, "--apply")
    assert rung(env) == 5, (out, state(env))
    assert not T.log(env, "fable"), (out, T.log(env, "fable"))
    row = state(env).get("ASK-1") or {}
    assert row.get("held") is True and (row.get("decision") or {}).get("target") == "ASK-2"
    rows = [r for r in report(env) if r.get("issue") == "ASK-1"]
    assert rows and "held on ASK-2" in (rows[-1].get("waiting_on") or ""), (out, rows)


def test_same_cap_moved_head_climbs(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_NO_REWORK"] = "1"
    rearm_cap(env)
    T.ladder(env, "--apply")
    rearm_cap(env)
    w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
    w["o/r"][0]["headRefOid"] = "b" * 40
    (Path(env["W"]) / "gh-world.json").write_text(json.dumps(w))
    out = T.ladder(env, "--apply")
    assert rung(env) == 2, (out, state(env))
    assert len(T.log(env, "fable")) == 2, (out, T.log(env, "fable"))


def test_no_pr_after_a_pr_rung_climbs(tmp_path):
    env = world(tmp_path)
    env["CAP_TEST_NO_REWORK"] = "1"
    rearm_cap(env)
    T.ladder(env, "--apply")
    rearm_cap(env)
    T.world(env, **{"o/r": []}, branches={"sana/ask-1": 0})
    out = T.ladder(env, "--apply")
    assert rung(env) == 2, (out, state(env))
    assert len(T.log(env, "fable")) == 2, (out, T.log(env, "fable"))


import ast
import fcntl
import re
import tempfile

RR_SCRIPTS = SCRIPTS
RR_ROOT = RR_SCRIPTS.parent.parent.parent
RR_REVIEW_ROUNDS = RR_SCRIPTS / "review-rounds.py"
RR_TIER = RR_SCRIPTS / "review-tier.py"
RR_LADDER = RR_SCRIPTS / "cap-ladder.py"
RR_HEAD = "a" * 40
RR_TEST_DIR = RR_SCRIPTS / "test"


def rr_load(name, path, env=None):
    saved = os.environ.copy()
    if env:
        os.environ.update(env)
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.environ.clear()
        os.environ.update(saved)


def rr_run(cmd, env=None, cwd=None):
    # Only a hang guard. 120 s was a load meter: a 9 s script passed it on a machine at
    # load 49 and refused a commit that had no defect.
    return subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True, timeout=600)


def rr_raise(mod, d, slug, pr, at, ladder_log):
    return mod.write_raise(str(d), slug, str(pr), at, str(ladder_log))


def rr_ladder_log(env):
    return Path(env["CAP_LADDER_STATE"]).parent / "raises.jsonl"


def test_rereview_refusal_outlives_only_until_the_ladder_raise(tmp_path):
    rr = rr_load("review_rounds_rr", RR_REVIEW_ROUNDS)
    d = tmp_path / "reviews"
    d.mkdir()
    slug = "o/r"
    pr = "10"
    (d / "o_r__pr-10.verdict.json").write_text(json.dumps({
        "head_sha": RR_HEAD, "verdict": "REQUEST CHANGES",
        "ts": "2026-12-23T01:00:00Z"}))
    rr.write_refusal(str(d), slug, pr, RR_HEAD, "reopen of #9", "cap-ladder.py",
                     "2026-12-23T02:00:00Z")
    state = tmp_path / "state/state.json"
    log = rr_ladder_log({"CAP_LADDER_STATE": str(state)})
    env = dict(os.environ, HOME=str(tmp_path), CAP_LADDER_STATE=str(state))
    cmd = [sys.executable, str(RR_REVIEW_ROUNDS), "refused", "--dir", str(d),
           "--slug", slug, "--pr", pr, "--head", RR_HEAD]
    before = rr_run(cmd, env)
    assert before.returncode == 0 and "refused:" in before.stdout, before.stdout
    rr_raise(rr, d, slug, pr, "2026-12-23T04:00:00+00:00", log)
    after = rr_run(cmd, env)
    assert after.returncode == 1 and after.stdout == "", (after.returncode, after.stdout)
    rr.consume(str(d), slug, pr)
    used = rr_run(cmd, env)
    assert used.returncode == 1 and used.stdout == "", (used.returncode, used.stdout)


def test_rereview_redrive_offers_after_ladder_raise(tmp_path):
    rr = rr_load("review_rounds_rr_candidates", RR_REVIEW_ROUNDS)
    d = tmp_path / "reviews"
    d.mkdir()
    slug = "o/r"
    (d / "o_r__pr-10.verdict.json").write_text(json.dumps({
        "head_sha": RR_HEAD, "verdict": "REQUEST CHANGES",
        "ts": "2026-12-23T01:00:00Z", "usable": True}))
    rr.write_refusal(str(d), slug, "10", RR_HEAD, "reopen of #9", "cap-ladder.py",
                     "2026-12-23T02:00:00Z")
    env = dict(os.environ, HOME=str(tmp_path),
               CAP_LADDER_STATE=str(tmp_path / "state/state.json"))
    saved = os.environ.copy()
    os.environ.update(env)
    try:
        red = rr_load("review_redrive_rr", RR_SCRIPTS / "review-redrive.py")
        pr = {"number": 10, "headRefOid": RR_HEAD, "headRefName": "sana/ask-1",
              "title": "Fix it (ASK-1)", "url": "u/10", "isDraft": False,
              "statusCheckRollup": [{"__typename": "StatusContext",
                                     "context": "kipi/reviewer-approved",
                                     "state": "FAILURE"}]}
        red.slug_for_repo = lambda _repo: slug
        red.CI.list_prs = lambda _repo: [pr]
        red.head_provenance = lambda _pr: red.SAME_REPO
        red.CI.attribute = lambda _pr: ("ASK-1", "sana", "branch")
        red.reviewer_slot_failing = lambda _pr: ["kipi/reviewer-approved"]
        red.red_ci_refusal = lambda *a, **k: None
        red.read_record = lambda *a: {"head_sha": RR_HEAD, "verdict": "REQUEST CHANGES",
                                      "usable": True}
        assert red.candidates(str(tmp_path), str(d)) == []
        rr_raise(rr, d, slug, "10", "2026-12-23T04:00:00+00:00", rr_ladder_log(env))
        got = red.candidates(str(tmp_path), str(d))
        assert [c["pr"] for c in got] == [10], got
    finally:
        os.environ.clear()
        os.environ.update(saved)


def test_rereview_cap_states_main_guard_is_at_end():
    tree = ast.parse((RR_SCRIPTS / "cap_states.py").read_text())
    last = tree.body[-1]
    assert isinstance(last, ast.If), last
    assert "__name__" in ast.unparse(last.test)
    assert not any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                   for n in tree.body[tree.body.index(last):])


def test_rereview_model_names_compare_after_login_and_claude_family(tmp_path):
    tier = rr_load("review_tier_rr", RR_TIER)
    assert tier.same_model("codex:primary/gpt-5.6-sol", "gpt-5.6-sol")
    assert tier.same_model("codex:secondary/gpt-5.6-sol", "codex:primary/gpt-5.6-sol")
    assert tier.same_model("bedrock:anthropic.claude-opus-4", "claude:seat")
    assert tier.same_model("opus", "anthropic")
    assert tier.same_model("kimi-k3.1", "kimi-k3.1")
    assert not tier.same_model("codex:primary/gpt-5.6-sol", "claude-opus-5")
    assert not tier.same_model("", "gpt-5.6-sol")
    assert not tier.same_model("seat", "gpt-5.6-sol")
    # Two exact Claude ids are two models; a name with no version may be either (ASK-7844).
    assert tier.different_model("claude-opus-5", "claude-opus-5-5")
    assert not tier.same_model("claude-opus-5-5", "claude-opus-5")
    for a, b in (("claude-opus-5", "claude-opus-5"), ("claude-opus-5-20261101", "claude-opus-5"),
                 ("bedrock:us.anthropic.claude-opus-5", "claude-opus-5"),
                 ("claude:seat", "claude-opus-5-5"), ("claude-opus-5", "claude:opus")):
        assert tier.same_model(a, b) and not tier.different_model(a, b), (a, b)

    def rec(name, path):
        path.write_text(json.dumps({"reviewed_by": name, "head_sha": RR_HEAD,
                                    "usable": True, "verdict": "APPROVE"}))
        return path

    prim = rec("codex:primary/gpt-5.6-sol", tmp_path / "prim.json")
    same = rec("gpt-5.6-sol", tmp_path / "same.json")
    other = rec("claude-opus-5", tmp_path / "other.json")
    assert tier.second_signal(RR_HEAD, str(prim), str(same))[0] is False
    assert tier.second_signal(RR_HEAD, str(prim), str(other))[0] is True

    ladder = rr_load("cap_ladder_model_rr", RR_LADDER, {"HOME": str(tmp_path)})
    base = {"carried_from": 9, "verdict": "APPROVE", "primary_verdict": "APPROVE",
            "reviewed_by": "codex:primary/gpt-5.6-sol"}
    assert ladder._seat_due(base, {"verdict": "APPROVE", "reviewed_by": "gpt-5.6-sol"}, 9) is True
    assert ladder._seat_due(base, {"verdict": "APPROVE", "reviewed_by": "claude-opus-5"}, 9) is False
    assert ladder._seat_due(base, {"verdict": "APPROVE", "reviewed_by": ""}, 9) is True

    script = ("set -uo pipefail; SCRIPT_DIR=" + str(RR_SCRIPTS) + "; "
              ". \"$SCRIPT_DIR/review-risk-lib.sh\"\n"
              "_risk_seat_same_model \"$1\" \"$2\" " + RR_HEAD + "\n")
    same_rc = rr_run(["bash", "-c", script, "_", str(prim), str(same)]).returncode
    other_rc = rr_run(["bash", "-c", script, "_", str(prim), str(other)]).returncode
    assert same_rc == 0 and other_rc == 1, (same_rc, other_rc)


def test_rereview_carry_does_not_copy_second_seat_mark(tmp_path):
    ladder = rr_load("cap_ladder_carry_rr", RR_LADDER, {"HOME": str(tmp_path)})
    src = tmp_path / "src.json"
    dst = tmp_path / "dst.json"
    src.write_text(json.dumps({"head_sha": RR_HEAD, "verdict": "APPROVE", "usable": True,
                               "reviewed_by": "kimi-k3.1", "carry_second_seat": "claude"}))
    got = ladder._carry_record(src, dst, RR_HEAD, 1, 2, False)
    assert got and dst.exists()
    copied = json.loads(dst.read_text())
    assert copied["carried_from"] == 1 and copied["pr"] == 2
    assert "carry_second_seat" not in copied, copied


def test_rereview_second_seat_due_counts_two_tries_then_failed_effect(tmp_path):
    env = T.make_world(tmp_path)
    head = "a" * 40
    pr = {"number": 10, "headRefName": "sana/ask-1", "headRefOid": head,
          "title": "fix (ASK-1)", "baseRefName": "main", "url": "u/10", "state": "OPEN",
          "statusCheckRollup": [{"__typename": "StatusContext",
                                 "context": "kipi/reviewer-approved", "state": "PENDING",
                                 "description": "risk hold: second seat due"}]}
    T.world(env, **{"o/r": [pr]})
    reviews = Path(env["CAP_LADDER_REVIEWS"])
    (reviews / "o_r__pr-10.verdict.json").write_text(json.dumps({
        "pr": 10, "verdict": "APPROVE", "usable": True, "head_sha": head,
        "reviewed_by": "codex:primary/gpt-5.6-sol"}))
    env["CAP_LADDER_SEAT_STAMPS"] = str(tmp_path / "seat")
    env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {tmp_path}/reviewer-stub.py"
    (tmp_path / "reviewer-stub.py").write_text(
        "import os,sys\nopen(os.environ['W'] + '/reviewer.log','a').write('run\\n')\n")
    env["KIPI_JOB_EFFECT_DIR"] = str(tmp_path / "effects")
    seen = []
    for _ in range(3):
        T.ladder(env, "--apply")
        seen.append([r for r in json.loads(Path(env["CAP_LADDER_REPORT"]).read_text())["rows"]
                     if r.get("state") == "second_seat_due"])
    assert all(len(rows) == 1 for rows in seen), seen
    assert seen[-1][0].get("exhausted") is True and seen[-1][0].get("red") is True, seen[-1]
    receipts = [json.loads(x) for x in
                (tmp_path / "effects/com.kipi.cap-ladder.jsonl").read_text().splitlines()]
    assert receipts[-1]["planned"] >= 1 and receipts[-1]["failed"] >= 1, receipts[-1]


def test_rereview_risk_sweep_dry_names_the_seat(tmp_path):
    env = T.make_world(tmp_path)
    head = "a" * 40
    pr = {"number": 10, "headRefName": "sana/ask-1", "headRefOid": head,
          "title": "fix (ASK-1)", "baseRefName": "main", "url": "u/10", "state": "OPEN",
          "statusCheckRollup": [{"__typename": "StatusContext",
                                 "context": "kipi/reviewer-approved", "state": "PENDING"}]}
    T.world(env, **{"o/r": [pr]})
    reviews = Path(env["CAP_LADDER_REVIEWS"])
    (reviews / "o_r__pr-10.verdict.json").write_text(json.dumps({
        "pr": 10, "verdict": "APPROVE", "usable": True, "head_sha": head,
        "reviewed_by": "gpt-5.6-sol"}))
    seat = tmp_path / "seat" / f"o/r__pr-10.{head}"
    seat.parent.mkdir(parents=True)
    seat.write_text(json.dumps({"pid": 99999999, "starts": 1}))
    env["CAP_LADDER_SEAT_STAMPS"] = str(tmp_path / "seat")
    ladder = rr_load("cap_ladder_dry_seat_rr", RR_LADDER, env)
    out = ladder.risk_sweep([("o/r", pr)], [{"slug": "o/r", "path": str(tmp_path)}], False)
    assert any("claude" in line and "seat" in line for line in out), out


def rr_carry_world(tmp_path):
    env = T.make_world(tmp_path)
    head = "a" * 40
    old = {"number": 10, "headRefName": "sana/ask-1", "headRefOid": head,
           "title": "fix (ASK-1)", "baseRefName": "main", "url": "u/10", "state": "OPEN"}
    new = dict(old, number=11, url="u/11",
               body="Ladder-successor: opened by cap-ladder.py\n\nResumes #10. ASK-1, cap ladder rung 2.")
    T.world(env, **{"o/r": [old, new]})
    reviews = Path(env["CAP_LADDER_REVIEWS"])
    (reviews / "o_r__pr-10.verdict.json").write_text(json.dumps({
        "pr": 10, "verdict": "REQUEST CHANGES", "usable": True, "head_sha": head,
        "reviewed_by": "codex:primary/gpt-5.6-sol"}))
    env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {tmp_path}/reviewer-stub.py"
    (tmp_path / "reviewer-stub.py").write_text(
        "import os,sys\nopen(os.environ['W'] + '/reviewer.log','a').write('run\\n')\n")
    return env, reviews / "o_r__pr-11.verdict.json"


def test_rereview_lock_loser_writes_nothing_and_issue_sweep_is_scoped(tmp_path):
    with tempfile.TemporaryDirectory() as td:
        env, carried = rr_carry_world(Path(td))
        lock = Path(env["CAP_LADDER_STATE"]).with_suffix(".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            p = T.ladder_result(env, "--apply")
        assert "another cap-ladder run holds the lock" in (p.stdout + p.stderr)
        assert not carried.exists(), carried.read_text()
        assert not (Path(env["W"]) / "reviewer.log").exists()
        assert not (Path(env["CAP_LADDER_STATE"]).parent / "raises.jsonl").exists()

    with tempfile.TemporaryDirectory() as td:
        env, carried = rr_carry_world(Path(td))
        T.ladder(env, "--apply", "--issue", "ASK-9999")
        assert not carried.exists(), carried.read_text()

    with tempfile.TemporaryDirectory() as td:
        env, carried = rr_carry_world(Path(td))
        T.ladder(env, "--apply")
        assert carried.exists() and json.loads(carried.read_text())["carried_from"] == 10


def test_rereview_explicit_write_verbs_ignore_the_run_lock(tmp_path):
    env = T.make_world(tmp_path)
    T.ladder(env, "--founder-ask", "ASK-1", "founder-decision", "keep this ask open")
    lock = Path(env["CAP_LADDER_STATE"]).with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resolved = T.ladder_result(env, "--apply", "--resolve", "ASK-1")
        asked = T.ladder_result(env, "--apply", "--founder-ask", "ASK-2", "founder-decision", "new")
        sent = T.ladder_result(env, "--apply", "--send-asks")
    rows = {r["issue"]: r for r in T._status_rows(env)}
    assert resolved.returncode == 0 and "resolved" in resolved.stdout, resolved.stdout + resolved.stderr
    assert asked.returncode == 0 and "ask added" in asked.stdout, asked.stdout + asked.stderr
    assert sent.returncode == 0, sent.stdout + sent.stderr
    assert rows["ASK-1"].get("resolved") is True, rows["ASK-1"]
    assert rows["ASK-2"].get("resolved") is not True, rows["ASK-2"]
    assert rows["ASK-2"].get("notified_at"), rows["ASK-2"]
    assert "another cap-ladder run holds the lock" not in (
        resolved.stdout + resolved.stderr + asked.stdout + asked.stderr + sent.stdout + sent.stderr)
    assert Path(env["W"], "notify.log").exists()


def test_ladder_keeps_a_capped_suffix_pr(tmp_path):
    """pr-owner.py's one action for it is a close with no finish run and no proof."""
    state_dir = tmp_path / "worker"
    (state_dir / "pr-reviews/codex").mkdir(parents=True)
    (state_dir / "linear-worker-attempts.json").write_text("{}")
    (state_dir / "pr-reviews/codex/.round-cap-o_r-pr-10").write_text("")
    state_file = tmp_path / "ladder/state.json"
    state_file.parent.mkdir(parents=True)
    state_file.write_text(json.dumps({"ASK-1": {"rung": 1, "history": [{
        "rung": 1, "head": RR_HEAD, "pr": 10, "branch": "sana/ask-1-suffix"}]}}))
    env = {"HOME": str(tmp_path), "CAP_LADDER_STATE": str(state_file),
           "CAP_LADDER_GH": f"{sys.executable} {tmp_path}/gh-stub.py"}
    (tmp_path / "gh-stub.py").write_text("print('10')\n")
    ladder = rr_load("cap_ladder_owner_rr", RR_LADDER, env)
    assert ladder.ladder_owns("o/r", 10, "sana/ask-1-suffix", str(state_dir), head=RR_HEAD) != ""
    assert ladder.ladder_owns("o/r", 10, "sana/ask-1", str(state_dir), head=RR_HEAD) != ""
    state_file.write_text(json.dumps({"ASK-1": {"rung": 3, "history": [{
        "rung": 3, "head": RR_HEAD, "pr": 10, "branch": "sana/ask-1-suffix"}]}}))
    ladder_finish = rr_load("cap_ladder_owner_finish_rr", RR_LADDER, env)
    assert ladder_finish.ladder_owns("o/r", 10, "sana/ask-1-suffix", str(state_dir),
                                     head=RR_HEAD) != ""


def rr_rearm_cap(env):
    p = Path(env["CAP_LADDER_ATTEMPTS"])
    data = json.loads(p.read_text()) if p.exists() else {}
    entry = data.get("ASK-1") or {}
    for key in ("count", "stuck_paged", "conflict_paged"):
        entry.pop(key, None)
    entry.pop("capout_noticed", None)
    entry.update(capout=True, capout_at="2026-11-09T00:00:00Z", capout_why="capped")
    data["ASK-1"] = entry
    p.write_text(json.dumps(data))


def test_rereview_waits_twelve_runs_then_fails_effect(tmp_path):
    env = T.make_world(tmp_path)
    T.led(env, "record-capout", "ASK-1", "capped")
    p = Path(env["CAP_LADDER_STATE"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"ASK-1": {"rung": 1, "history": [{
        "rung": 1, "name": "rca", "at": "2026-11-09T00:00:00+00:00",
        "pr": 10, "branch": "sana/ask-1", "head": "a" * 40}]}}))
    env["KIPI_JOB_EFFECT_DIR"] = str(tmp_path / "effects")
    for _ in range(12):
        T.ladder(env, "--apply")
        rr_rearm_cap(env)
    rows = [r for r in json.loads(Path(env["CAP_LADDER_REPORT"]).read_text())["rows"]
            if r.get("state") == "waits_for_rework"]
    assert len(rows) == 1 and not rows[-1].get("exhausted"), rows[-1]
    out = T.ladder(env, "--apply")
    rows = [r for r in json.loads(Path(env["CAP_LADDER_REPORT"]).read_text())["rows"]
            if r.get("state") == "waits_for_rework"]
    assert rows[-1].get("exhausted") is True and rows[-1].get("red") is True, (out, rows[-1])
    receipts = [json.loads(x) for x in
                (tmp_path / "effects/com.kipi.cap-ladder.jsonl").read_text().splitlines()]
    assert receipts[-1]["failed"] >= 1, receipts[-1]


def test_rereview_branch_guard_counts_failed_reads_then_sets_aside(tmp_path):
    dispatch = (RR_ROOT / "kipi-dispatch.sh").read_text()
    guard = re.search(r"branch_guard\(\) \{.*?\n\}", dispatch, re.S).group(0)
    refusal = re.search(r"if ! branch_guard; then.*?\nfi", dispatch, re.S).group(0)
    helpers = re.search(r"# --- BRANCH REFUSAL EXIT.*?# --- END BRANCH REFUSAL EXIT ---",
                        dispatch, re.S).group(0)
    repo = tmp_path / "repo"
    (repo / "q-system/.q-system/scripts").mkdir(parents=True)
    (repo / "q-system/.q-system/scripts/cap_states.py").write_text(
        "import os,sys\n"
        "p=os.path.join(os.environ['WORLD'],'reads')\n"
        "n=int(open(p).read()) if os.path.exists(p) else 0\n"
        "open(p,'w').write(str(n+1))\n"
        "sys.exit(4 if os.environ.get('CAP_GOOD')=='1' else 3)\n")
    home = tmp_path / "home"
    home.mkdir()
    log = tmp_path / "log"
    log.mkdir()
    ledger = home / ".config/kipi/dispatch-branch-refused.tsv"
    script = f'''set -uo pipefail
WORLD="{tmp_path}"; export WORLD
HOME="{home}"; LOG="{log}/dispatch.log"; REPO="{repo}"
TARGET_PATH="{repo}"; NEXT="${{NEXT_ISSUE:-ASK-1}}"; CAP_GOOD="${{CAP_GOOD:-0}}"; export CAP_GOOD
REDRIVE_NEXT=""; REDRIVE_SIG=""; REDRIVE_SHA=""; REDRIVE_BRANCH=""; REDRIVE_PR=""
REVIEW_ACTION=""; REVIEW_NEXT=""; REVIEW_PR=""; REVIEW_SHA=""; REVIEW_BRANCH=""
REVIEW_REDRIVE="{tmp_path}/no-redrive"; REDRIVE="{tmp_path}/no-ci"
say() {{ printf 'SAY %s\\n' "$*" >> "$WORLD/say"; }}
page_once() {{ printf 'PAGE %s\\n' "$1" >> "$WORLD/pages"; }}
page_clear() {{ :; }}
{helpers}
{guard}
if ! branch_guard; then
{refusal[len("if ! branch_guard; then"):]}
'''
    for i in (1, 2):
        p = rr_run(["bash", "-c", script], env=dict(os.environ, NEXT_ISSUE="ASK-1"))
        assert not ledger.exists(), (i, p.stdout, p.stderr,
                                     ledger.read_text() if ledger.exists() else "")
        assert list(log.glob("*read-fail*")), list(log.iterdir())
    p = rr_run(["bash", "-c", script], env=dict(os.environ, NEXT_ISSUE="ASK-1"))
    assert ledger.exists() and ledger.read_text().split("\t")[0] == "ASK-1", (p.stdout, p.stderr)
    pages = (tmp_path / "pages").read_text()
    assert pages.count("branch-guard-ASK-1") == 1, pages
    assert not list(log.glob("*read-fail*")), list(log.iterdir())
    good = rr_run(["bash", "-c", script], env=dict(os.environ, NEXT_ISSUE="ASK-1", CAP_GOOD="1"))
    assert good.returncode == 0, (good.stdout, good.stderr)
    assert not list(log.glob("*read-fail*")), list(log.iterdir())
    other = rr_run(["bash", "-c", script], env=dict(os.environ, NEXT_ISSUE="ASK-2", CAP_GOOD="1"))
    assert other.returncode == 0, (other.stdout, other.stderr)


def rr_append_case_and_run(source_name, marker, case, tmp_path):
    src = RR_TEST_DIR / source_name
    text = src.read_text()
    assert marker in text
    text = text.replace(marker, case + "\n" + marker, 1)
    # The process number, so two runs side by side do not remove each other's file.
    tmp = RR_TEST_DIR / f".tmp-{os.getpid()}-{source_name}"
    tmp.write_text(text)
    try:
        return rr_run(["bash", str(tmp)], env=dict(os.environ, HOME=str(tmp_path)))
    finally:
        tmp.unlink()


RR_REVIEW_CHAIN_CASE = r'''
# KIPI_REVIEW_SEAT=claude on an --engine codex run must use the Claude arm.
# KIPI_ROUTE_SEAT=claude alone means "no chain": a healthy Codex login still reviews.
unset KIPI_REVIEW_SEAT
export KIPI_ROUTE_SEAT=claude
echo ok > "$WORK/mode.none"  # the single-login arm sets no CODEX_HOME
REC_AT="$REVIEWS/codex/example-owner_example-repo__pr-1.verdict.json"
CASE_ENGINE=codex run_case ok credit fail
[ ! -s "$WORK/codex.calls" ] && fail "control: the codex single-login arm did not run"
[ ! -s "$WORK/claude.calls" ] || fail "control: a healthy Codex review also ran Claude"
export KIPI_REVIEW_SEAT=claude
# Same head, a clean Codex record on it: the seat still reads it, it is not re-posted.
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 1 --engine codex --post ) > "$WORK/out.reuse" 2>&1
[ -s "$WORK/claude.calls" ] || fail "the seat re-posted the Codex record instead of reading: $(tail -5 "$WORK/out.reuse")"
CASE_ENGINE=codex run_case ok credit fail
unset KIPI_ROUTE_SEAT KIPI_REVIEW_SEAT
[ -s "$WORK/claude.calls" ] || fail "route seat claude on engine codex never called the claude stub"
[ ! -s "$WORK/codex.calls" ] || fail "route seat claude on engine codex called the codex stub"
case "$(field reviewed_by)" in *claude*|*opus*|*anthropic*|*seat*) ;; *)
  fail "route seat claude on engine codex recorded reviewed_by=$(field reviewed_by)" ;; esac
unset REC_AT
ok "KIPI_REVIEW_SEAT=claude with --engine codex calls Claude, names it, and never calls Codex"
'''


RR_REVIEW_LEAK_CASE = r'''
# The second seat's start names its head. The reviewer reads that; what it starts must not
# have it, or a test the reader runs takes itself for a second read (PR #1508, 2026-12-24).
unset KIPI_ROUTE_SEAT KIPI_REVIEW_SEAT
for s in codex claude; do
  { head -1 "$STUB/$s"; echo "echo \"$s \${KIPI_RISK_SEAT_SHA-unset}\" >> '$WORK/leak'"; tail -n +2 "$STUB/$s"; } > "$STUB/$s.new"
  mv "$STUB/$s.new" "$STUB/$s"; chmod +x "$STUB/$s"
done
export KIPI_RISK_SEAT_SHA=1111111111111111111111111111111111111111
CASE_ENGINE=codex run_case ok ok fail
unset KIPI_RISK_SEAT_SHA
[ -s "$WORK/leak" ] || fail "control: no reader ran: $(tail -5 "$WORK/out.$n")"
grep -q ' unset$' "$WORK/leak" && ! grep -q ' 1111' "$WORK/leak" || fail "the reader got the second seat's variable: $(cat "$WORK/leak")"
'''


def rr_chain_case(case, tmp_path):
    # The harness setup only, through run_case(), so this case cannot inherit a
    # record or a background seat from an earlier scenario.
    # Cut at the first scenario, never at a line number: PR 1568 made the setup longer and
    # "the first 133 lines" then ended inside run_case().
    setup, first, _ = (RR_TEST_DIR / "test-review-chain.sh").read_text().partition("\nrun_case ")
    assert first
    text = setup + "\n" + case + '\necho "PASS: chain case"\n'
    tmp = RR_TEST_DIR / f".tmp-{os.getpid()}-{len(case)}-review-chain.sh"
    tmp.write_text(text)
    try:
        p = rr_run(["bash", str(tmp)], env=dict(os.environ, HOME=str(tmp_path)))
    finally:
        tmp.unlink()
    assert p.returncode == 0, (p.stdout[-4000:], p.stderr[-4000:])


def test_rereview_agent_route_seat_claude_uses_claude_arm(tmp_path):
    rr_chain_case(RR_REVIEW_CHAIN_CASE, tmp_path)


def test_a_reader_is_not_handed_the_second_seats_variable(tmp_path):
    rr_chain_case(RR_REVIEW_LEAK_CASE, tmp_path)


def test_a_test_does_not_see_who_is_reading():
    # conftest.py drops them: a second seat that runs this file has all three set.
    assert not [n for n in ("KIPI_RISK_SEAT_SHA", "KIPI_REVIEW_SEAT", "KIPI_ROUTE_SEAT") if n in os.environ]


RR_WORKER_CAP_CASE = r'''
# An approved PR that then got a safe fix gets one more read, not kind cap.
git -C "$TARGET_REPO" checkout -q -b main
echo base > "$TARGET_REPO/f.txt"
git -C "$TARGET_REPO" add f.txt
git -C "$TARGET_REPO" -c user.email=t@t -c user.name=t commit -q -m base
git -C "$TARGET_REPO" checkout -q -b approved-fix
echo approved >> "$TARGET_REPO/f.txt"
git -C "$TARGET_REPO" -c user.email=t@t -c user.name=t commit -q -am approved
APPROVED_FIX="$(git -C "$TARGET_REPO" rev-parse HEAD)"
echo fix >> "$TARGET_REPO/f.txt"
git -C "$TARGET_REPO" -c user.email=t@t -c user.name=t commit -q -am fix
FIX_HEAD="$(git -C "$TARGET_REPO" rev-parse HEAD)"
world 4 "$FIX_HEAD"
python3 - "$REVIEWS_DIR/assafkip_kipi-system__pr-1418.verdict.json" "$APPROVED_FIX" <<'PY2'
import json, sys
p, head = sys.argv[1:]
d = json.load(open(p))
d.update(verdict="APPROVE", stated="APPROVE", derived="APPROVE",
         head_sha=head, usable=True)
json.dump(d, open(p, "w"))
PY2
printf '%s\n' "$FIX_HEAD" > "$CAP_HEAD_FILE"
why="$(wip_move_why ASK-7701 1418)"
case "$why" in
  unreviewed\|"approved, then a fix was pushed: one more read is due"*)
    ok "an approved then fixed PR is unreviewed, not cap" ;;
  *) bad "an approved then fixed PR is not kind cap" "$why" ;;
esac
'''


def test_rereview_worker_approved_then_fixed_is_not_cap(tmp_path):
    p = rr_append_case_and_run("test-worker-capped-pick.sh",
                               'echo "PASS: $PASS  FAIL: $FAIL"\n[ "$FAIL" = 0 ]',
                               RR_WORKER_CAP_CASE, tmp_path)
    assert p.returncode == 0, (p.stdout[-5000:], p.stderr[-5000:])


def test_rereview_worker_cap_waits_for_ladder_and_never_requeues():
    table = json.loads((RR_SCRIPTS.parent / "terminal-states.json").read_text())
    cap = table["wip_release"]["kinds"]["cap"]
    assert cap["exit"] == "wait", cap
    assert not cap.get("backstop"), cap
    assert "cap-ladder.py" in cap["consumer"] and "requeue" not in cap["consumer"].lower(), cap
    worker = (RR_SCRIPTS / "linear-worker.sh").read_text()
    rows = re.search(r"wip_exit_rows\(\) \{.*?\n\}", worker, re.S).group(0)
    script = f'''set -uo pipefail
WIP_EXITS_FILE="{RR_SCRIPTS.parent / 'terminal-states.json'}"
{rows}
wip_exit_rows
'''
    p = rr_run(["bash", "-c", script])
    exits = dict(line.split("\t") for line in p.stdout.splitlines())
    assert exits["cap"] == "wait", (p.stdout, p.stderr)
    assert [k for k, v in exits.items() if v != "wait"] == ["ticket-closed"], exits


@pytest.mark.parametrize("row,seen", [
    ("bash /r/q-system/.q-system/scripts/pr-review-agent.sh 1508 --post", True),
    ("bash /r/kipi review 1508 --post", True),
    ("bash /r/q-system/.q-system/scripts/pr-review-agent.sh 15080 --post", False),
    ("bash /r/q-system/.q-system/scripts/pr-review-agent.sh --post --timeout 1508", False),
    ("grep pr-review-agent.sh 1508", False),
])
def test_a_reviewer_started_with_only_the_pr_number_is_live(monkeypatch, row, seen):
    """PR #1508 round 7, major: `--issue` is optional for the reviewer (lessons-daily.sh sends none)."""
    lad = _load("cap_ladder_for_live", LADDER)
    monkeypatch.setattr(lad, "run", lambda *a, **k: (0, f"4242 {row}\n"))
    monkeypatch.setattr(lad, "own_chain", lambda: set())
    assert lad.live("ASK-3829", {"number": 1508}) is seen
    assert lad.live("ASK-3829", None) is False


@pytest.mark.parametrize("row,seen", [
    # Real rows of `ps -Ao pid=,args=` on the fleet's Mac, 2026-12-24: the program is "Python".
    ("/opt/homebrew/Cellar/python@3.14/3.14.0/Frameworks/Python.framework/Versions/3.14/Resources/"
     "Python.app/Contents/MacOS/Python /r/q-system/.q-system/scripts/cap-ladder.py --issue ASK-3829 --apply", True),
    ("python3.14 -u /r/q-system/.q-system/scripts/cap-ladder.py --issue ASK-3829", True),
    ("bash /r/q-system/.q-system/scripts/linear-worker.sh --issue ASK-3829 --note it's open", True),
    ("python3 /r/q-system/.q-system/scripts/ticket_step0.py --issue ASK-3829", False),
    ("/bin/zsh -c python3 cap-ladder.py --issue ASK-3829", False),
])
def test_a_writer_is_live_however_ps_prints_it(monkeypatch, row, seen):
    lad = _load("cap_ladder_for_live", LADDER)
    monkeypatch.setattr(lad, "run", lambda *a, **k: (0, f"4242 {row}\n"))
    monkeypatch.setattr(lad, "own_chain", lambda: set())
    assert lad.live("ASK-3829", None) is seen
