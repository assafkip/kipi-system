"""A paused lane starts again when what it waits for is done (ASK-3962).

Every mark here is made by lane-mark.py itself, for an agent found through a transcript in the
shape Claude Code writes. Only gh, Linear and the clock are stand-ins. All state is in tmp_path.
"""
import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SESSION = "5e551011-0000-4000-8000-000000000001"
PR, PR2 = "assafkip/kipi-system#11", "assafkip/kipi-system#12"


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Lab:
    """One lanes dir, one live session, and the answers gh and Linear give."""

    def __init__(self, tmp, mp):
        self.tmp, self.mp = tmp, mp
        self.lanes, self.subs = tmp / "lanes", tmp / "projects" / "p" / SESSION / "subagents"
        self.subs.mkdir(parents=True)
        self.lanes.mkdir()
        (tmp / "projects" / "p" / f"{SESSION}.jsonl").write_text("")
        for k, v in {"KIPI_LANES_DIR": self.lanes, "KIPI_CLAUDE_PROJECTS": tmp / "projects",
                     "CLAUDE_CODE_SESSION_ID": SESSION, "CLAUDE_PID": os.getpid(),
                     "KIPI_DISPATCH_TREE": tmp / "dispatch"}.items():
            mp.setenv(k, str(v))
        self.h = load("lane_holds_t", "lane_holds.py")
        self.lm = self.h.lane_mark()
        self.prs, self.tickets, self.requeued, self.out = {}, {}, [], []
        mp.setattr(self.h, "read_pr", self._pr)
        mp.setattr(self.h, "read_ticket", lambda i: self.tickets[i])
        mp.setattr(self.h, "requeue", lambda issue, why: self.requeued.append((issue, why)) or True)
        mp.setattr(self.lm, "check_blocker", lambda on, waiter="": (True, "a consumer"))

    def _pr(self, slug, n):
        got = self.prs.get(f"{slug}#{n}", ("OPEN", ""))
        if isinstance(got, Exception):
            raise got
        return got

    def by(self, agent, op, issue, *args):
        """The agent runs one lane-mark command, the way its transcript shows it."""
        now = datetime.now(timezone.utc)
        row = {"type": "assistant", "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z",
               "message": {"content": [{"type": "tool_use", "name": "Bash",
                                        "input": {"command": f"python3 lane-mark.py {op} {issue}"}}]}}
        with open(self.subs / f"agent-{agent}.jsonl", "a") as fh:
            fh.write(json.dumps(row) + "\n")
        self.meta(agent)
        assert self.lm.main([op, issue, "--agent", "sana", *args]) == 0

    def meta(self, agent, **kw):
        (self.subs / f"agent-{agent}.meta.json").write_text(json.dumps(dict({"agentType": "sana"}, **kw)))

    def pause(self, issue, *on, agent="one1", pr="1", step="take main in"):
        self.by(agent, "start", issue, "--pr", pr, "--hours", "12")
        for ref in on:
            self.by(agent, "hold", issue, "--on", ref, "--next", step)
        self.meta(agent, finished=True)          # it handed back

    def mark(self, issue):
        return json.loads((self.lanes / f"{issue}.json").read_text())

    def run(self, later=0, apply=True):
        self.out = []
        rc = self.h.run(apply, datetime.now(timezone.utc) + timedelta(minutes=later), self.out.append)
        return rc

    def wakes(self):
        return [json.loads(f.read_text())["text"] for f in sorted((self.lanes / "wakes" / SESSION).glob("*.json"))]

    def held(self, issue, later=0):
        ls = load("linear_sync_t", "linear-sync.py")
        return ls.lane_marker(issue, datetime.now(timezone.utc) + timedelta(minutes=later))


def fake_gh(lab, body):
    binary = lab.tmp / "bin" / "gh"
    binary.parent.mkdir(exist_ok=True)
    binary.write_text(f"#!/bin/bash\n{body}\n")
    binary.chmod(0o755)
    lab.mp.setenv("PATH", f"{binary.parent}:{os.environ['PATH']}")


