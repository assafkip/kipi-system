#!/usr/bin/env python3
"""cap-ladder.py takes no step on a head no reviewer with tools has read (ASK-7786).

Scar, 2026-12-23: PRs 1535 and 1580 lost an Opus approval to a reviewer with no tools,
fixed its finding, and stood capped at a head nobody had read; PRs 1482 and 1489 were closed
at one. The rule buys one review before the step. The other half of this file is the
bound: a PR that keeps pushing still ends at the ladder, and no unread head is closed.

The harness (fake gh, ledger, sync, fable) is test_cap_ladder.py's own.

RED ON MAIN: CAP_LADDER_TEST_ROOT=<main scripts dir> python3 <this file>.
"""
from __future__ import annotations

import functools
import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("tcl_harness_unread", HERE / "test_cap_ladder.py")
T = importlib.util.module_from_spec(spec)
spec.loader.exec_module(T)
LADDER = T.LADDER
OPUS, KIMI = "claude-opus-5", "bedrock:us.moonshotai.kimi-k3.1"
FAILS: list = []

# The reviewer: pops the next answer, reads the head GitHub shows, writes the record the real
# one writes. "push" moves the head after the read; "none" is a review that did not finish.
REVIEWER = r'''
import json, os, sys
W = os.environ["W"]
w = json.load(open(W + "/gh-world.json"))
p = w["o/r"][0]
q = w.get("answers", [])
a = q.pop(0) if q else {}
head = p["headRefOid"]
open(W + "/reviewer.log", "a").write(json.dumps([sys.argv[1], head]) + "\n")
if a.get("push"):
    p["headRefOid"] = a["push"]
json.dump(w, open(W + "/gh-world.json", "w"))
if a.get("none"):
    sys.exit(1)
md = W + "/review-" + head[:8] + ".md"
open(md, "w").write("FINDINGS:\nmajor|still wrong|q-system/a.py:3\nEND FINDINGS\n")
v = a.get("verdict", "REQUEST CHANGES")
json.dump({"pr": 10, "verdict": v, "usable": True, "head_sha": head, "review": md, "ts": "2026-11-09T05:00:00Z",
           "reviewed_by": a.get("by", "claude-opus-5")}, open(W + "/reviews/o_r__pr-10.verdict.json", "w"))
'''


def check(name: str, ok: bool, detail=None) -> None:
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        FAILS.append(name)
        print("      ", str(detail)[-900:])


def sha(i: int) -> str:
    return format(i, "x").rjust(40, "d")


class World:
    """PR 10 of ASK-1, capped, at an unread head, after `rung` rungs."""

    def __init__(self, td: str, rung: int = 0, answers: list | None = None, record: dict | None = None,
                 findings: str = "major|wrong|q-system/a.py:3", **gh):
        self.t = Path(td)
        self.env = T.make_world(self.t)
        self.env["CAP_LADDER_TARGETS"] = json.dumps([{"slug": "o/r", "project": "kipi-system", "path": str(self.t / "repo")}])
        self.env["CAP_LADDER_REVIEWER"] = f"{sys.executable} {self.t}/bin/reviewer"
        (self.t / "repo").mkdir()
        (self.t / "reviews/codex").mkdir()
        (self.t / "bin/reviewer").write_text(REVIEWER)
        T.world(self.env, answers=answers or [], **gh)
        (self.t / "state").mkdir()
        if rung:
            (self.t / "state/state.json").write_text(json.dumps({"ASK-1": {"rung": rung}}))
        if record:
            (self.t / "old.md").write_text(f"FINDINGS:\n{findings}\nEND FINDINGS\n")
            self.record("", dict({"head_sha": sha(1), "usable": True, "ts": "2026-11-09T03:00:00Z",
                                  "review": str(self.t / "old.md")}, **record))
        self.cap()

    def record(self, engine: str, rec: dict) -> None:
        (self.t / "reviews" / engine / "o_r__pr-10.verdict.json").write_text(json.dumps(rec))

    def answered(self, ts: str = "2026-11-09T04:50:00Z", by: str = OPUS) -> None:
        """Another repo's PR gets a verdict, after the clock of these runs: no outage."""
        (self.t / "reviews/o_other__pr-77.verdict.json").write_text(json.dumps(
            {"pr": 77, "verdict": "APPROVE", "usable": True, "head_sha": sha(77), "ts": ts, "reviewed_by": by}))

    def reads_row(self) -> dict:
        return (self.row().get("unread_reads") or {}).get("o/r:sana/ask-1") or {}

    def cap(self) -> None:
        (self.t / "reviews/.round-cap-o_r-pr-10").write_text("")

    def push(self, head: str) -> None:
        w = json.loads((self.t / "gh-world.json").read_text())
        w["o/r"][0]["headRefOid"] = head
        (self.t / "gh-world.json").write_text(json.dumps(w))
        self.cap()

    def run(self, *args, script: Path = LADDER) -> str:
        return T.ladder(self.env, *(args or ("--apply",)), script=script)

    def reads(self) -> list:
        return [head for _, head in T.log(self.env, "reviewer")]

    def row(self) -> dict:
        p = self.t / "state/state.json"
        return (json.loads(p.read_text()) if p.exists() else {}).get("ASK-1") or {}

    def raises(self) -> int:
        """Raises for a READ: a taken rung writes one of its own for the next commit."""
        return len(T.raised_prs(self.env)) - self.rung()

    def reset_raises(self) -> None:
        (self.t / "state/raises.jsonl").unlink(missing_ok=True)

    def rung(self) -> int:
        return int(self.row().get("rung", 0))

    def closed(self) -> bool:
        return any(c[:2] == ["pr", "close"] for c in T.log(self.env, "gh"))


