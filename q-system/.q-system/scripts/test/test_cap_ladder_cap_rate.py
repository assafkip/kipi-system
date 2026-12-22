#!/usr/bin/env python3
"""cap-ladder.py: below 1 cap in 10 merged PRs, rung 4+ routes and never splits (ASK-7786).

Why: the SPLIT rung filed 28 child tickets in its life and delivered 0
(rca-ask6627-prs-never-converge-2026-12-09.md, root cause #4). When the review
cap is rare, a capped ticket goes back through rescope instead of multiplying.

The fixture world, the fakes and the helpers are test_cap_ladder.py's. The cap
rate comes from merge-survival.py through the ladder's own gh seam (merged PRs)
and CAP_LADDER_REVIEWS (the reviewer's verdict records), both inside the temp
world. Nothing live is read.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<a main tree's scripts dir> makes the
1-in-20 fixture split. The mutant at the end flips the comparison and must fail.

Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("test_cap_ladder_cases_rate", str(HERE / "test_cap_ladder.py"))
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)

SPLIT_ANSWER = T.RCA + "DECISION: SPLIT\nSUBTICKET: part one :: one works\nSUBTICKET: part two :: two works\n"


def rate_world(capped: int, merged: int = 20, off_main: int = 0, verdicts: int = 20):
    """decision_world (rung 4, the agent answers SPLIT) plus a cap-rate history for o/r.

    `verdicts` of the merged PRs carry a usable verdict record, including the capped ones.
    """
    td, env = T.decision_world([SPLIT_ANSWER, SPLIT_ANSWER])
    now = datetime.fromisoformat(env["CAP_LADDER_NOW"])
    prs = [{"number": 100 + i, "headRefName": f"sana/ask-{100 + i}", "title": f"t (ASK-{100 + i})",
            "mergedAt": (now - timedelta(days=1 + i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "baseRefName": "release" if i < off_main else "main",
            "mergeCommit": {"oid": f"{i:040x}"}} for i in range(merged)]
    T.world(env, merged={"o/r": prs})
    reviews = Path(env["CAP_LADDER_REVIEWS"])
    for i in range(capped):
        n = 100 + i
        (reviews / f"o_r__pr-{n}.verdict.json").write_text(json.dumps({
            "pr": n, "verdict": "REQUEST CHANGES", "usable": True, "usable_round": 3, "round": 3,
            "head_sha": "c" * 40, "ts": (now - timedelta(days=2 + i)).strftime("%Y-%m-%dT%H:%M:%SZ")}))
    for i in range(capped, min(verdicts, merged)):
        n = 100 + i
        (reviews / f"o_r__pr-{n}.verdict.json").write_text(json.dumps({
            "pr": n, "verdict": "APPROVE", "usable": True, "usable_round": 3, "round": 3,
            "head_sha": "d" * 40, "ts": (now - timedelta(days=2 + i)).strftime("%Y-%m-%dT%H:%M:%SZ")}))
    # A round-3 APPROVE is not a cap: it must not count toward the rate.
    (reviews / "o_r__pr-300.verdict.json").write_text(json.dumps({
        "pr": 300, "verdict": "APPROVE", "usable": True, "usable_round": 3, "round": 3,
        "head_sha": "d" * 40, "ts": (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")}))
    return td, env


def split_happened(env: dict) -> bool:
    w = T.writes(env)
    return (any(x["op"] == "create" for x in w)
            or {"op": "state", "issue": "ASK-1", "type": "completed"} in w)


def routed(env: dict) -> bool:
    sync = T.log(env, "sync")
    return (["label", "ASK-1", "needs-scope"] in sync
            and any("--issue" in c and "ASK-1" in c for c in T.log(env, "drafter"))
            and any(c[0] == "progress" and "SPLIT off, routed to rescope" in c[2] for c in sync))


def low_rate_routes(script: Path, off_main: int = 0) -> tuple:
    td, env = rate_world(capped=1, off_main=off_main)
    try:
        dry = T.ladder(env, script=script)
        out = T.ladder(env, "--apply", script=script)
        return (not split_happened(env) and routed(env), "routed" in dry, out + "\n" + dry)
    finally:
        td.cleanup()


def low_coverage_decision(script: Path) -> tuple:
    td, env = rate_world(capped=1, verdicts=10)
    try:
        dry = T.ladder(env, script=script)
        out = T.ladder(env, "--apply", script=script)
        usual = split_happened(env) and not routed(env)
        named = "verdict coverage 10/20" in dry and "50%" in dry
        return usual, named, out + "\n" + dry
    finally:
        td.cleanup()


def case_cap_rate(script: Path = T.LADDER) -> None:
    ok, dry_ok, out = low_rate_routes(script)
    T.check("1 capped in 20 merged (5%): rung 4 plans no SPLIT, routes to rescope (needs-scope, DoR redraft)",
            ok, out[-600:])
    T.check("1 capped in 20 merged: the dry run names the route", dry_ok, out[-400:])
    # PR #1324 review round 1, major: the denominator is every base, like the numerator.
    # 1 cap / 9 on main would be 11% and split; 1 / 20 over all bases is 5% and routes.
    ok, _, out = low_rate_routes(script, off_main=11)
    T.check("1 capped in 20 merged, 11 of them on another base: still 5%, still routed", ok, out[-600:])

    ok, named, out = low_coverage_decision(script)
    T.check("1 capped and 10 of 20 merged PRs with verdicts (50% coverage): the low rate is unreadable, usual SPLIT",
            ok, out[-600:])
    T.check("1 capped and 10 of 20 with verdicts: the dry run names the 10/20 coverage", named, out[-400:])

    td, env = rate_world(capped=4)
    try:
        out = T.ladder(env, "--apply", script=script)
        w = T.writes(env)
        T.check("4 capped in 20 merged (20%): rung 4 takes its usual SPLIT",
                sum(1 for x in w if x["op"] == "create") == 2
                and {"op": "state", "issue": "ASK-1", "type": "completed"} in w, (w, out[-400:]))
    finally:
        td.cleanup()


def case_mutant() -> None:
    """Flip each decision: the low-rate fixture must split, and the thin-coverage
    fixture must route, so both cases can fail."""
    src = T.LADDER.read_text()
    needle = "if rate is not None and rate < SPLIT_OFF_BELOW:"
    if needle not in src:
        T.check("mutant: the comparison exists to flip", False, needle)
    else:
        with tempfile.TemporaryDirectory() as d:
            mut = Path(d) / "cap-ladder.py"
            T.write_ladder_copy(mut, src.replace(needle, "if rate is not None and rate >= SPLIT_OFF_BELOW:"))
            ok, _, out = low_rate_routes(mut)
            T.check("mutant (comparison flipped) is killed: the 1-in-20 fixture no longer routes", not ok, out[-400:])

    coverage_needle = 'if c["coverage"] is None or c["coverage"] < MIN_VERDICT_COVERAGE:'
    if coverage_needle not in src:
        T.check("mutant: the coverage floor exists to flip", False, coverage_needle)
        return
    with tempfile.TemporaryDirectory() as d:
        mut = Path(d) / "cap-ladder.py"
        flipped = 'if c["coverage"] is not None and c["coverage"] >= MIN_VERDICT_COVERAGE:'
        T.write_ladder_copy(mut, src.replace(coverage_needle, flipped))
        ok, _, out = low_coverage_decision(mut)
        T.check("mutant (coverage floor flipped) is killed: 10/20 verdicts routes on a 5% rate", not ok, out[-400:])


def main() -> int:
    print("test_cap_ladder_cap_rate.py")
    if not T.LADDER.exists():
        print(f"FAIL: no {T.LADDER}")
        return 1
    case_cap_rate()
    case_mutant()
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
