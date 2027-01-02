#!/usr/bin/env python3
"""cap-ladder.py: an OPEN capped PR whose ticket is closed is climbed or closed, never skipped (ASK-7106).

Scar: the 08:25Z run said "20 capped, 0 climbed" with no line for PR #1225, whose ticket ASK-6627
was Done (closed by the GitHub-Linear link on an earlier merge) while the PR stayed open and capped.
`if state_type in DEAD_TYPES: continue` dropped it, so nothing reviewed, merged or closed it.

Fixtures only: the fake gh and fake Linear of test_cap_ladder.py, no live Linear or GitHub write.
RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.

Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_closed_ticket_pr.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def world(c, td: str, ticket_state: str, same_on_main: bool, ahead: int = 2) -> dict:
    """ASK-1 capped on open PR #10; its ticket in `ticket_state`; the PR's one file equal on main or not."""
    env = c.make_world(Path(td))
    c.led(env, "record-capout", "ASK-1", "hit the 3-round cap still at 'REQUEST CHANGES' on PR #10")
    c.edit_ticket(env, "ASK-1", state_type=ticket_state)
    head = "a" * 40
    c.world(env, branches={"sana/ask-1": ahead},
            contents={f"{head}:q-system/a.py": "s1", "main:q-system/a.py": "s1" if same_on_main else "s0"})
    return env


def case_superseded(c) -> None:
    for st in ("completed", "canceled", "duplicate"):
        with tempfile.TemporaryDirectory() as td:
            env = world(c, td, st, same_on_main=True)
            out = c.ladder(env, "--apply")
            gh = c.log(env, "gh")
            closed = [x for x in gh if x[:2] == ["pr", "close"]]
            c.check(f"{st} ticket, diff on main: PR #10 closed with the reason, branch kept, not silent",
                    len(closed) == 1 and closed[0][2] == "10" and "already on main" in " ".join(closed[0])
                    and "--delete-branch" not in closed[0] and "PR #10" in out, (gh, out))
            c.check(f"{st} ticket, diff on main: nothing is requeued or reopened",
                    not c.log(env, "sync") and not any(x[:2] == ["pr", "create"] for x in gh), c.log(env, "sync"))


def case_work_not_landed(c) -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "completed", same_on_main=False)
        out = c.ladder(env, "--apply")
        gh = c.log(env, "gh")
        c.check("completed ticket, diff NOT on main: the PR is climbed, and a line says why",
                # ASK-7787: the rung keeps PR #10 open, no successor.
                "climbed anyway" in out and "PR #10 continues" in out
                and not any(x[:2] in (["pr", "close"], ["pr", "create"]) for x in gh),
                (out, gh))


def case_dry_and_gh_fault(c) -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "completed", same_on_main=True)
        out = c.ladder(env)
        c.check("dry run: says it would close, writes nothing",
                "would close PR #10" in out and "would take rung" not in out
                and not any(x[:2] == ["pr", "close"] for x in c.log(env, "gh")), out)
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "completed", same_on_main=True)
        c.world(env, branch_files=[])  # an empty file list proves nothing, so it is not superseded
        out = c.ladder(env, "--apply")
        c.check("no provable file list: not closed as superseded, climbed instead",
                "climbed anyway" in out, out)


def case_live_lane_and_close_failure(c) -> None:
    """PR #1230 round 1: a live lane keeps its PR; a failed close is neither a climb nor a handled stamp."""
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "completed", same_on_main=True)
        c.lane(env, "ASK-1", "2026-11-10T04:40:00Z")
        out = c.ladder(env, "--apply")
        c.check("live lane marker, ticket Done, diff on main: the PR is NOT closed, the lane is named",
                not any(x[:2] == ["pr", "close"] for x in c.log(env, "gh")) and "sana-lane1" in out, out)
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "completed", same_on_main=True)
        c.world(env, close_fails=True)
        out = c.ladder(env, "--apply")
        st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()) if Path(env["CAP_LADDER_STATE"]).exists() else {}
        c.check("close fails: no rung, no RCA, no successor, no handled stamp, a RED retry line",
                not c.log(env, "fable") and not any(x[:2] == ["pr", "create"] for x in c.log(env, "gh"))
                and not (st.get("ASK-1") or {}).get("handled") and "next run retries" in out, (out, st))
        c.world(env, close_fails=False)
        c.ladder(env, "--apply")
        c.check("close fails, gh healthy next run: the next run closes it",
                any(x[:3] == ["pr", "close", "10"] for x in c.log(env, "gh"))
                and any(p["state"] == "CLOSED" for p in json.loads((Path(td) / "gh-world.json").read_text())["o/r"]), c.log(env, "gh"))