CLOSE = T.RCA + "DECISION: CLOSE\n"
A = "a" * 40


def case_one_read_then_the_step(w: World) -> None:
    out = w.run()
    check("an unread head gets one review, then the refused PR takes rung 1 in the same run",
          w.reads() == [A] and w.rung() == 1, (out, w.reads()))


def case_approved_takes_no_step(w: World) -> None:
    out = w.run()
    check("an approved read takes no step and arms auto-merge",
          w.reads() == [A] and w.rung() == 0 and len(T.log(w.env, "armer")) == 1, (out, T.log(w.env, "armer")))
    w.run()
    check("the approved head is not read again", w.reads() == [A], w.reads())


def case_keeps_pushing_ends_at_the_ladder(w: World) -> None:
    """Refuse, push, refuse, push: each refused read costs a rung, and rung 4 closes the PR."""
    seen = []
    for i in range(6):
        if i:
            w.push(sha(10 + i))
        T.at(w.env, i)
        w.run()
        seen.append((w.rung(), len(w.reads())))
        if w.closed():
            break
    check("a PR that keeps pushing: rungs 1, 2, 3, then closed at rung 4 after its 4th read",
          seen == [(1, 1), (2, 2), (3, 3), (4, 4)] and w.closed(), seen)


def case_second_push_in_one_rung(w: World) -> None:
    """The push lands while the read runs: the step is taken, the new head gets no second read."""
    out = w.run()
    check("a push during the read gets no second read: rung 1 is taken", w.reads() == [A] and w.rung() == 1, out)


def case_last_read_is_kept_for_rung_4(w: World) -> None:
    """3 reads gone before rung 3 (one approved, then moved): rung 3 gets none, rung 4 closes a read head."""
    st = {"ASK-1": {"rung": 2, "unread_reads": {"o/r:sana/ask-1": {"landed": 3, "fails": 0}}}}
    (w.t / "state/state.json").write_text(json.dumps(st))
    w.run()
    check("rung 3 does not spend the last read", not w.reads() and w.rung() == 3, w.row())
    w.push(sha(3))
    T.at(w.env, 1)
    out = w.run()
    check("rung 4 closes a head that got the last read", w.reads() == [sha(3)] and w.closed(), out)


def case_keeps_pushing_with_no_reads_left(w: World) -> None:
    """PR #1613 round 2: with the reads used, rungs 4, 5, 6, 7 and 8 were all rescoped."""
    st = {"ASK-1": {"rung": 3, "unread_reads": {"o/r:sana/ask-1": {"landed": 4, "fails": 0}}}}
    (w.t / "state/state.json").write_text(json.dumps(st))
    seen = []
    for i in range(5):
        w.push(sha(20 + i))
        T.at(w.env, i)
        w.run()
        seen.append((w.rung(), w.closed()))
        if w.closed():
            break
    check("no reads left: spared once at rung 4, closed at rung 5", seen == [(4, False), (5, True)] and not w.reads(), seen)


