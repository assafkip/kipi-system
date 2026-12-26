#!/usr/bin/env python3
"""A scheduled run that never ends is ended, and a slow one is not (ASK-6847).

Every case runs on a temp folder. The one process ended here is one this test starts."""
import contextlib
import importlib.util
import io
import json
import os
import plistlib
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wd = load("launchd-health-check")
TMP = Path(tempfile.mkdtemp())
wd.LAUNCH_AGENTS = TMP / "agents"
wd.LAUNCH_AGENTS.mkdir()
wd.RUN_DIR, wd.ENDED_LOG, wd.LAUNCHD_LOG = TMP, TMP / "ended.log", TMP / "launchd.log"
wd.END_FILE = TMP / "run-limits-end.txt"
FAILED = []
JOB = "com.kipi.example"


def check(name, got, want):
    print(("ok   " if got == want else "FAIL ") + name + ("" if got == want else f": got {got!r}, want {want!r}"))
    if got != want:
        FAILED.append(name)


def test_every_case():
    def machine(pid, age, cpu=1.0, keep=False, extra=None):
        """One running job as launchctl and ps would show it."""
        wd.own_jobs = lambda: {JOB: keep}
        wd.live_jobs = lambda: {JOB: pid}
        wd.processes = lambda: {pid: {"ppid": 1, "age": age, "cpu": cpu, "args": "python3 /x/drop.py --token=SECRET"},
                                **(extra or {})}
        wd._lsof = lambda pids, *flags: ["/x/followups.lock", "10.0.0.1:5->1.2.3.4:443"]


    def log_runs(*rows):
        wd.LAUNCHD_LOG.write_text("".join(
            f"2026-12-23 {at} (gui/501/{JOB} [{pid}]) <Notice>: exited due to {how}, ran for {ms}ms\n"
            for at, pid, how, ms in rows))


    ended = []

    def end(label, pid):
        """An end that worked, as end_run leaves it: the mark and the pid that is gone."""
        ended.append(pid)
        wd.end_mark(label).write_text(f"{pid}\n")
        return True

    wd.end_job = end
    T = 1_800_000_000

    # the limit comes from the job's own finished runs
    log_runs(*[(f"10:0{i}:00.000001", i, "exit(0)", 600_000) for i in range(6)],
             ("10:09:00.000001", 9, "SIGTERM | sent by bash[3]", 99_000_000))
    machine(77, age=40 * 60)
    check("40 min is inside 5 times a 10 min run", wd.run_limits(False, T), [])
    state = json.loads((TMP / "state.json").read_text())
    check("a run ended by a signal teaches no length", state["runs"][JOB], [600.0] * 6)
    wd.run_limits(False, T + 300)
    check("the log is there before the first hang", wd.ENDED_LOG.read_text(), "")
    reader = next(c for c in json.loads((SCRIPTS.parent / "problem-classes.json").read_text())["classes"]
                  if c["id"] == "C22")["symptom"][0]["re"]
    read = lambda: len(re.findall(reader, wd.ENDED_LOG.read_text()))  # noqa: E731
    check("a line already read is not counted twice",
          len(json.loads((TMP / "state.json").read_text())["runs"][JOB]), 6)
    check("no history: four hours", wd.limit_for([5.0] * 4), 4 * 3600)
    check("a job of seconds: half an hour", wd.limit_for([5.0] * 9), 1800)

    # past the limit and sitting: reported only, once, until the file allows more
    machine(77, age=60 * 60)
    for i in range(2):
        wd.run_limits(False, T + 600 + i)
    check("report only: nothing is ended", ended, [])
    check("one would-end line for one run",
          [l.split(" ", 1)[1][:9] for l in wd.ENDED_LOG.read_text().splitlines()], ["would end"])
    check("the longest sit is kept", json.loads((TMP / "state.json").read_text())["sat"][JOB], 601)
    check("problem class C22 reads a would-end line", read(), 1)
    wd.NEVER_END[JOB] = "writes into several repos"
    check("report only does not say it would end a job that is never ended",
          " kept " in "".join(wd.run_limits(True, T + 601)), True)
    wd.ENDED_LOG.unlink()
    wd.END_FILE.write_text("*\n")
    wd.run_limits(False, T + 602)
    check("a job that writes into repos is never ended", (ended, " kept " in wd.ENDED_LOG.read_text()), ([], True))
    check("problem class C22 reads a kept line", read(), 1)
    del wd.NEVER_END[JOB]
    wd.ENDED_LOG.unlink()

    # an end that failed is on record for C22 and is no exemption
    wd.end_job = lambda label, pid: False
    wd.run_limits(False, T + 602)
    check("problem class C22 reads a failed end", (" could not end " in wd.ENDED_LOG.read_text(), read()), (True, 1))
    check("a run that could not be ended is not exempt", wd.ended_by_limit(JOB), False)
    wd.ENDED_LOG.unlink()

    # the pass hits its own limit while it ends a job, or the end times out: only a run that
    # took our signal is exempt. Its own exit and its own watchdog's SIGTERM stay failures.
    class Cut(BaseException):
        pass

    before = wd.RUN_DIR.joinpath("state.json").read_text()
    for fault in (Cut(), subprocess.TimeoutExpired(["launchctl", "list"], 30)):
        for sent in (False, True):
            def cut(label, pid):
                if sent:
                    wd.end_mark(label).write_text(f"{pid}\n")
                raise fault
            wd.end_job, name = cut, f"{type(fault).__name__}, signal sent {sent}"
            with contextlib.suppress(Cut):
                wd.run_limits(False, T + 602)
            check(f"{name}: a run that still lives is no exemption", wd.ended_by_limit(JOB), False)
            for how in ("exit(3)", "SIGTERM | sent by bash[3]"):
                log_runs(("10:30:00.000001", 77, how, 5000))
                check(f"{name}: {how}", wd.ended_by_limit(JOB), sent)
            log_runs(("10:30:00.000001", 78, "SIGTERM | sent by bash[3]", 5000))
            check(f"{name}: a signal to another run says nothing", wd.ended_by_limit(JOB), False)
            log_runs()
            wd.end_mark(JOB).unlink(missing_ok=True)
    wd.end_job = end
    wd.end_mark(JOB).write_text("77\n")
    check("a mark with no exit on record is no exemption",
          (wd.end_mark("com.kipi.b").write_text("5\n"), wd.ended_by_limit("com.kipi.b")), (2, False))
    # the mark stays while its run lives and while its exit is the newest one, then it goes
    machine(77, age=5)
    wd.run_limits(False, T + 602)
    check("the mark of a run that still lives is kept", wd.marked(JOB), 77)
    log_runs(("10:31:00.000001", 77, "SIGTERM | sent by bash[3]", 5000))
    machine(79, age=5)
    wd.run_limits(False, T + 602)
    check("the mark of the newest exit is kept", (wd.marked(JOB), wd.ended_by_limit(JOB)), (77, True))
    log_runs(("10:32:00.000001", 79, "exit(0)", 5000))
    machine(80, age=5)
    wd.run_limits(True, T + 602)
    check("a dry pass drops no mark", wd.marked(JOB), 77)
    wd.run_limits(False, T + 602)
    check("a later exit drops the mark", wd.marked(JOB), None)
    log_runs()
    wd.RUN_DIR.joinpath("state.json").write_text(before)
    machine(77, age=60 * 60)

    # allowed: ended, with one line
    wd.run_limits(False, T + 603)
    check("ended once it sat ten minutes past its limit", ended, [77])
    line = wd.ENDED_LOG.read_text()
    check("one line", line.count("\n"), 1)
    check("problem class C22 reads an ended line", read(), 1)
    check("it names the job and what it waited on",
          f"ended {JOB} after 60 min (limit 50): no processor time" in line
          and "drop.py, lock followups.lock, network 1.2.3.4:443" in line, True)
    check("no argument is printed", "SECRET" in line, False)

    # no ticket for it, in either detector, until a later run finishes
    check("ended by the limit", wd.ended_by_limit(JOB), True)
    wd.job_status = lambda label: ("failing", 143)
    check("launchd-health files nothing", wd.status_problem(JOB, set()), None)
    real = wd.LAUNCH_AGENTS, wd.load_paused_labels, wd.paused_route_consumer_labels, wd.stale_copy_problems
    wd.LAUNCH_AGENTS = wd.RUN_DIR / "no-plists"
    wd.load_paused_labels = wd.paused_route_consumer_labels = lambda *a: {JOB}
    wd.stale_copy_problems = lambda: []
    check("nor for a paused job that has no plist any more", wd.discover_problems(), [])
    wd.LAUNCH_AGENTS, wd.load_paused_labels, wd.paused_route_consumer_labels, wd.stale_copy_problems = real
    fh = load("fleet-health-daily")
    fh._watchdog = lambda: wd
    fh.job_prefixes = lambda: ("com.kipi.",)
    fake = subprocess.CompletedProcess([], 0, f"PID\tStatus\tLabel\n-\t-15\t{JOB}\n")
    real_run, subprocess.run = subprocess.run, lambda *a, **k: fake
    check("fleet-health files nothing", fh.detect_failing_jobs(None, verdicts={}), [])
    subprocess.run = real_run
    log_runs(("11:00:00.000001", 88, "exit(3)", 5000))
    machine(89, age=5)
    wd.run_limits(False, T + 900)
    check("a later real failure is a failure again", wd.status_problem(JOB, set()), (JOB, "failing", "exit 143"))
    log_runs(("11:10:00.000001", 77, "exit(3)", 5000))
    check("a later run with the old pid is not exempt", wd.ended_by_limit(JOB), False)

    # past the limit but working: left alone, until the far limit
    ended.clear()
    for i, cpu in enumerate((1.0, 9.0, 17.0, 25.0)):
        machine(90, age=204 * 60, cpu=cpu)
        wd.run_limits(False, T + 2000 + 300 * i)
    check("a slow run that works is left alone at 204 min", ended, [])
    machine(90, age=6 * 3600 + 1, cpu=99.0)
    wd.run_limits(False, T + 3200)
    check("a busy run ends past the far limit", ended, [90])

    # a gap in the checks proves nothing: the Mac slept
    ended.clear()
    machine(91, age=5 * 3600)
    wd.run_limits(False, T + 5000)
    wd.run_limits(False, T + 5000 + 8 * 3600)
    check("not ended on the first check after a sleep", ended, [])

    # an always-on job is asked, never timed
    (TMP / "state.json").unlink()
    wd.LAUNCHD_LOG.write_text("")
    machine(92, age=13 * 86400, keep=True)
    wd.answers = lambda pid: True
    for i in range(5):
        wd.run_limits(False, T + 40000 + 300 * i)
    check("13 days old and answering: left alone", ended, [])
    state = json.loads((TMP / "state.json").read_text())
    state["runs"][JOB] = [120.0] * 5  # what a short crash loop leaves behind
    (TMP / "state.json").write_text(json.dumps(state))
    for i in range(3):
        wd.run_limits(False, T + 41000 + 300 * i)
    check("five quick crashes do not time a server that answers", ended, [])
    wd.answers = lambda pid: None
    wd.run_limits(False, T + 41900)
    check("nor does one look that finds no socket", ended, [])
    wd.answers = lambda pid: True
    wd.run_limits(False, T + 41950)
    wd.answers = lambda pid: False
    for i in range(2):
        wd.run_limits(False, T + 42000 + 300 * i)
    check("two missed answers: left alone", ended, [])
    wd.run_limits(False, T + 42600)
    check("the third missed answer ends it", ended, [92])

    # a miss belongs to one process, and to looks that follow each other
    ended.clear()
    machine(192, age=3, keep=True)
    wd.answers = lambda pid: False
    wd.run_limits(False, T + 42900)
    wd.run_limits(False, T + 43200)
    machine(193, age=3, keep=True)
    wd.run_limits(False, T + 43500)
    check("a fresh start does not inherit the misses of the process before it", ended, [])
    wd.run_limits(False, T + 43800)
    wd.run_limits(False, T + 43800 + 8 * 3600)
    check("nor do misses count across a sleep", ended, [])
    ended.clear()

    # its socket was there once and is gone for good: then its processor time is the answer
    (TMP / "state.json").unlink()
    machine(194, age=86400, keep=True)
    wd.answers = lambda pid: True
    wd.run_limits(False, T + 43000)
    wd.answers = lambda pid: None
    for i in range(1, 7):
        wd.run_limits(False, T + 43000 + 300 * i)
    check("a server that lost its socket and does nothing is ended", ended[:1], [194])

    # one with no socket to ask, like a bot that listens: its processor time is the answer
    (TMP / "state.json").unlink()
    ended.clear()
    wd.answers = lambda pid: None
    for i in range(6):
        machine(93, age=17 * 3600 + 300 * i, cpu=1.0 + i, keep=True)
        wd.run_limits(False, T + 44000 + 300 * i)
    check("a listener that works for 17 hours is left alone", ended, [])
    for i in range(3):
        wd.run_limits(False, T + 45800 + 300 * i)
    check("15 minutes of nothing: left alone", ended, [])
    wd.run_limits(False, T + 46700)
    check("20 minutes of nothing ends it", ended, [93])

    # a new job that writes into repos and is on neither list is named and never ended
    def plan(command):
        (wd.LAUNCH_AGENTS / f"{JOB}.plist").write_bytes(plistlib.dumps(
            {"Label": JOB, "ProgramArguments": ["/bin/bash", "-c", command]}))
        return wd.unsorted_jobs({JOB: False})


    (TMP / "copy.py").write_text("run(['git', 'commit', '-m', 'x'])\n")
    (TMP / "wrap.sh").write_text('python3 "$HERE/copy.py"\n')
    (TMP / "read.py").write_text("# git commit\nprint(1)\n")
    check("a program that commits", plan(f"python3 {TMP}/copy.py"), {JOB: "writes into repos"})
    check("a wrapper around one", plan(f"bash {TMP}/wrap.sh"), {JOB: "writes into repos"})
    check("a program that only reads", plan(f"python3 {TMP}/read.py"), {})
    check("the job's own command, next to a script that only reads",
          plan(f"cd /r && git commit -am x; python3 {TMP}/read.py"), {JOB: "writes into repos"})
    for verb in ("reset", "checkout", "rebase", "stash", "pull", "add"):
        (TMP / "verb.py").write_text(f"run(['git', '-C', d, '{verb}', 'x'])\n")
        check(f"git {verb} in a list", plan(f"python3 {TMP}/verb.py"), {JOB: "writes into repos"})
        (TMP / "verb.sh").write_text(f'git -C "$R" {verb} x\n')
        check(f"git {verb} in a shell", plan(f"bash {TMP}/verb.sh"), {JOB: "writes into repos"})
    (TMP / "words.py").write_text('a = sub.add_parser("add")\nlog("checkout", "clean")\n')
    check("the same words without git", plan(f"python3 {TMP}/words.py"), {})
    check("a program that cannot be read", plan("./kipi dor"), {JOB: "has a program this check cannot read"})
    plan(f"python3 {TMP}/copy.py")
    ended.clear()
    machine(94, age=7 * 3600)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        for i in range(3):
            wd.run_limits(False, T + 60000 + 300 * i)
    check("the check names it", f"NOT SORTED {JOB} writes into repos" in out.getvalue(), True)
    check("and never ends it", ended, [])
    (wd.LAUNCH_AGENTS / f"{JOB}.plist").unlink()

    # an always-on job is sorted like any other
    plan("git commit -m x")
    check("an always-on job that writes into repos is named too", list(wd.unsorted_jobs({JOB: True})), [JOB])
    (wd.LAUNCH_AGENTS / f"{JOB}.plist").unlink()

    # dry ends nothing; importing and calling main never arms it
    ended.clear()
    machine(94, age=7 * 3600)
    check("dry prints the line", len(wd.run_limits(True, T + 60900)), 1)
    check("dry ends nothing", ended, [])
    check("main() alone never ends a run", (wd.main(["--run-limits"]), ended), (0, []))
    kept_dir, wd.RUN_DIR = wd.RUN_DIR, TMP / "dry"
    kept_log, wd.ENDED_LOG = wd.ENDED_LOG, TMP / "dry" / "ended.log"
    wd.run_limits(True, T + 61000)
    check("dry writes no file", wd.RUN_DIR.exists(), False)
    wd.RUN_DIR, wd.ENDED_LOG = kept_dir, kept_log

    # the check's own limit gets out of the wait for an answer; it is no missed answer
    slow = load("launchd-health-check")
    here = Path(tempfile.mkdtemp(dir="/tmp"))  # a socket path has a length limit
    with contextlib.closing(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)) as mute:
        mute.bind(str(here / "s"))
        mute.listen(1)
        slow._lsof, slow.PASS_LIMIT_S = (lambda pids, *flags: [str(here / "s")]), 1
        got = []
        slow.run_limits = lambda dry: got.append(slow.answers(1))
        with contextlib.redirect_stderr(io.StringIO()) as err:
            slow.bounded_run_limits(True)
    check("the check's own limit is not read as a missed answer", (got, "own 1s limit" in err.getvalue()), ([], True))

    # the real end: the whole tree, and only while the label still owns the pid. No pipe to the
    # job, and it is always cleaned up: a leftover child holding stdout kept this test's own
    # caller waiting for 3 minutes (2026-12-23).
    job = subprocess.Popen(["/bin/bash", "-c", "set -m; sleep 600 & wait"], start_new_session=True,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    tree = {job.pid}
    try:
        fresh = load("launchd-health-check")
        for _ in range(50):
            time.sleep(0.2)
            tree = fresh.run_tree(job.pid, fresh.processes())
            if len(tree) == 2:
                break
        check("the run has a child in its own group", len(tree), 2)
        fresh.live_jobs = lambda: {JOB: 1}
        fresh.RUN_DIR = Path(tempfile.mkdtemp())
        check("a label that moved on is not touched", (fresh.end_job(JOB, job.pid), job.poll()), (False, None))
        check("and gets no mark", fresh.marked(JOB), None)
        fresh.live_jobs = lambda: {JOB: job.pid}
        threading.Thread(target=job.wait, daemon=True).start()  # launchd reaps its job; here we do
        done = fresh.end_job(JOB, job.pid)
        if "\nend_run() {" in (SCRIPTS / "env-failure-lib.sh").read_text():
            check("the run and its child are gone", (done, tree & set(fresh.processes())), (True, set()))
            check("the mark names the run that took the signal", fresh.marked(JOB), job.pid)
            fresh.end_mark(JOB).unlink()
            fresh.end_job(JOB, job.pid)
            check("a run that was gone before the signal gets no mark", fresh.marked(JOB), None)
        else:  # PR 1582 carries end_run; without it nothing may be reported as ended
            check("no helper: the run is not reported as ended", (done, job.poll()), (False, None))
        # it exited by itself and left a child: the child is ended, the exit stays the job's own
        left = subprocess.Popen(["/bin/bash", "-c", "sleep 600 & exit 3"], start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        left.wait()
        fresh.live_jobs = lambda: {JOB: left.pid}
        fresh.end_job(JOB, left.pid)
        check("a run that exited by itself gets no mark", fresh.marked(JOB), None)
        with contextlib.suppress(ProcessLookupError):
            os.killpg(left.pid, signal.SIGKILL)
            check("and what it left is ended", "still running", "ended")
    finally:
        for pid in tree:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
    print(f"{len(FAILED)} failed")
    assert not FAILED


if __name__ == "__main__":
    try:
        test_every_case()
    except AssertionError:
        sys.exit(1)
