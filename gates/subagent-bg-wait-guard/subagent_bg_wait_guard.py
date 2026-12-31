#!/usr/bin/env python3
"""SubagentStop guard: a subagent may not end its turn on background work it
started and still has in flight.

Scars this exists for (2026-11-07):
- ASK-3825 / PR #611: a lane left 8 background wait loops for 23.7h. Six were
  `until ! pgrep -f "pr-review-agent.sh 611"` and matched their own zsh -c argv,
  so they could never end; the harness parked the agent "waiting on its own
  background work" and nothing woke it.
- ASK-3829 / PR #621: the agent armed a 30-minute Monitor, ended its turn with
  "Monitor will notify", the CI run took 33 minutes, the watch expired first and
  the agent slept 11.5h.
In both, the agent ended its turn trusting background work to wake it. A
foreground wait always returns, so the agent stays awake to see an expired watch
or a stuck loop itself.

Contract (Claude Code 2.1.319, measured, not assumed):
- Registered under SubagentStop ONLY. Any other event is allowed untouched.
- `background_tasks` is the WHOLE session's registry: it lists the stopping
  agent's own task (id == agent_id), the parent's work and siblings' work, with
  no owner field. Ownership is therefore derived from the agent's own
  transcript: a task is this agent's when a tool result there names its id AND
  answers a call by this agent with the command the registry lists for that task.
  Without that, sibling A would be refused for sibling B's job (edge case 11).
  Until 2026-12-24 the id appearing ANYWHERE was enough: an agent that printed a
  log with 16 ids of other agents' jobs was refused three times for them
  (ASK-7634, the fault PR #1661 fixed in background-job-stop-gate.py). A listed
  task with no command keeps the old rule, so nothing of its own slips past.
- Child agents (type "subagent") never block: each child is under this same
  guard, so it cannot park on unbounded work, and its completion is delivered
  by the harness, not by a wait loop.
- Bounded: after MAX_REFUSALS refusals for one agent_id the stop is allowed and
  a loud line goes to alerts.jsonl for the lane watchdog. The harness has its
  own cap (CLAUDE_CODE_STOP_HOOK_BLOCK_CAP, default 8 consecutive); ours is
  lower so our alert fires before the harness override.
- FAIL-OPEN. Any error, missing field or unreadable transcript allows the stop
  and logs why. A bug here must never wedge every subagent on the machine; the
  external lane watchdog is the backstop for the stall this would have caught.
- Never exits 2. Blocking is only ever the JSON decision on stdout.
"""
import json
import mmap
import os
import re
import sys
import time

MAX_REFUSALS = 3
# Background subagents get foreground Bash calls moved to the background after
# 180s (Rjr=180000 in 2.1.319). A wait longer than that becomes in-flight work
# again, so the advice caps each wait under it.
FG_WAIT_HINT_SECONDS = 170
NON_BLOCKING_TYPES = {"subagent"}
IN_FLIGHT = {"running", "pending"}
AGENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
TASK_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
CUT_RE = re.compile(r"(.*)\u2026 \[\+\d+ chars\]\Z", re.S)
HOME_DIR = os.path.join(os.path.expanduser("~"), ".config", "kipi", "subagent-bg-wait-guard")


def _dirs():
    log_dir = os.environ.get("SBWG_LOG_DIR") or os.path.join(HOME_DIR, "logs")
    state_dir = os.environ.get("SBWG_STATE_DIR") or os.path.join(HOME_DIR, "state")
    return log_dir, state_dir


def _append(path, obj):
    # One line per write, O_APPEND: concurrent hook processes for different
    # agents interleave whole lines, never torn ones (lines are far under PIPE_BUF
    # only for short records, so keep records small).
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps(obj, sort_keys=True) + "\n")
    except Exception:
        pass


def log(event, **kw):
    log_dir, _ = _dirs()
    rec = {"ts": round(time.time(), 3), "event": event}
    rec.update(kw)
    _append(os.path.join(log_dir, "guard.jsonl"), rec)


def alert(**kw):
    log_dir, _ = _dirs()
    rec = {"ts": round(time.time(), 3), "alert": "subagent-bg-wait-guard-cap"}
    rec.update(kw)
    _append(os.path.join(log_dir, "alerts.jsonl"), rec)


def _state_path(agent_id):
    _, state_dir = _dirs()
    return os.path.join(state_dir, agent_id + ".json")


