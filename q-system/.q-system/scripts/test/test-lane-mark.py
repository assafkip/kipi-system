#!/usr/bin/env python3
"""lane-mark.py writes the lane marker that linear-sync.lane_marker reads (ASK-4095).
Scar: 2026-11-08 23:25Z, a redrive put a second writer on #666 because nothing told
the fleet an interactive lane was on it."""
import fcntl
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
FAILS = []


def check(name, got, want):
    if got == want:
        print(f"  ok: {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL: {name}\n     got  {got!r}\n     want {want!r}")


with tempfile.TemporaryDirectory() as d:
    os.environ["KIPI_LANES_DIR"] = d
    # `start` looks for its own agent in Claude Code's records, and the real ones are over
    # 100 MB of live data. Every row here reads a folder of its own.
    PROJECTS = Path(d) / "claude-projects" / "-repo"
    os.environ["KIPI_CLAUDE_PROJECTS"] = str(PROJECTS.parent)
    os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
    os.environ.pop("CLAUDE_PID", None)
    spec = importlib.util.spec_from_file_location("ls_lane", SCRIPTS / "linear-sync.py")
    ls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ls)

    def bare_env():
        env = dict(os.environ)
        env.pop("KIPI_AGENT", None)
        return env

    def start_async(issue):
        return subprocess.Popen(
            [sys.executable, str(SCRIPTS / "lane-mark.py"), "start", issue, "--agent", "x"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=bare_env())

    def mark(*args):
        # KIPI_AGENT is lane-mark's fallback for --agent, and the fleet worker
        # exports it (KIPI_AGENT=sana), so an inherited env made "start needs an
        # agent" pass an agent and read exit 0. Measured 2026-11-09 on
        # origin/main: rc 0 in the worker's shell, rc 64 in a bare one. The test
        # runs in a shell of its own choosing, so it states the variable.
        return subprocess.run([sys.executable, str(SCRIPTS / "lane-mark.py"), *args],
                              capture_output=True, text=True, env=bare_env()).returncode

    print("== lane-mark")
    check("no marker: no lane", ls.lane_marker("ASK-1"), "")
    check("start needs an agent", mark("start", "ASK-1"), 64)
    check("start with an agent writes the marker", mark("start", "ASK-1", "--agent", "rules-to-code"), 0)
    check("a started lane is live and names its agent",
          ls.lane_marker("ASK-1").startswith("lane marker: rules-to-code holds ASK-1 until "), True)
    rec = json.load(open(Path(d) / "ASK-1.json"))
    # pr and worktree joined the marker with the lane watchdog (ASK-3932):
    # lane-mark derives lanes.state from these fields, so they live on the
    # marker rather than in a second file a lane could forget to write. Read
    # linear-sync.lane_marker before changing this: it pulls "until" and "agent"
    # by key and ignores the rest, which is why adding fields is safe there.
    check("the marker records issue, agent, since, until, pr, worktree and owner",
          sorted(rec), ["agent", "issue", "owner", "pr", "since", "until", "worktree"])
    check("pr defaults to - when the lane names none", rec["pr"], "-")
    check("the state file skips lanes.state, which is not a marker",
          ls.lane_marker("lanes.state"), "")
    check("end ends it", mark("end", "ASK-1"), 0)
    check("an ended lane is not live", ls.lane_marker("ASK-1"), "")
    check("touch with no marker is refused", mark("touch", "ASK-2"), 1)
    check("a bad id is refused", mark("start", "not-an-id", "--agent", "x"), 64)
    check("more than 72 hours is refused", mark("start", "ASK-3", "--agent", "x", "--hours", "100"), 64)
    later = datetime.now(timezone.utc) + timedelta(hours=30)
    check("a lane is judged against the clock: 30h on, a 24h marker has expired",
          (mark("start", "ASK-4", "--agent", "x"), ls.lane_marker("ASK-4", now=later)), (0, ""))
    (Path(d) / "ASK-5.json").write_text("{not json")
    check("an unreadable marker is respected (fail closed)",
          ls.lane_marker("ASK-5").startswith("its lane marker"), True)
    (Path(d) / "ASK-6.json").write_text('{"issue": "ASK-6", "agent": "x"}')
    check("a marker with no expiry is respected", "names no expiry" in ls.lane_marker("ASK-6"), True)

    # --- the derived state file is written under a lock (ASK-3932, PR #706 r1) --
    # FINDING: two lanes starting at once interleaved as "A lists the markers ->
    # B lists them -> B replaces lanes.state -> A replaces it with its OLDER
    # list", so lane B vanished from the derived file and the watchdog never
    # watched it until the next lane-mark op, which for a lane that dies without
    # `end` never comes. The read of the markers and the write of the derived
    # file are now ONE critical section, held with flock on <state>.lock.
    # The lock file is not a marker: linear-sync.lane_marker:739 opens
    # <id>.json by exact name, so neither it nor lanes.state is ever read as one.
    print("== lane-mark: the derived state file is written under a lock")
    lock = Path(d) / "lanes.state.lock"
    with open(lock, "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        held = start_async("ASK-30")
        time.sleep(1.0)
        waiting = held.poll() is None     # must still be blocked on the lock
        fcntl.flock(fh, fcntl.LOCK_UN)
    check("the state writer waits for a held lock", (waiting, held.wait(timeout=20)), (True, 0))

    # 12 starts fired at once: every one of them has to be in the derived file.
    # This is the race itself rather than the lock, so it can pass by luck on a
    # broken build; the lock check above is the deterministic half.
    ids = [f"ASK-{40 + i}" for i in range(12)]
    procs = [start_async(i) for i in ids]
    for p in procs:
        p.wait(timeout=30)
    state_text = (Path(d) / "lanes.state").read_text()
    check("no lane is dropped when 12 start at once",
          [i for i in ids if f"{i} " not in state_text], [])

    # --- sync: the one writer can re-derive without touching a marker ---------
    # FINDING: an expired or dead marker kept its line in lanes.state until the
    # next start/touch/end, and the watchdog paged STALL on it in 0.1s on every
    # arm, forever. `sync` is how the watchdog gets a fresh file without
    # becoming a second parser of the markers.
    print("== lane-mark: sync re-derives the state file, markers untouched")
    before = json.load(open(Path(d) / "ASK-40.json"))
    expired = Path(d) / "ASK-41.json"
    rec41 = json.load(open(expired))
    rec41["until"] = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    json.dump(rec41, open(expired, "w"))
    check("sync needs no issue id", mark("sync"), 0)
    state_text = (Path(d) / "lanes.state").read_text()
    check("sync drops the expired lane", "ASK-41 " in state_text, False)
    check("sync keeps the live lane", "ASK-40 " in state_text, True)
    check("sync does not rewrite a marker", json.load(open(Path(d) / "ASK-40.json")), before)
    check("sync still refuses a bad id", mark("sync", "not-an-id"), 64)

    # ASK-3962. The agent on PR 1551 handed back at 6:36 PM PT and its mark held the PR to
    # 11:09 PM. A mark now counts only while the agent that made it is there. The row shapes
    # are Claude Code's own, read from the records of 2026-12-23.
    print("== lane-mark: a mark ends with the agent that made it")
    UTC = timezone.utc
    SESSION = "5e55a0b1-0000-4000-8000-000000000001"
    SUBS = PROJECTS / SESSION / "subagents"
    SUBS.mkdir(parents=True)

    def iso(t):
        # Milliseconds, as Claude Code writes them. Whole seconds made two agents tie on a fast
        # GitHub runner (run 51531896922) and never on a loaded Mac.
        return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"

    def row(command, at):
        return json.dumps({"type": "assistant", "timestamp": iso(at), "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}) + "\n"

    def agent(name, command, at=None, **meta):
        """One agent's two files. Returns its transcript."""
        f = SUBS / f"agent-{name}.jsonl"
        f.write_text(row(command, at or datetime.now(UTC)))
        (SUBS / f"agent-{name}.meta.json").write_text(json.dumps(dict({"agentType": "sana"}, **meta)))
        return f

    def quiet(f, minutes):
        t = (datetime.now(UTC) - timedelta(minutes=minutes)).timestamp()
        os.utime(f, (t, t))

    def in_session(*args, pid=None):
        env = dict(bare_env(), CLAUDE_CODE_SESSION_ID=SESSION, CLAUDE_PID=str(pid or os.getpid()))
        return subprocess.run([sys.executable, str(SCRIPTS / "lane-mark.py"), *args],
                              capture_output=True, text=True, env=env)

    def live(issue):
        return ls.lane_marker(issue).startswith("lane marker: ")

    def in_state(issue):
        mark("sync")
        return f"{issue} " in (Path(d) / "lanes.state").read_text()

    parent = PROJECTS / f"{SESSION}.jsonl"
    parent.write_text("")
    mine = agent("aaa1", "cd /repo && python3 q-system/.q-system/scripts/lane-mark.py start ASK-60 --agent x")
    agent("bbb2", "python3 lane-mark.py end ASK-60; grep -rn 'ASK-60' .")
    r = in_session("start", "ASK-60", "--agent", "x")
    owner = json.load(open(Path(d) / "ASK-60.json")).get("owner") or {}
    check("start records the agent that ran it, not one that only names the ticket",
          (r.returncode, owner.get("agent"), "WARNING" in r.stdout), (0, "aaa1", False))
    check("its mark is live while it works", (live("ASK-60"), in_state("ASK-60")), (True, True))
    quiet(mine, 90)
    check("90 quiet minutes on a long check keep the mark", (live("ASK-60"), in_state("ASK-60")), (True, True))
    began = datetime.now(UTC) - timedelta(hours=3)
    check("a live mark is not an ended lane", ls.lane_ended("ASK-60", began), "")
    meta = SUBS / "agent-aaa1.meta.json"
    meta.write_text(json.dumps({"agentType": "sana", "finished": True}))
    check("the agent handed back: the mark is over at once", (live("ASK-60"), in_state("ASK-60")), (False, False))
    check("and the worker reads the lane as ended", "handed back" in ls.lane_ended("ASK-60", began), True)
    check("but not for work that began after it left",
          ls.lane_ended("ASK-60", datetime.now(UTC) - timedelta(minutes=5)), "")
    meta.write_text(json.dumps({"agentType": "sana"}))
    check("the agent is resumed: its mark is back", (live("ASK-60"), in_state("ASK-60")), (True, True))
    meta.write_text("{torn")
    check("a record that cannot be read keeps the mark", live("ASK-60"), True)
    meta.write_text(json.dumps({"agentType": "sana"}))

    def notice(status, at):
        parent.write_text(json.dumps({"type": "queue-operation", "timestamp": iso(at), "content":
            f"<task-notification>\n<task-id>aaa1</task-id>\n<status>{status}</status>\n</task-notification>"}) + "\n")
    notice("killed", datetime.now(UTC) - timedelta(minutes=89))
    check("the agent was stopped: the mark is over", live("ASK-60"), False)
    quiet(mine, 30)
    check("stopped, resumed, then quiet 30 minutes: the mark holds", live("ASK-60"), True)

    gone = subprocess.Popen(["sleep", "60"])
    mine = agent("ccc3", "./kipi lane start ASK-61 --agent y")
    in_session("start", "ASK-61", "--agent", "y", pid=gone.pid)
    check("`kipi lane start` is found too",
          (json.load(open(Path(d) / "ASK-61.json")).get("owner") or {}).get("agent"), "ccc3")
    quiet(mine, 90)
    check("the session is there: the mark holds", live("ASK-61"), True)
    gone.kill()
    gone.wait()
    check("the session is gone: the mark is over", live("ASK-61"), False)
    quiet(mine, 1)
    check("its transcript still moves (a restarted session): the mark holds", live("ASK-61"), True)

    parent.write_text(row("python3 lane-mark.py start ASK-62 --agent z", datetime.now(UTC)))
    in_session("start", "ASK-62", "--agent", "z")
    owner = json.load(open(Path(d) / "ASK-62.json")).get("owner") or {}
    check("a main session's mark names the session", (owner.get("session"), owner.get("agent")), (SESSION, ""))
    r = in_session("start", "ASK-63", "--agent", "z")
    before = json.load(open(Path(d) / "ASK-63.json"))["owner"]
    agent("ddd4", "python3 lane-mark.py touch ASK-63")
    in_session("touch", "ASK-63", "--agent", "z")
    check("a touch gives a mark with no owner its agent",
          (before, json.load(open(Path(d) / "ASK-63.json"))["owner"].get("agent")), ({}, "ddd4"))
    agent("eee5", "python3 lane-mark.py touch ASK-60")
    in_session("touch", "ASK-60")
    check("a touch never takes a mark from its agent",
          json.load(open(Path(d) / "ASK-60.json"))["owner"]["agent"], "aaa1")
    check("a start with no agent behind it says only the time limit ends it",
          (r.returncode, "WARNING" in r.stdout, live("ASK-63")), (0, True, True))

    # 2026-12-23, PR 1590: a second agent's start replaced the first one's mark, its end
    # ended it, and cap-ladder closed the PR while the first agent was still working.
    print("== lane-mark: two agents on one ticket")

    def by(name, op, issue, *args):
        """The agent `name` runs one lane-mark command, found by its own transcript."""
        f = SUBS / f"agent-{name}.jsonl"
        with open(f, "a") as fh:
            fh.write(row(f"python3 lane-mark.py {op} {issue} " + " ".join(args), datetime.now(UTC)))
        if not (SUBS / f"agent-{name}.meta.json").exists():
            (SUBS / f"agent-{name}.meta.json").write_text(json.dumps({"agentType": "sana"}))
        time.sleep(0.01)
        return in_session(op, issue, *args)

    def holders(issue):
        rec = json.load(open(Path(d) / f"{issue}.json"))
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        return sorted((m.get("owner") or {}).get("agent") or m["agent"]
                      for m in [rec, *rec.get("others", [])] if m["until"] > now)

    # One label for both, as two Sana agents have.
    by("one1", "start", "ASK-70", "--agent", "sana", "--pr", "1590")
    r = by("two2", "start", "ASK-70", "--agent", "sana")
    check("a second agent's start keeps the first one's mark, and says so",
          (r.returncode, holders("ASK-70"), "ALSO HELD" in r.stdout), (0, ["one1", "two2"], True))
    began = datetime.now(UTC) - timedelta(hours=1)
    r = by("two2", "end", "ASK-70")
    check("the second agent's end ends its own mark only",
          (r.returncode, holders("ASK-70"), live("ASK-70"), in_state("ASK-70")), (0, ["one1"], True, True))
    check("the first agent's PR is still on the mark", json.load(open(Path(d) / "ASK-70.json"))["pr"], "1590")
    check("the lane is not over while one agent holds it", ls.lane_ended("ASK-70", began), "")
    r = by("thr3", "end", "ASK-70", "--agent", "sana")
    check("an agent with no mark cannot end another's, the shared name included",
          (r.returncode, holders("ASK-70")), (1, ["one1"]))
    r = by("thr3", "touch", "ASK-70", "--agent", "sana")
    check("nor push its time out", (r.returncode, holders("ASK-70")), (1, ["one1"]))
    by("one1", "start", "ASK-73", "--agent", "sana")
    r = in_session("end", "ASK-73", "--agent", "sana")   # no transcript holds this call
    check("an agent that cannot be named ends no named agent's mark",
          (r.returncode, holders("ASK-73")), (1, ["one1"]))
    by("one1", "start", "ASK-70", "--agent", "sana")
    check("a second start by the same agent renews its one mark", holders("ASK-70"), ["one1"])
    r = by("one1", "end", "ASK-70")
    check("the last agent's end frees the ticket", (r.returncode, live("ASK-70"), in_state("ASK-70")), (0, False, False))
    check("and the worker reads the lane as ended", "ended at" in ls.lane_ended("ASK-70", began), True)

    by("one1", "start", "ASK-71", "--agent", "sana")
    by("two2", "start", "ASK-71", "--agent", "sana")
    (SUBS / "agent-two2.meta.json").write_text(json.dumps({"agentType": "sana", "finished": True}))
    check("the second agent hands back with no end: the first still holds",
          (live("ASK-71"), in_state("ASK-71")), (True, True))
    (SUBS / "agent-one1.meta.json").write_text(json.dumps({"agentType": "sana", "finished": True}))
    check("both handed back: the ticket is free", (live("ASK-71"), in_state("ASK-71")), (False, False))

    mark("start", "ASK-72", "--agent", "old-lane")   # a mark from before the agent was recorded
    r = by("fou4", "end", "ASK-72")
    check("a mark with no agent on record is ended by its name, not by who comes first",
          (r.returncode, live("ASK-72")), (1, True))
    r = by("fou4", "end", "ASK-72", "--agent", "old-lane")
    check("... and its name does end it", (r.returncode, live("ASK-72")), (0, False))

print()
if FAILS:
    print(f"FAILED: {len(FAILS)}")
    sys.exit(1)
print("all lane-mark checks passed")
