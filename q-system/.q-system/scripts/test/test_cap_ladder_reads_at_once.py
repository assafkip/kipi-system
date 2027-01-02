#!/usr/bin/env python3
"""cap-ladder.py reads up to three capped PRs side by side (ASK-7786).

The harness (fake gh, ledger, sync, fable) is test_cap_ladder.py's own.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.
"""
# Five capped tickets, three review children.
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("tcl_harness_reads_at_once", HERE / "test_cap_ladder.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
LADDER = T.LADDER
FAILS: list = []

ISSUES = ("ASK-1", "ASK-2", "ASK-3", "ASK-4", "ASK-5")
SLUGS = {"o/r": "repo-main", "assafkip/chief": "repo-chief"}
PR_BY_ISSUE = {"ASK-1": ("o/r", 10), "ASK-2": ("o/r", 11), "ASK-3": ("o/r", 12),
               "ASK-4": ("o/r", 13), "ASK-5": ("assafkip/chief", 20)}
HEAD_BY_ISSUE = {issue: str(i) * 40 for i, issue in enumerate(ISSUES, 1)}

# ASK-7973: one ticket, three lane PRs with caps of their own.
THREE_PRS = (
    ("o/r", 10, "sana/ask-1-a", "a" * 40),
    ("assafkip/chief", 21, "sana/ask-1-b", "b" * 40),
    ("assafkip/chief", 22, "sana/ask-1-c", "c" * 40),
)
PR_SLUG = {number: slug for slug, number, _branch, _head in THREE_PRS}


def rollup(conclusion: str) -> list:
    return [{"__typename": "CheckRun", "name": "validate", "status": "COMPLETED",
             "conclusion": conclusion}]

REVIEWER = r'''
import json, os, sys, time
args = sys.argv[1:]
pr = args[0]
path = args[args.index("--repo") + 1]
issue = args[args.index("--issue") + 1]
slug = json.loads(os.environ["REVIEW_SLUGS"])[path]
w = json.load(open(os.environ["W"] + "/gh-world.json"))
me = next(p for p in w[slug] if str(p["number"]) == pr)
log = os.environ["REVIEW_LOG"]
def mark(kind):
    line = "%s %s %s %.6f\n" % (kind, path, pr, time.time())
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.write(fd, line.encode())
    os.close(fd)
mark("start")
# The clock alone was red twice on GitHub (run 52382501442): children start up to 10 s apart there,
# so reads of 1.5 s never overlapped. Hold until REVIEW_HOLD of them have started.
until = time.time() + 20
while open(log).read().count("start ") < int(os.environ.get("REVIEW_HOLD", "0")) and time.time() < until:
    time.sleep(0.05)
time.sleep(1.5)
mark("end")
if os.environ.get("REVIEW_FAIL_ISSUE") == issue:
    sys.exit(1)
review = os.environ["W"] + "/review-%s-%s.md" % (slug.replace("/", "_"), pr)
open(review, "w").write("FINDINGS:\nmajor|wrong|q-system/a.py:3\nEND FINDINGS\n")
json.dump({"pr": int(pr), "verdict": "REQUEST CHANGES", "usable": True, "tools": True,
           "head_sha": me["headRefOid"], "review": review, "ts": "2026-11-09T05:00:00Z",
           "reviewed_by": "claude-opus-5"},
          open(os.environ["CAP_LADDER_REVIEWS"] + "/%s__pr-%s.verdict.json" % (slug.replace("/", "_"), pr), "w"))
'''


def check(name: str, ok: bool, detail=None) -> None:
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        FAILS.append(name)
        print("      ", str(detail)[-900:])


def events(env: dict) -> list:
    p = Path(env["REVIEW_LOG"])
    return [line.split() for line in p.read_text().splitlines()] if p.exists() else []


def starts(env: dict) -> list:
    return [e for e in events(env) if e[0] == "start"]


def most_at_once(env: dict) -> int:
    active = best = 0
    rows = sorted(events(env), key=lambda e: (float(e[3]), 0 if e[0] == "end" else 1))
    for kind, _path, _pr, _at in rows:
        active += -1 if kind == "end" else 1
        best = max(best, active)
    return best


def make_world(td: str, room: int) -> dict:
    tmp = Path(td)
    env = T.make_world(tmp)
    paths = {slug: str(tmp / name) for slug, name in SLUGS.items()}
    for path in paths.values():
        Path(path).mkdir()
    env["CAP_LADDER_TARGETS"] = json.dumps([
        {"slug": slug, "project": "kipi-system", "path": paths[slug]} for slug in SLUGS])
    env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {tmp}/bin/reviewer"
    env["REVIEW_SLUGS"] = json.dumps({path: slug for slug, path in paths.items()})
    env["REVIEW_LOG"] = str(tmp / "reads.log")
    env["CAP_TEST_UNREAD"] = "1"       # the harness marks open heads read; these are the unread ones
    env["CAP_LADDER_READ_LOAD"] = "100000"
    env["CAP_LADDER_READ_DISK_GB"] = "0"
    env["CAP_LADDER_ROOM"] = f"bash {tmp}/bin/room"
    (tmp / "bin/reviewer").write_text(REVIEWER)
    (tmp / "bin/room").write_text(f"echo {room}\n")

    world = json.loads((tmp / "gh-world.json").read_text())
    world.pop("o/r", None)
    for issue in ISSUES:
        slug, number = PR_BY_ISSUE[issue]
        world.setdefault(slug, []).append({
            "number": number, "headRefName": f"sana/{issue.lower()}", "headRefOid": HEAD_BY_ISSUE[issue],
            "title": f"fix ({issue})", "baseRefName": "main",
            "url": f"https://github.com/{slug}/pull/{number}", "state": "OPEN"})
    (tmp / "gh-world.json").write_text(json.dumps(world))

    tickets = json.loads((tmp / "linear.json").read_text())
    for issue in ISSUES:
        tickets[issue] = {"state_type": "started", "labels": ["owner:sana"],
                          "project": "kipi-system", "title": f"fix {issue}", "description": "d"}
    (tmp / "linear.json").write_text(json.dumps(tickets))

    reviews = Path(env["CAP_LADDER_REVIEWS"])
    for issue in ISSUES:
        slug, number = PR_BY_ISSUE[issue]
        (reviews / f".round-cap-{slug.replace('/', '_')}-pr-{number}").write_text("")
    return env


def make_three_pr_world(td: str, room: int = 9) -> dict:
    env = make_world(td, room)
    tmp = Path(td)
    world = json.loads((tmp / "gh-world.json").read_text())
    for slug in SLUGS:
        world.pop(slug, None)
    for slug, number, branch, head in THREE_PRS:
        world.setdefault(slug, []).append({
            "number": number, "headRefName": branch, "headRefOid": head,
            "title": "fix (ASK-1)", "baseRefName": "main",
            "url": f"https://github.com/{slug}/pull/{number}", "state": "OPEN",
            "isDraft": False, "statusCheckRollup": rollup("FAILURE")})
        world.setdefault("branches", {})[branch] = 2
    (tmp / "gh-world.json").write_text(json.dumps(world))

    tickets = json.loads((tmp / "linear.json").read_text())
    (tmp / "linear.json").write_text(json.dumps({"ASK-1": tickets["ASK-1"]}))

    reviews = Path(env["CAP_LADDER_REVIEWS"])
    for marker in reviews.glob(".round-cap-*"):
        marker.unlink()
    for slug, number, _branch, _head in THREE_PRS:
        (reviews / f".round-cap-{slug.replace('/', '_')}-pr-{number}").write_text("")
    return env


def edit_three_pr(env: dict, number: int, **fields) -> None:
    p = Path(env["W"]) / "gh-world.json"
    world = json.loads(p.read_text())
    for prs in world.values():
        for pr in prs if isinstance(prs, list) else []:
            if isinstance(pr, dict) and pr.get("number") == number:
                pr.update(fields)
                p.write_text(json.dumps(world))
                return
    raise AssertionError(f"PR {number} is not in the world")


def write_ladder_state(env: dict, row: dict) -> None:
    p = Path(env["CAP_LADDER_STATE"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"ASK-1": row}))