@pytest.fixture
def lab(tmp_path, monkeypatch):
    return Lab(tmp_path, monkeypatch)


# ---------------------------------------------------------------- one blocker

def test_each_blocker_state(lab):
    git = lambda *a: subprocess.run(["git", "-C", str(lab.tmp / "dispatch"), "-c", "user.name=t", "-c",  # noqa: E731
                                     "user.email=t@t", *a], check=True, capture_output=True, text=True).stdout.strip()
    (lab.tmp / "dispatch").mkdir()
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "in")
    inside = git("rev-parse", "HEAD")
    lab.prs = {PR: ("MERGED", inside), PR2: ("MERGED", "9" * 40), "assafkip/kipi-system#13": ("CLOSED", ""),
               "assafkip/kipi-system#14": OSError("gh timed out")}
    lab.tickets = {"ASK-1": "completed", "ASK-2": "started", "ASK-3": "canceled"}
    now = datetime.now(timezone.utc)
    local = lambda m: "after " + (now + timedelta(minutes=m)).astimezone().strftime("%Y-%m-%d %H:%M")  # noqa: E731
    want = {PR: "done", PR + " deployed": "done", PR2: "done", PR2 + " deployed": "open",
            "assafkip/kipi-system#13": "dead", "assafkip/kipi-system#14": "unread", "assafkip/kipi-system#15": "open",
            "ASK-1": "done", "ASK-2": "open", "ASK-3": "dead", "ASK-4": "unread", local(-5): "done", local(5): "open"}
    assert {on: lab.h.blocker(on, now, {})[0] for on in want} == want


@pytest.mark.parametrize("bad", ["", "soon", "after tomorrow", "ASK_AI_consultant#3 deployed"])
def test_a_blocker_nothing_can_read_is_refused_at_the_hold(lab, bad):
    with pytest.raises(ValueError):
        lab.h.parse(bad)


def test_a_hold_on_a_done_blocker_is_refused(lab, capsys):
    fake_gh(lab, 'echo \'{"state": "MERGED", "mergeCommit": {"oid": "a"}}\'')
    lab.by("one1", "start", "ASK-60")
    lm = load("lane_mark_real", "lane-mark.py")
    assert lm.main(["hold", "ASK-60", "--on", PR, "--agent", "sana"]) == 1
    assert "is done already" in capsys.readouterr().err
    assert "holds" not in lab.mark("ASK-60")
    assert lm.main(["hold", "ASK-60", "--on", "after 2099-01-01 00:00", "--agent", "sana"]) == 0


# ---------------------------------------------------------------- pause and wake

def test_a_paused_lane_keeps_its_ticket_after_its_agent_handed_back(lab):
    lab.pause("ASK-60", PR)
    assert "sana holds ASK-60" in lab.held("ASK-60")
    lab.by("two2", "start", "ASK-61")            # the same, with no hold: over at the hand-back
    lab.meta("two2", finished=True)
    assert lab.held("ASK-61") == ""


def test_it_wakes_once_when_the_last_blocker_is_done(lab):
    lab.pause("ASK-60", PR, PR2)
    lab.prs[PR] = ("MERGED", "a")
    assert (lab.run(), lab.wakes()) == (0, [])
    lab.prs[PR2] = ("MERGED", "b")
    assert lab.run(apply=False) == 0
    assert (lab.wakes(), "woken" in lab.mark("ASK-60")) == ([], False)      # a dry run changes nothing
    assert lab.run() == 0
    assert len(lab.wakes()) == 1 and "Next: take main in." in lab.wakes()[0]
    (lab.lanes / "wakes" / SESSION / "ASK-60.one1.json").unlink()
    lab.run(5)
    assert (lab.wakes(), lab.requeued) == ([], [])


def test_a_blocker_closed_without_a_merge_wakes_with_an_alarm(lab):
    lab.pause("ASK-60", PR, PR2)
    lab.prs[PR] = ("CLOSED", "")
    lab.run()
    assert "ALARM" in lab.wakes()[0] and "closed without a merge" in lab.wakes()[0]


