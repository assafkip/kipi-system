#!/usr/bin/env python3
"""cap-ladder.py opens no PR at a head a closed PR already had, and keeps the open PR (ASK-7787).

Scar, 2026-12-21, ASK-7323 on sana/ask-7323 at e9e6e3a8: PR 1356, then 1387 (rung 2), then
1408 (rung 3, after the worker's WIP release closed 1387, so climb() had no open
predecessor), then 1412 (a BLOCKED-ON re-entry through release()). Four PR numbers, one
sha, three primary reviews of it, and 1356's second-seat REQUEST CHANGES replaced by an
empty verdict on 1408. Of 45 ladder successors in 14 days, 0 of the 21 that never moved
off the old head merged. Two rounds carried review state to the successor; this file pins
the other answer: no successor at an unchanged head at all.

The state row and the verdict records in fixtures/ask7787-no-same-head/ are the real ones
from ~/.local/state/kipi/cap-ladder/state.json and ~/.config/kipi/pr-reviews, home shortened.
The harness (fake gh, ledger, sync, fable) is test_cap_ladder.py's own.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures" / "ask7787-no-same-head"
spec = importlib.util.spec_from_file_location("tcl_harness", HERE / "test_cap_ladder.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
LADDER = T.LADDER
SLUG, KEY, BR = "assafkip/kipi-system", "assafkip_kipi-system", "sana/ask-7323"
E9 = "e9e6e3a8b4e3c4badac87256a0013e62cb932f4e"
NEW = "f" * 40
FAILS: list = []


def check(name: str, ok: bool, detail=None) -> None:
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        FAILS.append(name)
        print("      ", str(detail)[-900:])


def pr(n: int, state: str, head: str = E9, body: str = "") -> dict:
    return {"number": n, "headRefName": BR, "headRefOid": head, "title": "fix (ASK-7323)",
            "baseRefName": "main", "url": f"https://github.com/{SLUG}/pull/{n}", "state": state, "body": body}


def real_row(upto_rung: int) -> dict:
    """The real ASK-7323 ladder row, cut back to the moment after rung `upto_rung`."""
    row = json.loads((FIX / "state-ASK-7323.json").read_text())
    row["history"] = [h for h in row["history"] if h["rung"] <= upto_rung]
    row["rung"] = upto_rung
    last = row["history"][-1]
    row["handled"] = list(last["sigs"])
    for k in ("decision", "reentered_on", "held", "delta_reviewed"):
        row.pop(k, None)
    return row


def setup(td: str, prs: list, row: dict, cap_on: int | None = None, attempts: bool = False) -> dict:
    t = Path(td)
    env = T.make_world(t)
    env["CAP_TEST_NO_REWORK"] = "1"          # these cases model the head exactly
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": SLUG, "project": "kipi-system", "path": str(t / "repo")}])
    env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {t}/bin/reviewer"
    (t / "repo").mkdir()
    (t / "bin/reviewer").write_text("import json,os,sys\n"
                                    "open(os.environ['W']+'/reviewer.log','a').write(json.dumps(sys.argv[1:])+'\\n')\n")
    (t / "gh-world.json").write_text(json.dumps({SLUG: prs, "branches": {BR: 3}, "branch_heads": {BR: E9},
                                                 "branch_files": ["q-system/a.py"], "main_sha": "m1"}))
    lin = json.loads((t / "linear.json").read_text())
    lin["ASK-7323"] = dict(lin["ASK-1"], title="DoR drafter (ASK-7323)")
    (t / "linear.json").write_text(json.dumps(lin))
    (t / "state").mkdir(exist_ok=True)
    (t / "state/state.json").write_text(json.dumps({"ASK-7323": row}))
    for name in ("pr-1356", "pr-1387", "pr-1408"):
        (t / "reviews" / f"{KEY}__{name}.verdict.json").write_text((FIX / f"{name}.verdict.json").read_text())
    (t / "reviews/codex").mkdir(exist_ok=True)
    for name in ("pr-1356", "pr-1387"):
        (t / "reviews/codex" / f"{KEY}__{name}.verdict.json").write_text((FIX / f"codex-{name}.verdict.json").read_text())
    # Which PR gets a round is the question here, never whether a head was read (ASK-7786).
    T.mark_read(env, SLUG, E9, NEW, "e" * 40, D0012)
    if cap_on:
        (t / "reviews" / f".round-cap-{KEY}-pr-{cap_on}").write_text("")
    if attempts:
        for _ in range(3):
            T.led(env, "bump-attempt", "ASK-7323", "no code change (converge exit-5)")
    return env


def records(td: str) -> dict:
    return {p.name: p.read_bytes() for p in sorted(Path(td, "reviews").rglob("*.verdict.json"))}


def lines(td: str, name: str) -> list:
    p = Path(td) / f"{name}.log"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def created(td: str) -> list:
    return [c for c in lines(td, "gh") if c[:2] == ["pr", "create"]]


def closed(td: str) -> list:
    return [c for c in lines(td, "gh") if c[:2] == ["pr", "close"]]


def state(td: str) -> dict:
    return json.loads(Path(td, "state/state.json").read_text()).get("ASK-7323") or {}


def raised(env: dict) -> list:
    return T.raised_prs(env)


def ladder(env: dict, script: Path) -> str:
    return T.ladder(env, "--apply", script=script)


def case_1408(script: Path) -> bool:
    """Rung 3 after the worker closed 1387: the branch is at the head 1387 closed at, so no PR."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED")], real_row(2), attempts=True)
        before = records(td)
        out = ladder(env, script)
        ok = (not created(td) and state(td).get("rung") == 3 and records(td) == before
              and "PR #1387" in out and E9[:10] in out)
        if script == LADDER:
            check("1408: rung 3 is taken on the attempts cap", state(td).get("rung") == 3, out)
            check("1408: no PR opens at e9e6e3a8, the head 1387 closed at", not created(td), created(td))
            check("1408: the log names the closed PR and the head", "PR #1387" in out and E9[:10] in out, out)
            check("1408: the ticket is requeued for the worker",
                  any(c[:2] == ["requeue", "ASK-7323"] for c in lines(td, "sync")), lines(td, "sync"))
            check("1408: 1356's REQUEST CHANGES and every record are byte-identical", records(td) == before)
            check("1408: no review of e9e6e3a8 ran", not lines(td, "reviewer"), lines(td, "reviewer"))
        return ok


def case_1412(script: Path) -> bool:
    """The BLOCKED-ON re-entry (release()) on 1408 closed: same head, so no PR either."""
    with tempfile.TemporaryDirectory() as td:
        row = json.loads((FIX / "state-ASK-7323.json").read_text())
        row["held"] = True
        row.pop("reentered_on", None)
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED"), pr(1408, "CLOSED")], row)
        out = ladder(env, script)
        if script == LADDER:
            check("1412: the blocker closing re-enters ASK-7323", "re-entered" in out, out)
            check("1412: no PR opens at e9e6e3a8 on re-entry", not created(td), created(td))
        return "re-entered" in out and not created(td)


def case_kept(script: Path) -> bool:
    """1387 shape: the open capped PR is kept, gets the one ladder round, and a second cap waits."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "OPEN")], real_row(1), cap_on=1387)
        before = records(td)
        out1 = ladder(env, script)
        first = (not created(td) and not closed(td) and raised(env) == [1387]
                 and state(td).get("rung") == 2 and records(td) == before)
        if script == LADDER:
            check("1387: rung 2 is taken", state(td).get("rung") == 2, out1)
            check("1387: the open PR is not closed and no successor opens", not closed(td) and not created(td),
                  lines(td, "gh"))
            check("1387: the one ladder round goes to #1387", raised(env) == [1387], raised(env))
            check("1387: its REQUEST CHANGES records are untouched", records(td) == before)
            check("1387: the history names the kept PR and its head",
                  state(td)["history"][-1].get("pr") == 1387 and state(td)["history"][-1].get("head") == E9,
                  state(td)["history"][-1])
        T.reset(env)
        T.at(env, 1)                          # the next run after the rung
        out2 = ladder(env, script)
        second = state(td).get("rung") == 2 and raised(env) == [1387] and not lines(td, "reviewer")
        if script == LADDER:
            check("1387: a cap at the same head on the kept PR waits, no rung 3", state(td).get("rung") == 2, out2)
            check("1387: the second run writes nothing to the ticket", not lines(td, "sync"), lines(td, "sync"))
            check("1387: no second raise and no review of the same sha", second, (raised(env), lines(td, "reviewer")))
        return first and second


def case_kept_attempts(script: Path) -> bool:
    """A worker attempts cap on the kept PR at the same head is an attempt that ran: it climbs."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "OPEN")], dict(real_row(2), handled=["reviewcap:x"]),
                    attempts=True)
        st = json.loads(Path(td, "state/state.json").read_text())
        st["ASK-7323"]["history"][-1].update(pr=1387, new_pr="")
        Path(td, "state/state.json").write_text(json.dumps(st))
        out = ladder(env, script)
        ok = state(td).get("rung") == 3 and not created(td)
        if script == LADDER:
            check("attempts on the kept PR at the same head climbs to rung 3", ok, out)
        return ok


