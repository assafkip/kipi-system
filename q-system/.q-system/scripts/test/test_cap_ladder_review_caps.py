#!/usr/bin/env python3
"""cap-ladder.py and the review cap: which PRs it sees, and the delta rung (ASK-5788).

Three gaps, each pinned here against the fixture world in test_cap_ladder.py:

1. A PR maps to its ticket from the ASK id in its title when its branch has none.
   PR #885 (sana/fleet-plan-weekly-45, ASK-5782 in the title) was capped and had
   no consumer.
2. A last review round that ends without an approval is a cap. The marker is
   written only when a 4th review is refused, so #909 waited until the
   orchestrator triggered that refusal by hand.
3. A PR approved at the cap whose head then moved (CI went red, PR #892) gets ONE
   delta review with the cap raised by one, never rung 1 and never a hand
   override of KIPI_REVIEW_MAX_ROUNDS. An approval of the current head is no cap.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> fails every case below.
Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("test_cap_ladder_cases_rc", str(HERE / "test_cap_ladder.py"))
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)

FAKE_REVIEWER = r'''#!/usr/bin/env python3
import json, os, sys
def _read(path):
    try:
        return open(path).read()
    except OSError:
        return None
# ASK-6627: the raise is a file the ladder writes, with the same row in its own log. The env var
# is gone, so this records what the REVIEWER would read at the moment it is called.
_raise = _read(os.environ["CAP_LADDER_REVIEWS"] + "/.round-raise-o_r-pr-10")
_log = _read(os.path.join(os.path.dirname(os.environ["CAP_LADDER_STATE"]), "raises.jsonl"))
open(os.environ["W"] + "/reviewer.log", "a").write(json.dumps(
    {"argv": sys.argv[1:], "max_rounds": os.environ.get("KIPI_REVIEW_MAX_ROUNDS"),
     "raise": json.loads(_raise) if _raise else None,
     "ladder_rows": [json.loads(l) for l in (_log or "").splitlines() if l.strip()],
     "api_keys": os.environ.get("KIPI_FLEET_API_KEYS"),
     "route_seat": os.environ.get("KIPI_ROUTE_SEAT")}) + "\n")
'''

# The judge cases drive this one reviewer through a mode file: an outage (exit 1),
# a run that ends well and records no round, then a real round. The round row
# is the reviewer's own record, so the ladder must judge the round, not the rc.
JUDGE_REVIEWER = r'''
import re
from pathlib import Path
mode = open(os.environ["W"] + "/judge-reviewer.mode").read().strip()
if mode == "exit1":
    sys.exit(1)
if mode in ("no-row", "lands"):
    reviews = Path(os.environ["CAP_LADDER_REVIEWS"])
    world = json.loads(open(os.environ["W"] + "/gh-world.json").read())
    number = int(sys.argv[1])
    pr = next(p for p in world["o/r"] if int(p["number"]) == number)
    head = pr["headRefOid"]
    name = "o_r__pr-%d-judge-%s.md" % (number, mode)
    (reviews / name).write_text(
        "VERDICT: REQUEST CHANGES\nFINDINGS:\nseverity|file|line|what\n"
        "major|app.txt|1|synthetic judge round\nEND FINDINGS\n")
    branch = pr.get("headRefName") or ""
    m = re.match(r"sana/(ask-\d+)", branch, re.I)
    row = {"slug": "o/r", "pr": number, "issue": m.group(1).upper() if m else "ASK-7789",
           "branch": branch, "review": name, "head": head}
    if mode == "lands":
        with (reviews / ".work-rounds.jsonl").open("a") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
sys.exit(0)
'''


def use_judge_reviewer(env: dict, td: str, mode: str) -> None:
    rv = Path(td) / "bin/judge-reviewer"
    rv.write_text(FAKE_REVIEWER + JUDGE_REVIEWER)
    rv.chmod(0o755)
    env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {rv}"
    (Path(td) / "judge-reviewer.mode").write_text(mode)


def judge_mode(td: str, mode: str) -> None:
    (Path(td) / "judge-reviewer.mode").write_text(mode)


def world(td: str) -> dict:
    env = T.make_world(Path(td))
    rv = Path(td) / "bin/reviewer"
    rv.write_text(FAKE_REVIEWER)
    rv.chmod(0o755)
    env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {rv}"
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": td}])
    (Path(td) / "reviews").mkdir(exist_ok=True)
    return env


def record(env: dict, pr: int, round_: int, verdict: str, head: str, blips: int = 0) -> None:
    """The record pr-review-agent.sh writes: `round` counts blips, `usable_round` does not."""
    (Path(env["CAP_LADDER_REVIEWS"]) / f"o_r__pr-{pr}.verdict.json").write_text(json.dumps(
        {"pr": pr, "verdict": verdict, "usable": True, "round": round_ + blips, "usable_round": round_,
         "head_sha": head}))


def _last_rung(env: dict) -> dict:
    try:
        st = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
    except (OSError, ValueError):
        return {}
    rows = [r for row in st.values() if isinstance(row, dict) for r in (row.get("history") or [])]
    return rows[-1] if rows else {}


def closed(env: dict, pr: int) -> bool:
    """The rung took PR `pr`. Since ASK-7787 it keeps the PR open (never `pr close`) and
    records it in the rung's history row, so that row is the evidence, not a close."""
    if any(c[:2] == ["pr", "close"] for c in T.log(env, "gh")):
        return False
    return _last_rung(env).get("pr") == pr


def case_title_mapping() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [{"number": 20, "headRefName": "fix/weekly-45", "headRefOid": "a" * 40,
                                 "title": "Weekly cap (ASK-2)", "baseRefName": "main", "url": "u/20",
                                 "state": "OPEN"}], "branches": {"fix/weekly-45": 2}})
        (Path(env["CAP_LADDER_REVIEWS"]) / ".round-cap-o_r-pr-20").write_text("")
        out = T.ladder(env, "--apply")
        gh = T.log(env, "gh")
        T.check("title: a capped PR with no ASK id in its branch climbs by the ASK id in its title",
                "ASK-2: rung 1" in out and closed(env, 20), out)
        T.check("title: it continues on its own branch, not a sana/ask-2 that does not exist (kept PR)",
                _last_rung(env).get("branch") == "fix/weekly-45"
                and not any(c[:2] == ["pr", "create"] for c in gh), (gh, _last_rung(env)))


def case_last_round() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        record(env, 10, 2, "REQUEST CHANGES", "a" * 40)
        T.ladder(env, "--apply")
        T.check("last round: a round-2 REQUEST CHANGES is not a cap", not closed(env, 10), T.log(env, "gh"))
        record(env, 10, 3, "REQUEST CHANGES", "a" * 40)
        out = T.ladder(env, "--apply")
        T.check("last round: round 3 ended REQUEST CHANGES with no marker is a cap (rung 1)",
                "ASK-1: rung 1" in out and closed(env, 10), out)
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        record(env, 10, 1, "REQUEST CHANGES", "a" * 40, blips=2)   # PR #913 round 1, finding 1
        T.ladder(env, "--apply")
        T.check("last round: two blips and one real review is not round 3", not closed(env, 10), T.log(env, "gh"))


def pr_row(n, branch, title, head="a" * 40):
    return {"number": n, "headRefName": branch, "headRefOid": head, "title": title,
            "baseRefName": "main", "url": f"u/{n}", "state": "OPEN"}


def case_title_precedence() -> None:
    """PR #913 round 1, finding 3: a PR that mentions a capped id never shadows its own PR."""
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [pr_row(20, "docs/notes", "docs: note the ASK-1 cap"),
                                pr_row(10, "sana/ask-1", "fix (ASK-1)")]})
        T.led(env, "record-capout", "ASK-1", "capped")
        T.ladder(env, "--apply")
        T.check("title: the ticket's own sana/ask-1 PR is closed, never the PR that mentions it",
                closed(env, 10) and not closed(env, 20), T.log(env, "gh"))
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [pr_row(20, "docs/notes", "docs: note the ASK-2 cap")]})
        T.led(env, "record-capout", "ASK-2", "capped")
        T.ladder(env, "--apply")
        T.check("title: a ticket-only cap never closes a title-mapped PR", not closed(env, 20), T.log(env, "gh"))
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [pr_row(20, "fix/x", "revert the ASK-456 fix for ASK-2")]})
        (Path(env["CAP_LADDER_REVIEWS"]) / ".round-cap-o_r-pr-20").write_text("")
        T.ladder(env, "--apply")
        T.check("title: two ASK ids map to no ticket", not closed(env, 20), T.log(env, "gh"))


def case_upper_case_lane() -> None:
    """PR #913 round 2, finding 1: sana/ASK-1 continues on sana/ASK-1, never sana/ask-1."""
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        T.world(env, **{"o/r": [pr_row(10, "sana/ASK-1", "fix (ASK-1)")], "branches": {"sana/ASK-1": 2}})
        T.led(env, "record-capout", "ASK-1", "capped")
        out = T.ladder(env, "--apply")
        gh = T.log(env, "gh")
        T.check("upper case: the rung keeps the PR on its own branch spelling",
                closed(env, 10) and _last_rung(env).get("branch") == "sana/ASK-1"
                and not any(c[:2] == ["pr", "create"] for c in gh), (out, gh))


def case_approved_head() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        record(env, 10, 3, "APPROVE WITH NITS", "a" * 40)
        (Path(env["CAP_LADDER_REVIEWS"]) / ".round-cap-o_r-pr-10").write_text("")
        out = T.ladder(env, "--apply")
        T.check("approved: a marker over an approval of the current head climbs nothing",
                not closed(env, 10) and not T.log(env, "fable") and not T.log(env, "reviewer"), out)


def case_delta_rung() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        # The reviewer records its refusal at the new head, so the delta try is
        # spent and the next cap is the normal rung.
        (Path(td) / "bin/reviewer").write_text(FAKE_REVIEWER + """
import json, os
from pathlib import Path
_p = Path(os.environ["CAP_LADDER_REVIEWS"]) / "o_r__pr-10.verdict.json"
_p.write_text(json.dumps({"pr": 10, "verdict": "REQUEST CHANGES", "usable": True,
                          "round": 4, "usable_round": 4, "head_sha": "a" * 40}))
""")
        record(env, 10, 3, "APPROVE", "c" * 40)          # approved, then a CI-fix commit moved the head
        out = T.ladder(env, "--apply")
        rv = T.log(env, "reviewer")
        T.check("delta: approved at the cap, then moved, runs ONE review with a one-shot ladder raise, no env",
                len(rv) == 1 and rv[0]["max_rounds"] is None
                and (rv[0]["raise"] or {}).get("by") == "cap-ladder.py" and "allow_round" not in rv[0]["raise"]
                and rv[0]["ladder_rows"] == [rv[0]["raise"]] and rv[0]["api_keys"] == "0"
                and rv[0]["argv"][:1] == ["10"] and "--post" in rv[0]["argv"]
                and "--full" not in rv[0]["argv"]
                and rv[0]["argv"][rv[0]["argv"].index("--issue") + 1] == "ASK-1", (out, rv))
        T.check("delta: no RCA, no close, no rung spent",
                not closed(env, 10) and not T.log(env, "fable")
                and int((json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get("ASK-1") or {}).get("rung", 0)) == 0,
                out)
        T.at(env, 1)
        T.reset(env)
        (Path(td) / "reviewer.log").unlink()
        out = T.ladder(env, "--apply")
        T.check("delta: one per PR; a later moved head after it takes rung 1",
                not T.log(env, "reviewer") and "ASK-1: rung 1" in out and closed(env, 10), out)
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        rv = Path(td) / "bin/reviewer"
        rv.write_text(FAKE_REVIEWER + "sys.exit(1)\n")     # PR #913 round 1 finding 2, round 2 minor 2
        record(env, 10, 3, "APPROVE", "c" * 40)
        T.ladder(env, "--apply")
        T.at(env, 1)
        T.ladder(env, "--apply")
        T.check("delta: a review that never ran (rc 1) does not spend the one shot",
                len(T.log(env, "reviewer")) == 2 and not closed(env, 10), T.log(env, "gh"))