def read_refusals(agent_id):
    try:
        with open(_state_path(agent_id)) as f:
            n = int(json.load(f).get("refusals", 0))
            return max(0, n)
    except Exception:
        return 0


def write_refusals(agent_id, n):
    # Single writer: only this hook writes state/<agent_id>.json, and the harness
    # runs one SubagentStop at a time per agent. tmp + rename so a reader never
    # sees half a file. Keyed by agent_id so two agents never share a counter.
    path = _state_path(agent_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp.%d" % os.getpid()
    with open(tmp, "w") as f:
        json.dump({"refusals": n, "updated_at": time.time()}, f)
    os.replace(tmp, path)


def clear_refusals(agent_id):
    try:
        os.remove(_state_path(agent_id))
    except FileNotFoundError:
        pass


def _items_with(mm, needle, pos, back=False):
    """(line start, content item) for each transcript record (one JSON line) that holds
    needle, from its place `pos` on, or backwards from there. The transcript is up to 70 MB:
    only these lines are parsed, and no search starts again at the top of the file."""
    while pos >= 0:
        start = mm.rfind(b"\n", 0, pos) + 1
        end = mm.find(b"\n", pos)
        end = len(mm) if end < 0 else end
        try:
            rec = json.loads(mm[start:end])
        except ValueError:
            rec = None
        msg = rec.get("message") if isinstance(rec, dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        for item in content if isinstance(content, list) else []:
            if isinstance(item, dict):
                yield start, item
        pos = mm.rfind(needle, 0, start) if back else mm.find(needle, end)


def _same_command(listed, typed):
    """The registry cuts a command over 1000 characters and says so: `... [+N chars]`."""
    cut = CUT_RE.match(listed)
    return typed.startswith(cut.group(1)) if cut else typed == listed


def _started_here(mm, tid, command, pos):
    """Did a call in this transcript start this task? The result that names the id must
    answer a call with the same command; a printed list of ids answers another command."""
    for line, item in _items_with(mm, tid.encode(), pos):
        call_id = item.get("tool_use_id")
        if item.get("type") != "tool_result" or not isinstance(call_id, str) or not call_id:
            continue
        if tid not in json.dumps(item.get("content")):
            continue
        # A call stands before its result, mostly in the line right above it.
        needle = call_id.encode()
        for _, call in _items_with(mm, needle, mm.rfind(needle, 0, line), back=True):
            if call.get("type") == "tool_use" and call.get("id") == call_id:
                typed = (call.get("input") or {}).get("command")
                if isinstance(typed, str) and _same_command(command, typed):
                    return True
                break
    return False


def owned_ids(transcript_path, tasks):
    """Return (set of this agent's task ids, {id: output_path}) or None if unreadable."""
    ids = {t["id"]: t.get("command") for t in tasks}
    if not transcript_path or not ids:
        return (set(), {}) if transcript_path else None
    try:
        with open(transcript_path, "rb") as f:
            if os.fstat(f.fileno()).st_size == 0:
                return set(), {}
            mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                found, outputs = set(), {}
                for tid, command in ids.items():
                    b = tid.encode()
                    pos = mm.find(b)
                    if pos < 0:
                        continue
                    if isinstance(command, str) and command and not _started_here(mm, tid, command, pos):
                        continue
                    found.add(tid)
                    m = re.search(rb"(/[^\s\"'\\]*/tasks/" + re.escape(b) + rb"\.output)", mm[max(0, pos - 4096): pos + 4096])
                    if m:
                        outputs[tid] = m.group(1).decode(errors="replace")
                return found, outputs
            finally:
                mm.close()
    except Exception as e:
        log("transcript_unreadable", path=transcript_path, error=repr(e)[:200])
        return None


def describe(t, outputs):
    what = t.get("command") or t.get("description") or ""
    what = " ".join(str(what).split())[:160]
    line = "- %s (%s, %s): %s" % (t.get("id"), t.get("type"), t.get("status"), what)
    if t.get("id") in outputs:
        line += "\n  output file: " + outputs[t["id"]]
    return line


def reason_text(blocking, outputs, n):
    tasks = "\n".join(describe(t, outputs) for t in blocking)
    return (
        "You are ending your turn while background work you started is still running:\n"
        + tasks
        + "\n\nNothing is guaranteed to wake you if you stop now: a watch can expire first and a loop"
        " can run forever. Before you finish, do one of these for each task:\n"
        "1. If you need its result, wait for it in the FOREGROUND (Bash without run_in_background) with a"
        " command that ends on its own in under %d seconds, for example:"
        " for i in $(seq 1 16); do grep -q DONE <output file> && break; sleep 10; done; cat <output file>"
        " . Check the result. If it is not done yet, wait again the same way. Then continue your work.\n"
        "2. If you no longer need it, or it can never end on its own (a loop with no deadline, a"
        " `pgrep -f` that matches its own command line, an expired watch), stop it with TaskStop.\n"
        "Next time, when a script takes the next step, start the job with q-system/.q-system/scripts/wait-guard.sh"
        " --then \"<next script>\" -- <job>: it holds nobody.\n"
        "This is refusal %d of %d. After %d refusals the stop is allowed and an alert is logged."
        % (FG_WAIT_HINT_SECONDS, n, MAX_REFUSALS, MAX_REFUSALS)
    )


def decide(payload):
    """Pure decision. Returns (decision, detail) where decision is 'allow' or 'block'."""
    if not isinstance(payload, dict):
        return "allow", {"why": "payload_not_object"}
    if payload.get("hook_event_name") != "SubagentStop":
        return "allow", {"why": "not_subagentstop", "hook_event_name": payload.get("hook_event_name")}
    agent_id = payload.get("agent_id")
    if not isinstance(agent_id, str) or not AGENT_ID_RE.match(agent_id):
        return "allow", {"why": "bad_agent_id"}
    tasks = payload.get("background_tasks")
    if tasks is None:
        return "allow", {"why": "no_background_tasks_field", "agent_id": agent_id}
    if not isinstance(tasks, list):
        return "allow", {"why": "background_tasks_not_list", "agent_id": agent_id}
    cand = [t for t in tasks
            if isinstance(t, dict) and isinstance(t.get("id"), str) and TASK_ID_RE.match(t["id"])
            and t["id"] != agent_id and t.get("status") in IN_FLIGHT]
    if not cand:
        return "allow", {"why": "nothing_in_flight", "agent_id": agent_id, "session_tasks": len(tasks)}
    got = owned_ids(payload.get("agent_transcript_path"), cand)
    if got is None:
        return "allow", {"why": "transcript_unavailable_fail_open", "agent_id": agent_id, "candidates": len(cand)}
    found, outputs = got
    owned = [t for t in cand if t["id"] in found]
    blocking = [t for t in owned if t.get("type") not in NON_BLOCKING_TYPES]
    children = [t["id"] for t in owned if t.get("type") in NON_BLOCKING_TYPES]
    foreign = [t["id"] for t in cand if t["id"] not in found]
    base = {"agent_id": agent_id, "stop_hook_active": payload.get("stop_hook_active"),
            "owned_blocking": [t["id"] for t in blocking], "owned_children": children,
            "not_owned": foreign}
    if not blocking:
        return "allow", dict(base, why="no_owned_blocking_work")
    n = read_refusals(agent_id)
    if n >= MAX_REFUSALS:
        return "allow", dict(base, why="refusal_cap_reached", refusals=n, cap=True)
    return "block", dict(base, refusals=n + 1, reason=reason_text(blocking, outputs, n + 1))


def main():
    t0 = time.time()
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except Exception as e:
        log("allow", why="unparsable_input", error=repr(e)[:200], ms=round((time.time() - t0) * 1000, 1))
        return 0
    decision, d = decide(payload)
    agent_id = d.get("agent_id")
    ms = round((time.time() - t0) * 1000, 1)
    if decision == "block":
        write_refusals(agent_id, d["refusals"])
        log("block", ms=ms, **{k: v for k, v in d.items() if k != "reason"})
        sys.stdout.write(json.dumps({"decision": "block", "reason": d["reason"]}))
        return 0
    if d.get("cap"):
        alert(agent_id=agent_id, refusals=d.get("refusals"), owned_blocking=d.get("owned_blocking"),
              session_id=payload.get("session_id"), transcript=payload.get("agent_transcript_path"),
              msg="subagent allowed to stop with background work still in flight after the refusal cap; it may park forever")
    if agent_id:
        clear_refusals(agent_id)
    log("allow", ms=ms, **d)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BaseException as e:  # fail-open: never wedge the machine on a hook bug
        if isinstance(e, SystemExit) and e.code in (0, None):
            raise
        try:
            log("allow", why="hook_crash_fail_open", error=repr(e)[:300])
        except Exception:
            pass
        sys.exit(0)