def case_drift_rounds(script: Path) -> bool:
    """Chief #1023: the rung's clear left "2 of 2 drift rounds", so the worker named another job and the ladder
    waited for the worker, run after run. The rung gives them back, and so does the clear it runs again."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "OPEN")], real_row(1), cap_on=1387)
        ledger, left = Path(env["CAP_LADDER_ATTEMPTS"]), []
        for day in (0, 1):
            T.reset(env)
            T.at(env, day)
            ledger.write_text(json.dumps({"ASK-7323": {"drift_rounds": 2, "drift_paged": True, "last_drift": "x"}}))
            out = ladder(env, script)
            left += [k for k in json.loads(ledger.read_text()).get("ASK-7323") or {} if "drift" in k]
        ok = not left and state(td).get("rung") == 2
        if script == LADDER:
            check("the rung gives the drift rounds back, and so does the clear it runs again", ok, (out, left))
        return ok


def case_unread_start(script: Path) -> bool:
    """Chief #1204: no verdict, the worker's one review start spent, a rung taken at this head. The worker named
    the ladder and the ladder waited for the worker. Now the ladder reads the head itself, unless the start is
    unspent, a check still runs, or a required check is red: that one is the worker's repair."""
    def reads(flag: bool, conclusion: str, required: str = "pass") -> int:
        with tempfile.TemporaryDirectory() as td:
            rollup = [{"__typename": "CheckRun", "name": "validate", "conclusion": conclusion,
                       "status": "COMPLETED" if conclusion else "IN_PROGRESS"}] if conclusion != "none" else []
            env = setup(td, [pr(1356, "CLOSED"), dict(pr(1387, "OPEN"), statusCheckRollup=rollup)], real_row(1))
            T.world(env, required_checks=[{"name": "validate", "bucket": required},   # the floor posts the next one red
                                          {"name": "kipi/reviewer-approved", "bucket": "fail"}])
            st = json.loads(Path(td, "state/state.json").read_text())
            st["ASK-7323"]["history"][-1].update(pr=1387, new_pr="", head=E9)
            Path(td, "state/state.json").write_text(json.dumps(st))
            for rec in Path(td).rglob("*.verdict.json"):
                if E9 in rec.read_text():
                    rec.unlink()                  # nobody read this head
            env["CAP_TEST_UNREAD"] = "1"
            flags = {f"review_escalated_rereview_pr1387_{E9[:12]}": True, f"gate20_review_pr1387_{E9[:12]}": flag}
            Path(env["CAP_LADDER_ATTEMPTS"]).write_text(json.dumps({"ASK-7323": flags}))
            ladder(env, script)
            return len(lines(td, "reviewer"))
    got = [reads(True, "SUCCESS"), reads(True, "none"), reads(True, "FAILURE"),
           reads(False, "SUCCESS"), reads(True, ""), reads(True, "FAILURE", "fail")]
    ok = got == [1, 1, 1, 0, 0, 0]
    if script == LADDER:
        check("an unread head whose review start is spent is read by the ladder, and only when no other job has it", ok, got)
    return ok


def case_kept_moved(script: Path) -> bool:
    """The kept PR got its round at the rung; a cap at its new head is the next rung, no second raise."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "OPEN", head=NEW)], real_row(2), cap_on=1387)
        T.world(env, branch_heads={BR: NEW})
        st = json.loads(Path(td, "state/state.json").read_text())
        st["ASK-7323"]["history"][-1].update(pr=1387, new_pr="")      # a kept-PR row, as climb writes it now
        Path(td, "state/state.json").write_text(json.dumps(st))
        out = ladder(env, script)
        ok = state(td).get("rung") == 3 and raised(env) == [1387] and not lines(td, "reviewer")
        if script == LADDER:
            check("kept PR capped at its new head: rung 3, its rung round is not given twice", ok,
                  (out, raised(env), lines(td, "reviewer")))
        return ok


def case_new_head(script: Path) -> bool:
    """1387 closed by the worker, which then opened 1420 at a new head, capped on arrival."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED"), pr(1420, "OPEN", head=NEW)],
                    real_row(2), cap_on=1420)
        T.world(env, branch_heads={BR: NEW})
        out = ladder(env, script)
        ok1 = (raised(env) == [1420] and state(td).get("rung") == 2
               and any(c[:1] == ["1420"] for c in lines(td, "reviewer")))
        if script == LADDER:
            check("new head: PR #1420 gets one ladder round and one review, no rung spent", ok1,
                  (out, raised(env), lines(td, "reviewer")))
        T.reset(env)
        T.at(env, 1)                          # the next run after the rung
        out2 = ladder(env, script)
        ok2 = (state(td).get("rung") == 2 and len(lines(td, "reviewer")) == 1
               and "waiting on rework" in out2)
        if script == LADDER:
            check("new head: still capped at the round's head waits for rework, no rung, no second review",
                  ok2, (out2, raised(env), lines(td, "reviewer")))
        return ok1 and ok2


def case_round_then_fix(script: Path) -> bool:
    """#1399 shape: a fix commit 13 minutes after the new-head round is the next rung now."""
    newer = "e" * 40
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED"), pr(1420, "OPEN", head=NEW)],
                    real_row(2), cap_on=1420)
        T.world(env, branch_heads={BR: NEW})
        ladder(env, script)
        w = json.loads(Path(td, "gh-world.json").read_text())
        w[SLUG][-1]["headRefOid"] = newer
        w["branch_heads"] = {BR: newer}
        Path(td, "gh-world.json").write_text(json.dumps(w))
        T.reset(env)
        env["CAP_LADDER_NOW"] = "2026-11-09T04:53:00+00:00"     # 13 minutes later
        out = ladder(env, script)
        ok = state(td).get("rung") == 3 and "waiting on rework" not in out
        if script == LADDER:
            check("round then fix commit: the moved head takes the next rung now", ok, out)
        return ok


def case_old_head_pr(script: Path) -> bool:
    """1412 as it is now: open at e9e6e3a8 with the real rung-3 row (head ''): no round for that sha.

    A rung answered these caps at this head, so it waits for a worker run or a
    new head before rung 4; it does not spend a rung twice on one head.
    """
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED"), pr(1408, "CLOSED"), pr(1412, "OPEN")],
                    real_row(3), cap_on=1412)
        out = ladder(env, script)
        ok = (not raised(env) and not lines(td, "reviewer") and not created(td)
              and not closed(td) and state(td).get("rung") == 3
              and "waiting on rework" in out)
        if script == LADDER:
            check("1412: no new-head round, review or successor, and no second rung at one head", ok,
                  (out, raised(env), lines(td, "reviewer")))
        return ok


