#!/usr/bin/env python3
"""cap-ladder.py takes steps side by side, and asks again when what turned it away ends (ASK-7786).

2026-12-24, 4:51 to 5:33 AM PT: one lock covered each run, reviews included. PRs 1564, 1656 and
1660 were read one after another while 1595, which others waited for, stood outside. And the
ladder turned away from a run that ended five seconds later, and looked again two hours after.

Everything runs in a temp world with the real ladder. The job is a stand-in that does what
launchd does: one pass at a time, and a start that comes during a pass runs after it.

Run: python3 test_cap_ladder_side_by_side.py [case]   (exit 0 = pass)
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import signal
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
FAILS: list = []

# A reviewer that takes a while. It logs when it began and ended, and approves the head.
REVIEWER = r'''
import json, os, sys, time
W, n = os.environ["W"], sys.argv[1]
p = next(p for p in json.load(open(W + "/gh-world.json"))["o/r"] if str(p["number"]) == n)
a = time.time()
open(W + "/began.log", "a").write(json.dumps([n, p["headRefOid"], a, os.getppid()]) + "\n")
time.sleep(float(open(W + "/takes").read()))
md = W + "/review-" + n + ".md"
open(md, "w").write("FINDINGS:\nEND FINDINGS\n")
json.dump({"pr": int(n), "verdict": "APPROVE", "usable": True, "head_sha": p["headRefOid"], "review": md,
           "ts": "2026-11-09T05:00:00Z", "reviewed_by": "claude-opus-5"},
          open(W + "/reviews/o_r__pr-" + n + ".verdict.json", "w"))
open(W + "/ended.log", "a").write(json.dumps([n, a, time.time()]) + "\n")
'''
# launchctl for one job, as measured on 2026-12-24 (ASK-7973): a start during a run answers 0 and is
# dropped. The first stand-in kept it, and every wake-up test was green on a launchd that is not there.
LAUNCHCTL = r'''
import fcntl, os, subprocess, sys, time
W, what = os.environ["W"], sys.argv[1]
if what == "run":
    subprocess.run([sys.executable, os.environ["LADDER"], "--apply"])
    time.sleep(float(os.environ.get("JOB_TAIL", "0")))
    open(W + "/job.done", "a").write("done\n")
    sys.exit(0)
one_at_a_time = open(W + "/launchctl.lock", "w")
fcntl.flock(one_at_a_time, fcntl.LOCK_EX)
job = open(W + "/job.running", "a+")
try:
    fcntl.flock(job, fcntl.LOCK_EX | fcntl.LOCK_NB)
    going = False
except OSError:
    going = True
if what == "print":
    log = W + "/kicks.log"
    print("\truns = %d" % (len(open(log).readlines()) if os.path.exists(log) else 0))
    if going:
        print("\tpid = " + open(W + "/job.pid").read())
elif going:
    open(W + "/dropped.log", "a").write("dropped\n")
else:
    open(W + "/kicks.log", "a").write("kick\n")
    p = subprocess.Popen([sys.executable, __file__, "run"], start_new_session=True, pass_fds=[job.fileno()],
                         stdin=subprocess.DEVNULL, stdout=open(W + "/job.log", "a"), stderr=subprocess.STDOUT)
    open(W + "/job.pid", "w").write(str(p.pid))
'''


def check(name: str, ok: bool, detail=None) -> None:
    print(("  ok   " if ok else "  FAIL ") + name)
    if not ok:
        FAILS.append(name)
        print("      ", str(detail)[-1500:])


def pr(n: int, **kw) -> dict:
    return dict({"number": 10 * n, "headRefName": f"sana/ask-{n}", "headRefOid": format(n, "x").rjust(40, "a"),
                 "title": f"fix (ASK-{n})", "baseRefName": "main", "url": f"u/{10 * n}", "mergeable": "MERGEABLE",
                 "state": "OPEN"}, **kw)


def until(what, limit: float = 90):
    end = time.time() + limit
    while time.time() < end:
        got = what()
        if got:
            return got
        time.sleep(0.2)
    return what()


class World:
    """PRs 10, 20, ... of ASK-1, ASK-2, ..., each at its review cap with a head nobody has read."""

    def __init__(self, td: str, prs: int = 1, takes: float = 0.1):
        self.t = Path(td)
        self.env = T.make_world(self.t)
        (self.t / "repo").mkdir()
        (self.t / "reviews/codex").mkdir()
        (self.t / "bin/slow-reviewer").write_text(REVIEWER)
        (self.t / "bin/launchctl").write_text(LAUNCHCTL)
        (self.t / "takes").write_text(str(takes))
        py = sys.executable
        self.env.update(KIPI_NOTIFY="/usr/bin/true", CAP_LADDER_REVIEWER=f"{py} {self.t}/bin/slow-reviewer", LADDER=str(LADDER),
                        KIPI_LAUNCHCTL=f"{py} {self.t}/bin/launchctl", KIPI_START_POLL="0.05",
                        KIPI_STATE_DIR=str(self.t / "starts"),
                        CAP_LADDER_TARGETS=json.dumps([{"slug": "o/r", "project": "kipi-system",
                                                        "path": str(self.t / "repo")}]))
        issues = range(1, prs + 1)
        lin = json.loads((self.t / "linear.json").read_text()) if (self.t / "linear.json").exists() else {}
        T.world(self.env, **{"o/r": [pr(i) for i in issues]})
        lin = json.loads((self.t / "linear.json").read_text())
        for i in issues:
            lin[f"ASK-{i}"] = dict(lin["ASK-1"], title=f"ticket {i}")
            (self.t / f"reviews/.round-cap-o_r-pr-{10 * i}").write_text("")
        (self.t / "linear.json").write_text(json.dumps(lin))
        self.base = self.t / "state"

    def start(self, *args) -> subprocess.Popen:
        out = open(self.t / "out.log", "a")         # a file: a pipe would stay open until the last step ends
        return subprocess.Popen([sys.executable, str(LADDER), *args], env=self.env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=subprocess.STDOUT)

    def run(self, *args) -> tuple:
        a = time.time()
        rc = self.start(*args).wait(timeout=170)
        return rc, time.time() - a

    def lines(self, name: str) -> list:
        p = self.t / name
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def text(self) -> str:
        return "".join(p.read_text() for p in (self.t / "out.log", self.t / "job.log") if p.exists())

    def kicks(self) -> int:
        p = self.t / "kicks.log"
        return len(p.read_text().splitlines()) if p.exists() else 0

    def rows(self) -> dict:
        p = self.base / "state.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def notes(self) -> dict:
        return load("steps_t", HERE.parent / "ladder_steps.py").Steps(self.base).owed()

    def quiet(self) -> bool:
        """No step holds its ticket and every start of the job has run to its end."""
        done = self.t / "job.done"
        steps = load("steps_q", HERE.parent / "ladder_steps.py").Steps(self.base)
        return (len(done.read_text().splitlines()) if done.exists() else 0) == self.kicks() and not any(
            steps.busy(i.stem) for i in (self.base / "steps").glob("*.lock"))

    def settle(self) -> None:
        """Quiet for three seconds: a step frees its locks just before it asks for a pass."""
        since = [time.time()]

        def still() -> bool:
            if not self.quiet():
                since[0] = time.time()
            return time.time() - since[0] > 3
        until(still, 120)


def most_at_once(ended: list) -> int:
    return max((sum(1 for _, a, b in ended if a <= at < b) for _, at, _ in ended), default=0)


def case_five_prs(w: World) -> None:
    rc, took = w.run("--apply", "--in-line")
    one = w.lines("ended.log")
    check("before: one after another in one run", rc == 0 and len(one) == 5 and most_at_once(one) == 1, (rc, one, w.text()))
    for name in ("began.log", "ended.log", "out.log"):
        (w.t / name).unlink()
    for i in range(1, 6):                           # five new heads
        world = json.loads((w.t / "gh-world.json").read_text())
        world["o/r"] = [dict(p, headRefOid=p["headRefOid"].replace("a", "b")) for p in world["o/r"]]
        (w.t / f"reviews/.round-cap-o_r-pr-{10 * i}").write_text("")
    (w.t / "gh-world.json").write_text(json.dumps(world))
    (w.base / "state.json").unlink()
    (w.t / "takes").write_text("8")
    rc, took = w.run("--apply")
    begun_at_end = len(w.lines("ended.log"))
    ended = until(lambda: len(w.lines("ended.log")) == 5 and w.lines("ended.log"), 150) or w.lines("ended.log")
    w.settle()
    heads = [h for _, h, *_ in w.lines("began.log")]
    check("after: three at once, never more", most_at_once(ended) == 3, ended)
    check("all five are read, each head once, and the end of a step starts the next",
          len(heads) == 5 == len(set(heads)), (heads, w.text()))
    check("the pass itself ends before the first read does", rc == 0 and begun_at_end == 0, (rc, took, begun_at_end))
    rows = w.rows()
    check("every step kept its own row in the one state file",
          sorted(rows) == [f"ASK-{i}" for i in range(1, 6)] and all(r.get("delta_reviewed") for r in rows.values()), rows)
    report = json.loads((Path(w.env["CAP_LADDER_REPORT"])).read_text())
    check("and its own row in the report", {"ASK-1", "ASK-2", "ASK-3"} <= {r["issue"] for r in report["rows"]}
          and not [k for r in report["rows"] for k in r if k.startswith("_")], report)
    check("no note is left over", w.notes() == {}, w.notes())


def case_two_runs_at_once(w: World) -> None:
    runs = [w.start("--apply"), w.start("--apply"), w.start("--issue", "ASK-1", "--apply"),
            w.start("--issue", "ASK-1", "--apply")]
    for p in runs:
        p.wait(timeout=170)
    w.settle()
    heads = [h for _, h, *_ in w.lines("began.log")]
    check("two passes and two runs by hand at once read each head once",
          sorted(heads) == sorted({h for h in heads}) and len(heads) == 2, (heads, w.text()))


def case_killed_step(w: World) -> None:
    (w.t / "takes").write_text("60")
    w.run("--apply")
    began = until(lambda: w.lines("began.log"))
    reviewer_of = lambda row: row[3]
    os.kill(reviewer_of(began[0]), signal.SIGKILL)          # the step, not its reviewer
    steps = load("steps_k", HERE.parent / "ladder_steps.py").Steps(w.base)
    free = until(lambda: not steps.busy("ASK-1"), 10)
    left = subprocess.run(["pgrep", "-f", f"{w.t}/bin/slow-reviewer"], capture_output=True, text=True).stdout
    check("what a step leaves behind does not hold its ticket", bool(free) and bool(left.strip()), (free, left))
    subprocess.run(["pkill", "-f", f"{w.t}/bin/slow-reviewer"], check=False)
    until(w.quiet, 30)
    seen = (w.rows()["ASK-1"].get("unread_reads") or {}).get("o/r:sana/ask-1") or {}
    check("a step that dies has read nothing and spent nothing", seen.get("landed") == 0 and seen.get("fails") == 0
          and not w.rows()["ASK-1"].get("rung"), w.rows())
    (w.t / "takes").write_text("0")
    w.run("--apply")
    ended = until(lambda: w.lines("ended.log"), 60)
    check("its lock went with it: the next pass reads the head", bool(ended), w.text())
    w.settle()


def case_wake(w: World) -> None:
    def wake(*args):
        return subprocess.run([sys.executable, str(LADDER), "--wake", *args], env=w.env, capture_output=True, text=True)
    p = wake("ASK-1", "--if-waiting", "--why", "converge ended")
    check("a run's end asks for nothing when the ladder waits for nothing",
          p.returncode == 0 and w.kicks() == 0 and w.notes() == {}, (p.stdout, p.stderr))
    check("a name that is no ticket is no failure and no file",
          wake("../../x").returncode == 0 and w.notes() == {}, w.notes())
    (w.t / "ps.txt").write_text("4242 bash /r/q-system/.q-system/scripts/converge.sh --issue ASK-1\n")
    w.run("--apply")
    until(lambda: w.lines("ended.log"))
    w.settle()
    check("a live run turns the ladder away: a note, no read",
          w.notes() == {"ASK-1": "back"} and [n for n, *_ in w.lines("began.log")] == ["20"], (w.notes(), w.text()))
    check("the line names what asks again", "its end asks the ladder again (--wake)" in w.text(), w.text())
    w.settle()
    check("a note that waits for a run's end starts no pass by itself", w.kicks() == 0, w.kicks())
    (w.t / "ps.txt").write_text("")
    (w.t / "reviews/.round-cap-o_r-pr-20").unlink()
    wake("ASK-1", "--if-waiting", "--why", "converge ended rc 5")
    got = until(lambda: "10" in [n for n, *_ in w.lines("ended.log")], 60)
    w.settle()
    job = (w.t / "job.log").read_text() if (w.t / "job.log").exists() else ""
    check("the run's end gets its ticket read at once", bool(got) and w.kicks() == 1, (w.kicks(), w.text()))
    check("by a pass for this ticket only", "run complete for ASK-1:" in job and "ASK-2" not in job, job)
    check("and the note is gone", w.notes() == {}, w.notes())


def case_lane_end(w: World) -> None:
    mark = [sys.executable, str(HERE.parent / "lane-mark.py")]
    lane = lambda *a: subprocess.run([*mark, *a], env=w.env, capture_output=True, text=True)
    w.env.pop("CAP_LADDER_NOW")                 # lane-mark.py stamps the real time
    lane("start", "ASK-1", "--agent", "x")
    w.run("--apply")
    check("a live lane turns the ladder away", w.notes() == {"ASK-1": "back"} and not w.lines("began.log"), (w.notes(), w.text()))
    p = lane("end", "ASK-1")
    got = until(lambda: w.lines("ended.log"), 60)
    w.settle()
    check("the lane's end gets the PR read at once", p.returncode == 0 and bool(got) and w.kicks() == 1, (p, w.kicks(), w.text()))
    lane("start", "ASK-1", "--agent", "x")
    lane("end", "ASK-1")
    w.settle()
    check("a lane nobody waited for starts nothing", w.kicks() == 1, w.kicks())


def case_half_written_note(w: World) -> None:
    m = load("steps_h", HERE.parent / "ladder_steps.py")
    s = m.Steps(w.base)
    s.owe("ASK-1", "wake", "x")
    half = w.base / "wake/.ASK-1.4242"
    half.write_text("wake")
    s.full_pass()
    got = s.scope()
    s.drop_all_but(["ASK-1"])
    check("a note another process is still writing is no note, and stays", got == {"ASK-1"} and half.exists(), got)


def case_job_end(w: World) -> None:
    """launchd ends a job's process group when the job ends. The step is not in it."""
    p = subprocess.Popen([sys.executable, w.env["LADDER"], "--apply"], env=w.env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    p.wait()
    try:
        os.killpg(p.pid, 9)
    except (ProcessLookupError, PermissionError):
        pass                                    # nobody is left in it
    check("the read outlives the end of its job", bool(until(lambda: w.lines("ended.log"), 60)), w.lines("began.log"))
    w.settle()


SHA = lambda short: short.ljust(40, "0")
REFUSED = (1648, 1639)          # 1639 is made up: a second refused PR, or nothing is passed over in the list
SEVERAL = {1648: ("not-started", SHA("508db55b7")), 1639: ("second", SHA("1639")), 1638: ("refused-redrive", SHA("bb5bc7395")),
           1580: ("live-type", SHA("b77753fb4"))}


def several(w: World, titled: bool = False) -> None:
    """ASK-7444 on 2026-12-24, as ASK-1 at rung 4: 1648 refused at its head, 1638 and 1580 approved and
    then moved, and with `titled` 1580 shares the ticket by its title only."""
    prs = [pr(1, number=n, headRefName=("claude/live" if titled and n == 1580 else f"sana/ask-1-{b}"), headRefOid=h)
           for n, (b, h) in SEVERAL.items()]
    world = json.loads((w.t / "gh-world.json").read_text())
    (w.t / "gh-world.json").write_text(json.dumps(dict(world, **{"o/r": prs})))
    for n, (_, h) in SEVERAL.items():
        (w.t / f"reviews/.round-cap-o_r-pr-{n}").write_text("")
        (w.t / f"reviews/o_r__pr-{n}.verdict.json").write_text(json.dumps(
            {"pr": n, "verdict": "REQUEST CHANGES" if n in REFUSED else "APPROVE", "usable": True, "round": 4,
             "usable_round": 4, "head_sha": h if n in REFUSED else "e" * 40, "reviewed_by": "claude-opus-5",
             "ts": "2026-11-09T03:00:00Z"}))
    w.base.mkdir(exist_ok=True)
    (w.base / "state.json").write_text(json.dumps({"ASK-1": {"rung": 4}}))
    T.finish_ran(w.env, "ASK-1", 1648, "sana/ask-1-not-started", SEVERAL[1648][1])


def case_every_pr_of_a_ticket(w: World) -> None:
    several(w)
    read = lambda: [n for n, *_ in w.lines("began.log")]
    w.run("--issue", "ASK-1")
    dry = w.text()
    check("the announced step is the read of the next PR, and --rung is refused before it",
          "before that rung:" in dry and "PR #1638" in dry and w.run("--issue", "ASK-1", "--rung", "decide")[0] == 5, dry)
    w.run("--apply", "--in-line")
    check("a PR refused at its head is passed over: the next one with an unread head is read",
          read() == ["1638"] and w.rows()["ASK-1"]["rung"] == 4, (read(), w.text()))
    rep = [r for r in json.loads((w.base / "report.json").read_text())["rows"] if r["issue"] == "ASK-1"]
    check("the report names the PR that was read", rep[-1].get("pr") == 1638, rep)
    w.run("--apply", "--in-line")
    check("the run after it reads the one after that, and still no rung",
          read() == ["1638", "1580"] and w.rows()["ASK-1"]["rung"] == 4, (read(), w.text()))
    # A fourth PR of the ticket (1640 that day): unread, with no cap of its own, so not the ladder's.
    world = json.loads((w.t / "gh-world.json").read_text())
    other = pr(1, number=1640, headRefName="sana/ask-1-test-folders", headRefOid=SHA("058a245fe"))
    (w.t / "gh-world.json").write_text(json.dumps(dict(world, **{"o/r": [*world["o/r"], other]})))
    (w.t / "out.log").unlink()
    w.run("--apply", "--in-line")
    check("no closing rung while a PR that is not the ladder's is unread, and the ladder does not read it",
          "PR #1640 of this ticket has an unread head" in w.text() and len(read()) == 2
          and w.rows()["ASK-1"]["rung"] == 4, (read(), w.text()))
    (w.t / "reviews/o_r__pr-1640.verdict.json").write_text(json.dumps(
        {"pr": 1640, "verdict": "APPROVE", "usable": True, "head_sha": SHA("058a245fe"), "reviewed_by": "claude-opus-5"}))
    (w.t / "out.log").unlink()
    w.run("--apply", "--in-line")
    check("with every head read the ticket is judged again", "unread head" not in w.text() and T.log(w.env, "fable"), w.text())


def case_closing_rung_from_a_pass(w: World) -> None:
    """--issue by hand refuses a closing rung without its name. A step that a pass started is no hand."""
    several(w)
    for n in (1639, 1638, 1580):
        world = json.loads((w.t / "gh-world.json").read_text())
        (w.t / "gh-world.json").write_text(json.dumps(dict(world, **{"o/r": [p for p in world["o/r"] if p["number"] != n]})))
    hand = w.run("--issue", "ASK-1", "--apply")[0]
    check("a run by hand is refused before it asks a model",
          hand != 0 and "pass --rung decide" in w.text() and not T.log(w.env, "fable"), (hand, w.text()))
    (w.t / "out.log").unlink()
    w.run("--apply")
    asked = until(lambda: T.log(w.env, "fable"), 60)
    w.settle()
    check("a pass gets its closing rung taken by the step", bool(asked) and "pass --rung decide" not in w.text(), w.text())


def case_ticket_prs_side_by_side(w: World) -> None:
    several(w, titled=True)
    w.run("--apply")
    got = until(lambda: len(w.lines("ended.log")) == 2, 90)
    w.settle()
    check("one pass, and the ends of the steps get every PR of the ticket read, by branch or by title",
          bool(got) and [n for n, *_ in w.lines("began.log")] == ["1638", "1580"], (w.lines("began.log"), w.text()))


def case_ci_of_a_sibling(w: World) -> None:
    several(w)
    world = json.loads((w.t / "gh-world.json").read_text())
    for p in world["o/r"][1:]:
        p["statusCheckRollup"] = [{"__typename": "CheckRun", "name": "verify", "status": "IN_PROGRESS"}]
    (w.t / "gh-world.json").write_text(json.dumps(world))
    w.run("--apply", "--in-line")
    check("while CI runs on them nothing is read and no rung is taken",
          not w.lines("began.log") and w.rows()["ASK-1"]["rung"] == 4 and "a CI check still runs" in w.text(), w.text())


def case_wake_during_a_pass(w: World) -> None:
    """A note that comes after the pass has read the notes, while the job still runs."""
    w.env["JOB_TAIL"] = "4"
    (w.t / "reviews/.round-cap-o_r-pr-10").unlink()          # nothing to do for the first pass
    subprocess.run([sys.executable, str(w.t / "bin/launchctl"), "kickstart", "x"], env=w.env)
    until(lambda: "run complete" in w.text(), 60)
    (w.t / "reviews/.round-cap-o_r-pr-10").write_text("")
    for _ in range(2):
        subprocess.run([sys.executable, str(LADDER), "--wake", "ASK-1", "--why", "cap"], env=w.env, capture_output=True)
    got = until(lambda: w.lines("ended.log"), 40)
    w.settle()
    check("a wake-up during a pass gets its PR read right after it, not at the next clock run",
          bool(got) and w.notes() == {}, (w.notes(), w.kicks(), w.text()))
    check("two of them are one start", w.kicks() == 2, w.kicks())


def case_wake_during_a_step(w: World) -> None:
    (w.t / "takes").write_text("6")
    w.run("--apply")
    until(lambda: w.lines("began.log"))
    subprocess.run([sys.executable, str(LADDER), "--wake", "ASK-1", "--why", "cap"], env=w.env, capture_output=True)
    until(lambda: "its step runs in another process" in w.text(), 60)
    check("a pass that finds the step running leaves the note for it", w.notes() == {"ASK-1": "wake"}, (w.notes(), w.text()))
    until(lambda: w.kicks() == 2, 60)
    w.settle()
    check("the step reads the note at its end and asks for a pass", w.kicks() == 2 and w.notes() == {}, (w.kicks(), w.notes(), w.text()))
    check("and the head is still read once", len(w.lines("began.log")) == 1, w.lines("began.log"))


def case_rows(w: World) -> None:
    os.environ["CAP_LADDER_STATE"] = str(w.base / "state.json")
    a, b = load("ladder_a", LADDER), load("ladder_b", LADDER)
    a.write_state({"ASK-1": {"rung": 1}, "ASK-2": {"rung": 1}, "ASK-3": {"rung": 1}})
    mine, theirs = a.track(a.read_state()), b.track(b.read_state())
    mine["ASK-1"]["rung"], theirs["ASK-2"]["rung"] = 2, 2
    theirs.pop("ASK-3")
    b.write_state(theirs)
    a.write_state(mine)
    rung = {i: r["rung"] for i, r in w.rows().items()}
    check("two runs that read the same file both keep their rows", rung == {"ASK-1": 2, "ASK-2": 2}, rung)
    mine["ASK-2"] = {"rung": 9}
    a.write_state(mine)
    check("a row another run changed since is not written over", w.rows()["ASK-2"] == {"rung": 2}, w.rows())
    a.refresh(mine, "ASK-2")
    mine["ASK-2"]["rung"] = 3
    a.write_state(mine)
    check("read again under its lock, it is this run's to write", w.rows()["ASK-2"] == {"rung": 3}, w.rows())


def case_order(w: World) -> None:
    git = lambda *a: subprocess.run(["git", "-C", str(w.t / "repo"), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                    capture_output=True, text=True, check=True).stdout.strip()
    def commit(branch: str, frm: str) -> str:
        git("checkout", "-q", "-B", branch, frm)
        git("commit", "-q", "--allow-empty", "-m", branch)
        return git("rev-parse", "HEAD")
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "main")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    h2 = commit("two", "main")
    h9 = commit("nine", "two")                      # PR 90's branch holds PR 20's commit
    for name, path in (("CAP_LADDER_STATE", w.base / "state.json"), ("KIPI_LANES_DIR", w.t / "lanes"),
                       ("CAP_LADDER_LINEAR_FIXTURE", w.t / "linear.json")):
        os.environ[name] = str(path)
    os.environ["CAP_LADDER_NOW"] = w.env["CAP_LADDER_NOW"]
    m = load("ladder_order", LADDER)
    lin = json.loads((w.t / "linear.json").read_text())
    block = lambda who, state: {"nodes": [{"type": "blocks", "relatedIssue": {"identifier": who, "state": {"type": state}}}]}
    lin["ASK-3"]["relations"], lin["ASK-5"]["relations"] = block("ASK-70", "started"), block("ASK-71", "completed")
    (w.t / "linear.json").write_text(json.dumps(lin))
    (w.t / "lanes").mkdir(exist_ok=True)
    for i, (until_, on) in enumerate((("2026-11-09T09:00:00Z", "o/r#40"), ("2026-11-09T01:00:00Z", "o/r#50"))):
        (w.t / f"lanes/ASK-8{i}.json").write_text(json.dumps(
            {"issue": f"ASK-8{i}", "agent": "x", "since": "2026-11-09T00:30:00Z", "until": until_, "holds": [{"on": on}]}))
    prs = {f"ASK-{i}": pr(i) for i in range(1, 7)}
    prs["ASK-2"]["headRefOid"] = h2
    listed = [("o/r", p) for p in prs.values()] + [("o/r", pr(9, headRefOid=h9))]
    caps = {i: ["x"] for i in prs}
    state = {"ASK-60": {"held": True, "decision": {"target_kind": "ticket", "target": "ASK-6"}}}
    who = m.waited_for(caps, prs, {(i, p["number"]): "o/r" for i, p in prs.items()}, state, listed,
                       [{"slug": "o/r", "path": str(w.t / "repo")}])
    check("who waits: commits in another branch, a Linear block, a live lane's hold, the ladder's own hold",
          who == {"ASK-1": set(), "ASK-2": {"#90"}, "ASK-3": {"ASK-70"}, "ASK-4": {"ASK-80"}, "ASK-5": set(),
                  "ASK-6": {"ASK-60"}}, who)
    old, new = "2026-11-08T01:00:00+00:00", "2026-11-09T04:30:00+00:00"
    state = {"ASK-1": {"last_step_at": old}, "ASK-2": {"last_step_at": new}, "ASK-4": {"last_step_at": old}}
    check("waited for first, then never started, then the oldest start; a start 10 minutes ago waits its turn",
          m.in_order(caps, state, who) == ["ASK-3", "ASK-6", "ASK-4", "ASK-5", "ASK-1", "ASK-2"],
          m.in_order(caps, state, who))
    check("with nobody waiting, the longest wait goes first",
          m.in_order(caps, state, {}) == ["ASK-3", "ASK-5", "ASK-6", "ASK-1", "ASK-4", "ASK-2"], m.in_order(caps, state, {}))


def case_watcher(w: World) -> None:
    """1595's runs of 5:21 and 5:31 AM PT: a watcher's text held the review command and the number."""
    os.environ["CAP_LADDER_STATE"] = str(w.base / "state.json")
    m = load("ladder_live", LADDER)
    r = "/x/q-system/.q-system/scripts/pr-review-agent.sh"
    rows = {"/bin/zsh -c until ! pgrep -f 'pr-review-agent.sh 1595' >/dev/null; do sleep 20; done": False,
            f"/bin/zsh -c while ps -axo command | grep -q bash {r} 1595 --issue ASK-4947 --post; do sleep 9; done": False,
            f"/bin/zsh -c cd /d && bash {r} 1595 --issue ASK-4947 --post > /tmp/l 2>&1; echo RC": False,
            "python3 -c import subprocess; subprocess.run(['pgrep','-f','pr-review-agent.sh 1595'])": False,
            "tail -f /tmp/pr-review-agent.sh-1595.log": False,
            f"bash {r} 1595 --issue ASK-4947 --post": True, f"/bin/bash {r} 1595 --post": True}
    m.own_chain = lambda: set()
    got = {}
    for row in rows:
        m.run = lambda *a, _r=row, **k: (0, f"4242 {_r}\n")
        got[row] = m.live("ASK-4947", {"number": 1595, "headRefName": "sana/ask-4947-run-after-merge"})
    check("a watcher that names the review is no review; the review itself is", got == rows, got)


CASES = [(case_five_prs, {"prs": 5}), (case_two_runs_at_once, {"prs": 2, "takes": 3}), (case_killed_step, {}),
         (case_wake, {"prs": 2}), (case_lane_end, {}), (case_half_written_note, {}), (case_job_end, {}), (case_every_pr_of_a_ticket, {}),
         (case_closing_rung_from_a_pass, {}), (case_ticket_prs_side_by_side, {}), (case_ci_of_a_sibling, {}), (case_wake_during_a_step, {}), (case_wake_during_a_pass, {}),
         (case_rows, {}), (case_order, {"prs": 6}),
         (case_watcher, {})]


def main() -> int:
    names = sys.argv[1:]
    for case, kw in CASES:
        if names and case.__name__ not in names:
            continue
        print(case.__name__)
        before = dict(os.environ)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            case(World(td, **kw))
        os.environ.clear()
        os.environ.update(before)
    print(("PASS" if not FAILS else "FAIL") + f": {len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