def case_owns_title() -> None:
    spec = importlib.util.spec_from_file_location("cl_rc", str(T.LADDER))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "pr-reviews").mkdir()
        (Path(td) / "linear-worker-attempts.json").write_text(json.dumps({"ASK-1": {"capout": True}}))
        got = {
            "title on a human branch": m.ladder_owns("o/r", 3, "fix/thing", td, title="x (ASK-1)"),
            "no id anywhere": m.ladder_owns("o/r", 3, "fix/thing", td, title="x"),
            "lane branch, title id": m.ladder_owns("o/r", 3, "sana/ask-1-slug", td, title="x (ASK-1)"),
            "upper-case lane branch": m.ladder_owns("o/r", 3, "sana/ASK-1-slug", td, title="x (ASK-1)"),
        }
    # PR #982 round 1, major 1: a capped sana/<id>-<suffix> PR is the ladder's (any
    # case), since rungs 1-3 act on it; a ticket capout still never claims a title-mapped PR.
    lanes = ("lane branch, title id", "upper-case lane branch")
    T.check("ladder_owns: a ticket capout never makes a title-mapped PR the ladder's; a capped suffix lane is",
            not any(v for k, v in got.items() if k not in lanes)
            and all(got[k].startswith("cap-ladder owns it: ASK-1 holds capout") for k in lanes), got)
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "pr-reviews").mkdir()
        (Path(td) / "linear-worker-attempts.json").write_text("{}")
        (Path(td) / "pr-reviews" / ".round-cap-o_r-pr-3").write_text("")
        own = m.ladder_owns("o/r", 3, "fix/thing", td, title="x (ASK-1)")
        lane = m.ladder_owns("o/r", 3, "sana/ASK-1-rows", td, title="x (ASK-1)")
    T.check("ladder_owns: a title-mapped PR with its own review cap is the ladder's", bool(own), own)
    T.check("ladder_owns: an upper-case lane branch is a lane, owned on its own review cap (PR #982 r1)",
            lane.startswith("cap-ladder owns it: ASK-1 holds reviewcap"), lane)


PENDING = [{"__typename": "CheckRun", "name": "validate", "status": "IN_PROGRESS", "conclusion": ""},
           {"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": "PENDING"}]