def case_sweep_wired(script: Path) -> bool:
    """main() still runs carry_sweep for a successor opened before this change (pins the call site)."""
    with tempfile.TemporaryDirectory() as td:
        body = "Ladder-successor: opened by cap-ladder.py\n\nResumes #1356. ASK-7323, rung 2."
        env = setup(td, [pr(1356, "CLOSED"), pr(1499, "OPEN", body=body)], real_row(2))
        env["CAP_LADDER_SEAT_STAMPS"] = str(Path(td) / "seat")
        out = ladder(env, script)
        p = Path(td, "reviews", f"{KEY}__pr-1499.verdict.json")
        rec = json.loads(p.read_text()) if p.exists() else {}
        ok = rec.get("carried_from") == 1356 and rec.get("verdict") == "REQUEST CHANGES"
        if script == LADDER:
            check("carry_sweep runs from main(): #1499 carries #1356's REQUEST CHANGES", ok, (out, rec))
        return ok


def case_head_fault(script: Path) -> bool:
    """The branch head cannot be read: no PR opens and the cap stays for the next run."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED")], real_row(2), attempts=True)
        T.world(env, head_fails=True)
        out = ladder(env, script)
        ok = not created(td) and state(td).get("rung") == 2 and "retries" in out
        if script == LADDER:
            check("a gh fault reading the branch head opens no PR and spends no rung", ok, out)
        return ok


def case_other_branch(script: Path) -> bool:
    """A PR on another branch than the rung's gets no round from it."""
    with tempfile.TemporaryDirectory() as td:
        other = dict(pr(1430, "OPEN", head=NEW), headRefName="sana/ask-7323-x")
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED"), other], real_row(2), cap_on=1430)
        st = json.loads(Path(td, "state/state.json").read_text())
        st["ASK-7323"]["history"][-1]["branch"] = BR
        Path(td, "state/state.json").write_text(json.dumps(st))
        out = ladder(env, script)
        # The rung itself may act on #1430 (a lane branch of the ticket); the new-head round may not.
        ok = "is new work" not in out and not lines(td, "reviewer")
        if script == LADDER:
            check("a PR on another branch than the rung's is not given the rung's round", ok, out)
        return ok


def case_1399_spent_round(script: Path) -> bool:
    """#1399 (rung 3 successor) spent its raise on the old head b03d9d5b; a fix commit gets one round."""
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        env = _1399_world(td)
        out = ladder(env, script)
        st = json.loads((t / "state/state.json").read_text()).get("ASK-7787") or {}
        ok = raised(env) == [1399] and st.get("rung") == 3 and len(lines(td, "reviewer")) == 1
        if script == LADDER:
            check("1399: a round spent on the rung's own head gives the fix commit one round, no rung 4", ok,
                  (out, raised(env), lines(td, "reviewer")))
        return ok


def _1399_world(td: str) -> dict:
    """The real ASK-7787 row after rung 3, #1399 moved to a fix commit and review-capped there."""
    b03, br = "b03d9d5b6b3c4edaf81f2c46fa5e975b6d2ff1ce", "sana/ask-7787-dead-seat"
    if True:
        t = Path(td)
        env = setup(td, [], real_row(2))
        p = dict(pr(1399, "OPEN", head=NEW), headRefName=br, title="dead seat (ASK-7787)")
        q = dict(pr(1398, "CLOSED", head=b03), headRefName=br)
        T.world(env, **{SLUG: [q, p], "branches": {br: 3}, "branch_heads": {br: NEW}})
        lin = json.loads((t / "linear.json").read_text())
        lin["ASK-7787"] = dict(lin["ASK-1"], title="dead seat (ASK-7787)")
        (t / "linear.json").write_text(json.dumps(lin))
        row = json.loads((FIX / "state-ASK-7787.json").read_text())
        row.update(handled=list(row["history"][-1]["sigs"]))
        (t / "state/state.json").write_text(json.dumps({"ASK-7787": row}))
        (t / "reviews" / f"{KEY}__pr-1399.verdict.json").write_text((FIX / "pr-1399.verdict.json").read_text())
        (t / "reviews" / f".round-cap-{KEY}-pr-1399").write_text("")
        return env