def case_reads_run_out(w: World) -> None:
    st = {"ASK-1": {"rung": 5, "unread_reads": {"o/r:sana/ask-1": {"landed": 4, "fails": 0}}}}
    (w.t / "state/state.json").write_text(json.dumps(st))
    out = w.run()
    check("4 reads used on the branch: no 5th read, the ladder still takes its rung", not w.reads() and w.rung() == 6, out)
    check("the unread head is not closed: routed to rescope, the PR stays open",
          not w.closed() and any(c[:3] == ["label", "ASK-1", "needs-scope"] for c in T.log(w.env, "sync")), out)


def case_pending_close_at_another_head(w: World) -> None:
    """A CLOSE decided at an older head is not finished on a head nobody read."""
    st = {"ASK-1": {"rung": 3, "pending_close": {"kind": "CLOSE", "rca": "x", "text": CLOSE},
                    "unread_reads": {"o/r:sana/ask-1": {"landed": 4, "fails": 0}}}}
    (w.t / "state/state.json").write_text(json.dumps(st))
    out = w.run()
    check("a pending close is dropped at an unread head", not w.closed() and "pending_close" not in w.row()
          and w.rung() == 4, out)


def case_pending_close_after_the_pass(w: World) -> None:
    st = {"ASK-1": {"rung": 3, "pending_close": {"kind": "CLOSE", "rca": "x", "text": CLOSE},
                    "unread_reads": {"o/r:sana/ask-1": {"landed": 4, "fails": 0, "spared": True}}}}
    (w.t / "state/state.json").write_text(json.dumps(st))
    out = w.run()
    check("after the pass a pending close is finished as decided", w.closed() and not T.log(w.env, "fable"), out)


def case_delta_tries_are_the_tries(w: World) -> None:
    """delta_review() failed 3 times at this head while others got verdicts: no three more here."""
    st = {"ASK-1": {"rung": 0, "delta_failed": {"o/r#10": 3},
                    "delta_reviewed": {"o/r#10": {"head": A, "rc": 1, "at": "2026-11-09T04:20:00.1+00:00"}}}}
    (w.t / "state/state.json").write_text(json.dumps(st))
    out = w.run("--issue", "ASK-1")
    check("three failed delta reviews in an outage are no tries: the read comes first", "would review it once" in out, out)
    w.answered()
    (w.t / "state/state.json").write_text(json.dumps(st))
    out = w.run()
    check("3 failed delta reviews at this head: the step is taken, no 4th try", not w.reads() and w.rung() == 1, out)


def case_no_new_reads_for_a_new_number(w: World) -> None:
    st = {"ASK-1": {"rung": 5, "unread_reads": {"o/r:sana/ask-1": {"landed": 4, "fails": 0}}}}
    (w.t / "state/state.json").write_text(json.dumps(st))
    g = json.loads((w.t / "gh-world.json").read_text())
    g["o/r"][0]["number"] = 11
    (w.t / "gh-world.json").write_text(json.dumps(g))
    (w.t / "reviews/.round-cap-o_r-pr-11").write_text("")
    out = w.run()
    check("a new PR number on the same branch brings no new reads", not w.reads() and w.rung() == 6, out)


def case_no_tools_is_no_read(w: World) -> None:
    before = (w.t / "reviews/o_r__pr-10.verdict.json").read_bytes()
    dry = w.run("--issue", "ASK-1")
    check("a refusal at this head by a reviewer without tools is no read", "would review it once" in dry, dry)
    check("the dry run writes no record, no raise, no state",
          (w.t / "reviews/o_r__pr-10.verdict.json").read_bytes() == before and not T.raised_prs(w.env)
          and not w.row(), T.raised_prs(w.env))
    w.run()
    check("and the head gets its read", w.reads() == [A], w.reads())


def case_read_by_tools_is_a_read(w: World) -> None:
    out = w.run()
    check("a head a tool reviewer refused is read: rung 1 with no new review", not w.reads() and w.rung() == 1, out)


def case_demoted_opus_record_is_a_read(w: World) -> None:
    w.run()
    check("an Opus record a second seat demoted is still a read of that head", not w.reads() and w.rung() == 1, w.reads())


def case_demoted_unread_head(w: World) -> None:
    """PRs 1535 and 1580: Opus approved, the seat without tools refused, a new head followed.
    The refusal of that seat is no open major, so nothing stands in the way of the read."""
    w.run()
    check("a second seat's refusal does not block the read after an Opus approval", w.reads() == [A], w.reads())