GREEN = [{"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "SUCCESS"}]
RED = [{"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "FAILURE"}]


def case_approved_waits_on_ci() -> None:
    """ASK-3866: a capped PR approved at its CURRENT head, no conflict, CI pending or green,
    waits on GitHub. kipi-system #1304 was approved at its head with auto-merge armed and
    still went to a close; rung 1 here closed it too. RED ON MAIN: the first two checks.
    The controls (CI red, head moved, conflict) keep today's close, so each kept state
    still has its exit."""
    def run(rollup, head="a" * 40, mergeable="MERGEABLE", ticket=None):
        with tempfile.TemporaryDirectory() as td:
            env = world(td)
            T.world(env, **{"o/r": [dict(pr_row(10, "sana/ask-1", "fix (ASK-1)"),
                                         statusCheckRollup=rollup, mergeable=mergeable, isDraft=False)]})
            record(env, 10, 2, "APPROVE", head)
            T.led(env, "record-capout", "ASK-1", "capped")
            if ticket:
                T.edit_ticket(env, "ASK-1", state_type=ticket)
            out = T.ladder(env, "--apply")
            return out, closed(env, 10)
    out, shut = run(PENDING)
    T.check("approved waits: CI pending at an approved head is never closed on a rung, and says why",
            not shut and "PR #10 waits on GitHub: approved at its head aaaaaaaa" in out
            and "waiting on CI to finish" in out, out)
    out, shut = run(GREEN, ticket="canceled")
    T.check("approved waits: a canceled ticket's approved, green PR is kept for GitHub, not closed",
            not shut and "waiting on GitHub to merge it" in out, out)
    out, shut = run(RED)
    T.check("approved waits control: CI red keeps today's close", shut, out)
    out, shut = run(PENDING, head="c" * 40, ticket="started")
    T.check("approved waits control: an approval of an older head is no wait", "waits on GitHub" not in out, out)
    out, shut = run(RED, mergeable="CONFLICTING")
    T.check("approved waits control: a conflict with CI finished keeps today's close", shut, out)


def case_an_open_order_is_no_wait() -> None:
    """ASK-3829 (B8): approved, green, not armed, its order still open, attempts spent. The worker said
    cap-ladder.py takes the cap and the ladder said it waits on GitHub, which never closes an order.
    RED ON MAIN: the two rung checks. Every other state still waits, and none of them is closed."""
    road = {"__typename": "StatusContext", "context": "kipi/road", "state": "PENDING", "description": "reads status: in-progress"}
    seat = {"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": "PENDING", "description": "risk hold: second seat"}
    open_ = "spec-merge-gate: REFUSED PR #10 at {}: .prd-os/issues/ASK-1.md reads status: in-progress. Close it, then merge."

    failed = []

    def run(rollup, line=open_.format("aaaaaaaa"), rc=2, armed=None, ticket=None, row=None):
        with tempfile.TemporaryDirectory() as td:
            env = world(td)
            gate = Path(td) / "bin/spec-gate"
            gate.write_text(f"import os, sys\nopen({td!r} + '/gate.log', 'a').write(' '.join(sys.argv[1:]) + '\\n')\nprint({line!r})\nsys.exit({rc})\n")
            env["KIPI_JOB_EFFECT_DIR"] = str(Path(td) / "job-effect")
            env["CAP_LADDER_SPEC_GATE"] = f"{sys.executable} {gate}"
            env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": td}])
            T.world(env, **{"o/r": [dict(pr_row(10, "sana/ask-1", "fix (ASK-1)"), statusCheckRollup=rollup,
                                         mergeable="MERGEABLE", isDraft=False, autoMergeRequest=armed)]})
            record(env, 10, 2, "APPROVE", "a" * 40)
            T.led(env, "record-capout", "ASK-1", "capped")
            if ticket:
                T.edit_ticket(env, "ASK-1", state_type=ticket)
            if row:
                Path(env["CAP_LADDER_STATE"]).parent.mkdir(parents=True, exist_ok=True)
                Path(env["CAP_LADDER_STATE"]).write_text(json.dumps({"ASK-1": row}))
            out = T.ladder(env, "--apply")
            log = Path(td) / "gate.log"
            asked = log.read_text().splitlines() if log.exists() else []
            failed.append([json.loads(ln)["failed"] for f in Path(td).rglob("com.kipi.cap-ladder.jsonl")
                                 for ln in f.read_text().splitlines()])
            shut = any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))
            rung = _last_rung(env).get("rung") if not row else None
            rows = json.loads(Path(env["CAP_LADDER_REPORT"]).read_text())["rows"]
            return out, rung, shut, asked, [r for r in rows if r.get("issue") == "ASK-1"][-1]

    for what, rollup in (("the lock is off", GREEN), ("kipi/road is required and pending", [*GREEN, road])):
        out, rung, shut, asked, _ = run(rollup)
        T.check(f"open order: {what}: the capped ticket takes rung 1 and its PR stays open",
                rung == 1 and not shut and "waits on GitHub" not in out, out)
        T.check(f"open order: {what}: the gate is asked once, about this PR", len(asked) == 1 and asked[0].startswith("10 --dir "), asked)
    armed = {"mergeMethod": "SQUASH"}
    for what, asks, kw in (
            ("green, order closed, armed", 0, {"rollup": GREEN, "armed": armed}),
            ("order closed, not armed", 1, {"rollup": GREEN, "line": "", "rc": 0}),
            ("order closed, kipi/road not answered yet", 1, {"rollup": [*GREEN, road], "line": "", "rc": 0}),
            ("the gate could not tell", 1, {"rollup": GREEN, "line": "spec-merge-gate: could not read PR #10", "rc": 3}),
            ("the gate file is missing", 1, {"rollup": GREEN, "line": "can't open file", "rc": 2}),
            ("the gate read another head", 1, {"rollup": GREEN, "line": open_.format("bbbbbbbb")}),
            ("open order, checks still run", 0, {"rollup": PENDING}),
            ("open order, the second reader is out", 0, {"rollup": [*GREEN, seat]}),
            ("open order, canceled ticket", 0, {"rollup": GREEN, "ticket": "canceled"})):
        out, rung, shut, asked, _ = run(**kw)
        T.check(f"open order control: {what}: still a wait, no rung, no close",
                rung is None and not shut and "no rung is spent" in out and len(asked) == asks, (asked, out))
    # The rungs are used and the next one can close: an approved PR stays open, and the run is red.
    out, _, shut, _, last = run(GREEN, row={"rung": 4, "finish_asks": {"o/r:sana/ask-1": 3}, "history": [
        {"rung": 4, "pr": 10, "head": "a" * 40, "branch": "sana/ask-1", "slug": "o/r", "sigs": [], "at": "2026-11-08T00:00:00+00:00"}]})
    T.check("open order: with every rung used the approved PR is not closed, and the report is red",
            not shut and "no rung is spent" in out and last.get("red") is True, (last, out))
    T.check("open order: only that last run is recorded as failed work", failed[-1] == [1] and not any(map(sum, failed[:-1])), failed)


# The real shape of kipi-system #1356 at head e9e6e3a8 on 2026-12-21 (gh api
# commits/<sha>/statuses and its statusCheckRollup): CI green, the gate held by the
# risk hold over an APPROVE record, the second seat's own slot failing.
HELD_1356 = [
    {"__typename": "CheckRun", "name": "validate", "status": "COMPLETED", "conclusion": "SUCCESS"},
    {"__typename": "CheckRun", "name": "verify", "status": "COMPLETED", "conclusion": "SUCCESS"},
    {"__typename": "StatusContext", "context": "kipi/codex-approved", "state": "FAILURE",
     "description": "DEGRADED (codex down, Opus fallback): REQUEST CHANGES"},
    {"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": "PENDING",
     "description": "risk hold (high autonomous_loop,billing,launchd,linear_writers: no second seat on this head and no li): APPROVE"},
]
CAP_PENDING = [dict(GREEN[0]), {"__typename": "StatusContext", "context": "kipi/reviewer-approved", "state": "PENDING",
                                "description": "review cap reached (3); cap-ladder.py takes this PR"}]


def case_kept_line_is_read() -> None:
    """ASK-7787: the kept line names what the PR really waits on, read from its state.
    RED ON MAIN: #1356's shape read "PR #10 waits on GitHub: ... (CI green)"."""
    def run(rollup, auto=None):
        with tempfile.TemporaryDirectory() as td:
            env = world(td)
            row = dict(pr_row(10, "sana/ask-1", "fix (ASK-1)"), statusCheckRollup=rollup,
                       mergeable="MERGEABLE", isDraft=False, autoMergeRequest=auto)
            T.world(env, **{"o/r": [row]})
            record(env, 10, 2, "APPROVE", "a" * 40)
            T.led(env, "record-capout", "ASK-1", "capped")
            return T.ladder(env, "--apply")
    out = run(HELD_1356)
    T.check("kept line: a risk-held head says the fleet holds it, not GitHub",
            "PR #10 is held by the fleet:" in out and "risk-hold second seat" in out
            and "waits on GitHub" not in out, out)
    out = run(GREEN)
    T.check("kept line: green, auto-merge not armed, says so", "CI green, auto-merge not armed" in out, out)
    out = run(GREEN, auto={"mergeMethod": "SQUASH"})
    T.check("kept line: green, auto-merge armed, says so", "CI green, auto-merge armed" in out, out)
    out = run(PENDING)
    T.check("kept line: pending CI names the running check", "waiting on CI to finish (validate)" in out, out)
    out = run(CAP_PENDING)
    T.check("kept line control: a cap's pending is not a risk hold", "is held by the fleet" not in out, out)


def case_seat_rounds() -> None:
    """Every usable round spends the cap, but one whose findings a dispute struck."""
    spec = importlib.util.spec_from_file_location(
        "review_rounds_seat_caps", str(T.SCRIPTS / "review-rounds.py"))
    rr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rr)
    round_counts = getattr(rr, "round_counts", None)
    strike = getattr(rr, "strike", None)

    slug = "assafkip/kipi-system"
    histories = [
        {"issue": "ASK-7814", "branch": "sana/ask-7814-base-red", "pr": 1482,
         "heads": ["56c3879d5", "9e5ff1a6e", "90222fcc4", "fce0a650e"]},
        {"issue": "ASK-7444", "branch": "sana/ask-7444-waits", "pr": 1489,
         "heads": ["518e1e549", "0babdd8ff", "02adce16b", "27b6b1535"]},
        {"issue": "ASK-7789", "branch": "sana/ask-7789-one-decision", "pr": 1479,
         "heads": ["a77890001", "a77890002", "a77890003", "a77890004", "a77890005", "a77890006"]},
    ]

    def review_text(findings: list) -> str:
        return ("VERDICT: REQUEST CHANGES\nFINDINGS:\nseverity|file|line|what\n"
                + "".join(f"{line}\n" for line in findings) + "END FINDINGS\n")

    def write_ledger(d: Path, rows: list) -> None:
        (d / ".work-rounds.jsonl").write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))

    def build(d: Path, seat: str = "") -> list:
        items = []
        for history in histories:
            for n, head in enumerate(history["heads"], 1):
                review = f"{history['issue'].lower()}-round-{n}.md"
                finding = f"major|FILE.txt|1|synthetic finding {history['issue']} round {n}"
                (d / review).write_text(review_text([finding]))
                for failed in ("codex-primary", "codex-secondary"):
                    (d / f"{review}.{failed}-failed").write_text("")
                row = {"slug": slug, "pr": history["pr"], "issue": history["issue"],
                       "branch": history["branch"], "review": review, "head": head}
                if seat:
                    row["seat"] = seat
                items.append({**history, "round": n, "review": review,
                              "head": head, "finding": finding, "row": row})
        write_ledger(d, [item["row"] for item in items])
        return items

    def spends(d: Path, slug_: str, review: str):
        if not callable(round_counts):
            return None
        try:
            return bool(round_counts(str(d), slug_, str(review)))
        except Exception as exc:
            return exc

    def work_count(d: Path, slug_: str, issue: str, branch: str):
        if not callable(round_counts):
            return None
        try:
            return rr.count(str(d), slug_, issue, branch)
        except Exception as exc:
            return exc

    def apply_strike(d: Path, slug_: str, pr: int, review: str, head: str,
                     finding: str, evidence: str) -> bool:
        if not callable(strike):
            return False
        try:
            strike(str(d), slug_, pr, review, head, finding, evidence)
            return True
        except Exception:
            return False

    def cli_counts(d: Path, slug_: str, review: str):
        if not callable(round_counts):
            return None
        try:
            proc = subprocess.run(
                [sys.executable, str(T.SCRIPTS / "review-rounds.py"), "counts",
                 "--dir", str(d), "--slug", slug_, "--review", str(review)],
                capture_output=True, text=True, timeout=20)
            if proc.returncode == 0 and proc.stdout.strip() in ("0", "1"):
                return int(proc.stdout.strip())
        except Exception:
            pass
        return None

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        # The shape of 24 live work keys on 2026-12-24: both Codex logins failed beside the
        # review and Opus wrote it. The files beside a review do not say who read it.
        items = build(d)
        for history in histories:
            got = work_count(d, slug, history["issue"], history["branch"])
            T.check(f"rounds: every {history['issue']} round counts, whatever lies beside its review",
                    got == len(history["heads"]), got)
        first = items[0]
        T.check("rounds: the counts CLI prints 1 for a review with both failed-login files",
                cli_counts(d, slug, first["review"]) == 1, cli_counts(d, slug, first["review"]))
        T.check("rounds: no review file at all still counts, so a lost file gives no free round",
                spends(d, slug, "missing-review.md") is True, spends(d, slug, "missing-review.md"))

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        items = build(d, seat="claude-opus-5-6")

        def item(issue: str, round_: int) -> dict:
            return next(x for x in items if x["issue"] == issue and x["round"] == round_)

        r4, r5, r6 = (item("ASK-7789", n) for n in (4, 5, 6))
        T.check("seat rounds: the 1479 Opus history starts at six counted rounds",
                work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision") == 6,
                work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision"))

        ledger = d / ".work-rounds.jsonl"
        before = len(ledger.read_text().splitlines())
        ok4 = apply_strike(d, slug, r4["pr"], r4["review"], r4["head"],
                           r4["finding"], "synthetic evidence 1479 round 4")
        middle = len(ledger.read_text().splitlines())
        ok4_again = apply_strike(d, slug, r4["pr"], r4["review"], r4["head"],
                                 r4["finding"], "synthetic evidence 1479 round 4")
        after = len(ledger.read_text().splitlines())
        T.check("seat rounds: striking the same finding twice adds one row only",
                ok4 and ok4_again and middle == before + 1 and after == middle,
                (before, middle, after))
        T.check("seat rounds: the strike is recorded under a struck key",
                any("struck" in json.loads(line) for line in ledger.read_text().splitlines()),
                ledger.read_text())

        ok5 = apply_strike(d, slug, r5["pr"], r5["review"], r5["head"],
                           r5["finding"], "synthetic evidence 1479 round 5")
        got = work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision")
        T.check("seat rounds: striking the only major of rounds 4 and 5 gives both rounds back",
                ok5 and spends(d, slug, r4["review"]) is False
                and spends(d, slug, r5["review"]) is False and got == 4,
                got)

        with ledger.open("a") as fh:
            fh.write(json.dumps({"slug": slug, "pr": 1479, "issue": "ASK-7789",
                                 "branch": "sana/ask-7789-one-decision",
                                 "review": "struck-only.md", "head": "a77890007",
                                 "struck": "synthetic-key"}, sort_keys=True) + "\n")
        got = work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision")
        T.check("seat rounds: count ignores a struck row as a round",
                got == 4, got)

        second_major = "major|FILE.txt|2|synthetic second major ASK-7789 round 6"
        (d / r6["review"]).write_text(review_text([r6["finding"], second_major]))
        ok6 = apply_strike(d, slug, r6["pr"], r6["review"], r6["head"],
                           r6["finding"], "synthetic evidence 1479 round 6 first major")
        T.check("seat rounds: a round with two majors and one struck still counts",
                ok6 and spends(d, slug, r6["review"]) is True
                and work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision") == 4,
                work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision"))
        ok6_second = apply_strike(d, slug, r6["pr"], r6["review"], r6["head"],
                                  second_major, "synthetic evidence 1479 round 6 second major")
        T.check("seat rounds: striking every blocker or major gives the round back",
                ok6_second and spends(d, slug, r6["review"]) is False
                and work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision") == 3,
                work_count(d, slug, "ASK-7789", "sana/ask-7789-one-decision"))

    extra = [
        ("chief PR 804 round 1", "assafkip/ask-ai-chief", 804, "ASK-804",
         "sana/ask-804-chief", "804000001"),
        ("kipi-system PR 1429 round 3", "assafkip/kipi-system", 1429, "ASK-1429",
         "sana/ask-1429-round-three", "142900003"),
    ]
    for label, slug_, pr, issue, branch, head in extra:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            review = f"synthetic-{pr}.md"
            finding = f"major|FILE.txt|1|synthetic finding {label}"
            (d / review).write_text(review_text([finding]))
            row = {"slug": slug_, "pr": pr, "issue": issue, "branch": branch,
                   "review": review, "head": head, "seat": "claude-opus-5-6"}
            write_ledger(d, [row])
            before = work_count(d, slug_, issue, branch)
            counts_before = spends(d, slug_, review)
            ok = apply_strike(d, slug_, pr, review, head, finding,
                              f"synthetic evidence {label}")
            T.check(f"seat rounds: {label} gives the round back when its only major is struck",
                    before == 1 and counts_before is True and ok
                    and spends(d, slug_, review) is False
                    and work_count(d, slug_, issue, branch) == 0,
                    (before, work_count(d, slug_, issue, branch)))

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        review = "minor-only.md"
        finding = "minor|FILE.txt|1|synthetic minor"
        (d / review).write_text(review_text([finding]))
        row = {"slug": slug, "pr": 6, "issue": "ASK-6", "branch": "sana/ask-6-minor",
               "review": review, "head": "6000001", "seat": "claude-opus-5-6"}
        write_ledger(d, [row])
        ok = apply_strike(d, slug, 6, review, "6000001", finding, "synthetic minor evidence")
        T.check("seat rounds: striking a minor alone does not give a round back",
                ok and spends(d, slug, review) is True
                and work_count(d, slug, "ASK-6", "sana/ask-6-minor") == 1,
                work_count(d, slug, "ASK-6", "sana/ask-6-minor"))



def pad(short: str) -> str:
    return short + "0" * (40 - len(short))


def add_issue(env: dict, issue: str) -> None:
    p = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
    d = json.loads(p.read_text())
    d[issue] = {"state_type": "started", "labels": ["owner:sana"], "project": "kipi-system",
                "title": f"work {issue}", "description": "d"}
    p.write_text(json.dumps(d))


def put_row(env: dict, issue: str, row: dict) -> None:
    p = Path(env["CAP_LADDER_STATE"])
    p.parent.mkdir(parents=True, exist_ok=True)
    st = json.loads(p.read_text()) if p.exists() else {}
    st[issue] = row
    p.write_text(json.dumps(st))


def state_row(env: dict, issue: str) -> dict:
    p = Path(env["CAP_LADDER_STATE"])
    return (json.loads(p.read_text()).get(issue) or {}) if p.exists() else {}


def report_rows(env: dict) -> list:
    p = Path(env["CAP_LADDER_REPORT"])
    return (json.loads(p.read_text()).get("rows") or []) if p.exists() else []


def kimi_rounds(env: dict, issue: str, branch: str, pr: int, heads: list) -> None:
    """Four counted reviews, both Codex logins failed beside each."""
    reviews = Path(env["CAP_LADDER_REVIEWS"])
    rows = []
    for n, short in enumerate(heads, 1):
        name = f"o_r__pr-{pr}-20261222-{n:06d}.md"
        (reviews / name).write_text(
            "VERDICT: REQUEST CHANGES\nFINDINGS:\nseverity|file|line|what\n"
            f"major|FILE.txt|1|synthetic {issue} round {n}\nEND FINDINGS\n")
        for failed in ("codex-primary", "codex-secondary"):
            (reviews / f"{name}.{failed}-failed").write_text("")
        rows.append({"slug": "o/r", "pr": pr, "issue": issue, "branch": branch,
                     "review": name, "head": pad(short)})
    with (reviews / ".work-rounds.jsonl").open("a") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def case_unread_head_before_any_rung() -> None:
    """ASK-7814: four Kimi rounds do not make the marker a cap, and the unread head is reviewed first."""
    branch, issue, pr = "sana/ask-7814-base-red", "ASK-7814", 1482
    head = pad("8ba53e5b3")
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        env["CAP_TEST_UNREAD"] = "1"
        env["CAP_TEST_NO_REWORK"] = "1"
        add_issue(env, issue)
        T.world(env, **{"o/r": [{"number": pr, "headRefName": branch, "headRefOid": head,
                                "title": f"{issue} base red", "baseRefName": "main",
                                "url": f"https://github.com/o/r/pull/{pr}", "state": "OPEN"}],
                        "branches": {branch: 2}, "branch_heads": {branch: head}})
        kimi_rounds(env, issue, branch, pr, ["56c3879d5", "9e5ff1a6e", "90222fcc4", "fce0a650e"])
        reviews = Path(env["CAP_LADDER_REVIEWS"])
        (reviews / f".round-cap-o_r-pr-{pr}").write_text("")
        put_row(env, issue, {"rung": 3, "history": [
            {"rung": 1, "at": "2026-12-21T01:00:00+00:00", "pr": 1447, "branch": branch,
             "head": pad("56c3879d5")},
            {"rung": 2, "at": "2026-12-21T02:00:00+00:00", "pr": pr, "branch": branch,
             "head": pad("9e5ff1a6e")},
            {"rung": 3, "at": "2026-12-21T03:00:00+00:00", "pr": pr, "branch": branch,
             "head": pad("fce0a650e")},
        ]})
        T.led(env, "record-capout", issue, "the attempts cap sends it to the ladder")
        out = T.ladder(env, "--apply")
        rv = T.log(env, "reviewer")
        st = state_row(env, issue)
        T.check("unread head: one review of 8ba53e5b3 starts before any rung, and no rung is spent",
                len(rv) == 1 and rv[0]["argv"][:1] == [str(pr)] and "--post" in rv[0]["argv"]
                and "--full" in rv[0]["argv"]
                and st.get("rung") == 3 and len(st.get("history") or []) == 3
                and "the review of its unread head" in out and "the cap stays" in out, (out, rv, st))
        T.check("unread head: the review runs with KIPI_ROUTE_SEAT=claude next to KIPI_FLEET_API_KEYS=0",
                len(rv) == 1 and rv[0].get("route_seat") == "claude" and rv[0].get("api_keys") == "0", rv)
        T.check("unread head: no PR is closed and no ticket is created",
                not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh"))
                and not any(w.get("op") == "create" for w in T.writes(env)), (T.log(env, "gh"), T.writes(env)))
        spec = importlib.util.spec_from_file_location("cl_unread_caps", T.LADDER)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        try:
            sigs = m.review_sigs("o/r", pr, reviews, head, branch=branch, issue=issue)
        except TypeError:
            sigs = m.review_sigs("o/r", pr, reviews, head)
        T.check("unread head: four rounds beside failed logins are still the cap, so a rung follows the read",
                sigs == [f"reviewcap:o/r#{pr}"], sigs)


def ci_world(td: str, unread: bool) -> dict:
    env = world(td)
    branch, issue, pr = "sana/ask-7444-waits", "ASK-7444", 1489
    head = pad("cfa086584")
    add_issue(env, issue)
    T.world(env, **{"o/r": [{"number": pr, "headRefName": branch, "headRefOid": head,
                            "title": f"{issue} waits", "baseRefName": "main",
                            "url": f"https://github.com/o/r/pull/{pr}", "state": "OPEN",
                            "statusCheckRollup": PENDING}],
                    "branches": {branch: 2}, "branch_heads": {branch: head}})
    T.led(env, "record-capout", issue, "capped")
    if unread:
        env["CAP_TEST_UNREAD"] = "1"
    return env


def case_no_rung_while_ci_runs() -> None:
    head = pad("cfa086584")
    with tempfile.TemporaryDirectory() as td:
        env = ci_world(td, unread=False)
        out = T.ladder(env, "--apply")
        T.check("CI running: a read head spends no rung and names the running check",
                f"ASK-7444: PR #1489: a CI check is still running at {head}" in out
                and "no rung is spent, the ladder looks again at its next run" in out
                and not T.log(env, "reviewer") and not state_row(env, "ASK-7444").get("history"), out)
        T.check("CI running: the report records what the PR waits on",
                any(r.get("issue") == "ASK-7444" and "CI" in str(r.get("waiting_on"))
                    for r in report_rows(env)), report_rows(env))
    with tempfile.TemporaryDirectory() as td:
        env = ci_world(td, unread=True)
        out = T.ladder(env, "--apply")
        rv = T.log(env, "reviewer")
        T.check("CI running: an unread head waits for CI too, with no review and no rung",
                not rv and "a CI check is still running" in out
                and not state_row(env, "ASK-7444").get("history"), (out, rv))


def rung_world(td: str) -> dict:
    env = world(td)
    env["CAP_TEST_NO_REWORK"] = "1"
    add_issue(env, "ASK-1")
    T.led(env, "record-capout", "ASK-1", "capped")
    return env


def case_rung_is_per_branch_and_restarts_after_merge() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = rung_world(td)
        put_row(env, "ASK-1", {"rung": 2, "history": [
            {"rung": 1, "at": "2026-11-01T00:00:00+00:00", "pr": 1447,
             "branch": "sana/ask-9-other", "head": "1" * 40},
            {"rung": 2, "at": "2026-11-02T00:00:00+00:00", "pr": 1448,
             "branch": "sana/ask-9-other", "head": "2" * 40},
        ]})
        out = T.ladder(env, "--apply")
        T.check("rung per branch: rungs 1 and 2 on another branch leave this branch at rung 1",
                state_row(env, "ASK-1").get("rung") == 1 and "rung 1 (rca)" in out, out)
    for label, merged_at, want in (("after the last rung", "2026-11-03T00:00:00Z", 1),
                                   ("before the last rung", "2026-11-01T12:00:00Z", 3)):
        with tempfile.TemporaryDirectory() as td:
            env = rung_world(td)
            T.world(env, merged={"o/r": [{"number": 1500, "title": "fix (ASK-1)",
                                          "headRefName": "sana/ask-1", "mergedAt": merged_at}]})
            put_row(env, "ASK-1", {"rung": 2, "history": [
                {"rung": 1, "at": "2026-11-01T00:00:00+00:00", "pr": 10,
                 "branch": "sana/ask-1", "head": "1" * 40},
                {"rung": 2, "at": "2026-11-02T00:00:00+00:00", "pr": 10,
                 "branch": "sana/ask-1", "head": "2" * 40},
            ]})
            out = T.ladder(env, "--apply")
            T.check(f"rung per branch: a merge for the ticket {label} makes the next rung {want}",
                    state_row(env, "ASK-1").get("rung") == want
                    and f"rung {want} (" in out, (out, state_row(env, "ASK-1")))
    with tempfile.TemporaryDirectory() as td:
        env = rung_world(td)
        put_row(env, "ASK-1", {"rung": 2, "rung_reset": {"sana/ask-1": "2026-11-03T00:00:00+00:00"},
                               "history": [
                                   {"rung": 1, "at": "2026-11-01T00:00:00+00:00", "pr": 10,
                                    "branch": "sana/ask-1", "head": "1" * 40},
                                   {"rung": 2, "at": "2026-11-02T00:00:00+00:00", "pr": 10,
                                    "branch": "sana/ask-1", "head": "2" * 40},
                               ]})
        out = T.ladder(env, "--apply")
        T.check("rung per branch: a recorded reset for this branch restarts the count at rung 1",
                state_row(env, "ASK-1").get("rung") == 1 and "rung 1 (" in out,
                (out, state_row(env, "ASK-1")))


def case_unread_head_never_lands() -> None:
    spec = importlib.util.spec_from_file_location("cl_codex_head", str(T.LADDER))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    with tempfile.TemporaryDirectory() as td:
        m.REVIEWS = Path(td)
        (m.REVIEWS / "codex").mkdir()
        pr = {"number": 10, "headRefOid": "a" * 40}
        head, rec = pr["headRefOid"], m.REVIEWS / "codex/o_r__pr-10.verdict.json"
        T.check("head read: no review in either engine folder is unread", not m.head_read("o/r", head))
        rec.write_text(json.dumps({"usable": True, "verdict": "REQUEST CHANGES", "head_sha": head,
                                   "reviewed_by": "gpt-5.5", "review": "o_r__pr-10-1.md"}))
        T.check("head read: a verdict in the Codex folder read the head", m.head_read("o/r", head))
        finding = "major|app.txt|1|synthetic false finding"
        (m.REVIEWS / "codex/o_r__pr-10-1.md").write_text(_finding_block([finding]))
        T.check("head read: with its finding open the head is still read", m.head_read("o/r", head))
        m._rounds_mod().strike(str(m.REVIEWS / "codex"), "o/r", "10", "o_r__pr-10-1.md", head, finding, "synthetic")
        rec.write_text(rec.read_text().replace("o_r__pr-10-1.md", str(m.REVIEWS / "codex/o_r__pr-10-1.md")))
        T.check("head read: a review whose every finding was proved false is no read", not m.head_read("o/r", head))
    tries = 3                       # DELTA_TRIES
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        env["CAP_TEST_UNREAD"] = "1"
        add_issue(env, "ASK-1")
        T.led(env, "record-capout", "ASK-1", "capped")
        out = ""
        for _ in range(tries):
            out = T.ladder(env, "--apply")
        rv = T.log(env, "reviewer")
        red = [r for r in report_rows(env) if r.get("issue") == "ASK-1" and r.get("red")]
        T.check("unread head never lands: two red waits, then the third failed review takes rung 1",
                len(rv) == tries and state_row(env, "ASK-1").get("rung") == 1
                and "rung 1 (rca) taken" in out, (out, rv, red, state_row(env, "ASK-1")))


def case_count_only_asks_matching_rows() -> None:
    """review-rounds count() must not read a review file for a row of another work."""
    spec = importlib.util.spec_from_file_location("review_rounds_count_scope", T.SCRIPTS / "review-rounds.py")
    rr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rr)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        for name in ("match.md", "other.md", "third.md"):
            (d / name).write_text("FINDINGS:\nseverity|file|line|what\n"
                                  f"major|FILE.txt|1|synthetic {name}\nEND FINDINGS\n")
        rows = [
            {"slug": "o/r", "pr": 1, "issue": "ASK-1", "branch": "sana/ask-1",
             "review": "match.md", "head": "a" * 40, "seat": "claude-opus-5-6"},
            {"slug": "o/r", "pr": 2, "issue": "ASK-2", "branch": "sana/ask-2",
             "review": "other.md", "head": "b" * 40, "seat": "claude-opus-5-6"},
            {"slug": "o/r", "pr": 3, "issue": "ASK-3", "branch": "sana/ask-3",
             "review": "third.md", "head": "c" * 40, "seat": "claude-opus-5-6"},
        ]
        (d / ".work-rounds.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        original = rr.round_counts
        asked = []

        def spy(d_, slug_, review):
            asked.append(Path(str(review)).name)
            return original(d_, slug_, review)

        rr.round_counts = spy
        try:
            got = rr.count(str(d), "o/r", "ASK-1", "sana/ask-1")
        finally:
            rr.round_counts = original
        T.check("count asks round_counts only for a row that already matched branch or issue",
                got == 1 and asked == ["match.md"], (got, asked))

REVIEW_DISPUTE = T.SCRIPTS / "review_dispute.py"


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise AssertionError(f"git {args}: {p.stdout}{p.stderr}")
    return p.stdout.strip()


def _dispute_repo(td: str) -> tuple[Path, str]:
    repo = Path(td) / "checkout"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    (repo / "app.txt").write_text("good\n")
    _git(repo, "add", "app.txt")
    _git(repo, "commit", "-q", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def _worktrees(repo: Path) -> list:
    return [line for line in _git(repo, "worktree", "list", "--porcelain").splitlines()
            if line.startswith("worktree ")]


def _only_worktree(repo: Path) -> bool:
    rows = _worktrees(repo)
    return (len(rows) == 1
            and Path(rows[0].split(" ", 1)[1]).resolve() == repo.resolve())


def _finding_block(findings: list) -> str:
    return ("VERDICT: REQUEST CHANGES\nFINDINGS:\nseverity|file|line|what\n"
            + "".join(f"{line}\n" for line in findings) + "END FINDINGS\n")


def _write_dispute(reviews: Path, slug: str, pr: int, head: str, issue: str,
                   review: Path, claims: list) -> Path:
    path = reviews / f"{slug.replace('/', '_')}__pr-{pr}.dispute.json"
    path.write_text(json.dumps({"head": head, "pr": pr, "slug": slug, "issue": issue,
                                "review": str(review), "claims": claims}))
    return path


def _dispute_world(td: str, findings: list, head: str | None = None,
                   branch: str = "sana/ask-7789-one-decision", issue: str = "ASK-7789",
                   pr: int = 1479, slug: str = "o/r") -> tuple[dict, Path, str, Path]:
    repo, repo_head = _dispute_repo(td)
    head = head or repo_head
    env = world(td)
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": slug, "project": "kipi-system",
                                             "path": str(repo)}])
    add_issue(env, issue)
    T.world(env, **{slug: [{"number": pr, "headRefName": branch, "headRefOid": head,
                            "title": f"{issue} dispute", "baseRefName": "main",
                            "url": f"https://github.com/{slug}/pull/{pr}", "state": "OPEN"}],
                    "branches": {branch: 2}, "branch_heads": {branch: head}})
    reviews = Path(env["CAP_LADDER_REVIEWS"])
    review = reviews / f"{slug.replace('/', '_')}__pr-{pr}-20261223-000001.md"
    review.write_text(_finding_block(findings))
    row = {"slug": slug, "pr": pr, "issue": issue, "branch": branch,
           "review": review.name, "head": head, "seat": "claude-opus-4-6"}
    with (reviews / ".work-rounds.jsonl").open("a") as fh:
        fh.write(json.dumps(row, sort_keys=True) + "\n")
    (reviews / f"{slug.replace('/', '_')}__pr-{pr}.verdict.json").write_text(json.dumps(
        {"pr": pr, "verdict": "REQUEST CHANGES", "usable": True, "round": 1,
         "usable_round": 1, "head_sha": head, "review": str(review)}))
    put_row(env, issue, {"rung": 0, "history": []})
    T.led(env, "record-capout", issue, "dispute test cap")
    return env, repo, head, review