def case_new_head_attempts(script: Path) -> bool:
    """An attempts cap on a worker-opened PR at a new head climbs; it is not the arrival round."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED"), pr(1420, "OPEN", head=NEW)],
                    real_row(2), attempts=True)
        T.world(env, branch_heads={BR: NEW})
        out = ladder(env, script)
        ok = state(td).get("rung") == 3 and "is new work" not in out and not lines(td, "reviewer")
        if script == LADDER:
            check("new head + attempts cap: rung 3, no arrival round (PR #1413 r1)", ok, out)
        return ok


def case_1399_reviewed_new_work(script: Path) -> bool:
    """A successor whose round reviewed new work (record off the rung head) gets no second round."""
    with tempfile.TemporaryDirectory() as td:
        t = Path(td)
        env = _1399_world(td)
        rec = json.loads((FIX / "pr-1399.verdict.json").read_text())
        rec["head_sha"] = "d" * 40
        (t / "reviews" / f"{KEY}__pr-1399.verdict.json").write_text(json.dumps(rec))
        out = ladder(env, script)
        # The new-head round was already spent on new work, so only the normal
        # rung 4 (finish) raises: one round for this PR, no second review.
        ok = raised(env) == [1399] and not lines(td, "reviewer") and "is new work" not in out
        if script == LADDER:
            check("1399: a round already spent on new work is not given again", ok, out)
        return ok


SUFFIX = "sana/ask-7323-dor-drafter-plan-fallback"     # ASK-7323's real suffix lane (PR 1273)
OLD = "740501049d" + "0" * 30                            # PR 1304's head on the bare lane, shortened


def _two_lanes(td: str, suffix_branch: str = SUFFIX, fault: str = "", live_ref: bool = True,
               search_miss: bool = False, newer: int = 100):
    """Rung 2 to 3 on ASK-7323 with no open PR. The bare lane sana/ask-7323 is at E9; its own
    closed PRs are at an older head, and a PR on `suffix_branch` closed at E9. `newer` closed
    PRs on other branches come after it (PR #1430 round 1: a newest-100 window missed it).
    live_ref: the suffix branch still exists; search_miss: GitHub's sha search lags on 1273."""
    others = [dict(pr(2000 + i, "CLOSED", head=format(i, "x").rjust(40, "9")), headRefName=f"sana/ask-{9000 + i}")
              for i in range(newer)]
    env = setup(td, [pr(1304, "CLOSED", head=OLD), dict(pr(1273, "CLOSED"), headRefName=suffix_branch)] + others,
                real_row(2), attempts=True)
    T.world(env, lane_refs=[suffix_branch] if live_ref else [],
            search_misses={"1273": True} if search_miss else {})
    if fault:
        T.world(env, **{fault: True})
    return env


def case_suffix_lane_closed_head(script: Path) -> bool:
    """The same sha on the ticket's other lane: a PR closed at E9 on the suffix lane means the
    bare lane at E9 gets no PR. The guard was keyed per branch, so it opened one (verifier E2).
    Three ways in, each behind 100 newer closed PRs: the suffix branch is live and the sha
    search lags; the branch is deleted and only the search finds it; both find it."""
    res = {}
    for name, kw in (("live ref, search lags", dict(search_miss=True)),
                     ("branch deleted, search finds it", dict(live_ref=False)),
                     ("both", {})):
        with tempfile.TemporaryDirectory() as td:
            env = _two_lanes(td, **kw)
            out = ladder(env, script)
            res[name] = not created(td) and "PR #1273" in out and state(td).get("rung") == 3
    ok = all(res.values())
    if script == LADDER:
        check("two lanes: no PR at E9 on sana/ask-7323 when the suffix lane's PR closed there", ok, res)
    return ok


def case_other_ticket_closed_head(script: Path) -> bool:
    """A closed PR at the same sha on ANOTHER ticket's branch (sana/ask-73230, not a lane of
    ASK-7323) is not this ticket's review: the bare lane still gets its PR."""
    with tempfile.TemporaryDirectory() as td:
        env = _two_lanes(td, suffix_branch="sana/ask-73230")
        out = ladder(env, script)
        ok = [c[c.index("--head") + 1] for c in created(td)] == [BR]
        if script == LADDER:
            check("two lanes: a closed PR on another ticket's branch does not block this ticket's PR", ok,
                  (out, created(td)))
        return ok


def case_ticket_list_fault(script: Path) -> bool:
    """The lane-ref read or the sha search fails: no PR opens and the rung is not spent."""
    res = {}
    for fault in ("closed_list_fails", "refs_fail"):
        with tempfile.TemporaryDirectory() as td:
            env = _two_lanes(td, fault=fault, search_miss=True)
            ladder(env, script)
            res[fault] = not created(td) and state(td).get("rung") == 2
    ok = all(res.values())
    if script == LADDER:
        check("two lanes: a gh fault on the lane refs or the sha search opens no PR, spends no rung", ok, res)
    return ok


D0012 = "d0012ef529dcedb7894e94099cd2cef14c9ac243"     # #1399's head after the lane's fix push
R7 = "7b26ee6f46720a653e2d6a58461368ac2c9f604f"        # the head #1399's round-7 review read


def _legacy_world(td: str, head: str, record: bool = True, open_pr: bool = True,
                  br: str = "sana/ask-7787-dead-seat") -> dict:
    """The real ASK-7787 row as state.json held it at 06:30Z on 2026-12-22: written before
    handled_head existed, 1.6 h old. #1399 capped, its record REQUEST CHANGES at 7b26ee6f."""
    t = Path(td)
    env = setup(td, [], real_row(2))
    p = dict(pr(1399, "OPEN" if open_pr else "CLOSED", head=head), headRefName=br, title="dead seat (ASK-7787)")
    T.world(env, **{SLUG: [p], "branches": {br: 3}, "branch_heads": {br: head}})
    lin = json.loads((t / "linear.json").read_text())
    lin["ASK-7787"] = dict(lin["ASK-1"], title="dead seat (ASK-7787)")
    (t / "linear.json").write_text(json.dumps(lin))
    (t / "state/state.json").write_text(json.dumps({"ASK-7787": json.loads((FIX / "state-ASK-7787-legacy.json").read_text())}))
    if record:
        (t / "reviews" / f"{KEY}__pr-1399.verdict.json").write_text((FIX / "pr-1399-r7.verdict.json").read_text())
    (t / "reviews" / f".round-cap-{KEY}-pr-1399").write_text("")
    env["CAP_LADDER_NOW"] = "2026-12-22T06:30:00+00:00"
    return env


def case_legacy_row_moved(script: Path) -> bool:
    """A legacy row (no handled_head) and a commit after the review it was written for:
    the head moved, so the cap is new work now."""
    with tempfile.TemporaryDirectory() as td:
        env = _legacy_world(td, D0012)
        out = T.ladder(env, "--issue", "ASK-7787", script=script)
        ok = "waiting on rework" not in out and "would take rung 4" in out
        if script == LADDER:
            check("legacy row: #1399 moved off its record's head 7b26ee6f, so it climbs now", ok, out)
        return ok


def case_legacy_row_unmoved(script: Path) -> bool:
    """A legacy row and the PR still at the head its record read.

    The wait is keyed on the head the rung was taken on, not on the verdict
    record's head, so this row has no rung at the live head and takes the next.
    """
    with tempfile.TemporaryDirectory() as td:
        env = _legacy_world(td, R7)
        out = T.ladder(env, "--issue", "ASK-7787", script=script)
        ok = "would take rung 4" in out and "waiting on rework" not in out
        if script == LADDER:
            check("legacy row: #1399 moved off the rung's head, so the next rung follows", ok, out)
        return ok


def case_legacy_row_no_record(script: Path) -> bool:
    """No verdict record: the head the last rung was taken on (b03d9d5b) stands in."""
    with tempfile.TemporaryDirectory() as td:
        env = _legacy_world(td, D0012, record=False)
        out = T.ladder(env, "--issue", "ASK-7787", script=script)
        ok = "waiting on rework" not in out
        if script == LADDER:
            check("legacy row, no record: off the rung's head b03d9d5b counts as moved", ok, out)
        return ok


def _ladder_module(script: Path, td: str):
    """cap-ladder.py imported with every live path pointed into td (it reads them at import)."""
    for k, v in T.make_world(Path(td)).items():
        if k.startswith("CAP_LADDER_") or k == "HOME":
            os.environ[k] = v
    s = importlib.util.spec_from_file_location("cap_ladder_unit", str(script))
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def case_head_moved_unit(script: Path) -> bool:
    """head_moved() on real rows: a modern row (handled_head set) with no open PR, or a PR with
    no head read, is no move; a legacy row with no PR is no move; the same head is no move."""
    saved = dict(os.environ)
    with tempfile.TemporaryDirectory() as td:
        try:
            m = _ladder_module(script, td)
            return _head_moved_cases(m, script)
        except AttributeError:
            return False                  # no head_moved on this tree (main before ASK-7814)
        finally:
            os.environ.clear()
            os.environ.update(saved)


def _head_moved_cases(m, script: Path) -> bool:
    legacy = json.loads((FIX / "state-ASK-7787-legacy.json").read_text())
    modern = dict(legacy, handled_head=R7)
    p = dict(pr(1399, "OPEN", head=D0012))
    res = {
        "modern, no PR": m.head_moved(modern, None, SLUG) is False,
        "modern, PR head unread": m.head_moved(modern, dict(p, headRefOid=""), SLUG) is False,
        "modern, same head": m.head_moved(modern, dict(p, headRefOid=R7), SLUG) is False,
        "modern, moved": m.head_moved(modern, p, SLUG) is True,
        "legacy, no PR": m.head_moved(legacy, None, SLUG) is False,
    }
    ok = all(res.values())
    if script == LADDER:
        check("head_moved: a missing PR or an unread head is never a move", ok, res)
    return ok


def case_rung_records_handled_head(script: Path) -> bool:
    """A rung stores the head it was taken on as handled_head (W12): the next run's move
    test reads it, not a fallback."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "OPEN")], real_row(1), cap_on=1387)
        ladder(env, script)
        ok = state(td).get("handled_head") == E9
        if script == LADDER:
            check("a rung on #1387 stores handled_head e9e6e3a8", ok, state(td))
        return ok


def case_closed_list_garbage(script: Path) -> bool:
    """gh answers rc 0 with a truncated closed-PR list (B03): read as a fault, never as 'no
    closed PR', so no PR opens at e9e6e3a8 and the rung is not spent."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED")], real_row(2), attempts=True)
        T.world(env, closed_list_garbage=True)
        out = ladder(env, script)
        ok = not created(td) and state(td).get("rung") == 2
        if script == LADDER:
            check("a truncated closed-PR list opens no PR and spends no rung", ok, (out, created(td)))
        return ok


def _arrival(td: str, **world) -> dict:
    """case_new_head's world: 1387 closed by the worker, 1420 opened at a new head, capped on arrival."""
    env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED"), pr(1420, "OPEN", head=NEW)],
                real_row(2), cap_on=1420)
    T.world(env, branch_heads={BR: NEW}, **world)
    return env


def case_arrival_gh_fault(script: Path) -> bool:
    """The new-head round cannot read the branch (B22): no raise, no review; it is not given blind."""
    with tempfile.TemporaryDirectory() as td:
        env = _arrival(td, head_fails=True)
        out = ladder(env, script)
        ok = "is new work" not in out and not lines(td, "reviewer")
        if script == LADDER:
            check("arrival round: a gh fault gives no arrival round and no review", ok, (out, raised(env)))
        return ok


def case_arrival_old_raises(script: Path) -> bool:
    """raises.jsonl holds a raise for #1420 from BEFORE the rung, and one for #1387 after it
    (B12, B13): neither is this rung's round for #1420, so #1420 still gets it."""
    with tempfile.TemporaryDirectory() as td:
        env = _arrival(td)
        at = real_row(2)["history"][-1]["at"]
        p = Path(td, "state/raises.jsonl")
        p.write_text(json.dumps({"at": "2026-01-01T00:00:00+00:00", "by": "cap-ladder.py", "pr": 1420, "slug": SLUG}) + "\n"
                     + json.dumps({"at": at, "by": "cap-ladder.py", "pr": 1387, "slug": SLUG}) + "\n")
        out = ladder(env, script)
        ok = raised(env)[-1:] == [1420] and len(lines(td, "reviewer")) == 1
        if script == LADDER:
            check("arrival round: an older raise for #1420 or a raise for #1387 does not spend #1420's round",
                  ok, (out, raised(env)))
        return ok


