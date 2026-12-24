#!/usr/bin/env python3
"""Every rung, taken by real scheduled passes through a child process (ASK-7786).

The other ladder tests run their steps in the pass's own process (--in-line). They stayed green
while a step that a pass had started was refused at the closing rung, so that no scheduled run
could have taken one. Here each pass has the arguments of the job's own plist, and nothing below
the pass is called directly: gh, Linear and the models are the stand-ins of test_cap_ladder.py.
"""
from __future__ import annotations

import importlib.util
import plistlib
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LADDER = HERE.parent / "cap-ladder.py"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


T = load("test_cap_ladder", HERE / "test_cap_ladder.py")
LAD = load("ladder_walk", LADDER)
STEPS = load("steps_walk", HERE.parent / "ladder_steps.py")


def job_args() -> list:
    """What launchd gives the ladder, read from the template it is installed from."""
    line = plistlib.loads((HERE.parent / "com.kipi.cap-ladder.plist").read_bytes())["ProgramArguments"][-1]
    return re.search(r"cap-ladder\.py (.+)$", line).group(1).split()


def scheduled_pass(env: dict) -> tuple[int, str, str]:
    """(exit code, the pass's lines, its step's lines). A file and no pipe: the step outlives the pass."""
    out = Path(env["W"]) / "pass.log"
    with open(out, "w") as fh:
        p = subprocess.Popen([sys.executable, str(LADDER), *job_args()], env=env, stdin=subprocess.DEVNULL,
                             stdout=fh, stderr=subprocess.STDOUT)
        rc = p.wait(timeout=120)
    steps = STEPS.Steps(Path(env["CAP_LADDER_STATE"]).parent)
    end = time.time() + 120
    while steps.busy("ASK-1") and time.time() < end:    # the pass hands the lock over, so there is no gap
        time.sleep(0.1)
    text = out.read_text()
    cut = text.find("run complete: ")
    mine = [l for l in text.splitlines() if "run complete: " in l]
    return rc, mine[0] if mine else text[:cut], text


def main() -> int:
    args = job_args()
    T.check("the job runs a full pass, side by side", "--apply" in args and not {"--in-line", "--issue"} & set(args), args)
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        env["KIPI_NOTIFY"] = "/usr/bin/true"
        for rung in range(1, LAD.CLOSE_RUNG + 1):
            name = LAD.rung_name(rung)
            T.at(env, rung - 1)
            if rung == LAD.CLOSE_RUNG:
                T.finish_ran(env, "ASK-1", 10)
                T.world(env, fable={"ASK-1": [T.CLOSE_ANSWER]})
            T.led(env, "record-capout", "ASK-1", f"cap {rung}")
            T.mark_open_heads_read(env)
            rc, line, text = scheduled_pass(env)
            row = (LAD.json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {})
            T.check(f"rung {rung} ({name}): the pass starts one step and takes none itself",
                    rc == 0 and "1 started" in line, text)
            T.check(f"rung {rung} ({name}): the step, a process of its own, takes it",
                    "run complete for ASK-1: 1 capped, 1 climbed" in text and row.get("rung") == rung, (row.get("rung"), text))
            closed = any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))
            T.check(f"rung {rung} ({name}): the PR is " + ("closed" if rung == LAD.CLOSE_RUNG else "still open"),
                    closed == (rung == LAD.CLOSE_RUNG), T.log(env, "gh")[-4:])
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
