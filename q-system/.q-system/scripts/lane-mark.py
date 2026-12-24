#!/usr/bin/env python3
"""lane-mark.py: an interactive lane says it is on a ticket (ASK-4095).

WHY. 2026-11-08 23:25:01Z: the red-CI redrive dispatched `converge --issue
ASK-4011` onto #666 while the rules-to-code agent was working that PR by hand.
That put two writers on one branch. The fleet cannot see an interactive session:
it holds no worker claim and writes no attempts-ledger row. This marker is how a
lane says "mine", and the redrives and the WIP release read it (linear-sync.py
lane_marker).

    lane-mark.py start ASK-4011 --agent rules-to-code [--hours 24] \
                 [--pr 621] [--worktree /path]      # worktree defaults to cwd
    lane-mark.py touch ASK-4011            # push the expiry out again
    lane-mark.py end   ASK-4011            # the lane is done: the fleet may act
    lane-mark.py sync                      # re-derive lanes.state, touch no marker
    lane-mark.py hold ASK-3834 --on ASK-4195   # the lane waits on ASK-4195 (RULE-2026-11-09-B)

The marker is ~/.config/kipi/lanes/<ID>.json (KIPI_LANES_DIR overrides it):
{"issue", "agent", "since", "until", "pr", "worktree", "owner"}. "owner" is the Claude
Code agent that ran `start`, found by lane_owner.py. Once that agent has handed back, was
stopped, or its session is gone, every reader treats the mark as over at once (ASK-3962:
PR 1551 was held 4.5h for an agent that had left). A mark with no owner on record still
expires by itself at "until".
`end` sets "until" to now and keeps the file, which is the record that the lane
ran.

ALSO THE ONE WRITER OF THE WATCHDOG STATE FILE (ASK-3932). Every liveness op (not hold, which changes no liveness field) rewrites
<lanes dir>/lanes.state from the live markers, one `label pr worktree` line each,
which is what lane-watchdog.py reads. 2026-11-06 cost 11.5 hours because the
waker was session-local and died with the session; hanging the state file off the
marker every lane already writes means no separate arming step to forget.

`sync` is that same rewrite with no marker change, so a reader can get a fresh
derived file without parsing the markers itself. lane-watchdog.py calls it: an
expired or dead marker used to keep its line in lanes.state until the next
start/touch/end -- which for a lane that died without `end` never comes -- and
the watchdog paged STALL on that ghost in 0.1s on every arm, forever (claude
review of PR #706, round 1). Two parsers of one marker format is the defect this
avoids: `sync` keeps the derivation in exactly one place.

HOLD (ASK-4306, RULE-2026-11-09-B). Founder, 2026-11-09: "No agent can be waiting on
things that are never gonna get done... It should be fixed in code." `hold` records
what the lane waits on, and REFUSES (exit 1) unless wait-has-consumer.py names a
consumer for the blocker: an owned open PR, a ticket the worker would pick, or a
ticket In Progress with a live marker or claim. The scar: ASK-3834's lane held on
two spillover tickets the fleet-alert path files and the worker skips. A check that
cannot run refuses too, because "could not look" is not "something will do it".
"""
import argparse
import fcntl
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

ID_RX = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")
STATE_NAME = "lanes.state"


def lanes_dir() -> str:
    return os.environ.get("KIPI_LANES_DIR") or os.path.expanduser("~/.config/kipi/lanes")


def state_path() -> str:
    return os.path.join(lanes_dir(), STATE_NAME)


def lock_path() -> str:
    return os.path.join(lanes_dir(), STATE_NAME + ".lock")


def stamp(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_stamp(s):
    try:
        return datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def live_lanes(now: datetime) -> list:
    """(issue, pr, worktree) for every unexpired, unended marker, issue-sorted.

    A field is written as `-` when the lane never named one, because
    lane-watchdog.py reads exactly three whitespace-separated fields per line and
    exits 2 on anything else. Whitespace in a worktree path would split the line,
    so such a lane is written as `-` rather than corrupting the file.
    """
    out = []
    for name in sorted(os.listdir(lanes_dir())):
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(lanes_dir(), name)) as fh:
                m = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(m, dict) or m.get("ended"):
            continue
        until = parse_stamp(m.get("until"))
        if not until or until <= now or owner_module().over(m, now):
            continue
        issue = str(m.get("issue") or "").strip()
        if not ID_RX.match(issue):
            continue
        fields = []
        for key in ("pr", "worktree"):
            val = str(m.get(key) or "").strip()
            fields.append(val if val and len(val.split()) == 1 else "-")
        out.append((issue, fields[0], fields[1]))
    return out


