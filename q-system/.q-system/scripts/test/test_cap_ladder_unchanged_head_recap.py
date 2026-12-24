#!/usr/bin/env python3
"""A new cap at the head a rung was taken on is a new attempt, not the same wait (ASK-7774)."""
from __future__ import annotations

import fcntl
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("tcl_harness", HERE / "test_cap_ladder.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)


def state(env: dict) -> dict:
    return json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}


def no_same_head():
    spec = importlib.util.spec_from_file_location("tc_no_same_head", HERE / "test_cap_ladder_no_same_head.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_case(script: Path) -> tuple[bool, object]:
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        env["CAP_TEST_NO_REWORK"] = "1"
        reviews = Path(env["CAP_LADDER_REVIEWS"])
        reviews.mkdir(parents=True, exist_ok=True)
        (reviews / ".round-cap-o_r-pr-10").write_text("")
        T.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        T.ladder(env, "--apply", script=script)
        first = state(env).get("rung") == 1

        T.at(env, 1)
        stale = T.ladder(env, "--apply", script=script)
        waited = state(env).get("rung") == 1 and "waiting on rework" in stale

        T.at(env, 2)
        T.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        fresh = T.ladder(env, "--apply", script=script)
        climbed = state(env).get("rung") == 2 and "waiting on rework" not in fresh
        return first and waited and climbed, (first, waited, climbed, stale[-300:], fresh[-300:])


def run_stale_capout_review_case(script: Path) -> tuple[bool, object]:
    """A capout whose clear failed is old; a reviewcap arriving beside it is no worker attempt."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        env["CAP_TEST_NO_REWORK"] = "1"
        why = "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10"
        T.led(env, "record-capout", "ASK-1", why)
        old_at = T.ledger_row(env, "ASK-1").get("capout_at")
        # Hold the attempts-ledger lock so the rung's clear fails, as it does when the
        # ledger is unwritable. The capout it answered survives into the next run.
        lock_path = Path(env["CAP_LADDER_ATTEMPTS"] + ".lock")
        with lock_path.open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            env["KIPI_ATTEMPTS_LOCK_TIMEOUT"] = "0.01"
            env["KIPI_ATTEMPTS_LOCK_TRIES"] = "1"
            T.ladder(env, "--apply", script=script)
        env.pop("KIPI_ATTEMPTS_LOCK_TIMEOUT")
        env.pop("KIPI_ATTEMPTS_LOCK_TRIES")
        first = state(env).get("rung") == 1
        survived = (T.ledger_row(env, "ASK-1").get("capout") is True
                    and T.ledger_row(env, "ASK-1").get("capout_at") == old_at)
        (Path(env["CAP_LADDER_REVIEWS"]) / ".round-cap-o_r-pr-10").write_text("")
        T.at(env, 1)
        out = T.ladder(env, "--apply", script=script)
        waited = (state(env).get("rung") == 1 and "waiting on rework" in out
                  and "no rung spent" in out)
        return first and survived and waited, (first, survived, state(env).get("rung"), out[-500:])


def run_stale_attempts_review_case(script: Path, with_capout: bool = False) -> tuple[bool, object]:
    """An attempts cap whose clear failed is old; a reviewcap arriving beside it is no new attempt."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        env["CAP_TEST_NO_REWORK"] = "1"
        why = "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10"
        if with_capout:
            T.led(env, "record-capout", "ASK-1", why)
        for _ in range(3):
            T.led(env, "bump-attempt", "ASK-1", "no code change (converge exit-5)")
        before = T.ledger_row(env, "ASK-1")
        # Hold the attempts-ledger lock so the rung's clear fails, as it does when the
        # ledger is unwritable. The attempts cap it answered survives into the next run.
        lock_path = Path(env["CAP_LADDER_ATTEMPTS"] + ".lock")
        with lock_path.open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            env["KIPI_ATTEMPTS_LOCK_TIMEOUT"] = "0.01"
            env["KIPI_ATTEMPTS_LOCK_TRIES"] = "1"
            T.ladder(env, "--apply", script=script)
        env.pop("KIPI_ATTEMPTS_LOCK_TIMEOUT")
        env.pop("KIPI_ATTEMPTS_LOCK_TRIES")
        row = T.ledger_row(env, "ASK-1")
        first = state(env).get("rung") == 1
        survived = row.get("count") == 3 and row.get("last") == before.get("last")
        if with_capout:
            survived = (survived and row.get("capout") is True
                        and row.get("capout_at") == before.get("capout_at"))
        (Path(env["CAP_LADDER_REVIEWS"]) / ".round-cap-o_r-pr-10").write_text("")
        T.at(env, 1)
        out = T.ladder(env, "--apply", script=script)
        waited = (state(env).get("rung") == 1 and "waiting on rework" in out
                  and "no rung spent" in out)
        return first and survived and waited, (with_capout, first, survived, state(env).get("rung"), out[-500:])


def run_stale_attempts_recovery_case(script: Path) -> tuple[bool, object]:
    """A stale attempts cap still gets its failed clear retried, without spending a rung."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        env["CAP_TEST_NO_REWORK"] = "1"
        for _ in range(3):
            T.led(env, "bump-attempt", "ASK-1", "no code change (converge exit-5)")
        # Hold the attempts-ledger lock so rung 1's clear fails. The cap survives.
        lock_path = Path(env["CAP_LADDER_ATTEMPTS"] + ".lock")
        with lock_path.open("a") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            env["KIPI_ATTEMPTS_LOCK_TIMEOUT"] = "0.01"
            env["KIPI_ATTEMPTS_LOCK_TRIES"] = "1"
            T.ladder(env, "--apply", script=script)
        env.pop("KIPI_ATTEMPTS_LOCK_TIMEOUT")
        env.pop("KIPI_ATTEMPTS_LOCK_TRIES")
        first = state(env).get("rung") == 1 and T.ledger_row(env, "ASK-1").get("count") == 3
        T.at(env, 1)
        out = T.ladder(env, "--apply", script=script)
        row = T.ledger_row(env, "ASK-1")
        waited = (state(env).get("rung") == 1 and "waiting on rework" in out
                  and "no rung spent" in out)
        cleared = not row.get("count")
        return first and waited and cleared, (first, waited, cleared, row, out[-500:])


def run_review_side_case(script: Path, kind: str) -> tuple[bool, object]:
    """A reviewer's new signature at the rung's unchanged head is not a worker attempt."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        env["CAP_TEST_NO_REWORK"] = "1"
        T.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        T.ladder(env, "--apply", script=script)
        first = state(env).get("rung") == 1
        if kind == "reviewcap":
            (Path(env["CAP_LADDER_REVIEWS"]) / ".round-cap-o_r-pr-10").write_text("")
        else:
            T.led(env, "claim-flag", "ASK-1", "review_escalated_rework_pr10_" + "a" * 40)
        T.at(env, 1)
        out = T.ladder(env, "--apply", script=script)
        waited = (state(env).get("rung") == 1 and "waiting on rework" in out
                  and "no rung spent" in out)
        return first and waited, (kind, first, state(env).get("rung"), out[-500:])


def run_review_side_cases(script: Path) -> tuple[bool, object]:
    results = []
    for kind in ("reviewcap", "escalated"):
        ok, detail = run_review_side_case(script, kind)
        results.append((kind, ok, detail))
    return all(ok for _, ok, _ in results), results


def run_worker_cap_case(script: Path, kind: str) -> tuple[bool, object]:
    """A new worker-side cap at the same head is an attempt that ran, so it climbs."""
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        env["CAP_TEST_NO_REWORK"] = "1"
        T.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        T.ladder(env, "--apply", script=script)
        first = state(env).get("rung") == 1
        T.at(env, 1)
        if kind == "capout":
            T.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        elif kind == "attempts":
            for _ in range(3):
                T.led(env, "bump-attempt", "ASK-1", "no code change (converge exit-5)")
        else:
            T.led(env, "claim-flag", "ASK-1", "conflict_paged")
        out = T.ladder(env, "--apply", script=script)
        climbed = state(env).get("rung") == 2 and "waiting on rework" not in out
        return first and climbed, (kind, first, state(env).get("rung"), out[-500:])


def run_new_head_round_case(script: Path, worker_cap: str = "") -> tuple[bool, object]:
    """The round a rung bought already read this sha: a cap at it waits, whatever sigs it carries."""
    n = no_same_head()
    with tempfile.TemporaryDirectory() as td:
        env = n.setup(td, [n.pr(1356, "CLOSED"), n.pr(1387, "CLOSED"),
                           n.pr(1420, "OPEN", head=n.NEW)], n.real_row(2), cap_on=1420)
        n.T.world(env, branch_heads={n.BR: n.NEW})
        first = n.ladder(env, script)
        opened = n.state(td).get("rung") == 2 and n.raised(env) == [1420]
        n.T.reset(env)
        n.T.at(env, 1)
        if worker_cap == "capout":
            n.T.led(env, "record-capout", "ASK-7323", "worker capped again at the new-head round's sha")
        elif worker_cap == "conflict":
            n.T.led(env, "claim-flag", "ASK-7323", "conflict_paged")
        out = n.ladder(env, script)
        waited = (n.state(td).get("rung") == 2 and "waiting on rework" in out
                  and "the new-head round after rung 2 reviewed" in out)
        return opened and waited, (worker_cap, opened, waited, first[-200:], out[-400:])


def main() -> int:
    ok, detail = run_case(T.LADDER)
    T.check("same cap waits; a new cap at the same head takes the next rung", ok, detail)
    for worker_cap in ("", "capout", "conflict"):
        ok, detail = run_new_head_round_case(T.LADDER, worker_cap)
        T.check(f"a {worker_cap or 'review'} cap at the head a new-head round reviewed waits, no second rung",
                ok, detail)
    ok, detail = run_review_side_cases(T.LADDER)
    T.check("new reviewcap and escalated signatures at the unchanged rung head wait", ok, detail)
    ok, detail = run_stale_capout_review_case(T.LADDER)
    T.check("an old capout whose clear failed is not a fresh worker attempt", ok, detail)
    for with_capout in (False, True):
        ok, detail = run_stale_attempts_review_case(T.LADDER, with_capout)
        T.check(f"an old attempts cap is not a fresh worker attempt (capout={with_capout})", ok, detail)
    ok, detail = run_stale_attempts_recovery_case(T.LADDER)
    T.check("a stale attempts cap is cleared on the wait path, no rung spent", ok, detail)
    for kind in ("capout", "attempts", "conflict"):
        ok, detail = run_worker_cap_case(T.LADDER, kind)
        T.check(f"a new worker {kind} cap at the unchanged rung head climbs", ok, detail)

    old = '        if round_spent or not worker_attempt or set(sigs) <= set(last.get("sigs") or []):\n'
    old_worker = ('    worker_attempt = any(s.startswith(("capout:", "attempts:", "conflict:")) and s not in last_sigs\n'
                  '                         for s in sigs)\n')
    src = T.LADDER.read_text()
    with tempfile.TemporaryDirectory() as td:
        control = Path(td) / "control" / "cap-ladder.py"
        control.parent.mkdir()
        T.write_ladder_copy(control, src, full=True)
        ok, detail = run_new_head_round_case(control, "capout")
        T.check("control: the unmutated copy reaches the new-head wait", ok, detail)
        ok, detail = run_review_side_cases(control)
        T.check("control: the unmutated copy reaches the review-side wait", ok, detail)
        ok, detail = run_stale_capout_review_case(control)
        T.check("control: the unmutated copy reaches the stale-capout wait", ok, detail)

        mut = Path(td) / "cap-ladder.py"
        T.write_ladder_copy(mut, src.replace(old, '        if False:\n', 1), full=True)
        T.check("mutant: dropping both wait disjuncts really differs", mut.read_text() != src)
        ok, detail = run_new_head_round_case(mut, "capout")
        T.check("mutant: dropping the new-head wait turns its case red", not ok, detail)
        ok, detail = run_review_side_cases(mut)
        T.check("mutant: dropping the review-side wait turns its cases red", not ok, detail)

        mut2 = Path(td) / "mut2" / "cap-ladder.py"
        mut2.parent.mkdir()
        T.write_ladder_copy(mut2, src.replace(
            old, '        if round_spent or set(sigs) <= set(last.get("sigs") or []):\n', 1), full=True)
        T.check("mutant: dropping the worker-attempt exception really differs", mut2.read_text() != src)
        ok, detail = run_review_side_cases(mut2)
        T.check("mutant: dropping the worker-attempt exception turns the review-side cases red",
                not ok, detail)

        mut3 = Path(td) / "mut3" / "cap-ladder.py"
        mut3.parent.mkdir()
        fresh_all = '    worker_attempt = any(s.startswith(("capout:", "attempts:", "conflict:")) for s in sigs)\n'
        T.write_ladder_copy(mut3, src.replace(old_worker, fresh_all, 1), full=True)
        T.check("mutant: counting a stale capout as fresh really differs", mut3.read_text() != src)
        ok, detail = run_stale_capout_review_case(mut3)
        T.check("mutant: counting a stale capout as fresh turns its case red", not ok, detail)
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