def case_arrival_at_rung_head(script: Path) -> bool:
    """A PR opened at the head the rung itself was taken on (B15) is not new work: no round."""
    with tempfile.TemporaryDirectory() as td:
        env = _arrival(td)
        st = json.loads(Path(td, "state/state.json").read_text())
        st["ASK-7323"]["history"][-1]["head"] = NEW
        Path(td, "state/state.json").write_text(json.dumps(st))
        out = ladder(env, script)
        ok = not lines(td, "reviewer") and "is new work" not in out
        if script == LADDER:
            check("arrival round: none for a PR at the rung's own head", ok, (out, raised(env)))
        return ok


def case_round_head_other_pr(script: Path) -> bool:
    """The worker closed #1420 after its round and opened #1430 at the same head (the #1415
    shape). The round-head wait is #1420's, so #1430's cap is not that wait (B31)."""
    with tempfile.TemporaryDirectory() as td:
        env = setup(td, [pr(1356, "CLOSED"), pr(1387, "CLOSED"), pr(1420, "CLOSED", head=NEW),
                         pr(1430, "OPEN", head=NEW)], real_row(2), cap_on=1430)
        T.world(env, branch_heads={BR: NEW})
        st = json.loads(Path(td, "state/state.json").read_text())
        st["ASK-7323"]["history"][-1].update(round_pr=1420, round_head=NEW)
        Path(td, "state/state.json").write_text(json.dumps(st))
        out = ladder(env, script)
        ok = "waiting on rework" not in out and "rung 3" in out
        if script == LADDER:
            check("round-head wait belongs to the round's PR, not a new number at its head", ok, out)
        return ok


def case_legacy_round_head(script: Path) -> bool:
    """A row whose history names this PR's new-head round (N4): its round_head is the head the
    memory is for, ahead of an older verdict record. On the lane branch it waits for the worker
    run. On the row's real branch no worker run comes, so finish is next (road-08b)."""
    got = {}
    for br in ("sana/ask-7787", "sana/ask-7787-dead-seat"):
        with tempfile.TemporaryDirectory() as td:
            env = _legacy_world(td, D0012, br=br)
            st = json.loads(Path(td, "state/state.json").read_text())
            st["ASK-7787"]["history"][-1].update(round_pr=1399, round_head=D0012)
            Path(td, "state/state.json").write_text(json.dumps(st))
            got[br] = T.ladder(env, "--issue", "ASK-7787", script=script)
    waits, goes = got.values()
    ok = ("waiting on rework" in waits and "waiting on rework" not in goes
          and "would take rung 4 (finish)" in goes)
    if script == LADDER:
        check("legacy row: the round's own head d0012ef5 holds the wait on the lane branch, "
              "and a branch no worker serves goes to finish", ok, got)
    return ok


REFOLD_NOW = "2026-12-23T00:00:00+00:00"
REFOLD_PARENTS = {
    "ASK-7814": {"pr": 1482, "branch": "sana/ask-7814-base-red", "head": "8ba53e5b3",
                 "children": [f"ASK-{n}" for n in range(7908, 7911)]},
    "ASK-7444": {"pr": 1489, "branch": "sana/ask-7444-waits", "head": "cfa086584",
                 "children": [f"ASK-{n}" for n in range(7911, 7916)]},
}
REFOLD_COMMENTS = {
    "ASK-7912": [("c1", "linear-sync and the 20-hour memory")],
    "ASK-7914": [("c2", "three 2-hour plists, one"), ("c3", "three 2-hour plists, two")],
    "ASK-7915": [("c4", "pr-owner")],
}


def _refold_world(td: str, child_changes: dict | None = None, live_desc: dict | None = None) -> dict:
    t = Path(td)
    env = T.make_world(t)
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": SLUG, "project": "kipi-system", "path": str(t / "repo")}])
    env["CAP_LADDER_NOW"] = REFOLD_NOW
    child_changes, live_desc = child_changes or {}, live_desc or {}
    prs, branches, branch_heads, state, lin = [], {}, {}, {}, json.loads((t / "linear.json").read_text())
    for parent, spec in REFOLD_PARENTS.items():
        branch, head = spec["branch"], spec["head"]
        prs.append({"number": spec["pr"], "headRefName": branch, "headRefOid": head,
                    "title": f"{parent} work", "baseRefName": "main",
                    "url": f"https://github.com/{SLUG}/pull/{spec['pr']}", "state": "CLOSED"})
        branches[branch], branch_heads[branch] = 3, head
        state[parent] = {"rung": 4, "decision": {"kind": "SPLIT", "rca": "rca.md"},
                         "handled": ["reviewcap:x"], "pending_close": {"kind": "CLOSE"},
                         "finish": {"pr": spec["pr"]}, "held": True, "snapshot": {"branch": branch},
                         "history": [{"rung": 3, "at": "2026-12-22T16:00:00+00:00",
                                      "pr": spec["pr"], "branch": branch, "head": head}]}
        desc = live_desc.get(parent, "## Definition of Ready\n\n* the split work")
        lin[parent] = {"state_type": "completed", "labels": [], "project": "kipi-system",
                       "title": f"{parent} parent", "description": desc,
                       "children": spec["children"], "comments": []}
        for child in spec["children"]:
            # Linear's stored form is a Markdown link; one child keeps the plain
            # spelling so both forms stay covered.
            by = ("cap-ladder.py" if child == "ASK-7908" else
                  "[cap-ladder.py](<http://cap-ladder.py>)")
            row = {"state_type": "backlog", "labels": [], "project": "kipi-system",
                   "title": f"{child} part",
                   "description": f"Split from {parent} by {by} (com.kipi.cap-ladder, every 2h), rung 4.",
                   "comments": [{"id": cid, "body": body, "createdAt": f"2026-12-22T1{i}:00:00Z"}
                                for i, (cid, body) in enumerate(REFOLD_COMMENTS.get(child, []))]}
            row.update(child_changes.get(child) or {})
            lin[child] = row
    T.world(env, **{SLUG: prs, "branches": branches, "branch_heads": branch_heads, "main_sha": "m1"})
    (t / "linear.json").write_text(json.dumps(lin))
    (t / "state").mkdir(exist_ok=True)
    (t / "state/state.json").write_text(json.dumps(state))
    return env


def _refold_state(env: dict) -> dict:
    return json.loads(Path(env["CAP_LADDER_STATE"]).read_text())


def _refold_events(env: dict, name: str = "refold-events.jsonl") -> list:
    p = Path(env["W"]) / name
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def _shared_sync(env: dict, name: str = "refold-events.jsonl") -> None:
    p = Path(env["W"]) / "bin/sync-refold"
    p.write_text("import json, os, sys\n"
                 f"with open(os.environ['W'] + '/{name}', 'a') as f:\n"
                 "    f.write(json.dumps({'src': 'sync', 'argv': sys.argv[1:]}) + '\\n')\n")
    p.chmod(0o755)
    env["CAP_LADDER_SYNC"] = f"{sys.executable} {p}"
    env["CAP_LADDER_LINEAR_LOG"] = str(Path(env["W"]) / name)