def write_state(now: datetime) -> str:
    """Rewrite the watchdog state file from the markers. One writer, every op.

    Listing the markers and replacing the derived file is ONE critical section,
    held with flock on <state>.lock. Without the lock, two lanes starting at
    once interleave as: A lists the markers and sees [A]; B lists them and sees
    [A, B]; B replaces lanes.state with [A, B]; A replaces it with its OLDER
    [A]. Lane B then has a live marker and no line in the derived file, so
    lane-watchdog.py never watches it until the next lane-mark op -- which for a
    lane that dies without `end` never comes (claude review of PR #706, round 1).
    The lock is advisory and per-file, so a reader of lanes.state is unaffected:
    os.replace keeps the swap atomic for anyone who does not take the lock.
    """
    path = state_path()
    os.makedirs(lanes_dir(), exist_ok=True)
    with open(lock_path(), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            lines = [
                "# lane-watchdog.py state, written by lane-mark.py (ASK-3932). Do not hand-edit:",
                "# every lane-mark start/touch/end/sync rewrites it from the live markers.",
            ]
            lines += [f"{i} {pr} {wt}" for i, pr, wt in live_lanes(now)]
            tmp = f"{path}.tmp.{os.getpid()}"
            with open(tmp, "w") as fh:
                fh.write("\n".join(lines) + "\n")
            os.replace(tmp, path)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    return path


_OWNER = None


def owner_module():
    """lane_owner.py, loaded from beside this file: who made a mark, and is it still there."""
    global _OWNER
    if _OWNER is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lane_owner.py")
        spec = importlib.util.spec_from_file_location("lane_owner_for_mark", path)
        _OWNER = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_OWNER)
    return _OWNER


def owner_of(issue: str, at: datetime) -> dict:
    """The Claude Code agent running this command, or {} outside one (a script, a terminal)."""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not session:
        return {}
    return owner_module().find(issue, at, session, os.environ.get("CLAUDE_PID", ""))


