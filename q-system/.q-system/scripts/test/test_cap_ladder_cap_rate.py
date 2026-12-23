#!/usr/bin/env python3
"""rung 4 finishes the PR, nothing splits, nothing closes on an unread head.

The 21 recorded SPLIT parents replay against the new ladder: their cap sends
them to rung 4 on the same PR, not to a decision. No ticket is filed, no PR is
closed and no state is completed or canceled. The two rung 4 commands of
2026-12-22 then pin the no-surprise-close gate: an unread head is refused even
when the caller names decide, and finish must have run on that very PR.

The fixture world, the fakes and the helpers are test_cap_ladder.py's. Nothing
live is read.

Run: python3 q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import os
import subprocess
import tempfile
import datetime as dt
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("test_cap_ladder_cases_rate", str(HERE / "test_cap_ladder.py"))
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)

PARENTS = [4431, 5322, 5451, 4323, 5042, 3831, 4899, 1082, 2860, 7159, 7324,
           7413, 7401, 7392, 7406, 7311, 7323, 7560, 7322, 7814, 7444]
SPLIT_ANSWER = T.SPLIT_ANSWER


def _reviewer(env: dict, td: Path) -> None:
    rv = td / "bin" / "reviewer"
    rv.write_text("import json,os,sys\n"
                  "open(os.environ['W']+'/reviewer.log','a').write(json.dumps(sys.argv[1:])+'\\n')\n")
    rv.chmod(0o755)
    env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {rv}"
    env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": str(td)}])


def _ticket(env: dict, issue: str) -> None:
    p = Path(env["CAP_LADDER_LINEAR_FIXTURE"])
    d = json.loads(p.read_text())
    d[issue] = {"state_type": "started", "labels": ["owner:sana"], "project": "kipi-system",
                "title": f"work {issue}", "description": "d"}
    p.write_text(json.dumps(d))


def _world(td: Path, issue: str, pr: int, branch: str, head: str, history: list,
           answers: list | None = None) -> dict:
    env = T.make_world(td)
    env["CAP_TEST_UNREAD"] = "1"
    env["CAP_TEST_NO_REWORK"] = "1"
    _reviewer(env, td)
    _ticket(env, issue)
    T.world(env, **{"o/r": [{"number": pr, "headRefName": branch, "headRefOid": head,
                             "title": f"work ({issue})", "baseRefName": "main",
                             "url": f"https://github.com/o/r/pull/{pr}", "state": "OPEN"}],
                    "branches": {branch: 2}, "branch_heads": {branch: head}})
    st = Path(env["CAP_LADDER_STATE"])
    st.parent.mkdir(parents=True, exist_ok=True)
    st.write_text(json.dumps({issue: {"rung": history[-1]["rung"] if history else 0,
                                      "history": history}}))
    T.led(env, "record-capout", issue, "capped")
    if answers:
        T.world(env, fable={issue: list(answers)})
    return env


def _history(pr: int, branch: str, head: str, upto: int = 4) -> list:
    names = {1: "rca", 2: "runner", 3: "rescope", 4: "finish"}
    # The rungs were taken on an older head; the open PR has moved since, so the
    # next cap climbs instead of waiting on rework at the rung's own head.
    old = "0" * 40 if head != "0" * 40 else "1" * 40
    return [{"rung": r, "name": names[r], "at": f"2026-12-2{r}T0{r}:00:00+00:00",
             "pr": pr, "branch": branch, "head": old} for r in range(1, upto + 1)]


def _writes_state(env: dict, kind: str) -> bool:
    return any(w.get("op") == "state" and w.get("type") == kind for w in T.writes(env))


def replay_one(parent: int) -> tuple[bool, str]:
    issue = f"ASK-{parent}"
    pr = 4000 + parent
    branch = f"sana/ask-{parent}-x"
    head = f"{parent:040x}"[-40:]
    with tempfile.TemporaryDirectory() as td:
        env = _world(Path(td), issue, pr, branch, head, _history(pr, branch, head, 3),
                     [SPLIT_ANSWER])
        rc1, out1 = T.ladder_rc(env, "--apply")
        first = (json.loads(Path(env["CAP_LADDER_STATE"]).read_text())[issue]["history"][-1]["rung"] == 3
                 and "unread head" in out1 and T.log(env, "reviewer"))
        env.pop("CAP_TEST_UNREAD", None)          # the review landed: the head is read now
        rc2, out2 = T.ladder_rc(env, "--apply")
        gh = T.log(env, "gh")
        w = T.writes(env)
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())[issue]
        ok = (first and rc1 == 0 and rc2 == 0
              and not any(c[:2] == ["pr", "close"] for c in gh)
              and not any(x.get("op") == "create" for x in w)
              and not _writes_state(env, "completed") and not _writes_state(env, "canceled")
              and row["history"][-1]["rung"] == 4
              and (row.get("finish") or {}).get("branch") == branch)
        return ok, (out1 + "\n" + out2)[-700:]


def case_replay_21() -> None:
    bad = []
    for parent in PARENTS:
        ok, out = replay_one(parent)
        if not ok:
            bad.append((parent, out))
    T.check(f"all {len(PARENTS)} recorded splits replay: 0 creates, 0 PR closes, 0 completed/canceled states",
            not bad, bad[:3])


def command_world(issue: str, pr: int, branch: str, head: str) -> dict:
    td = tempfile.TemporaryDirectory()
    env = _world(Path(td.name), issue, pr, branch, head, _history(pr, branch, head, 4),
                 [T.CLOSE_ANSWER])
    T.finish_ran(env, issue, pr, branch, head)
    return td, env


def command_run(issue: str, pr: int, branch: str, head: str, *args: str,
                read_head: bool = False) -> tuple[int, str, dict, Path]:
    td, env = command_world(issue, pr, branch, head)
    if read_head:
        env.pop("CAP_TEST_UNREAD", None)
    before = Path(env["CAP_LADDER_STATE"]).read_bytes()
    rc, out = T.ladder_rc(env, "--issue", issue, *args)
    after = Path(env["CAP_LADDER_STATE"]).read_bytes()
    return rc, out, {"unchanged": before == after, "env": env}, td


def case_two_commands() -> None:
    cases = (("ASK-7814", 1482, "sana/ask-7814-base-red", "8ba53e5b3"),
             ("ASK-7444", 1489, "sana/ask-7444-waits", "cfa086584"))
    for issue, pr, branch, head in cases:
        for label, args in (("no --rung", ()), ("--rung decide", ("--rung", "decide"))):
            rc, out, facts, td = command_run(issue, pr, branch, head, "--apply", *args)
            try:
                env = facts["env"]
                gh = T.log(env, "gh")
                ok = (rc == 5 and facts["unchanged"]
                      and f"PR #{pr} is at {head}, which no counted review has read" in out
                      and not any(c[:2] == ["pr", "close"] for c in gh)
                      and not T.log(env, "sync") and not T.writes(env))
                T.check(f"{issue}: {label} at an unread head exits 5 and writes nothing", ok,
                        (rc, out[-500:], gh, T.log(env, "sync"), T.writes(env)))
            finally:
                td.cleanup()
        rc, out, facts, td = command_run(issue, pr, branch, head)
        try:
            T.check(f"{issue}: a dry run prints the same refusal and exits 5",
                    rc == 5 and facts["unchanged"]
                    and f"PR #{pr} is at {head}, which no counted review has read" in out,
                    (rc, out[-500:]))
        finally:
            td.cleanup()
        rc, out, facts, td = command_run(issue, pr, branch, head, "--apply", "--rung", "runner")
        try:
            T.check(f"{issue}: --rung runner when the next rung is decide exits 5",
                    rc == 5 and "the next rung is decide, not runner" in out,
                    (rc, out[-400:]))
        finally:
            td.cleanup()
        # The head is read: the unnamed decide is still refused; named, it runs.
        td, env = command_world(issue, pr, branch, head)
        try:
            env.pop("CAP_TEST_UNREAD", None)
            before = Path(env["CAP_LADDER_STATE"]).read_bytes()
            rc, out = T.ladder_rc(env, "--issue", issue, "--apply")
            T.check(f"{issue}: a read head with no --rung still exits 5",
                    rc == 5 and Path(env["CAP_LADDER_STATE"]).read_bytes() == before
                    and "pass --rung decide" in out, (rc, out[-500:]))
            rc, out = T.ladder_rc(env, "--issue", issue, "--apply", "--rung", "decide")
            row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text()).get(issue) or {}
            T.check(f"{issue}: --rung decide on a read head is taken",
                    rc == 0 and (row.get("history") or [{}])[-1].get("rung") == 5
                    and (row["history"][-1].get("branch") == branch), (rc, out[-600:], row))
        finally:
            td.cleanup()


def case_closing_rung() -> None:
    """Scheduled runs take decide after finish and a read head; a hand run names it."""
    issue, pr, branch, head = "ASK-7814", 1482, "sana/ask-7814-base-red", "8ba53e5b3"

    td, env = command_world(issue, pr, branch, head)
    try:
        env.pop("CAP_TEST_UNREAD", None)
        rc, out = T.ladder_rc(env, "--apply")
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())[issue]
        T.check("closing rung: the scheduled run takes decide after finish and a read head",
                rc == 0 and (row.get("history") or [{}])[-1].get("rung") == 5,
                (rc, out[-500:], row))
    finally:
        td.cleanup()

    td, env = command_world(issue, pr, branch, head)
    try:
        rc, out = T.ladder_rc(env, "--apply")
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())[issue]
        T.check("closing rung: an unread head gets no decide row and the PR stays open",
                (row.get("history") or [{}])[-1].get("rung") == 4
                and not any(h.get("rung") == 5 for h in row.get("history") or [])
                and not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh")),
                (rc, out[-500:], row, T.log(env, "gh")))
    finally:
        td.cleanup()

    with tempfile.TemporaryDirectory() as tmp:
        env = _world(Path(tmp), issue, pr, branch, head, _history(pr, branch, head, 3),
                     [SPLIT_ANSWER])
        env.pop("CAP_TEST_UNREAD", None)
        rc, out = T.ladder_rc(env, "--apply")
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())[issue]
        T.check("closing rung: without finish on this PR the scheduled run takes rung 4",
                rc == 0 and (row.get("history") or [{}])[-1].get("rung") == 4
                and not any(h.get("rung") == 5 for h in row.get("history") or []),
                (rc, out[-500:], row))

    rc, out, facts, td = command_run(issue, pr, branch, head, "--apply", read_head=True)
    try:
        T.check("closing rung: a hand run without --rung decide exits 5 and writes nothing",
                rc == 5 and facts["unchanged"] and "pass --rung decide" in out,
                (rc, out[-500:], facts["unchanged"]))
    finally:
        td.cleanup()

    rc, out, facts, td = command_run(issue, pr, branch, head, "--apply", "--rung", "decide",
                                     read_head=True)
    try:
        row = json.loads(Path(facts["env"]["CAP_LADDER_STATE"]).read_text())[issue]
        T.check("closing rung: a hand run with --rung decide takes it",
                rc == 0 and (row.get("history") or [{}])[-1].get("rung") == 5,
                (rc, out[-500:], row))
    finally:
        td.cleanup()

    spec = importlib.util.spec_from_file_location("cap_ladder_closing_text", T.LADDER)
    ladder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ladder)
    for r in (4, 5):
        text = ladder.next_step_line(r)
        T.check(f"closing rung: next_step_line({r}) names both decide routes",
                "scheduled run" in text and "--rung decide" in text
                and "only when named" not in text, text)

    # The scheduled run calls close_gate directly, so its unread-head guard is tested here.
    pr_dict = {"number": pr, "headRefOid": head, "headRefName": branch}
    row = {"history": _history(pr, branch, head, 4)}
    unread = "PR #1482 is at 8ba53e5b3, which no counted review has read"
    ladder.unread_close_refusal = lambda slug, pr: unread
    answer = ladder.close_gate(issue, pr_dict, "o/r", row, 5, "decide", True)
    T.check("closing rung: close_gate refuses an unread head for a named hand run",
            answer.startswith("refused:") and "which no counted review has read" in answer,
            answer)
    answer = ladder.close_gate(issue, pr_dict, "o/r", row, 5, "", False)
    T.check("closing rung: close_gate refuses an unread head for the scheduled run",
            answer.startswith("refused:") and "which no counted review has read" in answer,
            answer)

    ladder.unread_close_refusal = lambda slug, pr: ""
    import os as _os
    with tempfile.TemporaryDirectory() as fd:
        finish_file = Path(fd) / "finish-runs.jsonl"
        finish_file.write_text(json.dumps({"slug": "o/r", "pr": pr, "outcome": "ran",
                                           "run_id": "direct-close-gate"}) + "\n")
        old_finish = _os.environ.get("CAP_LADDER_FINISH_RUNS")
        _os.environ["CAP_LADDER_FINISH_RUNS"] = str(finish_file)
        try:
            answer = ladder.close_gate(issue, pr_dict, "o/r", row, 5, "decide", True)
        finally:
            if old_finish is None:
                _os.environ.pop("CAP_LADDER_FINISH_RUNS", None)
            else:
                _os.environ["CAP_LADDER_FINISH_RUNS"] = old_finish
    T.check("closing rung: close_gate allows a named hand run on a read head",
            answer == "", answer)
    with tempfile.TemporaryDirectory() as fd:
        finish_file = Path(fd) / "finish-runs.jsonl"
        finish_file.write_text(json.dumps({"slug": "o/r", "pr": pr, "outcome": "ran",
                                           "run_id": "direct-close-gate"}) + "\n")
        old_finish = _os.environ.get("CAP_LADDER_FINISH_RUNS")
        _os.environ["CAP_LADDER_FINISH_RUNS"] = str(finish_file)
        try:
            answer = ladder.close_gate(issue, pr_dict, "o/r", row, 5, "", False)
            T.check("closing rung: close_gate allows the scheduled run on a read head",
                    answer == "", answer)
            answer = ladder.close_gate(issue, pr_dict, "o/r", row, 5, "", True)
            T.check("closing rung: close_gate still requires --rung decide on a hand run",
                    answer.startswith("refused:") and "--rung decide" in answer, answer)
        finally:
            if old_finish is None:
                _os.environ.pop("CAP_LADDER_FINISH_RUNS", None)
            else:
                _os.environ["CAP_LADDER_FINISH_RUNS"] = old_finish
    with tempfile.TemporaryDirectory() as fd:
        old_finish = _os.environ.get("CAP_LADDER_FINISH_RUNS")
        _os.environ["CAP_LADDER_FINISH_RUNS"] = str(Path(fd) / "no-finish-runs.jsonl")
        try:
            row = {"history": _history(pr, branch, head, 3)}
            answer = ladder.close_gate(issue, pr_dict, "o/r", row, 5, "", False)
            T.check("closing rung: close_gate still requires finish on this PR",
                    answer.startswith("refused:") and "finish" in answer, answer)
        finally:
            if old_finish is None:
                _os.environ.pop("CAP_LADDER_FINISH_RUNS", None)
            else:
                _os.environ["CAP_LADDER_FINISH_RUNS"] = old_finish


def case_finish_suffix_lane() -> None:
    issue, pr, branch, head = "ASK-7444", 1489, "sana/ask-7444-waits", "cfa086584"
    with tempfile.TemporaryDirectory() as td:
        env = _world(Path(td), issue, pr, branch, head, _history(pr, branch, head, 3),
                     [SPLIT_ANSWER])
        env.pop("CAP_TEST_UNREAD", None)              # the finish needs a read head
        rc, out = T.ladder_rc(env, "--apply")
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())[issue]
        gh = T.log(env, "gh")
        sync = T.log(env, "sync")
        T.check("finish: the PR stays open, one ladder round is raised, no ticket is created",
                rc == 0 and not any(c[:2] == ["pr", "close"] for c in gh)
                and T.raised_prs(env) == [pr]
                and not any(w.get("op") == "create" for w in T.writes(env)),
                (rc, out[-600:], gh, T.writes(env)))
        T.check("finish: the state row carries the PR's own suffix branch and rung 4",
                (row.get("finish") or {}).get("pr") == pr
                and row["finish"].get("branch") == branch
                and row["finish"].get("head") == head
                and row["history"][-1]["rung"] == 4, row)
        T.check("finish: the suffix lane is requeued, and the note names decide",
                any(c[:2] == ["requeue", issue] for c in sync)
                and any(c[0] == "progress" and "decide" in c[2] and "cuts it to the part" in c[2]
                        for c in sync), sync)


def case_finish_branch_needs_an_open_pr() -> None:
    """The worker's finish branch comes from the state row only while its PR is open."""
    worker = HERE.parent / "linear-worker.sh"
    func = subprocess.run(
        ["awk", r"/^ladder_finish_branch\(\) \{/{f=1} f{print} f&&/^\}/{exit}", str(worker)],
        capture_output=True, text=True, check=True).stdout
    script = func + '\nladder_finish_branch "$1"\n'
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        home = root / "home"
        state = home / ".local/state/kipi/cap-ladder/state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"ASK-7444": {"finish": {
            "pr": 1489, "branch": "sana/ask-7444-waits", "head": "cfa086584"}}}))
        bindir = root / "bin"
        bindir.mkdir()
        gh_log = root / "gh-args.log"
        (bindir / "gh").write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$*\" >> '{gh_log}'\n"
            "case \"${GH_MODE:-closed}\" in\n"
            "  open) printf '1489\\n' ;;\n"
            "  fail) exit 1 ;;\n"
            "esac\n"
            "exit 0\n")
        (bindir / "gh").chmod(0o755)
        base = {"HOME": str(home), "PATH": f"{bindir}:{os.environ.get('PATH', '')}",
                "KIPI_GH_REPO_ARGS": "-R o/r"}

        def run(mode: str, with_state: bool = True) -> str:
            gh_log.unlink(missing_ok=True)
            if not with_state:
                state.unlink(missing_ok=True)
            env = dict(base, GH_MODE=mode)
            got = subprocess.run(["bash", "-c", script, "_", "ASK-7444"], env=env,
                                 capture_output=True, text=True, timeout=30)
            assert got.returncode == 0, (got.returncode, got.stdout, got.stderr)
            if with_state and mode != "closed":
                assert gh_log.exists() and len(gh_log.read_text().splitlines()) == 1, gh_log
                args = gh_log.read_text()
                assert "-R o/r" in args and "--state open" in args and "sana/ask-7444-waits" in args, args
            return got.stdout.strip()

        T.check("finish branch: an OPEN PR returns the PR's own branch",
                run("open") == "sana/ask-7444-waits", "the branch was not returned")
        T.check("finish branch: a CLOSED PR returns nothing, so the lane fallback runs",
                run("closed") == "", "a closed PR still named the finish branch")
        T.check("finish branch: a gh failure returns nothing",
                run("fail") == "", "a gh failure still named the finish branch")
        T.check("finish branch: no state file returns nothing",
                run("open", with_state=False) == "", "a missing state file named a branch")