def _claim(finding: str, test: str, replacement: str = "bad", test_files: dict | None = None,
           break_file: str = "app.txt", anchor: str = "good") -> dict:
    claim = {"finding": finding, "test": test,
             "break": {"file": break_file, "anchor": anchor, "replacement": replacement}}
    if test_files is not None:
        claim["test_files"] = test_files
    return claim


def _round_count(env: dict, issue: str, branch: str) -> int:
    spec = importlib.util.spec_from_file_location("review_rounds_dispute", T.SCRIPTS / "review-rounds.py")
    rr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rr)
    return rr.count(env["CAP_LADDER_REVIEWS"], "o/r", issue, branch)


def _work_rounds(env: dict) -> list:
    path = Path(env["CAP_LADDER_REVIEWS"]) / ".work-rounds.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def case_dispute_settlement() -> None:
    """A claim is settled on the finding's own input, in a throwaway worktree."""
    finding = "major|app.txt|1|synthetic false finding"
    test_files = {"test_dispute.sh": "#!/bin/sh\ngrep -q '^good$' app.txt\n"}

    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        env["CAP_TEST_UNREAD"] = "1"        # the struck review alone answers whether the head was read
        for stub in Path(env["CAP_LADDER_REVIEWS"]).glob("*__pr-read-*.verdict.json"):
            stub.unlink()
        _write_dispute(Path(env["CAP_LADDER_REVIEWS"]), "o/r", 1479, head, "ASK-7789",
                       review, [_claim(finding, "sh test_dispute.sh", test_files=test_files)])
        before = _round_count(env, "ASK-7789", "sana/ask-7789-one-decision")
        out = T.ladder(env, "--apply")
        after = _round_count(env, "ASK-7789", "sana/ask-7789-one-decision")
        rv = T.log(env, "reviewer")
        row = state_row(env, "ASK-7789")
        struck = [r for r in _work_rounds(env) if r.get("struck")]
        T.check("dispute false: the finding is struck and its round is given back",
                before == 1 and after == 0 and len(struck) == 1, (before, after, struck, out))
        T.check("dispute false: one fresh tools-seat review starts at the same head, no rung, no push",
                len(rv) == 1 and rv[0]["argv"][:1] == ["1479"]
                and "--full" in rv[0]["argv"]
                and rv[0].get("route_seat") == "claude" and rv[0].get("api_keys") == "0"
                and row.get("rung") == 0 and not row.get("history")
                and not any(c[:2] == ["pr", "push"] for c in T.log(env, "gh")), (out, rv, row))
        T.check("dispute false: the settlement is keyed by head and checksum",
                bool(row.get("disputes")) and finding not in json.dumps(row), row)
        T.check("dispute false: the throwaway worktree is removed",
                _only_worktree(repo), _worktrees(repo))

    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        flag = f"disputed_{head[:12]}_trueclaim"
        T.led(env, "claim-flag", "ASK-7789", flag)
        _write_dispute(Path(env["CAP_LADDER_REVIEWS"]), "o/r", 1479, head, "ASK-7789",
                       review, [_claim(finding, "grep -q '^bad$' app.txt")])
        out = T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        T.check("dispute true: not struck, count unchanged, no judge review, no rung",
                _round_count(env, "ASK-7789", "sana/ask-7789-one-decision") == 1
                and not [r for r in _work_rounds(env) if r.get("struck")]
                and not T.log(env, "reviewer") and row.get("rung") == 0
                and not row.get("history") and bool(row.get("disputes")), (out, row))
        T.check("dispute true: the worker's flag is cleared after the settlement",
                flag not in T.ledger_row(env, "ASK-7789"), T.ledger_row(env, "ASK-7789"))
        T.check("dispute true: the worktree is removed",
                _only_worktree(repo), _worktrees(repo))

    for label, test, replacement in (
            ("green with its break", "sh test_dispute.sh", "good"),
            ("cannot run", "exit 127", "bad")):
        with tempfile.TemporaryDirectory() as td:
            env, repo, head, review = _dispute_world(td, [finding])
            use_judge_reviewer(env, td, "lands")
            _write_dispute(Path(env["CAP_LADDER_REVIEWS"]), "o/r", 1479, head, "ASK-7789",
                           review, [_claim(finding, test, replacement=replacement,
                                           test_files=test_files)])
            out = T.ladder(env, "--apply")
            rv = T.log(env, "reviewer")
            row = state_row(env, "ASK-7789")
            T.check(f"dispute {label}: not struck, one Opus judge review, one raise, no rung",
                    _round_count(env, "ASK-7789", "sana/ask-7789-one-decision") == 2
                    and not [r for r in _work_rounds(env) if r.get("struck")]
                    and len(rv) == 1 and rv[0].get("route_seat") == "claude"
                    and "--full" in rv[0]["argv"]
                    and T.raised_prs(env) == [1479] and row.get("rung") == 0
                    and not row.get("history"), (out, rv, row))
            before = len(T.log(env, "reviewer"))
            out2 = T.ladder(env, "--apply")
            T.check(f"dispute {label}: the next run starts no second judge",
                    len(T.log(env, "reviewer")) == before, (out2, T.log(env, "reviewer")))
            T.check(f"dispute {label}: the worktree is removed",
                    _only_worktree(repo), _worktrees(repo))

    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        escape = Path(td) / "escape.txt"
        bad_claim = _claim(finding, "sh test_dispute.sh",
                           test_files={str(escape): "must not be written"})
        _write_dispute(Path(env["CAP_LADDER_REVIEWS"]), "o/r", 1479, head, "ASK-7789",
                       review, [bad_claim])
        out = T.ladder(env, "--apply")
        T.check("dispute bad path: refused, the outside file is not created, worktree clean",
                not escape.exists() and _only_worktree(repo),
                (out, escape.exists(), _worktrees(repo)))


