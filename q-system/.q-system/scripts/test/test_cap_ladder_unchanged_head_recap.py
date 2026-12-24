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


def main() -> int:
    ok, detail = run_case(T.LADDER)
    T.check("same cap waits; a new cap at the same head takes the next rung", ok, detail)
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())