def case_refold_dry(script: Path) -> bool:
    """One plan for both parents and all 8 children, with no write of any kind."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        state_before = Path(env["CAP_LADDER_STATE"]).read_bytes()
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", script=script)
        gh = T.log(env, "gh")
        writes = [c for c in gh if c[:2] in (["pr", "reopen"], ["pr", "close"], ["pr", "create"],
                                             ["pr", "comment"], ["pr", "edit"], ["pr", "merge"])]
        linear = Path(env["CAP_LADDER_LINEAR_LOG"])
        lock = Path(env["CAP_LADDER_STATE"]).with_suffix(".lock")
        finish_lines = [line for line in out.splitlines() if "write the finish row" in line]
        said = ("refold plan: 2 parents, 8 children folded back, 0 left" in out
                and all(f"#{s['pr']}" in out for s in REFOLD_PARENTS.values())
                and all(c in out for s in REFOLD_PARENTS.values() for c in s["children"])
                and len(finish_lines) == len(REFOLD_PARENTS)
                and all(spec["branch"] in line for spec, line in
                        zip(REFOLD_PARENTS.values(), finish_lines)))
        ok = (rc == 0 and Path(env["CAP_LADDER_STATE"]).read_bytes() == state_before
              and not writes and not linear.exists() and not lock.exists())
        if script == LADDER:
            check("refold dry: plan names both PRs and all 8 children", said, out)
            check("refold dry: no gh write, Linear write, state write or lock file", ok,
                  (writes, linear.exists(), lock.exists(), out))
        return ok and said


def case_refold_apply(script: Path) -> bool:
    """Both PRs reopen on their own branches; 8 children fold back; comments land first."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        _shared_sync(env)
        original = _refold_state(env)
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
        prs = {p["number"]: p for p in w[SLUG]}
        events = _refold_events(env)
        canceled = {e.get("issue") for e in events if e.get("op") == "state" and e.get("type") == "canceled"}
        backlog = {e.get("issue") for e in events if e.get("op") == "state" and e.get("type") == "backlog"}
        st = _refold_state(env)
        reset_ok = True
        finish_ok = True
        for parent, spec in REFOLD_PARENTS.items():
            row = st.get(parent) or {}
            reset_ok = reset_ok and row.get("rung") == 0 and row.get("rung_reset", {}).get(spec["branch"]) == REFOLD_NOW
            reset_ok = reset_ok and row.get("history") == original[parent]["history"]
            reset_ok = reset_ok and not any(k in row for k in ("decision", "pending_close", "held",
                                                              "snapshot", "handled"))
            finish_ok = finish_ok and row.get("finish") == {
                "pr": spec["pr"], "branch": spec["branch"], "head": spec["head"], "at": REFOLD_NOW}
            live = (next((e for e in events if e.get("op") == "describe" and e.get("issue") == parent),
                         {}) or {}).get("text") or ""
            reset_ok = reset_ok and "Live:" in live and "Live: none" not in live
        comment_ok = True
        for child, pairs in REFOLD_COMMENTS.items():
            parent = "ASK-7444"
            marker = f"<!-- refold:{child}:"
            copy_at = next((i for i, e in enumerate(events)
                            if e.get("src") == "sync" and e.get("argv", [])[1:2] == [parent]
                            and marker in (e.get("argv") or [""])[2]), None)
            cancel_at = next((i for i, e in enumerate(events)
                              if e.get("op") == "state" and e.get("issue") == child
                              and e.get("type") == "canceled"), None)
            comment_ok = comment_ok and copy_at is not None and cancel_at is not None and copy_at < cancel_at
            if copy_at is not None:
                body = events[copy_at]["argv"][2]
                comment_ok = comment_ok and all(b in body for _, b in pairs)
        verb = HERE.parent / "cap_states.py"
        branch_reads = {}
        for parent, spec in REFOLD_PARENTS.items():
            got = subprocess.run([sys.executable, str(verb), "finish-branch", "--issue", parent,
                                  "--slug", SLUG], env=env, capture_output=True, text=True, timeout=30)
            branch_reads[parent] = (got.returncode, got.stdout.strip())
        finish_ok = finish_ok and all(branch_reads[p] == (0, s["branch"])
                                      for p, s in REFOLD_PARENTS.items())
        ok = (rc == 0 and all(prs[s["pr"]]["state"] == "OPEN" and prs[s["pr"]]["headRefName"] == s["branch"]
                              for s in REFOLD_PARENTS.values())
              and len(canceled) == 8 and backlog == set(REFOLD_PARENTS)
              and reset_ok and comment_ok and finish_ok)
        if script == LADDER:
            check("refold apply: both PRs OPEN on their own branches", rc == 0 and all(
                prs[s["pr"]]["state"] == "OPEN" for s in REFOLD_PARENTS.values()), out)
            check("refold apply: 8 children canceled, both parents back to Backlog",
                  len(canceled) == 8 and backlog == set(REFOLD_PARENTS), (canceled, backlog, out))
            check("refold apply: each child's comments reach its parent before that child cancels",
                  comment_ok, out)
            check("refold apply: Live line, rung reset, transient row fields cleared, history kept",
                  reset_ok, st)
            check("refold apply: rung 4's finish row is kept in the rung 4 shape",
                  finish_ok, (st, branch_reads))
            with tempfile.TemporaryDirectory() as td2:
                m = _ladder_module(script, td2)
                nxt = {p: m.next_rung(st[p], {"headRefName": s["branch"]}, "")
                       for p, s in REFOLD_PARENTS.items()}
            check("refold apply: the next rung for each branch is 1", nxt == {p: 1 for p in REFOLD_PARENTS}, nxt)
            ok = ok and nxt == {p: 1 for p in REFOLD_PARENTS}
        return ok


def case_refold_backlog_fails_after_finish(script: Path) -> bool:
    """Backlog can fail after the reopen; the finish row is already durable."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        env["CAP_LADDER_LINEAR_FAIL"] = "state"
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "--apply", script=script)
        row = _refold_state(env).get("ASK-7814") or {}
        spec = REFOLD_PARENTS["ASK-7814"]
        ok = (rc == 1 and row.get("finish") == {
            "pr": spec["pr"], "branch": spec["branch"], "head": spec["head"], "at": REFOLD_NOW})
        if script == LADDER:
            check("refold backlog fails: the finish row was written before Backlog", ok,
                  (rc, row, out))
        return ok


def case_refold_second_apply(script: Path) -> bool:
    """After a complete refold the row's decision is gone, so a second apply writes nothing."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        state_before = Path(env["CAP_LADDER_STATE"]).read_bytes()
        world_before = (Path(env["W"]) / "gh-world.json").read_bytes()
        linear_before = Path(env["CAP_LADDER_LINEAR_LOG"]).read_bytes() if Path(env["CAP_LADDER_LINEAR_LOG"]).exists() else b""
        gh_before = (Path(env["W"]) / "gh.log").read_bytes()
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        ok = (rc == 0 and Path(env["CAP_LADDER_STATE"]).read_bytes() == state_before
              and (Path(env["W"]) / "gh-world.json").read_bytes() == world_before
              and Path(env["CAP_LADDER_LINEAR_LOG"]).read_bytes() == linear_before
              and (Path(env["W"]) / "gh.log").read_bytes() == gh_before)
        if script == LADDER:
            check("refold second apply: no state, gh or Linear write", ok,
                  (out, Path(env["CAP_LADDER_LINEAR_LOG"]).read_text()))
        return ok


def case_refold_started_children(script: Path) -> bool:
    """A started child and a backlog child with a branch on origin are left and named."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td, child_changes={"ASK-7913": {"state_type": "started"}})
        T.world(env, branch_heads={"sana/ask-7814-base-red": "8ba53e5b3",
                                  "sana/ask-7444-waits": "cfa086584", "sana/ask-7914-x": "d" * 40})
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        canceled = {json.loads(x).get("issue") for x in
                    Path(env["CAP_LADDER_LINEAR_LOG"]).read_text().splitlines()
                    if json.loads(x).get("op") == "state" and json.loads(x).get("type") == "canceled"}
        ok = (rc == 0 and "ASK-7913" not in canceled and "ASK-7914" not in canceled
              and "ASK-7913" in out and "ASK-7914" in out and len(canceled) == 6)
        if script == LADDER:
            check("refold started children: 7913 and 7914 left alone and named", ok, (canceled, out))
        return ok


def case_refold_reopen_fails(script: Path) -> bool:
    """A PR that will not reopen leaves its parent and children exactly as they were."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        before = Path(env["CAP_LADDER_STATE"]).read_bytes()
        T.world(env, reopen_fails=True)
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        lin = Path(env["CAP_LADDER_LINEAR_LOG"])
        w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
        ok = (rc == 1 and Path(env["CAP_LADDER_STATE"]).read_bytes() == before
              and not lin.exists() and all(p["state"] == "CLOSED" for p in w[SLUG])
              and "RED" in out and "left as they were" in out)
        if script == LADDER:
            check("refold reopen fails: RED, exit 1, parent and children untouched", ok, out)
        return ok