def case_killed_or_exhausted(c) -> None:
    """PR #1230 round 2: a canceled ticket closes; done_not_landed reopens and finishes on its PR."""
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "canceled", same_on_main=False)
        out = c.ladder(env, "--apply")
        gh = c.log(env, "gh")
        c.check("canceled ticket, work NOT on main: PR closed with branch and head, no RCA, no successor",
                any(x[:3] == ["pr", "close", "10"] for x in gh) and "does not resume" in " ".join(
                    [y for x in gh if x[:2] == ["pr", "close"] for y in x])
                and "sana/ask-1" in " ".join([y for x in gh if x[:2] == ["pr", "close"] for y in x])
                and ("a" * 40) in " ".join([y for x in gh if x[:2] == ["pr", "close"] for y in x])
                and not c.log(env, "fable") and not any(x[:2] == ["pr", "create"] for x in gh)
                and not c.writes(env) and not c.log(env, "sync"), (out, gh, c.writes(env)))
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "duplicate", same_on_main=False)
        out = c.ladder(env, "--apply")
        c.check("duplicate ticket with no readable survivor: the PR stays open",
                not any(x[:2] == ["pr", "close"] for x in c.log(env, "gh")), (out, c.log(env, "gh")))
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "completed", same_on_main=False)
        Path(env["CAP_LADDER_STATE"]).parent.mkdir(parents=True, exist_ok=True)
        Path(env["CAP_LADDER_STATE"]).write_text(json.dumps({"ASK-1": {"rung": 3}}))
        out = c.ladder(env, "--apply")
        st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        c.check("completed ticket, work not on main, 3 rungs spent: reopened, then rung 4 on its own PR",
                not any(x[:2] == ["pr", "close"] for x in c.log(env, "gh"))
                and "the PR stays open" in out
                and any(k.endswith(":done_not_landed") for k in (st["ASK-1"].get("states") or {}))
                and st["ASK-1"].get("rung") == 4 and c.log(env, "fable")
                and {"op": "state", "issue": "ASK-1", "type": "backlog"} in c.writes(env),
                (out, st, c.writes(env)))


def case_remote_head_required(c) -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "canceled", same_on_main=False)
        c.world(env, ref_read_fails=True)
        out = c.ladder(env, "--apply")
        c.check("branch ref unreadable right before close: the PR stays open",
                not any(x[:2] == ["pr", "close"] for x in c.log(env, "gh")), (out, c.log(env, "gh")))
    with tempfile.TemporaryDirectory() as td:
        env = world(c, td, "canceled", same_on_main=False)
        c.world(env, branch_heads={"sana/ask-1": "b" * 40})
        out = c.ladder(env, "--apply")
        c.check("branch moved off the read head right before close: the PR stays open",
                not any(x[:2] == ["pr", "close"] for x in c.log(env, "gh")), (out, c.log(env, "gh")))


def case_no_pr_unchanged(c) -> None:
    with tempfile.TemporaryDirectory() as td:
        env = c.make_world(Path(td))
        c.world(env, **{"o/r": []})
        c.led(env, "record-capout", "ASK-3", "hit the 3-round cap")
        out = c.ladder(env, "--apply")
        c.check("completed ticket with no open PR: still dropped quietly as before, nothing closed",
                not any(x[:2] == ["pr", "close"] for x in c.log(env, "gh")) and "climbed anyway" not in out, out)


def main() -> int:
    c = load(HERE / "test_cap_ladder.py", "test_cap_ladder_cases")
    print("test_cap_ladder_closed_ticket_pr.py")
    if not c.LADDER.exists():
        print(f"FAIL: no {c.LADDER}")
        return 1
    case_superseded(c)
    case_work_not_landed(c)
    case_dry_and_gh_fault(c)
    case_live_lane_and_close_failure(c)
    case_killed_or_exhausted(c)
    case_remote_head_required(c)
    case_no_pr_unchanged(c)
    print(f"\n{'FAIL' if c.FAILS else 'PASS'}: {len(c.FAILS)} failed")
    return 1 if c.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
