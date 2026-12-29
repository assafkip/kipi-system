#!/usr/bin/env python3
"""cap-ladder.py re-evaluates a held head whose second seat is dead or refused (ASK-7787).

Scar, 2026-12-22: nothing scheduled re-ran the gate on a held head.
- PR 1428 at 2616012f: the seat's REQUEST CHANGES was overwritten by a later primary APPROVE at
  the same head; every run said "PR #1428 waits on GitHub ... auto-merge armed; no rung is spent".
- PR 1427 at 1b494733: the seat was refused at its cap, the approval was demoted to no verdict,
  and the ladder spent rung 1 instead of giving the seat its read.
- PR 1416 only merged because a lane ran the reviewer by hand from a one-shot launchd job.
The fixtures are those PRs' real verdict records and gh rollups (home path shortened).
gh's statusCheckRollup carries no status description, so the "risk hold" text cannot be read
from it; the sweep keys on the gating status not being success while the record approves.

Pinned:
  E1  1428 shape: held, seat answered with a refusal -> one --gate-only --post run, no model flag
  E2  1427 shape: no-verdict demotion, seat dead after 1 start -> approval restored, one run
  E3  1427 shape with 2 dead starts -> nothing restored, nothing run (the two-start rule)
  E4  a live seat at the head -> nothing run
  E5  dry run -> a [dry] line, no record written, no run
  E6  gating status already success -> nothing
  E7  a record at another head -> nothing
RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("CAP_LADDER_TEST_ROOT") or HERE.parent)
FX = HERE / "fixtures" / "ask7787-risk-sweep"
SLUG = "assafkip/kipi-system"
KEY = "assafkip_kipi-system"
FAILS: list = []


def check(name: str, ok: bool, detail=None) -> None:
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        FAILS.append(name)
        print("     ", detail)


def world(td: str) -> Path:
    t = Path(td)
    for k, v in {"HOME": td, "CAP_LADDER_REVIEWS": f"{td}/reviews", "CAP_LADDER_SEAT_STAMPS": f"{td}/seat",
                 "CAP_LADDER_STATE": f"{td}/ladder/state.json",
                 "CAP_LADDER_GH": f"{sys.executable} {td}/stub.py gh",
                 "CAP_LADDER_REVIEWER": f"{sys.executable} {td}/stub.py reviewer"}.items():
        os.environ[k] = v
    (t / "stub.py").write_text("import json,sys,os\n"
                               "d=os.path.dirname(__file__)\n"
                               "open(os.path.join(d,'calls.jsonl'),'a').write(json.dumps(sys.argv[1:])+'\\n')\n"
                               "n=os.path.join(d,'names')\n"
                               "sys.argv[1:3]==['gh','pr'] and 'diff' in sys.argv and os.path.exists(n) and print(open(n).read())\n")
    (t / "reviews/codex").mkdir(parents=True)
    (t / "seat/assafkip").mkdir(parents=True)
    return t


def fx(name: str) -> dict:
    return json.loads((FX / name).read_text())


def put(t: Path, rel: str, d: dict) -> None:
    (t / "reviews" / rel).write_text(json.dumps(d))


def rec(t: Path, rel: str) -> dict:
    try:
        return json.loads((t / "reviews" / rel).read_text())
    except OSError:
        return {}


def stamp(t: Path, n: int, head: str, pid: int, starts: int) -> None:
    (t / "seat" / f"{SLUG}__pr-{n}.{head}").write_text(json.dumps({"pid": pid, "starts": starts}))


def calls(t: Path) -> list:
    p = t / "calls.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def runs(t: Path) -> list:
    return [c for c in calls(t) if c[:1] == ["reviewer"]]


def dead_pid() -> int:
    p = subprocess.Popen(["true"]); p.wait()
    return p.pid


def load():
    spec = importlib.util.spec_from_file_location("cl_risk_%d" % len(FAILS), str(ROOT / "cap-ladder.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def sweep(m, pr, apply):
    fn = getattr(m, "risk_sweep", None)
    if fn is None:
        return ["NO risk_sweep ON THIS TREE"]
    return fn([(SLUG, pr)], [{"slug": SLUG, "path": "/repo"}], apply)


TGT = [{"slug": SLUG, "path": "/repo"}]


def case_1428() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        pr = fx("pr-1428.gh.json")
        put(t, f"{KEY}__pr-1428.verdict.json", fx("pr-1428.primary.json"))
        put(t, f"codex/{KEY}__pr-1428.verdict.json", fx("pr-1428.second.json"))
        stamp(t, 1428, pr["headRefOid"], dead_pid(), 1)
        out = sweep(load(), pr, True)
        r = runs(t)
        check("E1: 1428, seat refused at the head under a later APPROVE: one gate-only run",
              len(r) == 1 and "--gate-only" in r[0] and "--post" in r[0] and "1428" in r[0]
              and "--engine" not in r[0], (out, calls(t)))


def case_1427(starts: int) -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        pr = fx("pr-1427.gh.json")
        prim = fx("pr-1427.primary.json")
        put(t, f"{KEY}__pr-1427.verdict.json", prim)
        put(t, f"codex/{KEY}__pr-1427.verdict.json", fx("pr-1427.second.json"))   # at an older head
        stamp(t, 1427, pr["headRefOid"], dead_pid(), starts)
        out = sweep(load(), pr, True)
        now = rec(t, f"{KEY}__pr-1427.verdict.json")
        if starts == 1:
            check("E2: 1427, demoted on a capped seat, 1 dead start: approval restored at the head",
                  now.get("verdict") == "APPROVE" and now.get("head_sha") == prim["head_sha"]
                  and "verdict_from" not in now, (out, now))
            r = runs(t)
            check("E2: then one gate-only run starts the seat's second start",
                  len(r) == 1 and "--gate-only" in r[0], (out, calls(t)))
        else:
            check("E3: 2 dead starts: nothing restored, nothing run",
                  now == prim and not runs(t), (out, now, calls(t)))


def case_answered_demoted() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        pr = fx("pr-1427.gh.json")
        prim = fx("pr-1427.primary.json")
        put(t, f"{KEY}__pr-1427.verdict.json", prim)
        put(t, f"codex/{KEY}__pr-1427.verdict.json",
            dict(fx("pr-1427.second.json"), head_sha=prim["head_sha"], verdict="APPROVE",
                 reviewed_by=prim["reviewed_by"]))
        stamp(t, 1427, pr["headRefOid"], dead_pid(), 1)
        out = sweep(load(), pr, True)
        check("E8: demoted after the seat answered at the head (same model): nothing restored, nothing run",
              rec(t, f"{KEY}__pr-1427.verdict.json") == prim and not runs(t), (out, calls(t)))


def case_answered_unusable() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        pr = fx("pr-1427.gh.json")
        prim = fx("pr-1427.primary.json")
        put(t, f"{KEY}__pr-1427.verdict.json", prim)
        put(t, f"codex/{KEY}__pr-1427.verdict.json",
            dict(fx("pr-1427.second.json"), head_sha=prim["head_sha"], verdict="REQUEST CHANGES", usable=False))
        stamp(t, 1427, pr["headRefOid"], dead_pid(), 1)
        out = sweep(load(), pr, True)
        check("E12: demoted after the seat answered UNUSABLY at the head: nothing restored, nothing run",
              rec(t, f"{KEY}__pr-1427.verdict.json") == prim and not runs(t), (out, calls(t)))


def case_child_is_marked() -> None:
    """pr-review-agent.sh kick_cap_ladder() reads the mark: such a review starts no ladder."""
    with tempfile.TemporaryDirectory() as td:
        log = world(td) / "child.log"
        rc = load().run_logged(["/bin/sh", "-c", "echo mark=$KIPI_CAP_LADDER_RUN"], log, {"PATH": "/bin"})
        check("E12: every child of the ladder carries its mark",
              rc == 0 and log.read_text().strip() == "mark=1", log.read_text())


def case_1861() -> None:
    """2026-12-28: a start by hand was refused at the cap and took the approval back while the
    script's own second reader was still reading. That one approved at the same head."""
    for name, changed, starts, restored in (
            ("another model approved at this head", {}, 1, True),
            ("the same, both starts spent", {}, 2, True),
            ("it refused", {"verdict": "REQUEST CHANGES"}, 1, False),
            ("the primary's own model", {"reviewed_by": fx("pr-1861.primary.json")["reviewed_by"]}, 1, False),
            ("its approval is of another head", {"head_sha": "0" * 40}, 2, False),
            ("its record is not usable", {"usable": False}, 1, False)):
        with tempfile.TemporaryDirectory() as td:
            t = world(td)
            pr, prim = fx("pr-1861.gh.json"), fx("pr-1861.primary.json")
            put(t, f"{KEY}__pr-1861.verdict.json", prim)
            put(t, f"codex/{KEY}__pr-1861.verdict.json", {**fx("pr-1861.second.json"), **changed})
            stamp(t, 1861, pr["headRefOid"], dead_pid(), starts)
            if restored:
                dry = sweep(load(), pr, False)
                check("E10: the dry line names no start of a reader",
                      len(dry) == 1 and "would restore" in dry[0] and "start the" not in dry[0], dry)
            out = sweep(load(), pr, True)
            now, r = rec(t, f"{KEY}__pr-1861.verdict.json"), runs(t)
            ok = (now.get("verdict") == "APPROVE" and "verdict_from" not in now
                  and len(r) == 1 and "--gate-only" in r[0]) if restored else (now == prim and not r)
            check(f"E10: 1861, demoted with no verdict, {name}: "
                  + ("restored, one gate-only run" if restored else "left as it is"), ok, (out, now, calls(t)))