def load_consumer_module():
    """wait-has-consumer.py, loaded from beside this file. One rule, one place."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wait-has-consumer.py")
    spec = importlib.util.spec_from_file_location("wait_has_consumer_for_lane", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_blocker(blocker: str, waiter: str = ""):
    """(True, consumer) or (False, why). Raises ValueError for a bad ref, else when the check cannot look."""
    return load_consumer_module().consumer_for(blocker, waiter)


def hold(a, path: str, cur: dict, now: datetime) -> int:
    if not a.on:
        print("lane-mark: hold needs --on <ASK-id | owner/repo#N>, the blocker the lane waits on", file=sys.stderr)
        return 64
    if not cur:
        print(f"lane-mark: no lane marker for {a.issue} to hold; run start first", file=sys.stderr)
        return 1
    until0 = parse_stamp(cur.get("until"))
    if cur.get("ended") or not until0 or until0 <= now:
        print(f"lane-mark: {a.issue} has ended or expired; start it again before a hold", file=sys.stderr)
        return 1
    try:
        ok, text = check_blocker(a.on, a.issue)
    except ValueError as exc:
        # A typo in --on is the caller's, not the infrastructure's: 64, never retried.
        print(f"lane-mark: hold: {exc}", file=sys.stderr)
        return 64
    except Exception as exc:
        # FAIL CLOSED: a check that could not run is not a consumer.
        print(f"lane-mark: hold on {a.on} refused: the consumer check could not run ({str(exc)[:140]})", file=sys.stderr)
        return 1
    if not ok:
        print(f"lane-mark: hold on {a.on} refused. {text}", file=sys.stderr)
        return 1
    # THE CHECK ABOVE TAKES SECONDS (Linear, gh), SO `cur` IS STALE BY NOW (PR #712
    # review, round 2). Writing it back would erase an `end` that landed meanwhile
    # and give the lane its 24h back. So under the lanes lock the marker is read
    # AGAIN and only its `holds` key is changed; a marker that ended, expired or
    # vanished in the meantime refuses the hold.
    os.makedirs(lanes_dir(), exist_ok=True)
    with open(lock_path(), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            try:
                fresh = json.load(open(path))
            except (OSError, ValueError):
                fresh = {}
            until = parse_stamp(fresh.get("until"))
            if not fresh or fresh.get("ended") or not until or until <= now:
                print(f"lane-mark: hold on {a.on} refused: the {a.issue} marker ended, expired or vanished "
                      f"while the consumer was checked", file=sys.stderr)
                return 1
            holds = [h for h in fresh.get("holds") or [] if isinstance(h, dict) and h.get("on") != a.on]
            holds.append({"on": a.on, "consumer": text, "at": stamp(now)})
            fresh["holds"] = holds
            tmp = path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(fresh, fh, indent=1)
            os.replace(tmp, path)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    # No write_state: hold changes no liveness field, so lanes.state is unchanged.
    print(f"lane-mark: {a.issue} hold: {a.on} has a consumer: {text}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("op", choices=("start", "touch", "end", "sync", "hold"))
    ap.add_argument("--on", default="", help="hold: the blocker (ASK-123 or owner/repo#N) the lane waits on")
    ap.add_argument("issue", nargs="?", default="")
    ap.add_argument("--agent", default=os.environ.get("KIPI_AGENT", ""))
    ap.add_argument("--hours", type=float, default=24.0)
    ap.add_argument("--pr", default="", help="PR number or owner/repo#n the lane is driving")
    ap.add_argument("--worktree", default="", help="the lane's worktree (default: cwd on start)")
    a = ap.parse_args(argv)
    if a.issue and not ID_RX.match(a.issue):
        print(f"lane-mark: {a.issue!r} is not an issue id like ASK-123", file=sys.stderr)
        return 64
    if a.op == "sync":
        # Re-derive the watchdog state file and touch nothing else. An id is
        # accepted and ignored so `sync ASK-1` is not a silent no-op surprise,
        # but a malformed one is still refused above.
        os.makedirs(lanes_dir(), exist_ok=True)
        try:
            print(f"lane-mark: sync: watchdog state {write_state(datetime.now(timezone.utc))}")
        except OSError as e:
            print(f"lane-mark: sync: watchdog state not written ({e})", file=sys.stderr)
            return 1
        return 0
    if not a.issue:
        print("lane-mark: start, touch, end and hold need an issue id", file=sys.stderr)
        return 64
    if not 0 < a.hours <= 72:
        print("lane-mark: --hours runs from more than 0 to 72", file=sys.stderr)
        return 64
    os.makedirs(lanes_dir(), exist_ok=True)
    path = os.path.join(lanes_dir(), a.issue + ".json")
    now = datetime.now(timezone.utc)
    try:
        cur = json.load(open(path))
    except (OSError, ValueError):
        cur = {}
    if a.op == "hold":
        return hold(a, path, cur, now)
    if a.op in ("touch", "end") and not cur:
        print(f"lane-mark: no lane marker for {a.issue} to {a.op}", file=sys.stderr)
        return 1
    if a.op == "start":
        if not a.agent:
            print("lane-mark: start needs --agent (or KIPI_AGENT)", file=sys.stderr)
            return 64
        cur = {"issue": a.issue, "agent": a.agent, "since": stamp(now),
               "pr": a.pr or "-", "worktree": a.worktree or os.getcwd(),
               "owner": owner_of(a.issue, now)}
    else:
        # touch and end may correct the pr or worktree; they never erase one.
        if a.pr:
            cur["pr"] = a.pr
        if a.worktree:
            cur["worktree"] = a.worktree
        if a.op == "touch" and not cur.get("owner"):
            cur["owner"] = owner_of(a.issue, now)
    if a.op == "end":
        cur["until"] = stamp(now)
        cur["ended"] = stamp(now)
    else:
        cur["until"] = stamp(now + timedelta(hours=a.hours))
        cur.pop("ended", None)
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(cur, fh, indent=1)
    os.replace(tmp, path)
    # The watchdog state file is DERIVED, so it is rewritten here and nowhere
    # else. A failure to write it is reported and does not fail the marker: the
    # marker is what the redrives read, and losing the lane's claim to save the
    # watchdog would trade a 11.5-hour stall for a two-writer branch.
    try:
        state = write_state(now)
        note = f"; watchdog state {state}"
    except OSError as e:
        note = f"; WARNING watchdog state not written ({e})"
    if a.op == "start" and not cur["owner"]:
        # Said out loud, because this mark has only its time limit to end it.
        note += ("; WARNING no Claude Code agent found behind this start, so only `end` or the time "
                 "limit ends it. Run `lane-mark.py start <issue>` as its own command")
    print(f"lane-mark: {a.issue} {a.op}: {cur.get('agent')} until {cur['until']}{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