def case_refold_comment_post_fails(script: Path) -> bool:
    """The child whose comment copy failed is not canceled."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        p = Path(env["W"]) / "bin/sync-fail"
        p.write_text("import json, os, sys\n"
                     "open(os.environ['W'] + '/sync.log', 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                     "body = sys.argv[3] if len(sys.argv) > 3 else ''\n"
                     "sys.exit(1 if '<!-- refold:ASK-7912:' in body else 0)\n")
        p.chmod(0o755)
        env["CAP_LADDER_SYNC"] = f"{sys.executable} {p}"
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        canceled = {json.loads(x).get("issue") for x in Path(env["CAP_LADDER_LINEAR_LOG"]).read_text().splitlines()
                    if json.loads(x).get("op") == "state" and json.loads(x).get("type") == "canceled"}
        ok = rc == 1 and "ASK-7912" not in canceled and "RED" in out
        if script == LADDER:
            check("refold comment post fails: ASK-7912 is not canceled", ok, (canceled, out))
        return ok


def case_refold_skips(script: Path) -> bool:
    """A non-SPLIT row, a branch absent on origin, and unreadable children each skip cleanly."""
    results = []
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        st = _refold_state(env)
        st["ASK-7814"]["decision"] = {"kind": "CLOSE"}
        st["ASK-7444"]["decision"] = {"kind": "CLOSE"}
        Path(env["CAP_LADDER_STATE"]).write_text(json.dumps(st))
        before = Path(env["CAP_LADDER_STATE"]).read_bytes()
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", script=script)
        results.append(rc == 0 and "not SPLIT" in out and not T.log(env, "gh")
                       and Path(env["CAP_LADDER_STATE"]).read_bytes() == before)
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
        w["branch_heads"].pop("sana/ask-7814-base-red", None)
        (Path(env["W"]) / "gh-world.json").write_text(json.dumps(w))
        before = Path(env["CAP_LADDER_STATE"]).read_bytes()
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", script=script)
        results.append(rc == 0 and "sana/ask-7814-base-red is not on origin" in out
                       and Path(env["CAP_LADDER_STATE"]).read_bytes() == before)
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        lin = json.loads(Path(env["CAP_LADDER_LINEAR_FIXTURE"]).read_text())
        lin["ASK-7814"]["children"] = "unreadable"
        Path(env["CAP_LADDER_LINEAR_FIXTURE"]).write_text(json.dumps(lin))
        before = Path(env["CAP_LADDER_STATE"]).read_bytes()
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", script=script)
        results.append(rc == 0 and "children could not be read" in out
                       and Path(env["CAP_LADDER_STATE"]).read_bytes() == before)
    ok = all(results)
    if script == LADDER:
        check("refold skips: non-SPLIT, missing branch, unreadable children", ok, results)
    return ok


def case_refold_live_lines(script: Path) -> bool:
    """Append, replace Live: none, and leave an existing real Live line alone."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td, live_desc={
            "ASK-7814": "DoR\nLive: none\nmore", "ASK-7444": "DoR\nLive: https://old\nmore"})
        _shared_sync(env)
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        events = _refold_events(env)
        replaced = [e.get("text") or "" for e in events
                    if e.get("op") == "describe" and e.get("issue") == "ASK-7814"]
        left = [e for e in events if e.get("op") == "describe" and e.get("issue") == "ASK-7444"]
        ok = (rc == 0 and len(replaced) == 1 and "Live: none" not in replaced[0]
              and "prints MERGED" in replaced[0] and not left)
        if script == LADDER:
            check("refold Live line: append, replace none, leave an existing line", ok, (replaced, left, out))
        return ok


def case_refold_marker_dedupes(script: Path) -> bool:
    """A parent comment that already carries a child's marker is not posted again."""
    import hashlib
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        bodies = [body for _cid, body in REFOLD_COMMENTS["ASK-7912"]]
        digest = hashlib.sha256("\n".join(bodies).encode()).hexdigest()[:12]
        marker = f"<!-- refold:ASK-7912:{digest} -->"
        lin = json.loads(Path(env["CAP_LADDER_LINEAR_FIXTURE"]).read_text())
        lin["ASK-7444"]["comments"] = [{"id": "p1", "body": "already copied\n" + marker}]
        Path(env["CAP_LADDER_LINEAR_FIXTURE"]).write_text(json.dumps(lin))
        _shared_sync(env)
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        copies = [e for e in _refold_events(env)
                  if e.get("src") == "sync" and e.get("argv", [])[1:2] == ["ASK-7444"]
                  and marker in (e.get("argv") or [""])[2]]
        ok = rc == 0 and not copies
        if script == LADDER:
            check("refold marker: a copied child's parent comment is not posted again", ok, (copies, out))
        return ok


