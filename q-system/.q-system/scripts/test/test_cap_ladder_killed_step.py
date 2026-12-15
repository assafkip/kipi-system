#!/usr/bin/env python3
"""cap-ladder.py: a cap is marked handled only after its step finished (ASK-6247).

The scar: PR #1210's delta review was killed mid-run by a caller's 165 s timeout
wrapper. The ladder had stamped "handled" and spent the one-shot BEFORE the run,
so the PR waited 20 h for a review that never finished.

Cases (fixture world of test_cap_ladder_review_caps.py):
  1. The reviewer kills its caller (the ladder) mid-run. State: no handled stamp,
     the shot not spent. The next run retries the review, with no 20 h hold.
  2. A review that finishes (rc 0) is handled: the same cap is held, no rerun.
  3. A review that dies every time ends at the normal rung after DELTA_TRIES.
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
    rv.write_text(RC.FAKE_REVIEWER)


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
        T.check("killed: the next run retries the review, no 20 h wait",
                "waits 20h" not in out and reviews(env) == 2, out)
        r = row(env)
        T.check("killed: the retry finished, so the cap is handled now",
                r.get("handled") and r["delta_reviewed"]["o/r#10"].get("rc") == 0, r)


def case_finished_step_holds() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = RC.world(td)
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
        T.check("always dies: after DELTA_TRIES the PR takes the normal rung, not a 4th review",
                reviews(env) == 3 and "ASK-1: rung 1" in out, (reviews(env), out))


def case_stale_old_hold_heals() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = RC.world(td)
        RC.record(env, 10, 3, "APPROVE", "c" * 40)
        T.ladder(env, "--apply")                       # a finished review, rc recorded
        st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        ent = st["ASK-1"]["delta_reviewed"]["o/r#10"]
        ent.pop("rc")                                   # the shape the OLD code left when killed
        Path(env["CAP_LADDER_STATE"]).write_text(json.dumps(st))
        (Path(td) / "reviewer.log").unlink()
        out = T.ladder(env, "--apply")
        T.check("stale: an old-shape hold is released by the ladder, the review reruns",
                "waits 20h" not in out and reviews(env) == 1, out)


def main() -> int:
    for case in (case_killed_step_leaves_no_hold, case_finished_step_holds, case_always_dies_ends_at_rung,
                 case_stale_old_hold_heals):
        case()
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
