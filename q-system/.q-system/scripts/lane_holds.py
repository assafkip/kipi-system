#!/usr/bin/env python3
"""lane_holds.py: a paused lane starts again when what it waits for is done (ASK-3962).

    lane_holds.py            say what every hold waits for now; change nothing
    lane_holds.py --apply    also wake, end and requeue (critical-stall-alarm.py runs this
                             every 15 minutes)

WHY. 2026-12-23: PRs waited for each other all night, and the only thing that started the next
one was a session that remembered. `lane-mark.py hold` wrote down what a lane waited for and
nothing read it. Founder, by voice, on whether a merge wakes the one that waits: "Well, make it
that it does that ... and that always happens when it's necessary."

THE RULE, one blocker at a time:
  owner/repo#N            done when the PR merged; closed without a merge is an ALARM
  owner/repo#N deployed   done when it merged and the dispatch checkout holds the merge
  ASK-n                   done when the ticket is completed; canceled is an ALARM
  after 2026-12-24 14:00  done at that local time
A read that fails is never "done" and never an alarm: the lane stays paused and the read is
tried again. READ_FAILS_MAX runs in a row with the same blocker unread make the job exit 9.

WHO IS WOKEN. All blockers done, one ALARM, or two lanes that wait for each other: the session
that made the mark, by a file lane_wake.py waits on. If that session is gone, or nobody took the
lane again RETAKE_S after the wake, the mark ends and the ticket goes back to the queue with the
hold's text as a comment, which is in the brief of the next linear-worker.sh run.

ONE WRITER. Marks are changed by lane-mark.py's own functions under its lock, never here.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(os.path.dirname(os.path.abspath(__file__)))
PR_RX = re.compile(r"^(?:([\w.-]+)/)?([\w.-]+)#(\d+)( deployed)?$")
TICKET_RX = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")
OWNER = "assafkip"
DEPLOYS = "kipi-system"        # the one repo with a dispatch checkout
READ_FAILS_MAX = 4             # an hour of 15-minute runs
RENEW_S = 2 * 3600             # a paused mark with less than this left gets RENEW_TO_H hours
RENEW_TO_H = 6
_MODS = {}


def _load(name: str, filename: str):
    if name not in _MODS:
        spec = importlib.util.spec_from_file_location(name, HERE / filename)
        _MODS[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_MODS[name])
    return _MODS[name]


def lane_mark():
    return _load("lane_mark_for_holds", "lane-mark.py")


def dispatch_tree() -> str:
    return os.environ.get("KIPI_DISPATCH_TREE") or os.path.expanduser("~/.local/state/kipi/dispatch/kipi-system")


def state_path() -> Path:
    """Beside the marks, so a test that has its own marks has its own count. Not a .json: those are marks."""
    return Path(lane_mark().lanes_dir()) / "holds.unread"


def parse(on: str) -> tuple:
    """("after", when) | ("ticket", id) | ("pr", slug, number, deployed). ValueError for anything else."""
    on = " ".join((on or "").split())
    if on.startswith("after "):
        try:
            return "after", datetime.strptime(on[6:], "%Y-%m-%d %H:%M").astimezone(timezone.utc)
        except ValueError:
            raise ValueError(f"{on!r} is not a time like 'after 2026-12-24 14:00'") from None
    if TICKET_RX.match(on):
        return "ticket", on
    m = PR_RX.match(on)
    if not m:
        raise ValueError(f"{on!r} is none of ASK-123, owner/repo#12, 'owner/repo#12 deployed', 'after 2026-12-24 14:00'")
    if m.group(4) and m.group(2) != DEPLOYS:
        raise ValueError(f"{on!r}: only {DEPLOYS} has a deployed checkout to look at")
    return "pr", f"{m.group(1) or OWNER}/{m.group(2)}", m.group(3), bool(m.group(4))


# ---------------------------------------------------------------- reads

def read_pr(slug: str, number: str) -> tuple:
    """(state, merge commit). Raises on a read that failed."""
    p = subprocess.run(["gh", "pr", "view", number, "-R", slug, "--json", "state,mergeCommit"],
                       capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
    if p.returncode:
        raise OSError(" ".join((p.stderr or "gh failed").split())[:120])
    d = json.loads(p.stdout)
    return d["state"], (d.get("mergeCommit") or {}).get("oid") or ""


def deployed(sha: str) -> bool:
    """Does the dispatch checkout hold this commit? 0 yes, 1 no, 128 a commit it never fetched: no."""
    p = subprocess.run(["git", "-C", dispatch_tree(), "merge-base", "--is-ancestor", sha, "HEAD"],
                       capture_output=True, timeout=20)
    if p.returncode not in (0, 1) and not os.path.isdir(dispatch_tree()):
        raise OSError(f"no dispatch checkout at {dispatch_tree()}")
    return p.returncode == 0


def read_ticket(ident: str) -> str:
    """The Linear state type: completed, canceled, started, ..."""
    ls = _load("linear_sync_for_holds", "linear-sync.py")
    node = (ls.graphql("query($id: String!) { issue(id: $id) { state { type } } }", {"id": ident}) or {}).get("issue")
    if not node:
        raise OSError(f"Linear has no {ident}")
    return (node.get("state") or {}).get("type") or ""


def blocker(on: str, now: datetime, cache: dict) -> tuple:
    """("done" | "open" | "dead" | "unread", one line). Never raises: a failed read is "unread"."""
    try:
        want = parse(on)
        if want[0] == "after":
            return ("done", "that time has passed") if now >= want[1] else ("open", "that time has not come")
        key = want[1:3] if want[0] == "pr" else want[1]
        if key not in cache:
            cache[key] = read_pr(*key) if want[0] == "pr" else read_ticket(key)
        if want[0] == "ticket":
            return {"completed": ("done", "it is done"), "canceled": ("dead", "it was canceled")}.get(
                cache[key], ("open", f"it is {cache[key] or 'in no state'}"))
        state, sha = cache[key]
        if state == "CLOSED":
            return "dead", "it was closed without a merge"
        if state != "MERGED":
            return "open", "it is not merged"
        if want[3] and not (sha and deployed(sha)):
            return "open", "it is merged and not in the dispatch checkout yet"
        return "done", "it is merged and deployed" if want[3] else "it is merged"
    except Exception as exc:  # noqa: BLE001 - unread is a state of its own, never "done"
        return "unread", f"it could not be read ({type(exc).__name__}: {str(exc)[:100]})"


# ---------------------------------------------------------------- the decision

def paused(mark: dict) -> list:
    """The blockers this mark waits for now, [] once it was woken."""
    if mark.get("woken") or mark.get("ended"):
        return []
    return [h["on"] for h in mark.get("holds") or [] if isinstance(h, dict) and h.get("on")]


def _drives(mark: dict, issue: str) -> set:
    """What another lane would name to wait for this one: its ticket, its PR."""
    m = re.search(r"(\d+)$", str(mark.get("pr") or ""))
    return {issue, f"#{m.group(1)}"} if m else {issue}


def _names(on: str) -> str:
    return on if TICKET_RX.match(on) else "#" + PR_RX.match(on).group(3) if PR_RX.match(on) else ""


def circle(issue: str, lanes: dict) -> list:
    """The tickets of a ring of paused lanes that starts and ends at `issue`, or []."""
    def step(at, path):
        waits = {_names(on) for mark in lanes.get(at, []) for on in paused(mark)}
        for other, marks in lanes.items():
            if any(paused(m) and waits & _drives(m, other) for m in marks):
                if other == issue:
                    return path
                if other not in path:
                    found = step(other, path + [other])
                    if found:
                        return found
        return []
    return step(issue, [issue])


def decide(issue: str, mark: dict, lanes: dict, now: datetime, cache: dict) -> tuple:
    """("wake" | "wait" | "unread", text, blockers unread)."""
    rows = [(on, *blocker(on, now, cache)) for on in paused(mark)]
    said = "; ".join(f"{on}: {text}" for on, _s, text in rows)
    if any(s == "dead" for _on, s, _t in rows):
        return "wake", f"ALARM, it will never come: {said}", []
    if all(s == "done" for _on, s, _t in rows):
        return "wake", said, []
    ring = circle(issue, lanes)
    if ring:
        return "wake", f"ALARM, these lanes wait for each other: {', '.join(ring)}. {said}", []
    unread = [on for on, s, _t in rows if s == "unread"]
    return ("unread" if unread else "wait"), said, unread


def text_for(issue: str, mark: dict, why: str) -> str:
    """The next step first: a requeue comment is cut at 300 characters."""
    return (f"{issue} can start again. Next: {mark.get('next') or 'go on with its PR'}. "
            f"PR: {mark.get('pr') or '-'}. It waited: {why}")


# ---------------------------------------------------------------- the run

def requeue(issue: str, why: str) -> bool:
    p = subprocess.run([sys.executable, str(HERE / "linear-sync.py"), "requeue", issue, "--exit", "park",
                        "--why", why, "--agent", "sana"], capture_output=True, text=True, timeout=120)
    if p.returncode:
        print(f"lane-holds: {issue}: requeue FAILED: {' '.join((p.stderr or p.stdout).split())[:200]}", file=sys.stderr)
    return p.returncode == 0


def load_fails() -> dict:
    try:
        d = json.loads(state_path().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_fails(fails: dict) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(fails, sort_keys=True))
    os.replace(tmp, p)


def run(apply: bool, now: datetime | None = None, say=print) -> int:
    """0 clean, 6 an action failed, 9 one blocker unread READ_FAILS_MAX runs in a row."""
    now = now or datetime.now(timezone.utc)
    lm = lane_mark()
    owner = lm.owner_module()
    lanes = {}
    for f in sorted(Path(lm.lanes_dir()).glob("*.json")):
        marks = [m for m in owner.marks(lm.read_file(str(f))) if m.get("holds") and not m.get("ended")]
        if marks and lm.ID_RX.match(f.stem):
            lanes[f.stem] = marks
    old, fails, cache, failed = load_fails(), {}, {}, 0
    for issue, marks in lanes.items():
        for mark in marks:
            until = lm.parse_stamp(mark.get("until"))
            if until is None or until <= now:
                continue        # its time limit ended it before a run saw it: every reader says so too
            if not paused(mark):
                # Woken, and nobody took it again: the queue is the reader that is always there.
                if owner.left_after_wake(mark, now):
                    why = f"{mark.get('woken_why')}. Nobody took it in {owner.RETAKE_S // 60} minutes"
                    say(f"  {issue}: END, back to the queue: {why}")
                    if apply and not (lm.end_mark(issue, mark) and requeue(issue, why)):
                        failed += 1
                continue
            what, why, unread = decide(issue, mark, lanes, now, cache)
            for on in unread:
                fails[on] = old.get(on, 0) + (0 if on in fails else 1)
            say(f"  {issue}: {what}: {why}")
            if what != "wake":
                if apply and until - now < timedelta(seconds=RENEW_S):
                    lm.renew(issue, mark, now + timedelta(hours=RENEW_TO_H))
                continue
            text = text_for(issue, mark, why)
            here = owner.session_alive(mark)
            say(f"  {issue}: WAKE {'session ' + here[:8] if here else 'the queue, its session is gone'}")
            if not apply:
                continue
            # THE MARK FIRST. If the wake file is lost after it, RETAKE_S still ends the mark; the
            # other order would wake the session again on every run.
            if not lm.set_woken(issue, mark, now, text):
                failed += 1
            elif here:
                lm.wake_file(here, issue, mark, text)
            elif not (lm.end_mark(issue, mark) and requeue(issue, text)):
                failed += 1
    if apply and fails != old:
        save_fails(fails)
    stuck = sorted(on for on, n in fails.items() if n >= READ_FAILS_MAX)
    say(f"lane-holds: {sum(len(v) for v in lanes.values())} mark(s) with a hold, {failed} failed"
        + (f"; unread {READ_FAILS_MAX}+ runs in a row: {', '.join(stuck)}" if stuck else ""))
    return 9 if stuck else 6 if failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true")
    return run(ap.parse_args(argv).apply)


if __name__ == "__main__":
    sys.exit(main())
