#!/usr/bin/env python3
"""cap-ladder.py: a cap is marked handled only after its step finished (ASK-6247).

The scar: PR #1210's delta review was killed mid-run by a caller's 165 s timeout
wrapper. The ladder had stamped "handled" and spent the one-shot BEFORE the run,
so the PR waited on a hold for a review that never finished.

Cases (fixture world of test_cap_ladder_review_caps.py):
  1. The reviewer kills its caller (the ladder) mid-run. State: no handled stamp,
     the shot not spent. The next run retries the review, with no hold.
  2. A review that finishes (rc 0) is handled: the same cap is held, no rerun.
  3. A review that dies every time ends after DELTA_TRIES with the PR open and no rung spent.
  5. (round 1 of PR #1215) A dead marker never voids the hold once another cap joins.
  4. A stale hold written by the OLD code (handled stamp + delta_reviewed entry
     with no rc) is released by the next run through the ladder itself.
Mutant: restore the pre-run mark_handled in delta_review (cases 1 and 4 red).
RED ON MAIN: CAP_LADDER_TEST_ROOT is not needed; run this file against main's script.
Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_killed_step.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_cap_ladder_rc_kill", str(HERE / "test_cap_ladder_review_caps.py"))
RC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RC)
T = RC.T

# A review that finished leaves its verdict record at the live head, as pr-review-agent.sh
# does. rc 0 with no record is no verdict (PR 1508), so a fake that only exits is not one.
FINISHES = RC.FAKE_REVIEWER + """
_world = json.loads(open(os.environ["W"] + "/gh-world.json").read())
_pr = next(p for p in _world["o/r"] if int(p["number"]) == int(sys.argv[1]))
open(os.environ["CAP_LADDER_REVIEWS"] + "/o_r__pr-%s.verdict.json" % sys.argv[1], "w").write(json.dumps(
    {"pr": int(sys.argv[1]), "verdict": "APPROVE", "usable": True, "round": 4, "usable_round": 4,
     "head_sha": _pr["headRefOid"]}))
"""

KILLS_CALLER = RC.FAKE_REVIEWER + "\nimport signal\nos.kill(os.getppid(), signal.SIGKILL)\nimport time\ntime.sleep(1)\n"


def killed_world(td: str) -> dict:
    env = RC.world(td)
    rv = Path(td) / "bin/reviewer"
    rv.write_text(KILLS_CALLER)
    RC.record(env, 10, 3, "APPROVE", "c" * 40)       # approved at the cap, then the head moved
    return env


def row(env: dict) -> dict:
    return json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}


def heal(td: str) -> None:
    rv = Path(td) / "bin/reviewer"
    rv.write_text(FINISHES)


def reviews(env: dict) -> int:
    return len(T.log(env, "reviewer"))


def case_killed_step_leaves_no_hold() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = killed_world(td)
        T.ladder(env, "--apply")
        r = row(env)
        T.check("killed: the dead run left no handled stamp and no spent shot",
                not r.get("handled") and not r.get("last_at") and not r.get("delta_reviewed"), r)
        heal(td)
        T.at(env, 0)
        out = T.ladder(env, "--apply")
        T.check("killed: the next run retries the review, no wait",
                "waiting on rework" not in out and reviews(env) == 2, out)
        r = row(env)
        T.check("killed: the retry finished, so the cap is handled now",
                r.get("handled") and r["delta_reviewed"]["o/r#10"].get("rc") == 0, r)


def case_finished_step_holds() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = RC.world(td)
        heal(td)
        RC.record(env, 10, 3, "APPROVE", "c" * 40)
        T.ladder(env, "--apply")
        T.check("finished: a review that ran is handled", bool(row(env).get("handled")), row(env))
        T.ladder(env, "--apply")
        T.check("finished: it is not run twice", reviews(env) == 1, T.log(env, "reviewer"))


def case_always_dies_ends_at_rung() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = killed_world(td)
        for _ in range(3):
            T.ladder(env, "--apply")
        heal(td)
        out = T.ladder(env, "--apply")
        T.check("always dies: after DELTA_TRIES no 4th review and no rung; the PR stays open and says so",
                reviews(env) == 3 and "ASK-1: rung" not in out and "used its tries at this head" in out
                and not row(env).get("rung") and not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh")), (reviews(env), out))


def case_stale_old_hold_heals() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = RC.world(td)
        heal(td)
        RC.record(env, 10, 3, "APPROVE", "c" * 40)
        T.ladder(env, "--apply")                       # a finished review, rc recorded
        st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        ent = st["ASK-1"]["delta_reviewed"]["o/r#10"]
        ent.pop("rc")                                   # the shape the OLD code left when killed
        Path(env["CAP_LADDER_STATE"]).write_text(json.dumps(st))
        RC.record(env, 10, 3, "APPROVE", "c" * 40)     # killed, so its verdict never landed
        (Path(td) / "reviewer.log").unlink()
        out = T.ladder(env, "--apply")
        T.check("stale: an old-shape hold is released by the ladder, the review reruns",
                "waiting on rework" not in out and reviews(env) == 1, out)


def case_dead_key_never_voids_hold_forever() -> None:
    """PR #1215 round 1: another cap joins the row, the delta rung is never retried,
    and the dead marker must not void the hold (an RCA every run)."""
    with tempfile.TemporaryDirectory() as td:
        env = killed_world(td)
        T.ladder(env, "--apply")
        heal(td)
        T.led(env, "record-capout", "ASK-1", "worker capout")
        T.ladder(env, "--apply")                          # takes the normal rung
        r = row(env)
        T.check("dead key: the marker is pruned once the normal rung is taken",
                not r.get("delta_inflight") and r.get("rung") == 1, r)
    spec = importlib.util.spec_from_file_location("cap_ladder_mod", str(T.LADDER))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    dead = {"delta_inflight": {"o/r#10": {"head": "a"}}}
    T.check("dead key: the hold stands when another cap joined (reviewer's repro)",
            mod.hold_applies(dead, ["capout:x", "approvedmoved:o/r#10@a"]) and mod.hold_applies(dead, ["capout:x"]),
            dead)
    T.check("dead key: another PR's dead marker does not void this PR's hold (round 2)",
            mod.hold_applies(dead, ["approvedmoved:o/r#11@b"]), dead)
    T.check("dead key: the hold is void only while the delta rung can retry it",
            not mod.hold_applies(dead, ["approvedmoved:o/r#10@a"]), dead)


def main() -> int:
    for case in (case_killed_step_leaves_no_hold, case_finished_step_holds, case_always_dies_ends_at_rung,
                 case_stale_old_hold_heals, case_dead_key_never_voids_hold_forever):
        case()
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