def case_two_unusable_answers_hold_their_head() -> None:
    """NONE stamps the current head, so the same head is not asked again without new evidence."""
    issue, pr, branch = "ASK-1", 10, "sana/ask-1"
    old_head, head = "a" * 40, "c" * 40
    with tempfile.TemporaryDirectory() as td:
        env = T.make_world(Path(td))
        _reviewer(env, Path(td))
        _ticket(env, issue)
        T.world(env, **{"o/r": [{"number": pr, "headRefName": branch, "headRefOid": head,
                                 "title": f"work ({issue})", "baseRefName": "main",
                                 "url": f"https://github.com/o/r/pull/{pr}", "state": "OPEN"}],
                        "branches": {branch: 2}, "branch_heads": {branch: head}})
        T.finish_ran(env, issue, pr, branch, head)
        hist = [{"rung": r, "name": {1: "rca", 2: "runner", 3: "rescope", 4: "finish"}[r],
                 "at": f"2026-11-0{3 + r}T00:00:00+00:00", "sigs": [], "rca": "x",
                 "new_pr": "", "head": old_head, "pr": pr, "branch": branch}
                for r in range(1, 5)]
        Path(env["CAP_LADDER_STATE"]).parent.mkdir(parents=True, exist_ok=True)
        Path(env["CAP_LADDER_STATE"]).write_text(json.dumps({issue: {
            "rung": 4, "history": hist, "handled_head": old_head,
            "last_at": "2026-11-08T00:00:00+00:00", "handled": ["reviewcap:o/r#10"]}}))
        (Path(env["CAP_LADDER_REVIEWS"]) / "o_r__pr-10.verdict.json").write_text(json.dumps({
            "pr": pr, "verdict": "REQUEST CHANGES", "usable": True, "round": 3,
            "usable_round": 3, "head_sha": head}))
        start = dt.datetime(2026, 11, 9, 4, 40, tzinfo=dt.timezone.utc)
        for hours in (0, 2, 4, 6):
            env["CAP_LADDER_NOW"] = (start + dt.timedelta(hours=hours)).isoformat()
            out = T.ladder(env, "--apply")
        row = json.loads(Path(env["CAP_LADDER_STATE"]).read_text())[issue]
        calls = len(T.log(env, "fable"))
        T.check("two unusable answers: +0h, +2h, +4h, +6h make 2 model calls, not 8",
                calls == 2, (calls, out, T.log(env, "fable")))
        T.check("two unusable answers: the row records the current head and stays open",
                row.get("handled_head") == head and (row.get("decision") or {}).get("kind") == "NONE"
                and not any(c[:2] == ["pr", "close"] for c in T.log(env, "gh")), row)
        new_head = "d" * 40
        T.world(env, **{"o/r": [dict(next(p for p in json.loads(
            (Path(env["W"]) / "gh-world.json").read_text())["o/r"]
            if int(p["number"]) == pr), headRefOid=new_head)]})
        (Path(env["CAP_LADDER_REVIEWS"]) / "o_r__pr-10.verdict.json").write_text(json.dumps({
            "pr": pr, "verdict": "REQUEST CHANGES", "usable": True, "round": 3,
            "usable_round": 3, "head_sha": new_head}))
        env["CAP_LADDER_NOW"] = (start + dt.timedelta(hours=8)).isoformat()
        out = T.ladder(env, "--apply")
        calls = len(T.log(env, "fable"))
        T.check("two unusable answers: a new head is asked again",
                calls == 4, (calls, out, T.log(env, "fable")))


def main() -> int:
    print("test_cap_ladder_cap_rate.py")
    if not T.LADDER.exists():
        print(f"FAIL: no {T.LADDER}")
        return 1
    case_replay_21()
    case_two_commands()
    case_closing_rung()
    case_finish_suffix_lane()
    case_finish_branch_needs_an_open_pr()
    case_two_unusable_answers_hold_their_head()
    print(f"\n{'FAIL' if T.FAILS else 'PASS'}: {len(T.FAILS)} failed")
    return 1 if T.FAILS else 0


if __name__ == "__main__":
    sys.exit(main())