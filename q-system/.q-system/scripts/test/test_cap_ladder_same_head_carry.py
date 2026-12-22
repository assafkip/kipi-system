#!/usr/bin/env python3
"""cap-ladder.py: a successor PR at its predecessor's head carries that head's review state (ASK-7787).

Scar, 2026-12-21: rung 2 closed #1356 and opened #1387 from sana/ask-7323 at the same head
e9e6e3a8. Records are keyed per PR, statuses per sha. #1387 had no record, so review-redrive.py
re-reviewed it, the second seat started again (stamp keyed per PR) and was refused at its cap,
and risk_demote wrote verdict '' where #1356's REQUEST CHANGES had been. #1385 (successor of
#1345 at 61e7a43c) kept "second seat gave no verdict ... cap-ladder.py takes this PR" and no
script took it. The fixtures below are those PRs' real records, home paths shortened.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.
Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("CAP_LADDER_TEST_ROOT") or HERE.parent)
SLUG = "assafkip/kipi-system"
KEY = "assafkip_kipi-system"
H1387 = "e9e6e3a8b4e3c4badac87256a0013e62cb932f4e"
H1385 = "61e7a43cd7d8c3b45efc0870fb86a1ac561d59bb"
H1394 = "798a657623dcf897ca06203449d3e76bd33f7a4a"
TAG = "Ladder-successor: opened by cap-ladder.py"

R1356 = {"pr": 1356, "issue": "ASK-7323", "verdict": "REQUEST CHANGES", "stated": "REQUEST CHANGES",
         "derived": "REQUEST CHANGES", "source": "findings", "engine": "claude",
         "reviewed_by": "bedrock:us.moonshotai.kimi-k3.1", "degraded": False, "invoker": "dispatcher",
         "usable": True, "round": 1, "review": "codex/assafkip_kipi-system__pr-1356-20261221-152515.md",
         "head_sha": H1387, "usable_round": 5, "primary_verdict": "APPROVE",
         "primary_review": "assafkip_kipi-system__pr-1356-20261221-123808.md",
         "verdict_from": "second-seat", "demoted_at": "2026-12-21T23:55:10Z"}
C1356 = {"pr": 1356, "issue": "ASK-7323", "verdict": "REQUEST CHANGES", "engine": "codex",
         "reviewed_by": "claude-opus-5", "degraded": True, "usable": True, "round": 2,
         "review": "codex/assafkip_kipi-system__pr-1356-20261221-152515.md", "head_sha": H1387}
R1387 = {"pr": 1387, "issue": "ASK-7323", "verdict": "", "stated": "", "derived": "", "engine": "claude",
         "reviewed_by": "bedrock:us.moonshotai.kimi-k3.1", "usable": True, "round": 1,
         "review": "assafkip_kipi-system__pr-1387-20261221-160701.md", "head_sha": H1387,
         "usable_round": 6, "primary_verdict": "APPROVE",
         "primary_review": "assafkip_kipi-system__pr-1387-20261221-160701.md",
         "verdict_from": "second-seat", "demoted_at": "2026-12-22T00:10:11Z"}
R1345 = {"pr": 1345, "issue": "ASK-7844", "verdict": "", "stated": "", "derived": "", "engine": "claude",
         "reviewed_by": "bedrock:us.moonshotai.kimi-k3.1", "usable": True, "round": 5,
         "review": "assafkip_kipi-system__pr-1345-20261221-111326.md", "head_sha": H1385,
         "usable_round": 5, "primary_verdict": "APPROVE",
         "primary_review": "assafkip_kipi-system__pr-1345-20261221-111326.md",
         "verdict_from": "second-seat", "demoted_at": "2026-12-21T23:24:59Z"}
C1345 = {"pr": 1345, "verdict": "REQUEST CHANGES", "engine": "codex", "reviewed_by": "claude-opus-5",
         "usable": True, "round": 3, "head_sha": "551af4a60c5c3fcb8f027dc61955065e8f9cad59"}
R1379 = {"pr": 1379, "verdict": "REQUEST CHANGES", "engine": "claude", "usable": True,
         "head_sha": "6567f77925556ceb44f9e991bdb6324ca336bcc5", "primary_verdict": "APPROVE",
         "verdict_from": "second-seat"}
FAILS = []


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
                               "f=os.path.join(d,'gh.fail')\n"
                               "sys.argv[1]=='reviewer' and open(os.path.join(d,'seat.env'),'a').write(os.environ.get('KIPI_ROUTE_SEAT','-')+'\\n')\n"
                               "sys.argv[1]=='reviewer' and open(os.path.join(d,'route.env'),'a').write(os.environ.get('KIPI_RISK_SEAT_ROUTE','-')+'\\n')\n"
                               "if sys.argv[1]=='gh' and os.path.exists(f):\n    os.remove(f); sys.exit(1)\n")
    (t / "reviews/codex").mkdir(parents=True)
    return t


def put(t: Path, rel: str, d: dict) -> None:
    p = t / "reviews" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d))


def rec(t: Path, rel: str) -> dict:
    try:
        return json.loads((t / "reviews" / rel).read_text())
    except OSError:
        return {}


def calls(t: Path) -> list:
    p = t / "calls.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def load():
    spec = importlib.util.spec_from_file_location("cl_carry_%d" % len(FAILS), str(ROOT / "cap-ladder.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def carry(m, old, new, head):
    fn = getattr(m, "carry_same_head", None)
    if fn is None:
        return "NO carry_same_head ON THIS TREE"
    return fn(SLUG, old, new, head, "ASK-7323", [{"slug": SLUG, "path": "/repo"}])


def case_1387() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        put(t, f"{KEY}__pr-1356.verdict.json", R1356)
        put(t, f"codex/{KEY}__pr-1356.verdict.json", C1356)
        put(t, f"{KEY}__pr-1387.verdict.json", R1387)
        (t / f"seat/assafkip/kipi-system__pr-1356.{H1387}").parent.mkdir(parents=True)
        (t / f"seat/assafkip/kipi-system__pr-1356.{H1387}").write_text("")
        out = carry(load(), 1356, 1387, H1387)
        r = rec(t, f"{KEY}__pr-1387.verdict.json")
        check("#1387: #1356's REQUEST CHANGES replaces the no-verdict demotion at the same head",
              r.get("verdict") == "REQUEST CHANGES" and r.get("carried_from") == 1356 and r.get("pr") == 1387, (out, r))
        check("#1387: the second-seat record and its review file move with it",
              rec(t, f"codex/{KEY}__pr-1387.verdict.json").get("review") == C1356["review"], out)
        check("#1387: the one-start stamp moves, so the seat is not started again",
              (t / f"seat/assafkip/kipi-system__pr-1387.{H1387}").exists(), out)
        posts = [c for c in calls(t) if c[:1] == ["gh"] and f"repos/{SLUG}/statuses/{H1387}" in c]
        check("#1387: the gate on the sha says failure, carried from #1356 (redrive reworks it)",
              len(posts) == 1 and "state=failure" in posts[0] and any("carried from #1356" in x for x in posts[0]),
              calls(t))
        again = carry(load(), 1356, 1387, H1387)
        check("#1387: a second run moves nothing and posts nothing", again == "" and len(calls(t)) == 1, again)


def case_post_retry() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        put(t, f"{KEY}__pr-1356.verdict.json", R1356)
        put(t, f"{KEY}__pr-1387.verdict.json", R1387)
        (t / "gh.fail").write_text("")
        first = carry(load(), 1356, 1387, H1387)
        second = carry(load(), 1356, 1387, H1387)
        third = carry(load(), 1356, 1387, H1387)
        posts = [c for c in calls(t) if c[:1] == ["gh"]]
        check("a failed gate POST is retried on the next run, then never again (PR #1396 round 1)",
              "NOT posted" in first and "gate failure posted" in second and third == "" and len(posts) == 2,
              (first, second, third, posts))


def case_1385() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        put(t, f"{KEY}__pr-1345.verdict.json", R1345)
        put(t, f"codex/{KEY}__pr-1345.verdict.json", C1345)
        (t / f"seat/assafkip/kipi-system__pr-1345.{H1385}").parent.mkdir(parents=True)
        (t / f"seat/assafkip/kipi-system__pr-1345.{H1385}").write_text("")
        out = carry(load(), 1345, 1385, H1385)
        r = rec(t, f"{KEY}__pr-1385.verdict.json")
        check("#1385: the held approval is restored at the same sha by the same reviewer",
              r.get("verdict") == "APPROVE" and r.get("head_sha") == H1385 and "verdict_from" not in r, (out, r))
        check("#1385: the older-head second-seat record does not move", not rec(t, f"codex/{KEY}__pr-1385.verdict.json"), out)
        check("#1385: no stamp moves for a seat that never answered",
              not (t / f"seat/assafkip/kipi-system__pr-1385.{H1385}").exists(), out)
        raise_file = t / f"reviews/codex/.round-raise-{KEY}-pr-1385"
        check("#1385: the codex engine gets the ladder's one raise", raise_file.exists(), out)
        runs = [c for c in calls(t) if c[:1] == ["reviewer"]]
        check("#1385: the second seat runs once now, codex engine, posting",
              len(runs) == 1 and "--engine" in runs[0] and "codex" in runs[0] and "--post" in runs[0], calls(t))
        check("#1385: no failure is posted for a hold that is now served",
              not any(c[:1] == ["gh"] for c in calls(t)), calls(t))
        seats = [x for x in (t / "seat.env").read_text().split()] if (t / "seat.env").exists() else []
        check("#1385: the seat is another model's (claude, since the primary was kimi)", seats == ["claude"], seats)
        again = carry(load(), 1345, 1385, H1385)
        check("#1385: the seat never runs twice", again == "" and len([c for c in calls(t) if c[:1] == ["reviewer"]]) == 1,
              (again, calls(t)))


def case_1385_same_model() -> None:
    """Live 2026-12-21 01:28Z: the first build ran #1385's seat with no route, and kimi answered again."""
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        restored = dict(R1345, pr=1385, verdict="APPROVE", stated="APPROVE", derived="APPROVE", carried_from=1345)
        for k in ("verdict_from", "demoted_at"):
            restored.pop(k)
        put(t, f"{KEY}__pr-1345.verdict.json", R1345)
        put(t, f"{KEY}__pr-1385.verdict.json", restored)
        put(t, f"codex/{KEY}__pr-1385.verdict.json",
            {"pr": 1385, "verdict": "APPROVE", "engine": "codex", "usable": True, "head_sha": H1385,
             "reviewed_by": "bedrock:us.moonshotai.kimi-k3.1"})
        out = carry(load(), 1345, 1385, H1385)
        runs = [c for c in calls(t) if c[:1] == ["reviewer"]]
        check("#1385 live: a same-model second verdict is no second signal: the seat runs once more, on claude",
              len(runs) == 1 and (t / "seat.env").read_text().split() == ["claude"], (out, calls(t)))
        put(t, f"codex/{KEY}__pr-1385.verdict.json",
            {"pr": 1385, "verdict": "APPROVE", "engine": "codex", "usable": True, "head_sha": H1385,
             "reviewed_by": "claude-opus-5"})
        put(t, f"{KEY}__pr-1385.verdict.json", restored)
        before = len(calls(t))
        out2 = carry(load(), 1345, 1385, H1385)
        check("#1385 live: a different-model second verdict at the head means nothing runs",
              out2 == "" and len(calls(t)) == before, out2)