RELEASED = "major|wrong|q-system/a.py:3\nmajor|rejected, dry-run only|q-system/z.py:9|nonblocking"
DECORATED = "major|a|b claim has a pipe|`./q-system/a.py:3-9`"
SAME = [{"f": "q-system/a.py", "p": "@@ -1 +1 @@\n ctx\n+fix", "s": "1"}]
SHIFTED = [{"f": "q-system/a.py", "p": "@@ -9 +9 @@\n main moved\n+fix", "s": "2"}, {"f": "b.py", "p": "+x", "s": "3"}]


def case_open_major_gets_no_read(w: World) -> None:
    """623add6a's shape: another file changed, main moved under the file the major names."""
    out = w.run()
    check("an open major with no fix and no answer gets no read; the step is taken",
          not w.reads() and w.rung() == 1 and "no fix and no answer" in out, out)


def case_open_major_is_not_closed_unread(w: World) -> None:
    out = w.run()
    check("the same at rung 4: no read, and the unread head is not closed", not w.reads() and not w.closed()
          and w.rung() == 4, out)
    w.push(sha(2))
    T.at(w.env, 1)
    out = w.run()
    check("pushed again with the same open major: closed at rung 5", not w.reads() and w.closed(), out)


def case_released_major_is_not_open(w: World) -> None:
    """PR #1613 round 1: the mark of a released major was read as a file no push can fix."""
    out = w.run()
    check("a major marked nonblocking does not hold the read", w.reads() == [A], out)


def case_decorated_location_fixed(w: World) -> None:
    out = w.run()
    check("a pipe in the claim and a decorated location still name the file", w.reads() == [A], out)


def case_decorated_location_open(w: World) -> None:
    out = w.run()
    check("the same location with no fix holds the read", not w.reads() and "major on q-system/a.py has" in out, out)


def case_fixed_major_gets_its_read(w: World) -> None:
    w.run()
    check("the PR's own lines in the named file changed: it gets its read", w.reads() == [A], w.reads())


def case_answered_major_gets_its_read(w: World) -> None:
    w.run()
    check("a later comment that names the file is an answer: it gets its read", w.reads() == [A], w.reads())


def case_old_comment_is_no_answer(w: World) -> None:
    w.run()
    check("an older comment, or the reviewer's own, is no answer", not w.reads(), w.reads())


def case_gh_fault_takes_no_step(w: World) -> None:
    out = w.run()
    check("GitHub cannot be read: no read, no rung, a red line", not w.reads() and w.rung() == 0 and "the cap stays" in out, out)
    for _ in range(4):
        w.run()
    check("a GitHub outage takes no step, however long", not w.reads() and w.rung() == 0, w.row())
    w.answered()
    for _ in range(3):
        out = w.run()
    check("a diff only this PR cannot get: after 3 such runs the step, with no read", not w.reads() and w.rung() == 1, out)


def case_review_that_does_not_land(w: World) -> None:
    rungs = []
    w.answered()
    for i in range(5):
        w.push(A if i < 4 else sha(5))
        w.run()
        rungs.append((len(w.reads()), w.rung()))
    check("others get verdicts and this PR does not: 3 failed reads, then the step with no 4th",
          rungs[:4] == [(1, 0), (2, 0), (3, 0), (3, 1)], rungs)
    check("and the next rung's head can be read again", rungs[4] == (4, 2), rungs)


# Every reviewer with tools is out. The code of PR #1613 used the pass at the 3rd failed read
# and closed the PR at the 6th, with a push in between.
SEATS_OUT = {
    "a timeout": "sys.exit(124)",
    "a seat without tools": """
open(W + "/kimi.md", "w").write("FINDINGS:\\nmajor|wrong|q-system/a.py:3\\nEND FINDINGS\\n")
json.dump({"pr": 10, "verdict": "REQUEST CHANGES", "usable": True, "head_sha": w["o/r"][0]["headRefOid"],
           "review": W + "/kimi.md", "ts": "2026-11-09T05:00:00Z", "reviewed_by": "bedrock:us.moonshotai.kimi-k3.1"},
          open(W + "/reviews/o_r__pr-10.verdict.json", "w"))""",
    "no seat at all": "sys.exit(9)",
}


