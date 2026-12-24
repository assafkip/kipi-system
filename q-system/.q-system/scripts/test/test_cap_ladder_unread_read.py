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


def case_reads_run_out(w: World) -> None:
    """Under the 1-in-10 cap rate rung 4+ reroutes for ever, so only the count ends the reads."""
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


def case_delta_tries_are_the_tries(w: World) -> None:
    """delta_review() failed 3 times at this head: no three more here."""
    st = {"ASK-1": {"rung": 0, "delta_failed": {"o/r#10": 3}, "delta_reviewed": {"o/r#10": {"head": A, "rc": 1}}}}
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


def case_review_that_does_not_land(w: World) -> None:
    rungs = []
    for i in range(4):
        w.push(A if i < 3 else sha(5))
        w.run()
        rungs.append((len(w.reads()), w.rung()))
    check("a review that does not land spends no rung twice; the 3rd failure takes the step",
          rungs[:3] == [(1, 0), (2, 0), (3, 1)], rungs)
    check("and the next rung's head can be read again", rungs[3] == (4, 2), rungs)


def case_killed_run_is_a_try(w: World) -> None:
    """The state on disk while the review runs already holds the try."""
    p = w.t / "bin/reviewer"
    p.write_text("import os, shutil\nshutil.copy(os.environ['CAP_LADDER_STATE'], os.environ['W'] + '/during.json')\n")
    w.run()
    p = w.t / "during.json"
    d = json.loads(p.read_text())["ASK-1"]["unread_reads"]["o/r:sana/ask-1"] if p.exists() else "no review ran"
    check("a killed run counts as a failed try", d == {"landed": 0, "fails": 1}, d)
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


REFUSED = {"verdict": "REQUEST CHANGES", "reviewed_by": OPUS}
# PR 1535's record on 2026-12-23: Opus approved, the second seat (no tools) refused.
DEMOTED = {"verdict": "REQUEST CHANGES", "primary_verdict": "APPROVE", "verdict_from": "second-seat",
           "reviewed_by": OPUS, "primary_review": ""}


def _said(body: str, at: str = "2026-11-09T04:00:00Z") -> list:
    return [{"createdAt": at, "body": body}]


CASES = [
    (case_one_read_then_the_step, {}),
    (case_approved_takes_no_step, {"answers": [{"verdict": "APPROVE WITH NITS"}]}),
    (case_keeps_pushing_ends_at_the_ladder, {"fable": {"ASK-1": [T.RCA, T.RCA, T.RCA, CLOSE]}}),
    (case_second_push_in_one_rung, {"answers": [{"push": sha(2)}]}),
    (case_reads_run_out, {"fable": {"ASK-1": [CLOSE]}}),
    (case_pending_close_at_another_head, {}),
    (case_delta_tries_are_the_tries, {}),
    (case_no_new_reads_for_a_new_number, {"fable": {"ASK-1": [CLOSE]}}),
    (case_no_tools_is_no_read, {"record": {"verdict": "REQUEST CHANGES", "reviewed_by": KIMI, "head_sha": A}}),
    (case_read_by_tools_is_a_read, {"record": dict(REFUSED, head_sha=A)}),
    (case_demoted_opus_record_is_a_read, {"record": dict(DEMOTED, head_sha=A)}),
    (case_demoted_unread_head, {"record": DEMOTED, "own_diffs": {sha(1): SAME, A: SHIFTED}}),
    (case_open_major_gets_no_read, {"record": REFUSED, "own_diffs": {sha(1): SAME, A: SHIFTED}}),
    (case_open_major_is_not_closed_unread, {"record": REFUSED, "own_diffs": {sha(1): SAME, A: SHIFTED}, "rung": 3,
                                            "fable": {"ASK-1": [CLOSE]}}),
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
    (case_killed_run_is_a_try, {}),
    (case_push_during_the_decision, {"rung": 3, "record": dict(REFUSED, head_sha=A), "fable": {"ASK-1": [CLOSE]}}),
]


def main() -> int:
    only = sys.argv[1:]
    for case, kw in CASES:
        if only and case.__name__ not in only:
            continue
        with tempfile.TemporaryDirectory() as td:
            case(World(td, **kw))
    print(("PASS" if not FAILS else "FAIL") + f": {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