def case_1385_two_names() -> None:
    """One model under two names is no second signal (ASK-7787, PR 1337 merged on this pair).

    The PR 1439 seat's own major: _seat_due compared the raw strings, so a primary
    "codex:primary/gpt-5.6-sol" and a second "gpt-5.6-sol" read as another model and the
    one seat run that could lift the hold was skipped. The run it starts asks for the
    Claude seat by KIPI_RISK_SEAT_ROUTE, the variable pr-review-agent.sh reads.
    """
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        r = dict(R1345, reviewed_by="codex:primary/gpt-5.6-sol")
        restored = dict(r, pr=1385, verdict="APPROVE", stated="APPROVE", derived="APPROVE", carried_from=1345)
        for k in ("verdict_from", "demoted_at"):
            restored.pop(k)
        put(t, f"{KEY}__pr-1345.verdict.json", r)
        put(t, f"{KEY}__pr-1385.verdict.json", restored)
        put(t, f"codex/{KEY}__pr-1385.verdict.json",
            {"pr": 1385, "verdict": "APPROVE", "engine": "codex", "usable": True, "head_sha": H1385,
             "reviewed_by": "gpt-5.6-sol"})
        out = carry(load(), 1345, 1385, H1385)
        runs = [c for c in calls(t) if c[:1] == ["reviewer"]]
        route = (t / "route.env").read_text().split() if (t / "route.env").exists() else []
        check("two names, one model: the seat runs once more, on claude, asked by KIPI_RISK_SEAT_ROUTE",
              len(runs) == 1 and route == ["claude"], (out, calls(t), route))


