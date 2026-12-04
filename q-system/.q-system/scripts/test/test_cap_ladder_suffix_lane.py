#!/usr/bin/env python3
"""cap-ladder.py: a capped PR on sana/ask-n-<suffix> is the lane, rung 1 takes it (ASK-6341).

Scar: PR #762 (consulting, sana/ask-6337-hiring-signal) hit the 3-round review
cap. Rung 1 compared the head branch to sana/ask-6337 EXACTLY, so the suffix
sent it to pr-owner.py, which skips PRs under 48h. Nothing moved it.

The fixture world and helpers live in test_cap_ladder.py. This file has its own
capability-manifest entry because test_cap_ladder.py sits near its runtime bound.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.

Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_suffix_lane.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BRANCH = "sana/ask-1-hiring-signal"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    c = load(HERE / "test_cap_ladder.py", "test_cap_ladder_cases")
    print("test_cap_ladder_suffix_lane.py")
    if not c.LADDER.exists():
        print(f"FAIL: no {c.LADDER}")
        return 1
    with tempfile.TemporaryDirectory() as td:
        env = c.make_world(Path(td))
        w = json.loads((Path(td) / "gh-world.json").read_text())
        w["o/r"][0]["headRefName"] = BRANCH
        w["branches"] = {BRANCH: 2}
        (Path(td) / "gh-world.json").write_text(json.dumps(w))
        c.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
        out = c.ladder(env, "--apply")
        gh = c.log(env, "gh")
        c.check("suffix lane: rung 1 closes the capped PR on sana/ask-1-<suffix>, branch kept",
                any(x[:3] == ["pr", "close", "10"] for x in gh) and not any("--delete-branch" in x for x in gh),
                (gh, out))
        c.check("suffix lane: rung 1 reopens on the PR's own branch, never on bare sana/ask-1",
                any(x[:2] == ["pr", "create"] and BRANCH in x for x in gh)
                and not any(x[:2] == ["pr", "create"] and "sana/ask-1" in x for x in gh), gh)
        c.check("suffix lane: not deferred to pr-owner.py", "owns lane PRs" not in out, out)

    # The match is exactly "equal, or <lane>-". Nothing wider (brief, ASK-6341).
    m = load(c.LADDER, "cl_suffix")
    want = {("sana/ask-1", "ASK-1"): True, ("sana/ask-1-hiring", "ASK-1"): True,
            ("sana/ASK-1-hiring", "ASK-1"): True, ("sana/ask-12", "ASK-1"): False,
            ("sana/ask-12-x", "ASK-1"): False, ("sana/ask-1x", "ASK-1"): False,
            ("fix/ask-1-x", "ASK-1"): False, ("", "ASK-1"): False}
    got = {k: m.is_lane_branch(*k) for k in want} if hasattr(m, "is_lane_branch") else {}
    c.check("is_lane_branch: equal or <lane>- only; ask-12 and ask-1x are not ask-1", got == want, got)

    print(f"\n{'FAIL' if c.FAILS else 'PASS'}: {len(c.FAILS)} failed")
    return 1 if c.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