def mark_pr_head_read(env: dict, slug: str, number: int, head: str) -> None:
    reviews = Path(env["CAP_LADDER_REVIEWS"])
    review = reviews / f"review-{slug.replace('/', '_')}-{number}.md"
    review.write_text("FINDINGS:\nmajor|wrong|q-system/a.py:3\nEND FINDINGS\n")
    (reviews / f"{slug.replace('/', '_')}__pr-{number}.verdict.json").write_text(json.dumps({
        "pr": number, "verdict": "REQUEST CHANGES", "usable": True, "tools": True,
        "head_sha": head, "review": str(review), "ts": "2026-11-09T05:00:00Z",
        "reviewed_by": "claude-opus-5"}))


def refuse_pr(env: dict, slug: str, number: int, head: str) -> None:
    subprocess.run([sys.executable, str(LADDER.parent / "review-rounds.py"), "refuse",
                    "--dir", env["CAP_LADDER_REVIEWS"], "--slug", slug, "--pr", str(number),
                    "--head", head, "--reason", "the founder owns this head",
                    "--next-actor", "the founder", "--at", "2026-11-09T04:00:00Z"],
                   env=env, check=True, capture_output=True, text=True)


def check_worked(env: dict, out: str, number: int, label: str) -> None:
    line = next((line for line in out.splitlines() if "this run works PR" in line), "")
    got = [event[2] for event in starts(env)]
    check(f"{label}: PR {number} is the one worked",
          f"this run works PR {PR_SLUG[number]}#{number}" in line and got == [str(number)],
          (line, starts(env), out[-700:]))