def _settle_direct(repo: Path, reviews: Path, claim: Path) -> dict:
    p = subprocess.run([sys.executable, str(REVIEW_DISPUTE), "settle", "--repo", str(repo),
                        "--reviews", str(reviews), "--claim", str(claim)],
                       capture_output=True, text=True, timeout=60)
    lines = [line for line in p.stdout.splitlines() if line.strip()]
    if p.returncode != 0 or not lines:
        raise AssertionError(f"review_dispute rc={p.returncode}: {p.stdout}{p.stderr}")
    return json.loads(lines[-1])


def _direct_claim_world(td: str, findings: list, tracked: dict | None = None) -> tuple[Path, str, Path, Path]:
    repo, head = _dispute_repo(td)
    if tracked:
        for rel, content in tracked.items():
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "tracked test inputs")
        head = _git(repo, "rev-parse", "HEAD")
    reviews = Path(td) / "reviews"
    reviews.mkdir()
    review = reviews / "review.md"
    review.write_text(_finding_block(findings))
    return repo, head, reviews, review


def _settle_claims(repo: Path, reviews: Path, review: Path, head: str,
                   claims: list, name: str = "claim.json") -> dict:
    claim = reviews / name
    claim.write_text(json.dumps({"head": head, "pr": 1479, "slug": "o/r",
                                 "issue": "ASK-7789", "review": str(review),
                                 "claims": claims}))
    return _settle_direct(repo, reviews, claim)


def case_dispute_exit_code_contract() -> None:
    """Only exit 1 is red. An unrunnable test, or a break that cannot parse, settles nothing."""
    finding = "major|app.py|1|synthetic exit-code finding"
    py_app = {"app.py": "def div(a, b):\n    return a / b\n"}
    pytest_files = {"tests/test_d.py": "import app\ndef test_import():\n    assert app\n"}
    pytest_cmd = ("python3 -m pytest -q -p no:cacheprovider tests/test_d.py "
                  "--rootdir . -o pythonpath=.")

    with tempfile.TemporaryDirectory() as td:
        repo, head, reviews, review = _direct_claim_world(td, [finding], tracked=py_app)
        claim = _claim(finding, pytest_cmd, replacement="    return ((",
                       test_files=pytest_files, break_file="app.py",
                       anchor="    return a / b")
        got = _settle_claims(repo, reviews, review, head, [claim])
        result = got["results"][0]
        T.check("dispute rc contract: a pytest collection error settles nothing",
                result["outcome"] == "unsettled" and "syntax" in result["why"], result)
        T.check("dispute rc contract: the collection-error worktree is removed",
                _only_worktree(repo), _worktrees(repo))

    with tempfile.TemporaryDirectory() as td:
        repo, head, reviews, review = _direct_claim_world(td, [finding], tracked=py_app)
        claim = _claim(finding, pytest_cmd, replacement="    return a * b",
                       test_files=pytest_files, break_file="app.py",
                       anchor="    return a / b")
        got = _settle_claims(repo, reviews, review, head, [claim])
        result = got["results"][0]
        T.check("dispute rc contract: a break that still parses and stays green settles nothing",
                result["outcome"] == "unsettled" and "stayed green" in result["why"], result)

    with tempfile.TemporaryDirectory() as td:
        tracked = {"app.txt": "good\n", "code.txt": "x\n"}
        probe = "#!/bin/sh\nif grep -q '^bad$' app.txt; then exit 2; fi\nexit 0\n"
        repo, head, reviews, review = _direct_claim_world(td, [finding], tracked=tracked)
        claim = _claim(finding, "sh probe.sh", replacement="bad",
                       test_files={"probe.sh": probe}, break_file="app.txt", anchor="good")
        got = _settle_claims(repo, reviews, review, head, [claim])
        result = got["results"][0]
        T.check("dispute rc contract: exit 2 with a parseable break settles nothing",
                result["outcome"] == "unsettled" and "exited 2" in result["why"], result)

    with tempfile.TemporaryDirectory() as td:
        repo, head, reviews, review = _direct_claim_world(td, [finding], tracked=py_app)
        claim = _claim(finding, "python3 -m pytest -q tests/missing.py",
                       replacement="    return a * b", test_files=pytest_files,
                       break_file="app.py", anchor="    return a / b")
        got = _settle_claims(repo, reviews, review, head, [claim])
        result = got["results"][0]
        T.check("dispute rc contract: a pytest usage error without the break settles nothing",
                result["outcome"] == "unsettled" and "exit 4" in result["why"], result)
        T.check("dispute rc contract: the usage-error worktree is removed",
                _only_worktree(repo), _worktrees(repo))

    with tempfile.TemporaryDirectory() as td:
        runs = Path(td) / "plain-runs.log"
        tracked = {"app.py": "VALUE = 1\n"}
        plain = ("from pathlib import Path\n"
                 f"Path({str(runs)!r}).open('a').write('run\\n')\n"
                 "import app\n"
                 "assert app.VALUE == 1\n")
        repo, head, reviews, review = _direct_claim_world(td, [finding], tracked=tracked)
        claim = _claim(finding, "python3 plain_check.py", replacement="VALUE = (\n",
                       test_files={"plain_check.py": plain}, break_file="app.py",
                       anchor="VALUE = 1")
        got = _settle_claims(repo, reviews, review, head, [claim])
        result = got["results"][0]
        T.check("dispute rc contract: an unparsable Python break is unsettled",
                result["outcome"] == "unsettled" and "syntax" in result["why"], result)
        T.check("dispute rc contract: the plain Python test is not run after its break",
                runs.is_file() and len(runs.read_text().splitlines()) == 1,
                runs.read_text() if runs.is_file() else "missing")
        T.check("dispute rc contract: the plain Python worktree is removed",
                _only_worktree(repo), _worktrees(repo))

    with tempfile.TemporaryDirectory() as td:
        runs = Path(td) / "shell-runs.log"
        tracked = {"probe.sh": f"#!/bin/sh\nprintf 'run\\n' >> '{runs}'\nexit 0\n"}
        repo, head, reviews, review = _direct_claim_world(td, [finding], tracked=tracked)
        claim = _claim(finding, "sh probe.sh", replacement="if (", break_file="probe.sh",
                       anchor="exit 0")
        got = _settle_claims(repo, reviews, review, head, [claim])
        result = got["results"][0]
        T.check("dispute rc contract: a shell break refused by bash -n is unsettled",
                result["outcome"] == "unsettled" and "bash -n" in result["why"], result)
        T.check("dispute rc contract: the shell test is not run after its break",
                runs.is_file() and len(runs.read_text().splitlines()) == 1,
                runs.read_text() if runs.is_file() else "missing")

    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        test_files = {"test_dispute.sh": "#!/bin/sh\ngrep -q '^good$' app.txt\n"}
        claim = _write_dispute(Path(env["CAP_LADDER_REVIEWS"]), "o/r", 1479, head,
                               "ASK-7789", review,
                               [_claim(finding, "sh test_dispute.sh", test_files=test_files)])
        got = _settle_direct(repo, Path(env["CAP_LADDER_REVIEWS"]), claim)
        result = got["results"][0]
        T.check("dispute rc contract: exit 1 with the break still strikes",
                result["outcome"] == "false" and "then 1" in result["why"]
                and len([r for r in _work_rounds(env) if r.get("struck")]) == 1,
                (result, _work_rounds(env)))
        T.check("dispute rc contract: the strike worktree is removed",
                _only_worktree(repo), _worktrees(repo))