def case_outage_counts_nothing(w: World, seat: str) -> None:
    stand_in = w.t / "bin/reviewer"
    works = stand_in.read_text()
    stand_in.write_text("import json, os, sys\nW = os.environ['W']\nw = json.load(open(W + '/gh-world.json'))\n"
                        "open(W + '/reviewer.log', 'a').write(json.dumps([sys.argv[1], w['o/r'][0]['headRefOid']]) + chr(10))\n"
                        + SEATS_OUT[seat])
    rung = w.rung()
    w.answered(ts="2026-11-09T04:10:00Z")          # a verdict from before the outage
    for i in range(8):
        w.push(A if i < 4 else sha(5))
        out = w.run()
    row = w.reads_row()
    check(f"next rung {rung + 1}, {seat}, 8 runs and a push: no step, no read counted, the pass unused, still open",
          w.rung() == rung and not w.closed() and len(w.reads()) == 8 and not row.get("spared")
          and (row.get("landed"), row.get("fails")) == (0, 0), (w.rung(), row, out[-300:]))
    check("and the report is red", "could not finish" in out, out[-300:])
    w.answered(by=KIMI)
    w.cap()
    w.run()
    check("a verdict elsewhere by a seat without tools does not end the outage", w.reads_row().get("fails") == 0, w.reads_row())
    stand_in.write_text(works)
    w.cap()
    w.run()
    check("the seats are back: the head gets its read, and no failed try stays behind",
          w.reads_row() == {"landed": 1, "fails": 0}, w.reads_row())


def case_whose_verdict_ends_an_outage(w: World) -> None:
    m, since = _ladder_module(w), "2026-11-09T04:40:00Z"
    w.record("", {"pr": 10, "verdict": "REQUEST CHANGES", "usable": True, "head_sha": sha(3),
                  "ts": "2026-11-09T04:50:00Z", "reviewed_by": OPUS})
    got = [m.seats_answered("o/r", 10, since)]
    w.answered(ts="2026-11-09T04:39:59Z")
    got.append(m.seats_answered("o/r", 10, since))
    w.answered(by="light-lane")
    got.append(m.seats_answered("o/r", 10, since))
    w.answered()
    got.append(m.seats_answered("o/r", 10, since))
    check("only a later verdict by a model with tools on another PR, in any repo, says the seats answer",
          got == [False, False, False, True], got)


def case_cap_rate_route_keeps_the_pass(w: World) -> None:
    """The rescope for a low cap rate leaves the pass alone, and rung 6 ends it."""
    m = _ladder_module(w)
    low = dict(MOVES[0], low=True)

    def climb(rung: int, spared: bool = False) -> dict:
        return _climb_once(m, (rung, 4, 0, spared, "unread"), low)

    got = [climb(3)["next"][0][3], climb(4)["next"][0][3]]
    check("rescoped for a low cap rate at rungs 4 and 5: the pass is unused", got == [False, False], got)
    got = climb(5)
    check("rung 6 is a closing step whatever the rate says; the unread head gets its pass there",
          not got["closed"] and got["next"][0][3] is True, got)
    check("and the next one closes", bool(climb(6, spared=True)["closed"]))
    check("the note promises another rescope only while there is one",
          "to rescope again" in m.next_step_line(4, routed=True)
          and "to rescope again" not in m.next_step_line(5, routed=True))


def case_close_names_approved_work(w: World) -> None:
    m, said = _ladder_module(w), []
    m.run = lambda cmd, *_a, **_k: (said.append(cmd[-1]), (0, ""))[1]
    pr = {"number": 10, "headRefOid": A}
    for rec in ({"verdict": "APPROVE WITH NITS", "head_sha": A}, {"verdict": "REQUEST CHANGES", "head_sha": A},
                {"verdict": "APPROVE", "head_sha": sha(1)}):
        w.record("", dict(rec, usable=True))
        m.close_pr("o/r", pr, "Closed.")
    check("the close comment names approved work and its commit, so the next builder starts there",
          "APPROVED" in said[0] and A in said[0] and said[0].startswith("Closed."), said)
    check("a refused head, or an approval of another commit, claims nothing", said[1:] == ["Closed."] * 2, said)


def case_killed_run_is_a_try(w: World) -> None:
    """The state on disk while the review runs already holds the try."""
    p = w.t / "bin/reviewer"
    p.write_text("import os, shutil\nshutil.copy(os.environ['CAP_LADDER_STATE'], os.environ['W'] + '/during.json')\n")
    w.run()
    p = w.t / "during.json"
    d = json.loads(p.read_text())["ASK-1"]["unread_reads"]["o/r:sana/ask-1"] if p.exists() else "no review ran"
    check("a killed run leaves its time, so it is judged as a failed try", d == {"landed": 0, "fails": 0,
                                                                                "try_at": "2026-11-09T04:40:00Z"}, d)
    st = {"ASK-1": {"rung": 0, "unread_reads": {"o/r:sana/ask-1": {"landed": 0, "fails": 3}}}}
    (w.t / "state/state.json").write_text(json.dumps(st))
    w.reset_raises()
    w.run()
    check("three killed runs take the step with no 4th review", w.rung() == 1 and not w.raises(), (w.row(), w.raises()))