def climbed(env: dict) -> set:
    p = Path(env["CAP_LADDER_STATE"])
    state = json.loads(p.read_text()) if p.exists() else {}
    return {issue for issue, row in state.items() if int(row.get("rung", 0)) >= 1}


def case_room_for_three() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = make_world(td, room=9)
        env["REVIEW_HOLD"] = "3"
        out = T.ladder(env, "--apply")
        got = starts(env)
        if not got:
            for log in (Path(env["CAP_LADDER_STATE"]).parent / "reviews").glob("*.log"):
                print(log.name, log.read_text()[-1200:])
        check("a) room for 9: three reviews run at once", most_at_once(env) == 3,
              (most_at_once(env), events(env)))
        counts = {issue: sum(1 for e in got if e[2] == str(PR_BY_ISSUE[issue][1])) for issue in ISSUES}
        check("a) every head is read exactly once", len(got) == 5 and set(counts.values()) == {1}, counts)
        state = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())
        check("a) state.json has a row for every ticket that was stepped",
              climbed(env) == set(ISSUES), state)
        report = json.loads(Path(env["CAP_LADDER_REPORT"]).read_text())
        check("a) report.json is complete",
              set(report) == {"at", "rows"} and isinstance(report["rows"], list), report)
        check("a) the run line is right",
              "run complete: 5 capped, 5 climbed, 0 held, 0 asks resolved as moot" in out, out[-700:])


def case_no_room() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = make_world(td, room=0)
        out = T.ladder(env, "--apply")
        check("b) room for 0: never more than one read at once", most_at_once(env) <= 1,
              (most_at_once(env), events(env)))
        check("b) all five are still read",
              len(starts(env)) == 5 and {e[2] for e in starts(env)} == {str(n) for _, n in PR_BY_ISSUE.values()}, out)


def case_busy_machine() -> None:
    for var, value in (("CAP_LADDER_READ_LOAD", "0.0001"), ("CAP_LADDER_READ_DISK_GB", "9999999"),
                       ("CAP_LADDER_ROOM", "false")):
        with tempfile.TemporaryDirectory() as td:
            env = make_world(td, room=9)
            env[var] = value
            T.ladder(env, "--apply")
            check(f"b) no room by {var}: one read at a time, all five read",
                  most_at_once(env) == 1 and len(starts(env)) == 5, events(env))


def case_first_repo_first() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = make_world(td, room=9)
        T.ladder(env, "--apply")
        first = starts(env)[0]
        check("c) assafkip/chief's PR is read first",
              first[1].endswith("/repo-chief") and first[2] == "20", starts(env))


def case_limit_counts_running_steps() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = make_world(td, room=9)
        out = T.ladder(env, "--apply", "--limit", "2")
        requeues = [c for c in T.log(env, "sync") if c[0] == "requeue"]
        check("d) --limit 2 with room for three: exactly two tickets climb",
              climbed(env) == {"ASK-5", "ASK-1"} and len(requeues) == 2, (climbed(env), requeues, out[-700:]))


def case_one_reviewer_fails() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = make_world(td, room=9)
        env["REVIEW_FAIL_ISSUE"] = "ASK-3"
        out = T.ladder(env, "--apply")
        others = set(ISSUES) - {"ASK-3"}
        check("e) a reviewer exiting 1 does not stop the other reviewers",
              len(starts(env)) == 5 and climbed(env) == others and "run complete" in out,
              (climbed(env), events(env), out[-700:]))