def test_a_failed_read_is_never_done_and_four_in_a_row_are_an_error(lab):
    lab.pause("ASK-60", PR)
    lab.prs[PR] = OSError("gh timed out")
    assert [lab.run() for _ in range(4)] == [0, 0, 0, 9]
    assert lab.wakes() == []
    lab.prs[PR] = ("OPEN", "")
    assert lab.run() == 0
    lab.prs[PR] = OSError("gh timed out")
    assert lab.run() == 0                         # the count began again


def test_two_lanes_that_wait_for_each_other_are_an_alarm(lab):
    lab.pause("ASK-60", "assafkip/kipi-system#61", pr="60")
    lab.pause("ASK-61", "ASK-60", agent="two2", pr="61")
    lab.pause("ASK-62", "ASK-60", agent="thr3", pr="62")      # waits for the ring, is not in it
    lab.tickets["ASK-60"] = "started"
    lab.run()
    assert "wait for each other: ASK-60, ASK-61" in lab.wakes()[0]
    assert "woken" not in lab.mark("ASK-62")


def test_a_paused_mark_does_not_run_out(lab):
    lab.pause("ASK-60", PR)
    lab.run(11 * 60)
    assert "sana holds" in lab.held("ASK-60", 13 * 60)


# ---------------------------------------------------------------- who takes it

def test_with_its_session_gone_the_ticket_goes_to_the_queue_at_once(lab, monkeypatch):
    done = subprocess.Popen(["true"])
    monkeypatch.setenv("CLAUDE_PID", str(os.getpid()))
    lab.pause("ASK-60", PR)
    done.wait()
    rec = lab.mark("ASK-60")
    rec["owner"]["pid"] = str(done.pid)
    (lab.lanes / "ASK-60.json").write_text(json.dumps(rec))
    lab.prs[PR] = ("MERGED", "a")
    assert lab.run() == 0
    assert (lab.wakes(), [i for i, _ in lab.requeued], bool(lab.mark("ASK-60").get("ended"))) == ([], ["ASK-60"], True)
    assert "Next: take main in." in lab.requeued[0][1][:300]


def test_a_wake_nobody_takes_goes_to_the_queue_after_30_minutes(lab):
    lab.pause("ASK-60", PR)
    lab.prs[PR] = ("MERGED", "a")
    lab.run()
    lab.run(25)
    assert (lab.requeued, "sana holds" in lab.held("ASK-60", 25)) == ([], True)
    lab.run(31)
    assert [i for i, _ in lab.requeued] == ["ASK-60"]
    lab.run(46)
    assert len(lab.requeued) == 1 and lab.held("ASK-60") == ""


def test_a_mark_with_no_agent_on_record_gets_its_30_minutes_too(lab):
    lab.pause("ASK-60", PR)
    rec = lab.mark("ASK-60")
    del rec["owner"]
    (lab.lanes / "ASK-60.json").write_text(json.dumps(dict(rec, woken=rec["since"], woken_why="x")))
    lab.run(25)
    assert lab.requeued == []
    lab.run(31)
    assert [i for i, _ in lab.requeued] == ["ASK-60"]


def test_a_wake_that_was_taken_stays_with_its_agent(lab):
    lab.pause("ASK-60", PR)
    lab.prs[PR] = ("MERGED", "a")
    lab.run()
    lab.by("one1", "touch", "ASK-60")
    assert not {"holds", "woken", "next"} & set(lab.mark("ASK-60"))
    lab.run(60)
    assert lab.requeued == []


def test_a_new_hold_after_a_wake_waits_for_the_new_blocker_only(lab):
    lab.pause("ASK-60", PR)
    lab.prs[PR] = ("MERGED", "a")
    lab.run()
    lab.by("one1", "hold", "ASK-60", "--on", PR2)
    assert ([h["on"] for h in lab.mark("ASK-60")["holds"]], "woken" in lab.mark("ASK-60")) == ([PR2], False)


# ---------------------------------------------------------------- the two hooks, as Claude Code runs them