def case_dispute_read_is_charged_before_it_starts() -> None:
    """PR 1508: the fresh read gives its turn away; the next ticket must see it in --limit."""
    finding = "major|app.txt|1|synthetic false finding"
    with tempfile.TemporaryDirectory() as td:
        env, _repo, head, review = _dispute_world(td, [finding])
        add_issue(env, "ASK-7790")
        gh = Path(env["W"]) / "gh-world.json"
        prs = json.loads(gh.read_text())
        prs["o/r"].append({**prs["o/r"][0], "number": 1480, "headRefName": "sana/ask-7790-beside",
                           "headRefOid": "7" * 40, "title": "ASK-7790 beside"})
        gh.write_text(json.dumps(prs))
        T.led(env, "record-capout", "ASK-7790", "beside the dispute")
        slow = Path(td) / "slow-reviewer.sh"
        slow.write_text(f'sleep 3\nexec {env["CAP_LADDER_REVIEWER"]} "$@"\n')
        env.update({"CAP_TEST_UNREAD": "1", "CAP_LADDER_REVIEWER": f"bash {slow}", "CAP_LADDER_ROOM": "echo 9",
                    "CAP_LADDER_READ_LOAD": "100000", "CAP_LADDER_READ_DISK_GB": "0"})
        _write_dispute(Path(env["CAP_LADDER_REVIEWS"]), "o/r", 1479, head, "ASK-7789", review,
                       [_claim(finding, "sh test_dispute.sh",
                               test_files={"test_dispute.sh": "#!/bin/sh\ngrep -q '^good$' app.txt\n"})])
        out = T.ladder(env, "--apply", "--limit", "1")
        read = [r["argv"][0] for r in T.log(env, "reviewer")]
        T.check("dispute false, --limit 1: the ticket beside its fresh read waits for the next run",
                read == ["1479"] and "ASK-7790: over the limit of 1" in out, (read, out[-900:]))


def case_dispute_fresh_worktree_per_claim() -> None:
    """One claim's break and test files never sit in the next claim's tree."""
    first = "major|app.txt|1|synthetic first finding"
    second = "major|app.txt|2|synthetic second finding"
    green = {"one.sh": "#!/bin/sh\ngrep -q '^good$' app.txt\n"}
    with tempfile.TemporaryDirectory() as td:
        repo, head, reviews, review = _direct_claim_world(td, [first, second])
        got = _settle_claims(repo, reviews, review, head, [
            _claim(first, "sh one.sh", test_files=green),
            _claim(second, "sh two.sh", test_files={"two.sh": green["one.sh"]})])
        T.check("two false claims in one file are each tested on a clean head",
                [r["outcome"] for r in got["results"]] == ["false", "false"], got)
        T.check("two false claims leave no worktree behind",
                _only_worktree(repo), _worktrees(repo))
    with tempfile.TemporaryDirectory() as td:
        repo, head, reviews, review = _direct_claim_world(td, [first, second])
        got = _settle_claims(repo, reviews, review, head, [
            _claim(first, "sh one.sh", test_files=green),
            _claim(second, "grep -q '^bad$' app.txt")])
        T.check("a false claim then a true claim ends false, true",
                [r["outcome"] for r in got["results"]] == ["false", "true"], got)
        T.check("false then true leaves no worktree behind",
                _only_worktree(repo), _worktrees(repo))


def case_dispute_break_must_change_code() -> None:
    """A break may not aim at the claim's test input or a test path."""
    finding = "major|app.txt|1|synthetic false finding"
    why = "the break must change the code under review, not a test"

    def result_for(td, claim):
        repo, head, reviews, review = _direct_claim_world(td, [finding])
        got = _settle_claims(repo, reviews, review, head, [claim])
        return repo, got["results"][0]

    with tempfile.TemporaryDirectory() as td:
        repo, head = _dispute_repo(td)
        reviews = Path(td) / "reviews"
        reviews.mkdir()
        review = reviews / "review.md"
        review.write_text(_finding_block([finding]))
        claim = _claim(finding, "sh helper.sh", test_files={"helper.sh": "#!/bin/sh\nexit 0\n"},
                       break_file="helper.sh", anchor="exit 0", replacement="exit 1")
        got = _settle_claims(repo, reviews, review, head, [claim])
        result = got["results"][0]
        T.check("a break aimed at a file the claim itself writes is refused",
                result["outcome"] == "unsettled" and result["why"] == why, result)

    with tempfile.TemporaryDirectory() as td:
        repo, head = _dispute_repo(td)
        reviews = Path(td) / "reviews"
        reviews.mkdir()
        review = reviews / "review.md"
        review.write_text(_finding_block([finding]))
        script = ("#!/bin/sh\nif [ ! -f generated.txt ]; then printf 'good\\n' > generated.txt; fi\n"
                  "grep -q '^good$' generated.txt\n")
        claim = _claim(finding, "sh test_dispute.sh", test_files={"test_dispute.sh": script},
                       break_file="generated.txt", anchor="good", replacement="bad")
        got = _settle_claims(repo, reviews, review, head, [claim])
        result = got["results"][0]
        T.check("a break aimed at a file not tracked at the head is refused",
                result["outcome"] == "unsettled" and result["why"] == why, result)

    for rel in ("test/probe.sh", "tests/probe.sh", "fixtures/probe.sh",
                "test_probe.sh", "test-probe.sh", "probe_test.py"):
        with tempfile.TemporaryDirectory() as td:
            repo, head, reviews, review = _direct_claim_world(
                td, [finding], tracked={rel: "exit 0\n"})
            claim = _claim(finding, f"sh {rel}", break_file=rel,
                           anchor="exit 0", replacement="exit 1")
            got = _settle_claims(repo, reviews, review, head, [claim])
            result = got["results"][0]
            T.check(f"a break aimed at the test path {rel} is refused",
                    result["outcome"] == "unsettled" and result["why"] == why, result)
            T.check(f"the {rel} worktree is removed",
                    _only_worktree(repo), _worktrees(repo))


def case_dispute_without_a_test() -> None:
    """An evidence-only dispute flag is judged once, then cleared, no rung."""
    finding = "major|app.txt|1|synthetic evidence-only dispute"
    for other_head_file in (False, True):
        with tempfile.TemporaryDirectory() as td:
            env, repo, head, review = _dispute_world(td, [finding])
            use_judge_reviewer(env, td, "lands")
            if other_head_file:
                _write_dispute(Path(env["CAP_LADDER_REVIEWS"]), "o/r", 1479,
                               "b" * 40, "ASK-7789", review, [])
            flag = f"disputed_{head[:12]}_evidence"
            T.led(env, "claim-flag", "ASK-7789", flag)
            dry = T.ladder(env)
            T.check("evidence-only dispute: dry says Opus with tools would judge it once",
                    "Opus with tools" in dry and "evidence-only" in dry and "no rung" in dry,
                    dry)
            out = T.ladder(env, "--apply")
            rv = T.log(env, "reviewer")
            row = state_row(env, "ASK-7789")
            key = f"{head}:{flag}"
            T.check("evidence-only dispute: the judge key is recorded before review",
                    key in (row.get("disputes") or {}), row)
            T.check("evidence-only dispute: one full Opus with tools review, no rung",
                    len(rv) == 1 and "--full" in rv[0]["argv"]
                    and rv[0].get("route_seat") == "claude"
                    and row.get("rung") == 0 and not row.get("history"), (out, rv, row))
            T.check("evidence-only dispute: the flag is cleared",
                    flag not in T.ledger_row(env, "ASK-7789"),
                    T.ledger_row(env, "ASK-7789"))
            before = len(T.log(env, "reviewer"))
            out2 = T.ladder(env, "--apply")
            T.check("evidence-only dispute: the second run starts no review",
                    len(T.log(env, "reviewer")) == before,
                    (out2, T.log(env, "reviewer")))
            T.check("evidence-only dispute: no worktree is left",
                    _only_worktree(repo), _worktrees(repo))


def case_judge_waits_for_a_counted_round() -> None:
    """A judge that leaves no counted round has not landed."""
    finding = "major|app.txt|1|synthetic evidence-only dispute"
    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        use_judge_reviewer(env, td, "exit1")
        flag = f"disputed_{head[:12]}_evidence"
        T.led(env, "claim-flag", "ASK-7789", flag)
        out1 = T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        T.check("judge outage: the first run spends no rung and keeps the worker flag",
                len(T.log(env, "reviewer")) == 1 and flag in T.ledger_row(env, "ASK-7789")
                and row.get("rung") == 0 and not row.get("history") and "no rung" in out1,
                (out1, row, T.ledger_row(env, "ASK-7789")))
        T.check("judge outage: the report carries a red judge row",
                any(r.get("issue") == "ASK-7789" and r.get("red") and r.get("decision") == "JUDGE"
                    for r in report_rows(env)), report_rows(env))

        judge_mode(td, "no-row")
        out2 = T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        T.check("judge with no round recorded: the next run starts the judge again, still no rung",
                len(T.log(env, "reviewer")) == 2 and flag in T.ledger_row(env, "ASK-7789")
                and row.get("rung") == 0 and not row.get("history") and "no rung" in out2,
                (out2, row, T.ledger_row(env, "ASK-7789")))
        T.check("judge with no round recorded: one raise only for the entry",
                T.raised_prs(env) == [1479], T.raised_prs(env))
        dry = T.ladder(env)
        T.check("judge with no round recorded: dry says it would retry the judge, no rung",
                "would retry the Opus judge" in dry and "no rung" in dry, dry)

        judge_mode(td, "lands")
        out3 = T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        entry = next(iter((row.get("disputes") or {}).values()))
        T.check("judge lands: the flag is cleared and the key is final",
                len(T.log(env, "reviewer")) == 3 and flag not in T.ledger_row(env, "ASK-7789")
                and (entry.get("judge") or {}).get("finished_at") and "no rung" in out3,
                (out3, row, T.ledger_row(env, "ASK-7789")))
        T.check("judge lands: the entry records the one raise",
                T.raised_prs(env) == [1479] and entry.get("raised") is True
                and bool(entry.get("raise_at")), (T.raised_prs(env), entry))
        before = len(T.log(env, "reviewer"))
        T.ladder(env, "--apply")
        T.check("judge lands: the next run starts no judge", len(T.log(env, "reviewer")) == before,
                T.log(env, "reviewer"))


