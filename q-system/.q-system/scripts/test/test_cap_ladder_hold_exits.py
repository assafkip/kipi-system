#!/usr/bin/env python3
"""cap-ladder.py: every hold it sets has an exit (ASK-7774).

Scar 1 (2026-12-21): PR #1364 made alert-to-linear.py answer "digested into ASK-7162"
when the queue is over its line. file_fleet_ticket read only "filed|repeat", so the
verify fleet ticket was "never filed": ASK-7200 was skipped by the worker ("cap-ladder.py
takes this cap") and by cap-ladder ("its fleet ticket was not filed, no rung spent") on
every run, 21:20Z to 22:45Z. A hold on the digest would be no better: ASK-7162 is
triage:held and nothing closes it. A digest reply means the tickets climb their own rungs.

Fixtures only: the fake gh and fake Linear of test_cap_ladder.py, no live Linear or GitHub write.
The digest reply below is the real line from ~/.config/kipi/cap-ladder.out at 22:45:09Z.
RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.

Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent

DIGEST_REPLY = ("alert-to-linear: digested into ASK-7162 (again today, counted): cap-ladder: the verify "
                "pre-commit check refused commits on 3 tickets in 24h; fix the shared check, not the tic...")

FAKE_DIGEST_ALERT = r'''#!/usr/bin/env python3
import json, os, sys
open(os.environ["W"] + "/fleet-alert.log", "a").write(json.dumps(sys.argv[1:]) + "\n")
print(%r)
''' % DIGEST_REPLY


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def case_digest_reply_climbs(c, script: Path) -> list:
    """3 tickets refused by verify, the sink digests the alert: none is held, they climb."""
    bad = []
    with tempfile.TemporaryDirectory() as td:
        env = c.fleet_refusal_world(Path(td), [("ASK-1", "verify"), ("ASK-2", "verify"), ("ASK-3", "verify")])
        (Path(td) / "bin/fleet-alert").write_text(FAKE_DIGEST_ALERT)
        out = c.ladder(env, "--fixture", "--apply", "--limit", "5", script=script)
        state = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()) if Path(env["CAP_LADDER_STATE"]).exists() else {}
        held = [i for i in ("ASK-1", "ASK-2", "ASK-3")
                if (state.get(i) or {}).get("held") or c.ledger_row(env, i).get("ladder_hold") is True]
        if held:
            bad.append(("a digest reply holds no ticket", held, out[-600:]))
        if "never held on the digest" not in out:
            bad.append(("the run says the alert was digested and the tickets climb", out[-600:]))
        if "its fleet ticket was not filed" in out:
            bad.append(("no 'fleet ticket was not filed' wait line", out[-600:]))
        if not c.log(env, "fable"):
            bad.append(("the tickets climb their own rung (an RCA ran)", out[-600:]))
        if any(w.get("op") == "relate" and w.get("blocker") == "ASK-7162" for w in c.writes(env)):
            bad.append(("nothing is related to the digest", c.writes(env)))
    return bad


def case_reply_parity(ladder) -> list:
    """The ladder's copy of the sink regex names the same ticket ticket_named() does."""
    sink = load(ladder.parent / "alert-to-linear.py", "alert_to_linear_parity")
    bad = []
    for line in ("filed ASK-12 https://linear.app/x/issue/ASK-12/t", "repeat #3 on ASK-40: t",
                 "digested into ASK-7162 (again today, counted): t", "queued for drain: t", ""):
        mine = c_parse(ladder, "alert-to-linear: " + line)
        if mine != sink.ticket_named(line):
            bad.append((line, mine, sink.ticket_named(line)))
    return bad


def c_parse(ladder, out: str) -> str:
    mod = load(ladder, "cap_ladder_parity")
    m = mod.FLEET_REPLY_RE.search(out)
    return m.group(2) if m else ""