def case_push_during_the_decision(w: World) -> None:
    """Fable decides CLOSE while the author pushes: the PR stays, the next run reads the push."""
    fable = w.t / "bin/fable"
    fable.write_text(fable.read_text().replace("print(json.dumps({\"rca_path\": p}))", (
        "w['o/r'][0]['headRefOid'] = '%s'\njson.dump(w, open(W + '/gh-world.json', 'w'))\n"
        "print(json.dumps({\"rca_path\": p}))" % sha(9))))
    out = w.run()
    check("a push during the decision: not closed, no rung, red", not w.closed() and w.rung() == 3 and "is not at" in out, out)
    check("that was the branch's one pass", w.row().get("unread_reads", {}).get("o/r:sana/ask-1", {}).get("spared") is True, w.row())
    w.push(A)                                   # a read head; the decision run pushes again
    out = w.run()
    check("a push during the next decision does not stop the close", w.closed(), out)


def case_gh_fault_before_the_close(w: World) -> None:
    """GitHub cannot say where the PR is: nothing is closed and the pass is not spent."""
    out = w.run()
    check("a fault before the close: not closed, no rung, no pass spent",
          not w.closed() and w.rung() == 3 and "is not at" in out and not w.row().get("unread_reads"), (out, w.row()))


# EVERY WAY A BRANCH GOES THROUGH THE LADDER. Both majors of PR #1613 were a state nobody had
# listed. So this lists them: reads used 0 to 4, the head unread, refused or approved, the next
# rung 1 to 5, the pass used or not. From each one the real climb() is driven through every move
# below, with a new commit or none after each run, until the PR is closed. The stubs answer for GitHub,
# the reviewer and Fable; the cases above run those for real.
# A move is also made under a low cap rate, and a failed read also in an outage.
# Left out, because no move of the branch ends them: a lane marker, and GitHub giving no head
# right before a close. An outage has no end here either: it must change nothing, checked per state.
HEADS = ("unread", "refused", "approved")
MOVES = [dict(review=v, major=m, moved=d) for d in (False, True) for v, m in (
    ("refuse", ""), ("refuse+push", ""), ("approve", ""), ("approve+push", ""), ("none", ""), ("refuse", "a.py"),
    ("refuse", None))]
MOVES += [dict(m, low=True) for m in MOVES]
OUTAGE = [dict(review="none", major=m, moved=False, outage=True) for m in ("", None)]
ROUTES = [(landed, head, rung, spared) for landed in range(5) for head in HEADS for rung in range(5)
          for spared in (False, True)]


def _climb_once(m, start: tuple, move: dict) -> dict:
    """One run of climb() from `start` under one move. The next row state, what was read and closed."""
    rung, landed, fails, spared, head = start
    # `fails` counts the last try too, which is still to be judged ("try_at").
    seen = {"landed": landed, "fails": max(fails - 1, 0), **({"spared": True} if spared else {}),
            **({"try_at": "t"} if fails else {})}
    row = {"rung": rung, "unread_reads": {"o/r:sana/ask-1": seen}}
    pr = {"number": 10, "headRefName": "sana/ask-1", "headRefOid": A}
    w = {"live": A, "read": {A: head} if head != "unread" else {}, "reads": 0, "closed": ""}

    def review(*_a, **_k):
        what = move["review"]
        w["reads"] += 1
        if what != "none":
            w["read"][w["live"]] = "approved" if what.startswith("approve") else "refused"
        if what.endswith("+push"):
            w["live"] = sha(8)
        return 0

    def record(*_a, **_k):
        at = A if A in w["read"] else ""
        return {"head_sha": at, "verdict": {"approved": "APPROVE", "refused": "REQUEST CHANGES"}.get(w["read"].get(at))}

    def decide(*_a, **_k):
        if move["moved"]:
            w["live"] = sha(9)
        return {"kind": "CLOSE", "rca": "p", "text": CLOSE}

    def close(_issue, _d, _t, p, *_a, **_k):
        w["closed"] = w["read"].get(p["headRefOid"], "unread")
        return "closed"

    for name, fn in {"head_read": lambda _s, h: h in w["read"], "open_major": lambda *_a: move["major"],
                     "live_head": lambda *_a: w["live"], "run_logged": review, "review_record": record,
                     "decide": decide, "apply_decision": close, "late_lane": lambda *_a, **_k: "",
                     "rung_zero": lambda *_a: None, "split_gate": lambda *_a: (0.02 if move.get("low") else None, "n/a"),
                     "seats_answered": lambda *_a: not move.get("outage"),
                     "raise_one_round": lambda *_a: None, "rca": lambda *_a: ("p", ""), "gate_note": lambda *_a: "",
                     "ledger": lambda *_a: (0, ""), "run": lambda *_a, **_k: (0, ""), "clear_caps": lambda *_a: None,
                     "write_state": lambda *_a: None, "say": lambda *_a: None,
                     "arm_if_approved": lambda *_a: ", armed"}.items():
        assert hasattr(m, name), name
        setattr(m, name, fn)
    state = {"ASK-1": row}
    m.climb("ASK-1", ["attempts:x"], {"title": "t"}, pr, "o/r", state, True,
            [{"slug": "o/r", "path": "/nowhere"}], [])
    now = state["ASK-1"]
    s = now["unread_reads"]["o/r:sana/ask-1"]
    # A new commit, or none: the cap comes back at the head as it is now.
    return {"next": [(now["rung"], s["landed"], s["fails"] + bool(s.get("try_at")), bool(s.get("spared")), h)
                     for h in sorted({"unread", w["read"].get(w["live"], "unread")})],
            "reads": w["reads"], "closed": w["closed"]}


