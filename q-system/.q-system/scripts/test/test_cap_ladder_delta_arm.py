#!/usr/bin/env python3
"""cap-ladder.py: a delta review that approves the current head arms auto-merge (ASK-6802).

The scar: ASK_AI_consultant #822 and #823 sat CLEAN and approved from
2026-12-08 23:28Z to 2026-12-10. The delta rung posted kipi/reviewer-approved
and stopped; pr-owner.py skips PRs under 48h, and #823 conflicted when #822 landed.

Cases, all against the fixture world in test_cap_ladder.py with a stub armer:
  1. APPROVE on the current head -> exactly one arm call, result recorded.
  2. REQUEST CHANGES -> no arm call (negative self-test).
  3. APPROVE of an OLDER head -> no arm call.
  4. A fake gh with the real armer -> refused, never armed.
  5. A refused arm is retried by arm_retry_sweep on later runs, at most DELTA_TRIES
     times, and never after it took (PR #1087 round 1, major 1).
  6. The PRODUCTION armer, with a fake gh on PATH: it arms from the checkout dir,
     and refuses when that checkout reads another repo or head (round 1, minors 2, 4).
Mutants: delete the arm_if_approved call in delta_review (case 1 red); drop the
arm_retry_sweep call in main (case 5 red); arm from "." in ARM_SCRIPT (case 6 red).

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> fails case 1.
Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_delta_arm.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_cap_ladder_rc_arm", str(HERE / "test_cap_ladder_review_caps.py"))
RC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RC)
T = RC.T

# The reviewer stub writes the verdict record pr-review-agent.sh would write.
REVIEWER_WRITES = RC.FAKE_REVIEWER + r'''
from pathlib import Path
Path(os.environ["CAP_LADDER_REVIEWS"], "o_r__pr-10.verdict.json").write_text(json.dumps(
    {"pr": 10, "verdict": os.environ["V"], "usable": True, "round": 4, "usable_round": 4,
     "head_sha": os.environ["H"]}))
'''

FAKE_ARMER = r'''#!/usr/bin/env python3
import json, os, sys
open(os.environ["W"] + "/arm.log", "a").write(json.dumps(sys.argv[1:]) + "\n")
print(os.environ.get("ARM_OUT", "armed|1|"))
'''


def arm_world(td: str, verdict: str, head: str, stub_armer: bool = True) -> dict:
    env = RC.world(td)
    rv = Path(td) / "bin/reviewer"
    rv.write_text(REVIEWER_WRITES)
    env["V"], env["H"] = verdict, head
    if stub_armer:
        arm = Path(td) / "bin/armer"
        arm.write_text(FAKE_ARMER)
        arm.chmod(0o755)
        env["CAP_LADDER_ARM"] = f"{sys.executable} {arm}"
    RC.record(env, 10, 3, "APPROVE", "c" * 40)      # approved at the cap, then the head moved to a*40
    return env


def arms(td: str) -> list:
    p = Path(td) / "arm.log"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def arm_note(env: dict) -> str:
    row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}
    return ((row.get("delta_reviewed") or {}).get("o/r#10") or {}).get("arm", "")


def case_approve_arms() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = arm_world(td, "APPROVE", "a" * 40)
        out = T.ladder(env, "--apply")
        got = arms(td)
        T.check("arm: an approving delta review on the current head arms auto-merge once",
                len(got) == 1 and got[0][:2] == ["10", td] and "auto-merge armed" in out, (out, got))
        T.check("arm: the arm result is recorded on the ladder row", arm_note(env) == "armed", arm_note(env))


def case_request_changes_no_arm() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = arm_world(td, "REQUEST CHANGES", "a" * 40)
        out = T.ladder(env, "--apply")
        T.check("arm: a REQUEST CHANGES delta review arms nothing", not arms(td) and "not armed" in out, out)


def case_old_head_no_arm() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = arm_world(td, "APPROVE", "b" * 40)
        out = T.ladder(env, "--apply")
        T.check("arm: an approval of an older head never arms the new one", not arms(td), out)


def case_fake_gh_real_armer_refused() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = arm_world(td, "APPROVE", "a" * 40, stub_armer=False)
        env.pop("CAP_LADDER_ARM")
        out = T.ladder(env, "--apply")
        T.check("arm: a fake gh with the real armer refuses, never arms a real PR",
                "REFUSED to arm" in out and arm_note(env).startswith("refused"), out)


def case_refused_arm_is_retried() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = arm_world(td, "APPROVE", "a" * 40)
        env["ARM_OUT"] = "unarmed|0|Pull request is not mergeable"
        counts = []
        for i in range(4):
            T.at(env, i)
            T.ladder(env, "--apply")
            counts.append(len(arms(td)))
        T.check("retry: a refused arm is retried at later runs, capped at DELTA_TRIES (3)",
                counts == [1, 2, 3, 3], counts)
    with tempfile.TemporaryDirectory() as td:
        env = arm_world(td, "APPROVE", "a" * 40)
        env["ARM_OUT"] = "unknown|0|HTTP 502"
        T.ladder(env, "--apply")
        env["ARM_OUT"] = "armed|1|"
        T.at(env, 1)
        T.ladder(env, "--apply")
        T.at(env, 2)
        T.ladder(env, "--apply")
        T.check("retry: once the arm takes, no run asks again", len(arms(td)) == 2 and arm_note(env) == "armed",
                (arms(td), arm_note(env)))


PATH_GH = r"""#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
open(os.environ["W"] + "/pathgh.log", "a").write(json.dumps({"cwd": os.getcwd(), "argv": a}) + "\n")
if a[:2] == ["pr", "view"] and "url,headRefOid" in a:
    print(os.environ["SEEN"])