def case_judge_tries_are_capped() -> None:
    """A judge that never lands gets DELTA_TRIES starts, then the normal rung."""
    finding = "major|app.txt|1|synthetic judge cap"
    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        use_judge_reviewer(env, td, "exit1")
        flag = f"disputed_{head[:12]}_evidence"
        T.led(env, "claim-flag", "ASK-7789", flag)
        notes = []
        for _ in range(12):
            T.ladder(env, "--apply")
            notes.extend(str(r.get("note") or "") for r in report_rows(env)
                         if r.get("decision") == "JUDGE"
                         and "did not land after" in str(r.get("note") or ""))
        row = state_row(env, "ASK-7789")
        entry = next(iter((row.get("disputes") or {}).values()))
        T.check("judge cap: twelve runs start exactly DELTA_TRIES reviews",
                len(T.log(env, "reviewer")) == 3, T.log(env, "reviewer"))
        T.check("judge cap: the entry records the three starts",
                entry.get("judge_tries") == 3, entry)
        T.check("judge cap: the flag stays after the judge is spent",
                flag in T.ledger_row(env, "ASK-7789"), T.ledger_row(env, "ASK-7789"))
        T.check("judge cap: one red row says the judge did not land after three tries",
                len(notes) == 1 and "after 3 tries" in notes[0], notes)
        T.check("judge cap: the normal rung is taken after the judge is spent",
                any(h.get("rung") == 1 for h in row.get("history") or []),
                (row, T.log(env, "fable")))
        T.check("judge cap: the worktree is removed",
                _only_worktree(repo), _worktrees(repo))

    spec = importlib.util.spec_from_file_location("cap_ladder_judge_spent", T.LADDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod._judge_landed = lambda *args, **kwargs: False
    started = []
    mod.raise_one_round = lambda *args, **kwargs: started.append("raise")
    mod.review_successor = lambda *args, **kwargs: started.append("review") or "ran"
    entry = {"judge": {"at": "2026-11-09T04:40:00+00:00", "started_epoch": 1},
             "judge_tries": 3}
    report = []
    out = mod._judge_entry("ASK-1", {"number": 10}, "o/r", {}, True, [], report,
                           None, "a" * 40, entry, evidence=True)
    T.check("judge cap: an entry with DELTA_TRIES already spent starts and raises nothing",
            out == "" and not started and entry.get("judge_tries") == 3
            and any(r.get("decision") == "JUDGE" and r.get("red")
                    and "after 3 tries" in str(r.get("note")) for r in report),
            (out, started, entry, report))

    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        use_judge_reviewer(env, td, "exit1")
        flag = f"disputed_{head[:12]}_evidence"
        T.led(env, "claim-flag", "ASK-7789", flag)
        T.ladder(env, "--apply")
        judge_mode(td, "lands")
        out = T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        entry = next(iter((row.get("disputes") or {}).values()))
        T.check("judge cap: a judge that lands on try 2 settles the entry",
                len(T.log(env, "reviewer")) == 2 and entry.get("judge_tries") == 2
                and bool((entry.get("judge") or {}).get("finished_at"))
                and flag not in T.ledger_row(env, "ASK-7789"), (out, row, T.ledger_row(env, "ASK-7789")))
        T.check("judge cap: landing on try 2 spends no rung",
                row.get("rung") == 0 and not row.get("history") and "no rung" in out,
                (out, row))


def case_unsettled_claim_retries_only_the_judge() -> None:
    """The settler runs once; only the judge retries on the next run."""
    finding = "major|app.txt|1|synthetic unsettled claim"
    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        runs = Path(td) / "claim-runs.log"
        test_files = {"test_dispute.sh": f"#!/bin/sh\necho run >> '{runs}'\nexit 127\n"}
        flag = f"disputed_{head[:12]}_unsettled"
        T.led(env, "claim-flag", "ASK-7789", flag)
        _write_dispute(Path(env["CAP_LADDER_REVIEWS"]), "o/r", 1479, head, "ASK-7789",
                       review, [_claim(finding, "sh test_dispute.sh", test_files=test_files)])
        use_judge_reviewer(env, td, "exit1")
        out1 = T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        T.check("unsettled claim: the first judge failure spends no rung and keeps the flag",
                len(T.log(env, "reviewer")) == 1 and flag in T.ledger_row(env, "ASK-7789")
                and row.get("rung") == 0 and not row.get("history") and "no rung" in out1,
                (out1, row, T.ledger_row(env, "ASK-7789")))
        T.check("unsettled claim: the claim test ran once",
                runs.is_file() and len(runs.read_text().splitlines()) == 1,
                runs.read_text() if runs.is_file() else "missing")

        judge_mode(td, "no-row")
        out2 = T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        T.check("unsettled claim: the retry is the judge only, no second settlement, no rung",
                len(T.log(env, "reviewer")) == 2 and flag in T.ledger_row(env, "ASK-7789")
                and row.get("rung") == 0 and not row.get("history") and "no rung" in out2
                and len(runs.read_text().splitlines()) == 1,
                (out2, row, T.ledger_row(env, "ASK-7789")))
        T.check("unsettled claim: the judge did not land is recorded on the entry",
                any("judge did not land" in str((e.get("judge") or {}).get("review"))
                    for e in (row.get("disputes") or {}).values()), row)

        judge_mode(td, "lands")
        T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        T.check("unsettled claim: a landed judge clears the flag",
                len(T.log(env, "reviewer")) == 3 and flag not in T.ledger_row(env, "ASK-7789"),
                (row, T.ledger_row(env, "ASK-7789")))
        T.check("unsettled claim: the claim test still ran only once",
                len(runs.read_text().splitlines()) == 1, runs.read_text())
        before = len(T.log(env, "reviewer"))
        T.ladder(env, "--apply")
        T.check("unsettled claim: the next run starts no judge", len(T.log(env, "reviewer")) == before,
                T.log(env, "reviewer"))


def case_one_landed_judge_per_head_evidence() -> None:
    """A new dispute of the judge's review at the same head starts no second judge."""
    finding = "major|app.txt|1|synthetic second evidence dispute"
    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        use_judge_reviewer(env, td, "lands")
        first = f"disputed_{head[:12]}_evidence"
        T.led(env, "claim-flag", "ASK-7789", first)
        T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        T.check("one judge per head: the first judge landed",
                any((e.get("judge") or {}).get("finished_at")
                    for e in (row.get("disputes") or {}).values()), row)
        second = f"disputed_{head[:12]}_new_review"
        T.led(env, "claim-flag", "ASK-7789", second)
        out = T.ladder(env, "--apply")
        rv = T.log(env, "reviewer")
        row = state_row(env, "ASK-7789")
        T.check("one judge per head: a new evidence flag starts no second judge",
                len(rv) == 1, (out, rv))
        T.check("one judge per head: the new flag is cleared and the ladder reaches rung 1",
                second not in T.ledger_row(env, "ASK-7789")
                and row.get("rung") == 1 and bool(row.get("history")),
                (out, row, T.ledger_row(env, "ASK-7789")))


def case_one_landed_judge_per_head_claim() -> None:
    """An unsettled claim at a judged head runs its test, then starts no second judge."""
    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, ["major|app.txt|1|synthetic judge round"])
        use_judge_reviewer(env, td, "lands")
        first = f"disputed_{head[:12]}_evidence"
        T.led(env, "claim-flag", "ASK-7789", first)
        T.ladder(env, "--apply")
        before = len(T.log(env, "reviewer"))
        runs = Path(td) / "claim-runs.log"
        test_files = {"test_dispute.sh": f"#!/bin/sh\necho run >> '{runs}'\nexit 127\n"}
        flag = f"disputed_{head[:12]}_claim_after_judge"
        T.led(env, "claim-flag", "ASK-7789", flag)
        judge_review = Path(env["CAP_LADDER_REVIEWS"]) / _work_rounds(env)[-1]["review"]
        _write_dispute(Path(env["CAP_LADDER_REVIEWS"]), "o/r", 1479, head, "ASK-7789",
                       judge_review, [_claim("major|app.txt|1|synthetic judge round",
                                             "sh test_dispute.sh", test_files=test_files)])
        out = T.ladder(env, "--apply")
        T.check("one judge per head claim: its test still runs once",
                runs.is_file() and len(runs.read_text().splitlines()) == 1,
                runs.read_text() if runs.is_file() else "missing")
        T.check("one judge per head claim: no second judge starts and the flag is cleared",
                len(T.log(env, "reviewer")) == before
                and flag not in T.ledger_row(env, "ASK-7789"),
                (out, T.log(env, "reviewer"), T.ledger_row(env, "ASK-7789")))
        T.check("one judge per head claim: the line says Opus judged this head and the finding stays",
                "Opus already judged this head" in out and "the finding stays" in out, out)


def case_new_head_starts_its_own_judge() -> None:
    """The same head guard never blocks the first judge at a new head."""
    finding = "major|app.txt|1|synthetic new head dispute"
    with tempfile.TemporaryDirectory() as td:
        env, repo, head, review = _dispute_world(td, [finding])
        use_judge_reviewer(env, td, "lands")
        old_flag = f"disputed_{head[:12]}_evidence"
        T.led(env, "claim-flag", "ASK-7789", old_flag)
        T.ladder(env, "--apply")
        before = len(T.log(env, "reviewer"))
        new_head = "b" * 40 if head != "b" * 40 else "c" * 40
        world = json.loads((Path(env["W"]) / "gh-world.json").read_text())
        pr = next(p for p in world["o/r"] if int(p["number"]) == 1479)
        pr["headRefOid"] = new_head
        world["branch_heads"] = {pr["headRefName"]: new_head}
        (Path(env["W"]) / "gh-world.json").write_text(json.dumps(world))
        flag = f"disputed_{new_head[:12]}_evidence"
        T.led(env, "claim-flag", "ASK-7789", flag)
        out = T.ladder(env, "--apply")
        row = state_row(env, "ASK-7789")
        T.check("new head: the judge starts for it",
                len(T.log(env, "reviewer")) == before + 1
                and any(e.get("head") == new_head and (e.get("judge") or {}).get("finished_at")
                        for e in (row.get("disputes") or {}).values()),
                (out, T.log(env, "reviewer"), row))


def case_live_head_guard_before_close() -> None:
    """The close guard reads the PR's head now, not the head listed before the RCA."""
    for label, fails in (("a new unread live head", False), ("a gh failure", True)):
        td, env = T.decision_world([T.CLOSE_ANSWER])
        try:
            wpath = Path(env["W"]) / "gh-world.json"
            world = json.loads(wpath.read_text())
            listed = next(p for p in world["o/r"] if int(p["number"]) == 10)["headRefOid"]
            if fails:
                world["head_view_fails"] = True
                want = "the head of PR #10 could not be read"
            else:
                live = "d" * 40
                if live == listed:
                    live = "e" * 40
                world["live_heads"] = {"10": live}
                env["CAP_TEST_UNREAD"] = "1"
                want = f"{live[:10]} was read by no reviewer with tools, so no closing step this once"
            wpath.write_text(json.dumps(world))
            out = T.ladder(env, "--apply")
            after = json.loads(wpath.read_text())
            state = next(p for p in after["o/r"] if int(p["number"]) == 10)
            canceled = any(x.get("op") == "state" and x.get("type") == "canceled"
                           for x in T.writes(env))
            T.check(f"live head guard: {label} closes nothing, cancels nothing, and says so",
                    state.get("state") == "OPEN" and not canceled and want in out
                    and not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh")),
                    (out, state, T.writes(env), T.log(env, "gh")))
        finally:
            td.cleanup()


def case_dispute_timeout_and_call_site() -> None:
    """The settle timeout scales per claim, and only main() calls it."""
    spec = importlib.util.spec_from_file_location("cap_ladder_dispute_timeout", T.LADDER)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    seen = []
    with tempfile.TemporaryDirectory() as td:
        claim_path = Path(td) / "claim.json"
        m._dispute_file = lambda slug, number: claim_path
        m._save_dispute_row = lambda *args, **kwargs: None

        def fake_run(argv, timeout=0, **kwargs):
            if any("review_dispute.py" in str(part) for part in argv):
                seen.append((len(current_claims), timeout))
                return 0, json.dumps({"results": [{"outcome": "true", "why": "synthetic"}
                                                   for _ in current_claims]})
            return 0, ""

        m.run = fake_run
        for current_claims in ([], [{}], [{}, {}], [{}, {}, {}]):
            claim_path.write_text(json.dumps({"head": "a" * 40, "slug": "o/r",
                                              "pr": 1479, "claims": current_claims}))
            m.settle_dispute("ASK-7789", {"number": 1479, "headRefOid": "a" * 40},
                             "o/r", {}, True, [], [], None)
    T.check("settle timeout is 650 seconds per claim plus 150, at least one claim",
            [timeout for _count, timeout in seen] == [800, 800, 1450, 2100], seen)

    tree = ast.parse(T.LADDER.read_text())

    def settle_calls(fn_name: str) -> int:
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == fn_name:
                return sum(1 for child in ast.walk(node)
                           if isinstance(child, ast.Call)
                           and isinstance(child.func, ast.Name)
                           and child.func.id == "settle_dispute")
        return 0

    T.check("settle_dispute is called from main() only",
            settle_calls("main") == 1 and settle_calls("climb") == 0,
            (settle_calls("main"), settle_calls("climb")))
    T.check("review_dispute.py ends with a newline",
            REVIEW_DISPUTE.read_bytes().endswith(b"\n"), REVIEW_DISPUTE.read_bytes()[-10:])