def _held_on(c, answers: list, target: str = "", capped: bool = False) -> tuple:
    """ASK-1 decides on `answers`. With `target`, its hold is then pointed there, as the four of ASK-8339 stood."""
    td, env = c.decision_world([c.RCA + f"DECISION: BLOCKED-ON {a}\n" for a in answers])
    w = json.loads((Path(env["W"]) / "gh-world.json").read_text())
    own = next(p for p in w["o/r"] if p["state"] == "OPEN" and p["headRefName"].startswith("sana/ask-1"))
    c.world(env, **{"o/r": w["o/r"] + [{**own, "number": n, "headRefName": b, "title": "x"} for n, b in
                                       ((901, "sana/ask-1-guard"), (902, "sana/ask-77"), (903, "sana/ask-12"))]})
    out = c.ladder(env, "--apply")
    path = Path(env["CAP_LADDER_STATE"])
    if target:
        st = json.loads(path.read_text())
        st["ASK-1"]["decision"].update(target=target, target_kind="pr" if "/pull/" in target else "ticket")
        path.write_text(json.dumps(st))
        if capped:
            led = Path(env["CAP_LADDER_ATTEMPTS"])   # as the worker leaves it, at the head the hold was made on
            rows = json.loads(led.read_text())
            rows["ASK-1"][f"review_escalated_rework_pr{own['number']}_{own['headRefOid'][:12]}"] = True
            led.write_text(json.dumps(rows))
        out = c.ladder(env, "--apply")
    row = json.loads(path.read_text())["ASK-1"]
    held = c.ledger_row(env, "ASK-1").get("ladder_hold") is True
    td.cleanup()
    return held, (row.get("decision") or {}).get("target"), out


def case_own_pr_is_no_blocker(c) -> None:
    """ASK-8339: 4 tickets waited a week for their own PRs. The PR waited for the ladder, the ladder for the PR."""
    url = "https://github.com/o/r/pull/%d"
    for name, first in (("its own second PR", url % 901), ("itself", "ASK-1")):
        held, on, out = _held_on(c, [first, "ASK-50"])
        c.check(f"a ticket may not wait for {name}: refused, asked again, held on the real blocker", (held, on) == (True, "ASK-50"), (held, on, out[-500:]))
        held, _, out = _held_on(c, ["ASK-50"], first)
        c.check(f"... and a hold on {name} from before is let go", not held and "re-entered on (f)" in out, out[-500:])
        # All four still had their cap on record, and the decide try at that head had gone into the hold (PR 2006 round 1).
        held, on, out = _held_on(c, ["ASK-50", "ASK-50"], first, capped=True)
        c.check(f"... with its cap still recorded it is let go and decided anew, held on {name} no more",
                on == "ASK-50" and "decide used its tries" not in out, (held, on, out[-500:]))
    for n, whose in ((902, "another ticket's"), (903, "ASK-12's, whose name only starts like ASK-1's")):
        held, on, out = _held_on(c, [url % n])
        c.check(f"{whose} open PR is a blocker as before", (held, on) == (True, url % n), (held, on, out[-500:]))
        held, _, out = _held_on(c, ["ASK-50"], url % n)
        c.check("... and its hold stands", held and "re-entered" not in out, out[-500:])


def main() -> int:
    c = load(HERE / "test_cap_ladder.py", "test_cap_ladder_cases")
    print("test_cap_ladder_hold_exits.py")
    if not c.LADDER.exists():
        print(f"FAIL: no {c.LADDER}")
        return 1
    case_own_pr_is_no_blocker(c)
    bad = case_digest_reply_climbs(c, c.LADDER)
    c.check("digest reply: no hold on the digest, the tickets climb their own rungs", not bad, bad)
    try:
        parity = case_reply_parity(c.LADDER)
    except AttributeError as exc:     # main has no FLEET_REPLY_RE: red there, by design
        parity = [f"no FLEET_REPLY_RE in cap-ladder.py ({exc})"]
    c.check("the ladder's reply regex names the same ticket as alert-to-linear ticket_named()", not parity, parity)
    with tempfile.TemporaryDirectory() as td:
        # MUTANT: the pre-ASK-7774 regex, without "digested into". Must turn the case red.
        mut = Path(td) / "cap-ladder.py"
        src = c.LADDER.read_text()
        old = "(filed|repeat #\\d+ on|digested into)"
        c.write_ladder_copy(mut, src.replace(old, "(filed|repeat #\\d+ on)", 1))
        c.check("mutant 1: the regex copy really differs", mut.read_text() != src)
        c.check("mutant 1: a ladder blind to the digest reply turns the case red",
                bool(case_digest_reply_climbs(c, mut)))
    with tempfile.TemporaryDirectory() as td:
        # MUTANT: the digest is seen but the tickets stay fleet-held. Must turn the case red.
        mut = Path(td) / "cap-ladder.py"
        src = c.LADDER.read_text()
        drop = "                fleet_checks.pop(issue, None)\n"
        c.write_ladder_copy(mut, src.replace(drop, "                pass\n", 1))
        c.check("mutant 2: the no-drop copy really differs", mut.read_text() != src)
        c.check("mutant 2: a ladder that keeps digested tickets fleet-held turns the case red",
                bool(case_digest_reply_climbs(c, mut)))
    print(f"\n{'FAIL' if c.FAILS else 'PASS'}: {len(c.FAILS)} failed")
    return 1 if c.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