elif a[:2] == ["pr", "view"]:
    print("false")
"""


def run_real_armer(td: str, seen: str) -> tuple[str, list]:
    import os
    import subprocess
    spec = importlib.util.spec_from_file_location("cl_arm_real", str(T.LADDER))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    b = Path(td) / "pbin"
    b.mkdir()
    (b / "gh").write_text(PATH_GH)
    (b / "gh").chmod(0o755)
    co = Path(td) / "checkout"
    co.mkdir()
    env = dict(os.environ, PATH=f"{b}:{os.environ['PATH']}", W=td, SEEN=seen)
    env.pop("CAP_LADDER_ARM", None)
    p = subprocess.run(m.ARMER + ["10", str(co), str(Path(td) / "arm.err"), "o/r", "a" * 40],
                       capture_output=True, text=True, env=env, cwd=td, timeout=60)
    log = Path(td) / "pathgh.log"
    calls = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    return p.stdout.strip(), [c for c in calls if c["argv"][:2] == ["pr", "merge"]]


def case_production_armer() -> None:
    with tempfile.TemporaryDirectory() as td:
        out, merges = run_real_armer(td, "https://github.com/o/r/pull/10 " + "a" * 40)
        T.check("real armer: arms with gh pr merge --auto --squash from the checkout dir",
                out.startswith("armed|1|") and len(merges) == 1
                and merges[0]["argv"] == ["pr", "merge", "--auto", "--squash", "10"]
                and merges[0]["cwd"].endswith("/checkout"), (out, merges))
    with tempfile.TemporaryDirectory() as td:
        out, merges = run_real_armer(td, "https://github.com/x/fork/pull/10 " + "a" * 40)
        T.check("real armer: a checkout that reads another repo is never armed",
                out.startswith("unarmed|0|") and not merges, (out, merges))
    with tempfile.TemporaryDirectory() as td:
        out, merges = run_real_armer(td, "https://github.com/o/r/pull/10 " + "b" * 40)
        T.check("real armer: a head other than the approved one is never armed",
                out.startswith("unarmed|0|") and not merges, (out, merges))


def main() -> int:
    print("test_cap_ladder_delta_arm.py")
    for case in (case_approve_arms, case_request_changes_no_arm, case_old_head_no_arm,
                 case_fake_gh_real_armer_refused, case_refused_arm_is_retried, case_production_armer):
        case()
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