def case_refold_non_split_child_left(script: Path) -> bool:
    """A child the split did not file is named, counted as left, never canceled."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td, child_changes={
            "ASK-7910": {"description": "Filed by hand after the split, not by cap-ladder."}})
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", script=script)
        dry_ok = (rc == 0 and "2 parents, 7 children folded back, 1 left" in out
                  and "leave ASK-7910 (not filed by the split)" in out)
        if script == LADDER:
            check("refold non-split child: dry counts it left and names it", dry_ok, out)
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td, child_changes={
            "ASK-7910": {"description": "Filed by hand after the split, not by cap-ladder."}})
        _shared_sync(env)
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        canceled = {json.loads(x).get("issue") for x in
                    Path(env["CAP_LADDER_LINEAR_LOG"]).read_text().splitlines()
                    if json.loads(x).get("op") == "state" and json.loads(x).get("type") == "canceled"}
        ok = (rc == 0 and "ASK-7910" not in canceled and len(canceled) == 7
              and "leave ASK-7910 (not filed by the split)" in out)
        if script == LADDER:
            check("refold non-split child: apply leaves it and cancels the other seven", ok,
                  (canceled, out))
        return dry_ok and ok


def case_refold_live_none_spellings(script: Path) -> bool:
    """'Live: none (why)' and '* Live: none' both have their whole line replaced."""
    results = []
    for issue, line in (("ASK-7814", "Live: none (not built yet)"),
                        ("ASK-7444", "* Live: none (waiting on the split)")):
        with tempfile.TemporaryDirectory() as td:
            env = _refold_world(td, live_desc={issue: f"DoR\n{line}\nmore"})
            _shared_sync(env)
            rc, out = T.ladder_rc(env, "--refold", issue, "--apply", script=script)
            events = _refold_events(env)
            text = next((e.get("text") or "" for e in events
                         if e.get("op") == "describe" and e.get("issue") == issue), "")
            results.append(rc == 0 and "prints MERGED" in text
                           and line not in text and "DoR\n" in text and "\nmore" in text)
    ok = all(results)
    if script == LADDER:
        check("refold Live line: both none spellings are replaced whole", ok, results)
    return ok


def case_refold_unreadable_parent_comments(script: Path) -> bool:
    """An unreadable parent comment thread is RED before any child comment is copied."""
    with tempfile.TemporaryDirectory() as td:
        env = _refold_world(td)
        _shared_sync(env)
        lin = json.loads(Path(env["CAP_LADDER_LINEAR_FIXTURE"]).read_text())
        lin["ASK-7814"]["comments"] = "unreadable"
        Path(env["CAP_LADDER_LINEAR_FIXTURE"]).write_text(json.dumps(lin))
        rc, out = T.ladder_rc(env, "--refold", "ASK-7814", "ASK-7444", "--apply", script=script)
        events = _refold_events(env)
        children = set(REFOLD_PARENTS["ASK-7814"]["children"])
        touched = [e for e in events if e.get("issue") in children
                   or (e.get("src") == "sync" and (e.get("argv") or [None, None])[1] == "ASK-7814")]
        ok = (rc == 1 and "RED" in out and "ASK-7814" in out and not touched
              and (_refold_state(env).get("ASK-7814") or {}).get("decision", {}).get("kind") == "SPLIT")
        if script == LADDER:
            check("refold parent comments unreadable: RED, nothing copied or canceled", ok,
                  (touched, out))
        return ok


def _move_head(env: dict, head: str) -> None:
    p = Path(env["W"]) / "gh-world.json"
    w = json.loads(p.read_text())
    w["o/r"][0]["headRefOid"] = head
    p.write_text(json.dumps(w))


def _head(env: dict) -> str:
    w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
    return w["o/r"][0]["headRefOid"]


def _fable_close_during_call(env: dict, new_head: str) -> None:
    real = Path(env["W"]) / "bin/fable"
    wpath = Path(env["W"]) / "gh-world.json"
    wrapper = Path(env["W"]) / "bin/fable-push"
    wrapper.write_text(
        "import json,runpy,sys\n"
        f"p={str(wpath)!r}\n"
        "w=json.load(open(p))\n"
        f"w['o/r'][0]['headRefOid']={new_head!r}\n"
        "json.dump(w,open(p,'w'))\n"
        f"sys.argv[0]={str(real)!r}\n"
        f"runpy.run_path({str(real)!r},run_name='__main__')\n")
    env["CAP_LADDER_FABLE"] = f"{sys.executable} {wrapper}"


def case_pending_close_unread_refusal(script: Path) -> bool:
    """A CLOSE refused on an unread head saves nothing, so the next run decides again."""
    td, env = T.decision_world([T.CLOSE_ANSWER])
    try:
        new_head = "d" * 40 if _head(env) != "d" * 40 else "e" * 40
        _fable_close_during_call(env, new_head)
        out1 = T.ladder(env, "--apply", script=script)
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        first = (not row.get("pending_close")
                 and not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh")))
        env["CAP_LADDER_FABLE"] = f"{sys.executable} {Path(env['W']) / 'bin/fable'}"
        out2 = T.ladder(env, "--apply", script=script)
        row2 = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
        state = next(p for p in w["o/r"] if int(p["number"]) == 10)["state"]
        ok = (first and state == "OPEN" and not row2.get("pending_close")
              and len(T.log(env, "fable")) == 3
              and not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh")))
        check("pending close: an unread-head refusal saves no CLOSE", first,
              (out1, row, T.log(env, "gh")))
        check("pending close: the next run asks for a fresh decision and the PR stays open", ok,
              (out2, row2, state, T.log(env, "fable"), T.log(env, "gh")))
        return ok and first
    finally:
        td.cleanup()


def case_pending_close_failed_cancel_same_head(script: Path) -> bool:
    """A failed cancel saves the decision and head, and retries without a model call."""
    td, env = T.decision_world([T.CLOSE_ANSWER])
    try:
        head = _head(env)
        env["CAP_LADDER_LINEAR_FAIL"] = "state"
        out1 = T.ladder(env, "--apply", script=script)
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        saved = (row.get("pending_close") or {}).get("kind") == "CLOSE" \
            and row.get("pending_close_head") == head
        env.pop("CAP_LADDER_LINEAR_FAIL")
        before = len(T.log(env, "fable"))
        out2 = T.ladder(env, "--apply", script=script)
        row2 = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
        state = next(p for p in w["o/r"] if int(p["number"]) == 10)["state"]
        ok = (saved and len(T.log(env, "fable")) == before and state == "CLOSED"
              and not row2.get("pending_close") and not row2.get("pending_close_head"))
        check("pending close: a failed cancel saves the CLOSE with its head", saved, (out1, row))
        check("pending close: the same head retries the saved CLOSE with no new model call", ok,
              (out2, row2, state, T.log(env, "fable")))
        return ok
    finally:
        td.cleanup()


def case_pending_close_failed_post_same_head(script: Path) -> bool:
    """A failed reason post saves the decision and head, and retries without a model call."""
    td, env = T.decision_world([T.CLOSE_ANSWER])
    try:
        head = _head(env)
        real_sync = env["CAP_LADDER_SYNC"]
        fail = Path(env["W"]) / "bin/sync-fail"
        fail.write_text("import sys\nsys.exit(1)\n")
        env["CAP_LADDER_SYNC"] = f"{sys.executable} {fail}"
        out1 = T.ladder(env, "--apply", script=script)
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        saved = (row.get("pending_close") or {}).get("kind") == "CLOSE" \
            and row.get("pending_close_head") == head
        env["CAP_LADDER_SYNC"] = real_sync
        before = len(T.log(env, "fable"))
        out2 = T.ladder(env, "--apply", script=script)
        row2 = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
        state = next(p for p in w["o/r"] if int(p["number"]) == 10)["state"]
        ok = (saved and len(T.log(env, "fable")) == before and state == "CLOSED"
              and not row2.get("pending_close") and not row2.get("pending_close_head"))
        check("pending close: a failed reason post saves the CLOSE with its head", saved,
              (out1, row))
        check("pending close: the same head retries the posted CLOSE with no new model call", ok,
              (out2, row2, state, T.log(env, "fable")))
        return ok
    finally:
        td.cleanup()


def case_pending_close_changed_and_legacy_heads(script: Path) -> bool:
    """A moved head, or a pending CLOSE with no saved head, decides again."""
    td, env = T.decision_world([T.CLOSE_ANSWER])
    try:
        env["CAP_LADDER_LINEAR_FAIL"] = "state"
        T.ladder(env, "--apply", script=script)
        env.pop("CAP_LADDER_LINEAR_FAIL")
        _move_head(env, "e" * 40)
        T.reset(env)
        out = T.ladder(env, "--apply", script=script)
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
        w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
        state = next(p for p in w["o/r"] if int(p["number"]) == 10)["state"]
        changed = (len(T.log(env, "fable")) == 2 and state == "OPEN"
                   and not row.get("pending_close"))
        check("pending close: a live head different from the saved head decides again", changed,
              (out, row, state, T.log(env, "fable")))
    finally:
        td.cleanup()

    td, env = T.decision_world([T.CLOSE_ANSWER])
    try:
        path = Path(env["CAP_LADDER_STATE"])
        st = json.loads(path.read_text())
        st["ASK-1"]["pending_close"] = {"kind": "CLOSE", "evidence": "old",
                                        "rca": "old"}
        st["ASK-1"].pop("pending_close_head", None)
        path.write_text(json.dumps(st))
        T.reset(env)
        out = T.ladder(env, "--apply", script=script)
        row = json.loads(path.read_text()).get("ASK-1") or {}
        legacy = len(T.log(env, "fable")) == 1 and not row.get("pending_close")
        check("pending close: a legacy row with no saved head decides again", legacy,
              (out, row, T.log(env, "fable")))
        return changed and legacy
    finally:
        td.cleanup()


CASES = [case_pending_close_unread_refusal, case_pending_close_failed_cancel_same_head,
         case_pending_close_failed_post_same_head, case_pending_close_changed_and_legacy_heads,
         case_refold_dry, case_refold_apply, case_refold_backlog_fails_after_finish,
         case_refold_second_apply, case_refold_started_children,
         case_refold_reopen_fails, case_refold_comment_post_fails, case_refold_skips,
         case_refold_live_lines, case_refold_marker_dedupes,
         case_refold_non_split_child_left, case_refold_live_none_spellings,
         case_refold_unreadable_parent_comments,
         case_closed_list_garbage, case_arrival_gh_fault, case_arrival_old_raises, case_arrival_at_rung_head,
         case_round_head_other_pr, case_legacy_round_head, case_legacy_row_moved, case_legacy_row_unmoved, case_legacy_row_no_record, case_head_moved_unit,
         case_rung_records_handled_head, case_suffix_lane_closed_head, case_other_ticket_closed_head, case_ticket_list_fault, case_round_then_fix, case_1399_reviewed_new_work, case_new_head_attempts, case_1399_spent_round, case_head_fault, case_other_branch, case_1408, case_1412, case_kept, case_kept_attempts, case_drift_rounds, case_unread_start, case_kept_moved, case_new_head,
         case_old_head_pr, case_sweep_wired]


def main() -> int:
    root = os.environ.get("CAP_LADDER_TEST_ROOT")
    script = Path(root) / "cap-ladder.py" if root else LADDER
    if root:
        res = {c.__name__: c(script) for c in CASES}
        print(json.dumps(res))
        return 0 if all(res.values()) else 1
    for c in CASES:
        c(LADDER)
    print(("PASS" if not FAILS else "FAIL") + f": {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