def case_green_unread_read_first() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = make_three_pr_world(td)
        edit_three_pr(env, 22, statusCheckRollup=rollup("SUCCESS"))
        out = T.ladder(env, "--apply")
        check_worked(env, out, 22, "f) green unread")
        line = next((line for line in out.splitlines() if "further capped PRs wait" in line), "")
        check("f) the waiting line names the PRs left out",
              "this run works PR assafkip/chief#22" in line
              and "further capped PRs wait for their turn: o/r#10, assafkip/chief#21" in line,
              line or out[-900:])


def case_no_read_first() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = make_three_pr_world(td)
        edit_three_pr(env, 22, statusCheckRollup=rollup("SUCCESS"), isDraft=True)
        out = T.ladder(env, "--apply")
        check_worked(env, out, 10, "g) green draft")

    with tempfile.TemporaryDirectory() as td:
        env = make_three_pr_world(td)
        edit_three_pr(env, 22, statusCheckRollup=rollup("SUCCESS"))
        mark_pr_head_read(env, "assafkip/chief", 22, "c" * 40)
        out = T.ladder(env, "--apply")
        check_worked(env, out, 10, "g) green head already read")


def case_read_first_blockers() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = make_three_pr_world(td)
        edit_three_pr(env, 22, statusCheckRollup=rollup("SUCCESS"))
        write_ladder_state(env, {"rung": 1, "history": [{
            "rung": 1, "pr": 22, "branch": "sana/ask-1-c", "head": "c" * 40,
            "at": "2026-11-08T00:00:00+00:00"}]})
        out = T.ladder(env, "--apply")
        check_worked(env, out, 10, "h) a rung already used this head")

    with tempfile.TemporaryDirectory() as td:
        env = make_three_pr_world(td)
        edit_three_pr(env, 22, statusCheckRollup=rollup("SUCCESS"))
        write_ladder_state(env, {"rung": 1, "unread_reads": {
            "assafkip/chief:sana/ask-1-c": {"landed": 3, "fails": 0}}})
        out = T.ladder(env, "--apply")
        check_worked(env, out, 10, "h) unread reads used")

    with tempfile.TemporaryDirectory() as td:
        env = make_three_pr_world(td)
        edit_three_pr(env, 22, statusCheckRollup=rollup("SUCCESS"))
        refuse_pr(env, "assafkip/chief", 22, "c" * 40)
        out = T.ladder(env, "--apply")
        check_worked(env, out, 10, "h) refusal names the founder")


def case_read_first_asks_its_own_branch() -> None:
    """PR #1746 round 1: the closing rung's fourth read, and another lane's rung at the same sha."""
    with tempfile.TemporaryDirectory() as td:
        env = make_three_pr_world(td)
        edit_three_pr(env, 22, statusCheckRollup=rollup("SUCCESS"))
        write_ladder_state(env, {"rung": 4, "history": [{
            "rung": 4, "pr": 22, "branch": "sana/ask-1-c", "head": "d" * 40,
            "at": "2026-11-08T00:00:00+00:00"}], "unread_reads": {
            "assafkip/chief:sana/ask-1-c": {"landed": 3, "fails": 0}}})
        Path(env["CAP_LADDER_FINISH_RUNS"]).write_text(json.dumps({
            "slug": "assafkip/chief", "pr": 22, "outcome": "ran", "run_id": "r1"}) + "\n")
        out = T.ladder(env, "--apply")
        check_worked(env, out, 22, "i) the closing rung still has a read")

    with tempfile.TemporaryDirectory() as td:
        env = make_three_pr_world(td)
        edit_three_pr(env, 22, statusCheckRollup=rollup("SUCCESS"))
        write_ladder_state(env, {"rung": 1, "history": [{
            "rung": 1, "pr": 10, "branch": "sana/ask-1-a", "head": "c" * 40,
            "at": "2026-11-08T00:00:00+00:00"}]})
        out = T.ladder(env, "--apply")
        check_worked(env, out, 22, "i) another branch took a rung at this sha")


CASES = [case_room_for_three, case_no_room, case_busy_machine, case_first_repo_first,
         case_limit_counts_running_steps, case_one_reviewer_fails, case_green_unread_read_first,
         case_no_read_first, case_read_first_blockers,
         case_read_first_asks_its_own_branch]


def main() -> int:
    only = sys.argv[1:]
    for case in CASES:
        if only and case.__name__ not in only:
            continue
        case()
    print(("PASS" if not FAILS else "FAIL") + f": {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