def case_dispute_histories() -> None:
    """The recorded histories: rounds 4 and 5 false, round 6 true, count 4."""
    with tempfile.TemporaryDirectory() as td:
        repo, head = _dispute_repo(td)
        reviews = Path(td) / "reviews"
        reviews.mkdir()
        slug, issue, branch, pr = "o/r", "ASK-7789", "sana/ask-7789-one-decision", 1479
        items = []
        for n in range(1, 7):
            finding = f"major|FILE.txt|{n}|synthetic ASK-7789 round {n}"
            review = reviews / f"ask-7789-round-{n}.md"
            review.write_text(_finding_block([finding]))
            items.append((n, finding, review))
        rows = [{"slug": slug, "pr": pr, "issue": issue, "branch": branch,
                 "review": review.name, "head": head, "seat": "claude-opus-4-6"}
                for _n, _f, review in items]
        (reviews / ".work-rounds.jsonl").write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows))
        rr_spec = importlib.util.spec_from_file_location("rr_hist", T.SCRIPTS / "review-rounds.py")
        rr = importlib.util.module_from_spec(rr_spec)
        rr_spec.loader.exec_module(rr)

        def count() -> int:
            return rr.count(str(reviews), slug, issue, branch)

        T.check("dispute history: six Opus rounds start at six", count() == 6, count())
        for n in (4, 5):
            finding, review = items[n - 1][1], items[n - 1][2]
            claim = reviews / f"dispute-round-{n}.json"
            claim.write_text(json.dumps({"head": head, "pr": pr, "slug": slug, "issue": issue,
                                         "review": str(review), "claims": [
                                             _claim(finding, "sh test_dispute.sh",
                                                    test_files={"test_dispute.sh":
                                                                "#!/bin/sh\ngrep -q '^good$' app.txt\n"})]}))
            got = _settle_direct(repo, reviews, claim)
            T.check(f"dispute history: round {n} is false on its own input",
                    [r["outcome"] for r in got["results"]] == ["false"], got)
            T.check(f"dispute history: round {n} worktree is removed",
                    _only_worktree(repo), _worktrees(repo))
        T.check("dispute history: rounds 4 and 5 struck leave four counted rounds", count() == 4, count())
        n = 6
        finding, review = items[n - 1][1], items[n - 1][2]
        claim = reviews / f"dispute-round-{n}.json"
        claim.write_text(json.dumps({"head": head, "pr": pr, "slug": slug, "issue": issue,
                                     "review": str(review), "claims": [
                                         _claim(finding, "grep -q '^bad$' app.txt")]}))
        got = _settle_direct(repo, reviews, claim)
        T.check("dispute history: round 6 is true and stays open",
                [r["outcome"] for r in got["results"]] == ["true"] and count() == 4
                and bool(rr.open_blocking(str(reviews), slug, str(review))), (got, count()))

    for label, slug, pr, issue, branch in (
            ("chief PR 804 round 1", "assafkip/ask-ai-chief", 804, "ASK-804", "sana/ask-804-chief"),
            ("kipi-system PR 1429 round 3", "assafkip/kipi-system", 1429, "ASK-1429",
             "sana/ask-1429-round-three")):
        with tempfile.TemporaryDirectory() as td:
            repo, head = _dispute_repo(td)
            reviews = Path(td) / "reviews"
            reviews.mkdir()
            finding = f"major|FILE.txt|1|synthetic finding {label}"
            review = reviews / f"synthetic-{pr}.md"
            review.write_text(_finding_block([finding]))
            row = {"slug": slug, "pr": pr, "issue": issue, "branch": branch,
                   "review": review.name, "head": head, "seat": "claude-opus-4-6"}
            (reviews / ".work-rounds.jsonl").write_text(json.dumps(row, sort_keys=True) + "\n")
            claim = reviews / "claim.json"
            claim.write_text(json.dumps({"head": head, "pr": pr, "slug": slug, "issue": issue,
                                         "review": str(review), "claims": [
                                             _claim(finding, "sh test_dispute.sh",
                                                    test_files={"test_dispute.sh":
                                                                "#!/bin/sh\ngrep -q '^good$' app.txt\n"})]}))
            got = _settle_direct(repo, reviews, claim)
            rr_spec = importlib.util.spec_from_file_location("rr_extra", T.SCRIPTS / "review-rounds.py")
            rr = importlib.util.module_from_spec(rr_spec)
            rr_spec.loader.exec_module(rr)
            T.check(f"dispute history: {label} ends struck and the round is given back",
                    [r["outcome"] for r in got["results"]] == ["false"]
                    and rr.count(str(reviews), slug, issue, branch) == 0
                    and not rr.open_blocking(str(reviews), slug, str(review)), (got,))
            T.check(f"dispute history: {label} worktree is removed",
                    _only_worktree(repo), _worktrees(repo))


def cap_world(td: str, specs: list) -> dict:
    """Capped PRs, all unread unless the test writes a read row. specs: (issue, pr, head, state)."""
    env = world(td)
    env["CAP_TEST_UNREAD"] = "1"
    prs = []
    branches = {}
    heads = {}
    for issue, number, head, ticket_state in specs:
        add_issue(env, issue)
        if ticket_state != "started":
            T.edit_ticket(env, issue, state_type=ticket_state)
        branch = f"sana/{issue.lower()}"
        prs.append({"number": number, "headRefName": branch, "headRefOid": head,
                    "title": f"work ({issue})", "baseRefName": "main",
                    "url": f"https://github.com/o/r/pull/{number}", "state": "OPEN"})
        branches[branch] = 2
        heads[branch] = head
        T.led(env, "record-capout", issue, "capped")
    T.world(env, **{"o/r": prs, "branches": branches, "branch_heads": heads})
    return env


def case_limit_shares_climbs_and_reviews() -> None:
    """The run's limit is one budget: unread-head reviews and climbs together."""
    specs = [(f"ASK-{100 + i}", 100 + i, f"{i + 1:040x}", "started") for i in range(5)]
    with tempfile.TemporaryDirectory() as td:
        env = cap_world(td, specs)
        out = T.ladder(env, "--apply", "--limit", "2")
        rv = T.log(env, "reviewer")
        over = [line for line in out.splitlines() if "over the limit of 2" in line]
        T.check("limit: five unread heads at --limit 2 start exactly two reviews and hold three",
                len(rv) == 2 and len(over) == 3
                and all("its review runs at the next run" in line for line in over), (out, rv))
        T.check("limit: a held review writes no state and starts no climb",
                not any(state_row(env, issue).get("head_reviews") for issue, _n, _h, _s in specs[2:])
                and not T.log(env, "fable"), (out, rv))
    with tempfile.TemporaryDirectory() as td:
        specs2 = [("ASK-111", 111, "a" * 40, "started"),
                  ("ASK-112", 112, "b" * 40, "started"),
                  ("ASK-113", 113, "c" * 40, "started")]
        env = cap_world(td, specs2)
        for _issue, _number, head, _state in specs2[1:]:
            T.mark_read(env, "o/r", head)
        out = T.ladder(env, "--apply", "--limit", "2")
        rv = T.log(env, "reviewer")
        over = [line for line in out.splitlines() if "over the limit of 2" in line]
        T.check("limit: one review and one climb use the two slots, the third waits",
                len(rv) == 1 and len(over) == 1 and "climbed" in out
                and not state_row(env, "ASK-113").get("head_reviews"), (out, rv))


def case_over_limit_dispute_dry_writes_nothing() -> None:
    """A dispute seen with apply=False leaves no row, raise or settlement behind."""
    specs = [("ASK-401", 401, "1" * 40, "started"),
             ("ASK-402", 402, "2" * 40, "started"),
             ("ASK-403", 403, "3" * 40, "started")]
    with tempfile.TemporaryDirectory() as td:
        env = cap_world(td, specs)
        (Path(env["CAP_LADDER_REVIEWS"]) / "o_r__pr-402.dispute.json").write_text(
            json.dumps({"head": specs[1][2], "claims": [{}]}))
        out = T.ladder(env, "--apply", "--limit", "1")
        state = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        raises = Path(env["CAP_LADDER_STATE"]).parent / "raises.jsonl"
        raised = [json.loads(line).get("pr") for line in raises.read_text().splitlines()
                  if line.strip()] if raises.exists() else []
        T.check("limit: an over-limit dispute is only read, it writes no state or raise",
                len(T.log(env, "reviewer")) == 1 and "ASK-402" not in state
                and "ASK-403" not in state and 402 not in raised and 403 not in raised
                and out.count("over the limit of 1") == 2, (out, state, raised))


def case_dead_ticket_order() -> None:
    """A dead ticket's PR closes with no review, and the comment says when nobody read the head."""
    def comments(gh: list) -> str:
        return " ".join(" ".join(c) for c in gh if c[:2] == ["pr", "close"])

    head = "f" * 40
    with tempfile.TemporaryDirectory() as td:
        env = cap_world(td, [("ASK-301", 301, head, "canceled")])
        T.world(env, contents={f"{head}:q-system/a.py": "s1", "main:q-system/a.py": "s1"})
        out = T.ladder(env, "--apply", "--limit", "2")
        gh = T.log(env, "gh")
        T.check("dead ticket, superseded, unread head: closed, no reviewer starts",
                any(c[:3] == ["pr", "close", "301"] for c in gh)
                and not T.log(env, "reviewer"), (out, gh))
    with tempfile.TemporaryDirectory() as td:
        env = cap_world(td, [("ASK-302", 302, head, "canceled")])
        T.world(env, contents={f"{head}:q-system/a.py": "s1", "main:q-system/a.py": "s1"},
                live_heads={"302": "b" * 40}, branch_heads={"sana/ask-302": "b" * 40})
        out = T.ladder(env, "--apply", "--limit", "2")
        gh = T.log(env, "gh")
        # The facts come from the live head now (ASK-3829): the moved head is not proven to be
        # on main, so it closes as a killed ticket's work, not as superseded.
        rv = T.log(env, "reviewer")
        T.check("dead ticket, live head moved: closed as canceled, the comment names the unread head and the branch",
                "is canceled in Linear" in comments(gh) and "superseded" not in comments(gh)
                and f"No reviewer with tools has read this head, {'b' * 40}; branch sana/ask-302 keeps its commits."
                in comments(gh) and not rv, (out, gh, rv))
    with tempfile.TemporaryDirectory() as td:
        env = cap_world(td, [("ASK-303", 303, head, "canceled")])
        T.world(env, contents={f"{head}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
        out = T.ladder(env, "--apply", "--limit", "2")
        gh = T.log(env, "gh")
        T.check("dead ticket, not superseded, unread head: closed with no review, the comment says it was not read",
                not T.log(env, "reviewer") and f"has read this head, {head}; branch sana/ask-303" in comments(gh),
                (out, gh))
    with tempfile.TemporaryDirectory() as td:
        env = cap_world(td, [("ASK-305", 305, head, "canceled")])
        T.mark_read(env, "o/r", head)
        T.world(env, contents={f"{head}:q-system/a.py": "s1", "main:q-system/a.py": "s0"})
        T.ladder(env, "--apply", "--limit", "2")
        gh = T.log(env, "gh")
        T.check("dead ticket, read head: the comment claims nothing about an unread head",
                comments(gh) and "No reviewer with tools" not in comments(gh), gh)


def case_approved_head_no_review() -> None:
    head = "0" * 40
    with tempfile.TemporaryDirectory() as td:
        env = world(td)
        env["CAP_TEST_UNREAD"] = "1"
        add_issue(env, "ASK-304")
        T.world(env, **{"o/r": [dict(pr_row(304, "sana/ask-304", "work (ASK-304)"), headRefOid=head,
                                      statusCheckRollup=GREEN, mergeable="MERGEABLE", isDraft=False,
                                      autoMergeRequest={"mergeMethod": "SQUASH"})]})
        record(env, 304, 2, "APPROVE", head)
        T.led(env, "record-capout", "ASK-304", "capped")
        out = T.ladder(env, "--apply", "--limit", "2")
        T.check("approved head: waits on GitHub before any review and starts none",
                "waits on GitHub" in out and not T.log(env, "reviewer"), (out, T.log(env, "reviewer")))


def main() -> int:
    # `--part K/N` runs every Nth case from the Kth, so N runs side by side cover the
    # whole list once. No argument runs all of them, which is what CI does.
    part, parts = 1, 1
    if sys.argv[1:]:
        part, parts = (int(x) for x in sys.argv[sys.argv.index("--part") + 1].split("/"))
        assert 1 <= part <= parts, sys.argv
    print("test_cap_ladder_review_caps.py")
    cases = (case_title_mapping, case_last_round, case_title_precedence, case_upper_case_lane, case_approved_head,
                 case_delta_rung, case_owns_title, case_approved_waits_on_ci, case_an_open_order_is_no_wait,
                 case_kept_line_is_read, case_seat_rounds, case_unread_head_before_any_rung,
                  case_no_rung_while_ci_runs, case_rung_is_per_branch_and_restarts_after_merge,
                  case_unread_head_never_lands, case_count_only_asks_matching_rows,
                  case_dispute_settlement, case_dispute_exit_code_contract,
                  case_dispute_read_is_charged_before_it_starts,
                  case_dispute_fresh_worktree_per_claim,
                  case_dispute_break_must_change_code, case_dispute_without_a_test,
                  case_judge_waits_for_a_counted_round,
                  case_judge_tries_are_capped,
                  case_unsettled_claim_retries_only_the_judge,
                  case_one_landed_judge_per_head_evidence,
                  case_one_landed_judge_per_head_claim,
                  case_new_head_starts_its_own_judge,
                  case_live_head_guard_before_close,
                  case_dispute_timeout_and_call_site, case_dispute_histories,
                  case_limit_shares_climbs_and_reviews, case_over_limit_dispute_dry_writes_nothing,
                  case_dead_ticket_order,
                  case_approved_head_no_review)
    ran = cases[part - 1::parts]
    for case in ran:
        case()
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    print(f"cases: {len(ran)} of {len(cases)}")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