def case_other_head() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        put(t, f"{KEY}__pr-1379.verdict.json", R1379)
        put(t, f"{KEY}__pr-1356.verdict.json", dict(R1356, verdict="APPROVE", verdict_from=None))
        m = load()
        a = carry(m, 1379, 1394, H1394)
        b = carry(m, 1356, 1394, H1394)
        check("#1394: a record at another sha never reaches the successor (no approval for a new sha)",
              a == "" and b == "" and not rec(t, f"{KEY}__pr-1394.verdict.json"), (a, b))


def case_own_verdict_kept() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        put(t, f"{KEY}__pr-1356.verdict.json", dict(R1356, verdict="APPROVE"))
        own = dict(R1356, pr=1387, verdict="REQUEST CHANGES", verdict_from=None)
        put(t, f"{KEY}__pr-1387.verdict.json", own)
        carry(load(), 1356, 1387, H1387)
        check("a successor's own REQUEST CHANGES is never replaced by the predecessor's APPROVE",
              rec(t, f"{KEY}__pr-1387.verdict.json").get("verdict") == "REQUEST CHANGES",
              rec(t, f"{KEY}__pr-1387.verdict.json"))


def case_sweep_and_line() -> None:
    with tempfile.TemporaryDirectory() as td:
        t = world(td)
        put(t, f"{KEY}__pr-1356.verdict.json", R1356)
        m = load()
        pr = {"number": 1387, "headRefOid": H1387, "headRefName": "sana/ask-7323",
              "title": "Ergo build edits, committed by the worker (ASK-7323)",
              "body": f"{TAG}\n\nResumes #1356. ASK-7323, cap ladder rung 2 (runner)."}
        sweep = getattr(m, "carry_sweep", lambda *a: [])
        dry = sweep([(SLUG, pr)], [], False)
        check("sweep, dry: names the carry it would make and writes nothing",
              len(dry) == 1 and "#1356" in dry[0] and not rec(t, f"{KEY}__pr-1387.verdict.json"), dry)
        live = sweep([(SLUG, pr)], [{"slug": SLUG, "path": "/repo"}], True)
        check("sweep, apply: an open successor from before this code is carried",
              rec(t, f"{KEY}__pr-1387.verdict.json").get("carried_from") == 1356, live)
        note = getattr(m, "gate_note", lambda *a: "")(SLUG, {"number": 1356})
        check("climb's log line names the gating record's verdict and verdict_from",
              "verdict 'REQUEST CHANGES'" in note and "verdict_from second-seat" in note, note)


def main() -> int:
    print("test_cap_ladder_same_head_carry.py")
    case_1387()
    case_post_retry()
    case_1385()
    case_1385_same_model()
    case_1385_two_names()
    case_other_head()
    case_own_verdict_kept()
    case_sweep_and_line()
    print(f"{len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