def _ladder_module(w: World):
    os.environ.update({k: v for k, v in w.env.items() if k.startswith("CAP_LADDER_")})
    lspec = importlib.util.spec_from_file_location("ladder_every_way", LADDER)
    m = importlib.util.module_from_spec(lspec)
    lspec.loader.exec_module(m)
    return m


def case_every_way_through(w: World) -> None:
    m = _ladder_module(w)
    done: dict = {}       # state -> (most runs to the end, most reads to the end)
    bad: list = []

    def walk(s: tuple, path: tuple) -> tuple:
        if s in path or len(path) > 60:       # 60: the rung rises for ever and no state repeats
            bad.append(("no end", (path + (s,))[-6:]))
            return (999, 999)
        if s not in done:
            runs = reads = 0
            for move in OUTAGE:
                got = _climb_once(m, s, move)
                n = got["next"][0]
                tried = got["reads"] or (move["major"] is None and n[0] == s[0])
                if tried and ((n[0], n[1], n[3]) != (s[0], s[1], s[3]) or n[2] > max(s[2], 1) or got["closed"]):
                    bad.append(("an outage changed something", s, move, got))
            for move in MOVES:
                if move.get("low") and s[0] < 3:
                    continue                  # the rate is read from rung 4 on
                got = _climb_once(m, s, move)
                if move.get("low") and s[0] < 5 and (got["closed"] or got["next"][0][3] != s[3]):
                    bad.append(("a low cap rate closed it or used the pass", s, move))
                if got["closed"] in ("unread", "approved") and not s[3]:
                    bad.append((f"closed at an {got['closed']} head with the pass unused", s, move))
                if got["closed"] and s[0] < 3:
                    bad.append(("closed before rung 4", s, move))
                for a, b in [(0, 0)] if got["closed"] else [walk(n, path + (s,)) for n in got["next"]]:
                    runs, reads = max(runs, a + 1), max(reads, b + (got["reads"] and move["review"] != "none"))
            done[s] = (runs, reads)
        return done[s]

    for landed, head, rung, used in ROUTES:
        runs, reads = walk((rung, landed, 0, used, head), ())
        if reads > 4 - landed:
            bad.append(("more than 4 reads", landed, head, rung, used, reads))
    check(f"all {len(ROUTES)} states end, under every move, with at most 4 reads and no unread or approved head "
          f"closed before the pass (longest: {max(r for r, _ in done.values())} runs)", not bad, bad[:4])


REFUSED = {"verdict": "REQUEST CHANGES", "reviewed_by": OPUS}
# PR 1535's record on 2026-12-23: Opus approved, the second seat (no tools) refused.
DEMOTED = {"verdict": "REQUEST CHANGES", "primary_verdict": "APPROVE", "verdict_from": "second-seat",
           "reviewed_by": OPUS, "primary_review": ""}


def _said(body: str, at: str = "2026-11-09T04:00:00Z") -> list:
    return [{"createdAt": at, "body": body}]