def hook(name, event, **popen):
    return subprocess.Popen([sys.executable, str(SCRIPTS / name)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, **popen), json.dumps(event)


def say(name, event, timeout=30):
    p, text = hook(name, event)
    _, err = p.communicate(text, timeout=timeout)
    return p.returncode, err


def test_the_wake_hook_waits_for_the_file_and_tells_it_once(lab):
    lab.pause("ASK-60", PR)
    p, text = hook("lane_wake.py", {"session_id": SESSION, "hook_event_name": "Stop"})
    p.stdin.write(text)
    p.stdin.close()
    lock = lab.lanes / "wakes" / SESSION / "waiter.lock"
    for _ in range(100):
        if lock.exists():
            break
        time.sleep(0.1)
    time.sleep(1)
    assert p.poll() is None
    assert say("lane_wake.py", {"session_id": SESSION}) == (0, "")      # one waiter a session
    lab.prs[PR] = ("MERGED", "a")
    lab.run()
    assert p.wait(timeout=30) == 2
    assert "ASK-60 can start again. Next: take main in." in p.stderr.read()
    assert say("lane_wake.py", {"session_id": SESSION}) == (0, "")


def test_the_wake_hook_ends_at_once_for_a_session_with_no_paused_lane(lab):
    lab.by("one1", "start", "ASK-60")
    began = time.time()
    assert say("lane_wake.py", {"session_id": SESSION}) == (0, "")
    assert say("lane_wake.py", {}) == (0, "")
    assert time.time() - began < 8 and not (lab.lanes / "wakes").exists()


def gate(lab, state, agent="one1", **event):
    fake_gh(lab, "exit 1" if state is None else f"echo '{state} https://github.com/o/r/pull/9'")
    return say("lane_hold_gate.py", dict({"session_id": SESSION, "agent_id": agent, "background_tasks": []}, **event))


def test_the_gate_names_itself_and_gives_way_after_three(lab):
    lab.by("one1", "start", "ASK-60", "--pr", "o/r#9")
    got = [gate(lab, "OPEN") for _ in range(4)]
    assert [rc for rc, _ in got] == [2, 2, 2, 0]
    assert "lane_hold_gate.py: you hold ASK-60" in got[0][1]


def test_the_gate_lets_every_other_stop_through(lab):
    lab.by("one1", "start", "ASK-60", "--pr", "o/r#9")
    assert gate(lab, "MERGED")[0] == 0
    assert gate(lab, None)[0] == 0                                  # gh did not answer
    assert gate(lab, "OPEN", agent="two2")[0] == 0                  # another agent's lane
    log = lab.subs / "agent-one1.jsonl"
    log.write_text(log.read_text() + '{"toolUseResult": {"backgroundTaskId": "bjob1"}}\n')
    mine = {"agent_transcript_path": str(log)}
    assert gate(lab, "OPEN", background_tasks=[{"id": "one1"}, {"id": "bjob1"}], **mine)[0] == 0
    # The list Claude Code gives a stopping agent: itself, and jobs of other agents in the session.
    assert gate(lab, "OPEN", background_tasks=[{"id": "one1", "type": "subagent"}, {"id": "bother"}], **mine)[0] == 2
    lab.by("one1", "hold", "ASK-60", "--on", PR)
    assert gate(lab, "OPEN")[0] == 0
    lab.prs[PR] = ("MERGED", "a")
    lab.run()
    assert gate(lab, "OPEN")[0] == 2                                # woken, and it stops again with no new hold


# ---------------------------------------------------------------- the job

def test_the_15_minute_job_looks_at_holds_with_no_critical_ticket(lab, monkeypatch):
    stall = load("critical_stall_t", "critical-stall-alarm.py")
    seen = []
    monkeypatch.setattr(stall, "critical_ids", lambda path: [])
    monkeypatch.setattr(stall, "_load", lambda name, path: type("M", (), {"run": staticmethod(lambda a: seen.append((path.name, a)) or 9)}))
    assert (stall.main(["--apply"]), seen) == (9, [("lane_holds.py", True)])
