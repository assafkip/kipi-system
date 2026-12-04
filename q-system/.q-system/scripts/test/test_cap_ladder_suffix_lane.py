#!/usr/bin/env python3
"""cap-ladder.py: a capped PR on sana/ask-n-<suffix> is the lane, with one owner (ASK-6341).

Scar: PR #762 (consulting, a suffixed lane branch) hit the 3-round review cap.
Rung 1 compared the head branch to sana/ask-n EXACTLY, so the suffix sent it to
pr-owner.py, which skips PRs under 48h. Nothing moved it.

PR #982 round 1 pinned three more: ladder_owns() must agree (else pr-owner.py
close-requeues the same PR), the rung must not requeue a worker that only reads
sana/<id> (it reviews the successor instead), and with a bare and a suffix PR
both open the bare one is the lane whatever gh's list order.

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
FAKE_REVIEWER = "import json, os, sys\nopen(os.environ['W'] + '/reviewer.log', 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def suffix_world(c, td: str, prs: list, capout: bool = True, ahead: int = 2) -> dict:
    """The base world with `prs` as o/r's open PRs, a fake reviewer and a checkout path."""
    env = c.make_world(Path(td))
    w = json.loads((Path(td) / "gh-world.json").read_text())
    w["o/r"] = [{"number": n, "headRefName": b, "headRefOid": "a" * 40, "title": "hiring signal (ASK-1)",
                 "baseRefName": "main", "url": f"u/{n}", "state": "OPEN"} for n, b in prs]
    w["branches"] = {b: ahead for _, b in prs}
    (Path(td) / "gh-world.json").write_text(json.dumps(w))
    (Path(td) / "bin/reviewer").write_text(FAKE_REVIEWER)
    env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {td}/bin/reviewer"
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": td}])
    if capout:
        c.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
    return env


def case_suffix_rung(c) -> None:
    with tempfile.TemporaryDirectory() as td:
        env = suffix_world(c, td, [(10, BRANCH)])
        out = c.ladder(env, "--apply")
        gh, sync = c.log(env, "gh"), c.log(env, "sync")
        rv = c.log(env, "reviewer")
        c.check("suffix lane: rung 1 closes the capped PR on sana/ask-1-<suffix>, branch kept",
                any(x[:3] == ["pr", "close", "10"] for x in gh) and not any("--delete-branch" in x for x in gh),
                (gh, out))
        c.check("suffix lane: rung 1 reopens on the PR's own branch, never on bare sana/ask-1",
                any(x[:2] == ["pr", "create"] and BRANCH in x for x in gh)
                and not any(x[:2] == ["pr", "create"] and "sana/ask-1" in x for x in gh), gh)
        c.check("suffix lane: not deferred to pr-owner.py", "owns lane PRs" not in out, out)
        c.check("suffix lane: no requeue, the worker only reads sana/ask-1 (round 1, major 2)",
                not any(x[:2] == ["requeue", "ASK-1"] for x in sync), sync)
        new = [x for x in gh if x[:2] == ["pr", "create"]]
        c.check("suffix lane: the reviewer runs once, on the successor PR, with --post",
                len(rv) == 1 and rv[0][0].isdigit() and rv[0][0] != "10" and "--post" in rv[0]
                and rv[0][rv[0].index("--repo") + 1] == td, (rv, new))
        c.check("suffix lane: the Linear note says why there is no requeue and what pr-owner.py may do (r2, C)",
                any(x[0] == "progress" and "Not requeued now" in x[2] and "may close it and requeue" in x[2]
                    and "Review of the new PR: ran (rc 0" in x[2] for x in sync), sync)
    # The bare lane keeps its old path: requeue, no successor review.
    with tempfile.TemporaryDirectory() as td:
        env = suffix_world(c, td, [(10, "sana/ask-1")])
        c.ladder(env, "--apply")
        c.check("bare lane: still requeued, no successor review",
                any(x[:2] == ["requeue", "ASK-1"] for x in c.log(env, "sync")) and not c.log(env, "reviewer"),
                (c.log(env, "sync"), c.log(env, "reviewer")))


def case_nothing_to_resume(c) -> None:
    """Round 2, finding B: a suffix branch with nothing ahead of main opens no successor."""
    with tempfile.TemporaryDirectory() as td:
        env = suffix_world(c, td, [(10, BRANCH)], ahead=0)
        c.ladder(env, "--apply")
        gh, sync = c.log(env, "gh"), c.log(env, "sync")
        c.check("suffix lane, nothing to resume: no successor, so requeued like a bare lane, no review, no false note",
                not any(x[:2] == ["pr", "create"] for x in gh)
                and any(x[:2] == ["requeue", "ASK-1"] for x in sync) and not c.log(env, "reviewer")
                and not any(x[0] == "progress" and "Not requeued" in x[2] for x in sync), (gh, sync))


def case_own_cap_wins(c) -> None:
    """Round 2, finding A: the suffix PR holds the only cap; an uncapped bare PR must not hide it."""
    for order in ([(10, "sana/ask-1"), (11, BRANCH)], [(11, BRANCH), (10, "sana/ask-1")]):
        with tempfile.TemporaryDirectory() as td:
            env = suffix_world(c, td, order, capout=False)
            (Path(td) / "reviews/.round-cap-o_r-pr-11").write_text("")
            out = c.ladder(env, "--apply")
            gh = c.log(env, "gh")
            closed = [x[2] for x in gh if x[:2] == ["pr", "close"]]
            c.check(f"own cap wins, list order {[n for n, _ in order]}: capped suffix #11 is closed and resumed, bare #10 untouched",
                    closed == ["11"] and any(x[:2] == ["pr", "create"] and BRANCH in x for x in gh), (closed, out))


def case_owner_agrees(c) -> None:
    m = load(c.LADDER, "cl_owns")
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "pr-reviews").mkdir()
        (Path(td) / "linear-worker-attempts.json").write_text(json.dumps({"ASK-1": {"capout": True}}))
        owned = m.ladder_owns("o/r", 10, BRANCH, td)
        other = m.ladder_owns("o/r", 10, "sana/ask-12-x", td)
    c.check("ladder_owns: a capped suffix-lane PR is the ladder's, so pr-owner.py stands down (major 1)",
            owned.startswith("cap-ladder owns it") and other == "", (owned, other))


def case_two_prs(c) -> None:
    for order in ([(11, BRANCH), (10, "sana/ask-1")], [(10, "sana/ask-1"), (11, BRANCH)]):
        with tempfile.TemporaryDirectory() as td:
            env = suffix_world(c, td, order)
            c.ladder(env, "--apply")
            closed = [x[2] for x in c.log(env, "gh") if x[:2] == ["pr", "close"]]
            c.check(f"two PRs, list order {[n for n, _ in order]}: the bare lane #10 is the one closed",
                    closed == ["10"], closed)


def main() -> int:
    c = load(HERE / "test_cap_ladder.py", "test_cap_ladder_cases")
    print("test_cap_ladder_suffix_lane.py")
    if not c.LADDER.exists():
        print(f"FAIL: no {c.LADDER}")
        return 1
    case_suffix_rung(c)
    case_owner_agrees(c)
    case_two_prs(c)
    case_nothing_to_resume(c)
    case_own_cap_wins(c)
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