# The refused head's own lines differ from the new heads': its major was acted on.
FIXED = [{"f": "q-system/a.py", "p": "@@ -1 +1 @@\n+another fix", "s": "4"}]
OUTAGE_WORLD = {"record": REFUSED, "own_diffs": {sha(1): SAME, A: FIXED, sha(5): FIXED}, "fable": {"ASK-1": [CLOSE] * 9}}
CASES = [
    (case_every_way_through, {}),
    (case_one_read_then_the_step, {}),
    (case_approved_takes_no_step, {"answers": [{"verdict": "APPROVE WITH NITS"}]}),
    (case_keeps_pushing_ends_at_the_ladder, {"fable": {"ASK-1": [T.RCA, T.RCA, T.RCA, CLOSE]}}),
    (case_second_push_in_one_rung, {"answers": [{"push": sha(2)}]}),
    (case_last_read_is_kept_for_rung_4, {"fable": {"ASK-1": [T.RCA, CLOSE]}}),
    (case_keeps_pushing_with_no_reads_left, {"fable": {"ASK-1": [T.RCA] + [CLOSE] * 4}}),
    (case_reads_run_out, {"fable": {"ASK-1": [CLOSE]}}),
    (case_pending_close_at_another_head, {}),
    (case_pending_close_after_the_pass, {}),
    (case_delta_tries_are_the_tries, {}),
    (case_no_new_reads_for_a_new_number, {"fable": {"ASK-1": [CLOSE]}}),
    (case_no_tools_is_no_read, {"record": {"verdict": "REQUEST CHANGES", "reviewed_by": KIMI, "head_sha": A}}),
    (case_read_by_tools_is_a_read, {"record": dict(REFUSED, head_sha=A)}),
    (case_demoted_opus_record_is_a_read, {"record": dict(DEMOTED, head_sha=A)}),
    (case_demoted_unread_head, {"record": DEMOTED, "own_diffs": {sha(1): SAME, A: SHIFTED}}),
    (case_open_major_gets_no_read, {"record": REFUSED, "own_diffs": {sha(1): SAME, A: SHIFTED}}),
    (case_open_major_is_not_closed_unread, {"record": REFUSED, "own_diffs": {sha(1): SAME, A: SHIFTED, sha(2): SAME}, "rung": 3,
                                            "fable": {"ASK-1": [T.RCA, CLOSE]}}),
    (case_released_major_is_not_open, {"record": REFUSED, "findings": RELEASED}),
    (case_decorated_location_fixed, {"record": REFUSED, "findings": DECORATED}),
    (case_decorated_location_open, {"record": REFUSED, "findings": DECORATED,
                                    "own_diffs": {sha(1): SAME, A: SHIFTED}}),
    (case_fixed_major_gets_its_read, {"record": REFUSED}),
    (case_answered_major_gets_its_read, {"record": REFUSED, "own_diffs": {sha(1): SAME, A: SHIFTED},
                                         "comments": _said("a.py is right as it is, because ...")}),
    (case_old_comment_is_no_answer, {"record": REFUSED, "own_diffs": {sha(1): SAME, A: SHIFTED},
                                     "comments": _said("a.py is right", "2026-11-09T02:00:00Z")
                                     + _said("## Verdict: REQUEST CHANGES a.py")}),
    (case_gh_fault_takes_no_step, {"record": REFUSED, "own_diffs": {A: "fault"}}),
    (case_review_that_does_not_land, {"answers": [{"none": 1}] * 3}),
    *[(functools.partial(case_outage_counts_nothing, seat=seat), dict(OUTAGE_WORLD, rung=rung))
      for seat in SEATS_OUT for rung in (3, 4)],
    (case_whose_verdict_ends_an_outage, {}),
    (case_cap_rate_route_keeps_the_pass, {}),
    (case_close_names_approved_work, {}),
    (case_killed_run_is_a_try, {}),
    (case_push_during_the_decision, {"rung": 3, "record": dict(REFUSED, head_sha=A), "fable": {"ASK-1": [CLOSE, CLOSE]}}),
    (case_gh_fault_before_the_close, {"rung": 3, "record": dict(REFUSED, head_sha=A), "fable": {"ASK-1": [CLOSE]},
                                      "head_fault": True}),
]


def main() -> int:
    only = sys.argv[1:]
    for case, kw in CASES:
        if only and getattr(case, "func", case).__name__ not in only:
            continue
        with tempfile.TemporaryDirectory() as td:
            case(World(td, **kw))
    print(("PASS" if not FAILS else "FAIL") + f": {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
