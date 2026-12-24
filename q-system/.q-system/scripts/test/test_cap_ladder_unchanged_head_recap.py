#!/usr/bin/env python3
"""A new cap at the head a rung was taken on is a new attempt, not the same wait (ASK-7774)."""
from __future__ import annotations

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


def run_new_head_round_case(script: Path) -> tuple[bool, object]:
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
        out = n.ladder(env, script)
        waited = (n.state(td).get("rung") == 2 and "waiting on rework" in out
                  and "the new-head round after rung 2 reviewed" in out)
        return opened and waited, (opened, waited, first[-200:], out[-400:])


def main() -> int:
    ok, detail = run_case(T.LADDER)
    T.check("same cap waits; a new cap at the same head takes the next rung", ok, detail)
    ok, detail = run_new_head_round_case(T.LADDER)
    T.check("a cap at the head a new-head round reviewed waits, no second rung", ok, detail)

    old = '        if round_spent or set(sigs) <= set(last.get("sigs") or []):\n'
    new = '        if set(sigs) <= set(last.get("sigs") or []):\n'
    src = T.LADDER.read_text()
    with tempfile.TemporaryDirectory() as td:
        mut = Path(td) / "cap-ladder.py"
        T.write_ladder_copy(mut, src.replace(old, new, 1))
        T.check("mutant: the subset-only new-head wait really differs", mut.read_text() != src)
        ok, detail = run_new_head_round_case(mut)
        T.check("mutant: the subset-only new-head wait turns its case red", not ok, detail)
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())