def case_live_seat() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        pr = fx("pr-1428.gh.json")
        put(t, f"{KEY}__pr-1428.verdict.json", fx("pr-1428.primary.json"))
        agent = t / "pr-review-agent.sh"
        agent.write_text("sleep 30\n")
        p = subprocess.Popen(["bash", str(agent)])
        try:
            stamp(t, 1428, pr["headRefOid"], p.pid, 1)
            out = sweep(load(), pr, True)
            check("E4: a live seat at the head: nothing run", not runs(t), (out, calls(t)))
        finally:
            p.kill(); p.wait()


def case_dry() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        pr = fx("pr-1427.gh.json")
        prim = fx("pr-1427.primary.json")
        put(t, f"{KEY}__pr-1427.verdict.json", prim)
        stamp(t, 1427, pr["headRefOid"], dead_pid(), 1)
        out = sweep(load(), pr, False)
        check("E5: dry: a [dry] line, the record untouched, nothing run",
              any(x.startswith("[dry]") for x in out) and rec(t, f"{KEY}__pr-1427.verdict.json") == prim
              and not runs(t), (out, calls(t)))


def case_green_and_other_head() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        pr = fx("pr-1428.gh.json")
        put(t, f"{KEY}__pr-1428.verdict.json", fx("pr-1428.primary.json"))
        stamp(t, 1428, pr["headRefOid"], dead_pid(), 1)          # a seat to restart, if the sweep went on
        for state in ("SUCCESS", "FAILURE"):
            other = dict(pr, statusCheckRollup=[dict(c, state=state) if c.get("context") == "kipi/reviewer-approved"
                                                else c for c in pr["statusCheckRollup"]])
            out = sweep(load(), other, True)
            check(f"E6: gating status {state}: nothing", not runs(t) and not out, (out, calls(t)))
        (t / "seat" / f"{SLUG}__pr-1428.{pr['headRefOid']}").unlink()
        (t / "names").write_text("docs/notes.md\n")
        out = sweep(load(), pr, True)
        check("E9: no stamp, not demoted, and gh says nothing HIGH: nothing (a NORMAL approval)",
              not runs(t) and not out, (out, calls(t)))
        (t / "names").write_text("q-system/.q-system/scripts/com.kipi.example.plist\n")
        out = sweep(load(), pr, True)
        r = runs(t)
        check("E10: no stamp, held, gh lists a HIGH file: the gate runs once (an absent seat)",
              len(r) == 1 and "--gate-only" in r[0], (out, calls(t)))
        (t / "calls.jsonl").unlink()
        moved = dict(pr, headRefOid="f" * 40)
        out = sweep(load(), moved, True)
        check("E7: the record is at another head: nothing", not runs(t) and not out, (out, calls(t)))


