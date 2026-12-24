#!/usr/bin/env python3
"""lane_wake.py: Stop hook (asyncRewake) that wakes an idle session when its paused lane is free.

lane_holds.py writes ~/.config/kipi/lanes/wakes/<session>/<ticket>.<agent>.json when everything a
hold waits for is done (ASK-3962). An idle session reads nothing by itself, so this hook starts
when the session stops, waits for that file in the background, and exits 2 with its text, which
Claude Code gives to the session as a new turn. Proven 2026-12-24: file written 1:36:02 AM PT, the
idle session answered at 1:36:04.

IT WAITS ONLY FOR A SESSION THAT HAS A PAUSED LANE. Every other stop, and every `claude -p` run,
exits at once: a headless run is held open while an async hook of its own still runs.
ONE WAITER A SESSION, by a lock: every stop starts this hook again.
IF NOBODY WAITS (a hook that hit its timeout, a session that crashed), nothing is lost: the file
stays for the next stop, and lane_holds.py gives the ticket back to the queue after RETAKE_S.
"""
from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

POLL_S = 10
MAX_S = 11.5 * 3600        # under the hook's own timeout, 12 hours, so it ends by itself


def lane_mark():
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location("lane_mark_for_wake", os.path.join(here, "lane-mark.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def paused_here(lm, session: str) -> bool:
    """Does this session have a live mark with an open hold?"""
    for f in Path(lm.lanes_dir()).glob("*.json"):
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        if session not in text or '"holds"' not in text:
            continue
        for m in lm.owner_module().marks(lm.read_file(str(f))):
            until = lm.parse_stamp(m.get("until"))
            if (m.get("holds") and not m.get("ended") and not m.get("woken") and until
                    and until.timestamp() > time.time() and (m.get("owner") or {}).get("session") == session):
                return True
    return False


def take(folder: Path) -> list:
    """The texts of the waiting wakes, each moved away first so it is told once."""
    texts = []
    for f in sorted(folder.glob("*.json")):
        taken = f.with_suffix(".taken")
        try:
            os.replace(f, taken)
            texts.append(str(json.loads(taken.read_text(encoding="utf-8")).get("text") or f.stem))
        except (OSError, ValueError, AttributeError):
            texts.append(f"{f.stem} was woken, and its note could not be read. Look at its lane mark.")
    return texts


def main() -> int:
    try:
        session = str(json.load(sys.stdin).get("session_id") or "")
    except (ValueError, AttributeError):
        return 0
    if not session or "/" in session:
        return 0
    lm = lane_mark()
    folder = Path(lm.wake_dir(session))
    if not folder.is_dir() and not paused_here(lm, session):
        return 0
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "waiter.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0
        started, parent = time.time(), os.getppid()
        while True:
            texts = take(folder)
            if texts:
                print("A paused lane of this session can start again (lane_wake.py).\n" + "\n".join(texts)
                      + "\nGive it to the agent that paused it (SendMessage), or start a new one on it. The agent's first "
                        "step is `lane-mark.py touch <ticket>`: with no touch in 30 minutes the ticket goes back to "
                        "the fleet's queue.", file=sys.stderr)
                return 2
            if time.time() - started > MAX_S or os.getppid() != parent or not paused_here(lm, session):
                return 0
            time.sleep(POLL_S)


if __name__ == "__main__":
    sys.exit(main())