def case_main_wired() -> None:
    """The real run, dry, through main(): the sweep is called every run, before any rung."""
    spec = importlib.util.spec_from_file_location("test_cap_ladder_cases_rs", str(HERE / "test_cap_ladder.py"))
    T = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(T)
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": td}])
        env["CAP_LADDER_SEAT_STAMPS"] = f"{td}/seat"
        head = "a" * 40
        T.world(env, **{"o/r": [{"number": 10, "headRefName": "sana/ask-1", "headRefOid": head,
                                 "title": "fix (ASK-1)", "baseRefName": "main", "url": "u/10", "state": "OPEN",
                                 "statusCheckRollup": [{"__typename": "StatusContext",
                                                        "context": "kipi/reviewer-approved", "state": "PENDING"}]}]})
        (Path(env["CAP_LADDER_REVIEWS"]) / "o_r__pr-10.verdict.json").write_text(json.dumps(
            {"pr": 10, "verdict": "APPROVE", "usable": True, "head_sha": head, "reviewed_by": "kimi-k3.1"}))
        (Path(td) / "seat/o").mkdir(parents=True)
        (Path(td) / f"seat/o/r__pr-10.{head}").write_text(json.dumps({"pid": dead_pid(), "starts": 1}))
        out = T.ladder(env)
        check("E11: main() runs the sweep: a held head with a dead seat gets its [dry] line",
              "[dry] ASK-1: PR #10 held at aaaaaaaaaa" in out and "re-run the gate" in out, out[-1500:])


def main() -> int:
    print("test_cap_ladder_risk_sweep.py")
    case_1428()
    case_1427(1)
    case_1427(2)
    case_answered_demoted()
    case_answered_unusable()
    case_live_seat()
    case_dry()
    case_green_and_other_head()
    case_1861()
    case_main_wired()
    case_child_is_marked()
    print(f"{len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
