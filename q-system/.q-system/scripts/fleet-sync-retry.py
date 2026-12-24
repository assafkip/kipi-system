#!/usr/bin/env python3
"""Copy main to every project that missed today's fleet sync, until each one has it (ASK-7405).

Usage: fleet-sync-retry.py [--dry-run]      (com.kipi.fleet-sync-retry, every 30 minutes)

WHY. The fleet sync ran once a day, at 08:00, inside com.kipi.lessons-daily. On
2026-12-23 one uncommitted file stopped it and all 13 projects stayed a day behind;
from 12-18 to 12-21 one project failed alone, four days in a row. Nothing tried again.
Founder, 2026-12-23: "how did you make it so the fleet sync doesn't die and not even
try again next time?"

SUCCESS IS READ IN THE PROJECT, never from an exit code or a log line. A project has a
version when every file of PROBE at that skeleton commit is in the project's HEAD with
the same bytes. PROBE spans both halves the updater writes, q-system/ and then plugins/ with
.claude/: they are two commits, and a project that got one of them is not current. Measured
2026-12-23 against the commit last synced: 906 of 906 and 680 of 680 files equal in 12 of 13
projects, and 79 off for the commit one day older. The thirteenth had 3 off, one of them a
*.bak its own .gitignore keeps out for good, so a file a project ignores is not asked for.

WHAT IT OWES A PROJECT. The commit fleet_sync_commit.py picked for today's copy, or newer. It
never picks a newer one on the same day: main moves about 40 times a day, and chasing it would
open a carry PR per project per half hour. No pick since 08:00 means no copy ran, so it picks.
It looks at the projects and not at the 08:00 run, so a run that never started is
found the same way as one that failed.

ONE PROJECT AT A TIME (`kipi-update.sh --only`), so one that fails holds no other. The
updater's own run marker refuses a second updater; this script also waits while the
08:00 job is alive, because a copy made between its lessons half and its fan-out would
make that fan-out fail on the marker. A daily job past 4 hours is handed over, once that day.

THREE TIMES THE SAME REASON ENDS THE BLIND RETRY. If the block is the updater's own
leftovers, fleet-unblock.py clears them and the project gets one more try. Otherwise the
reason goes on the standing ticket HANDOFF_TICKET, which is moved to Todo and put on the
critical list, so linear-worker.sh takes it first. A held project is tried again when the
updater or the project's own HEAD changed, or at the next day's version.

Exit 0: the pass ran, whatever it found. Exit 1: it could not do its job (no readable
source or registry, or a hand-over that was not delivered).
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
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
SOURCE = HERE.parents[2]
# The updater reads its projects with this same file, so the two cannot disagree.
_spec = importlib.util.spec_from_file_location("preserve_scan", SOURCE / "kipi-update-preserve-scan.py")
scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan)
sys.path.insert(0, str(HERE))
import fleet_sync_commit as fsc  # noqa: E402
import skeleton_bytes  # noqa: E402
DAILY_JOB = "com.kipi.lessons-daily"
DAILY_HOUR = 8
QUIET_BEFORE_MIN = 60       # start no project this close to the daily run: longer than one may take, below
DAILY_HUNG_S = 4 * 3600     # 2026-12-23: its lessons half alone took 2 h 50 min
UPDATE_TIMEOUT_S = 45 * 60
SAME_REASON_MAX = 3
HANDOFF_TICKET = "ASK-6137"
BUSY = "another kipi-update.sh run holds"
FLEET = "(every project)"


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def day_start(now):
    """The last 08:00 at or before `now`."""
    at = now.replace(hour=DAILY_HOUR, minute=0, second=0, microsecond=0)
    return at if at <= now else at - dt.timedelta(days=1)


def primary_checkout(source):
    common = git(source, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common).parent if common.endswith("/.git") else Path(source)


def read_registry(path):
    """The projects the updater must bring to main: what it reports as skipped on purpose is left out."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))["instances"]
    return [r for r in rows if r.get("name") and r.get("path")
            and not str(r.get("status", "")).startswith("merged") and r.get("skeleton_managed") is not False
            and not (r.get("absent") and not os.path.isdir(os.path.expanduser(r["path"])))]


def todays_commit(source, since, dry=False):
    """The commit today's copy ships, with `source` standing on it. "" when there is none."""
    sha = fsc.picked(since)
    if dry:
        return sha or fsc.picked()
    try:
        if not sha:
            return fsc.pick(source)[1]
        if sha != fsc.git(source, "rev-parse", "HEAD"):
            fsc.git(source, "checkout", "-q", "--detach", sha)
        return sha
    except RuntimeError as e:
        raise ValueError(f"no commit to copy: {e}") from e


def wanted_versions(source, first):
    """`first` and every commit on main after it, as distinct probe trees."""
    if not first:
        return []
    trees, seen = [], set()
    for sha in [first, *git(source, "rev-list", "--first-parent", f"{first}..{skeleton_bytes.main_ref(str(source))}").split()]:
        key = tuple(git(source, "rev-parse", f"{sha}:{p}") for p in scan.PROBE)
        if key not in seen:
            seen.add(key)
            trees.append(scan.blobs(source, sha))
    return [t for t in trees if t]


def holds(row, versions):
    """True when the project's own files are one of these versions."""
    return any(not scan.files_off(row, tree) for tree in versions)


def daily_job_seconds():
    """How long the 08:00 job has been running, 0 when it is not."""
    r = subprocess.run(["launchctl", "list", DAILY_JOB], capture_output=True, text=True)
    m = re.search(r'"PID" = (\d+)', r.stdout)
    if not m:
        return 0
    t = subprocess.run(["ps", "-o", "etime=", "-p", m.group(1)], capture_output=True, text=True).stdout.strip()
    days, _, clock = t.rpartition("-")
    total = 0
    for part in clock.split(":"):
        total = total * 60 + int(part or 0)
    return max(total + int(days or 0) * 86400, 1) if t else 0


def run_updater(source, registry, name):
    """The updater's output. It gets its own process group, so a hang ends with its children."""
    p = subprocess.Popen(["bash", str(Path(source) / "kipi-update.sh"), "--only", name, "--registry", str(registry)],
                         cwd=source, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         errors="replace", start_new_session=True)
    try:
        return p.communicate(timeout=UPDATE_TIMEOUT_S)[0]
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGTERM)
        try:
            out = p.communicate(timeout=30)[0]
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            out = p.communicate()[0]
        return (out or "") + f"\nERROR: the updater ran past {UPDATE_TIMEOUT_S // 60} minutes and was ended\n"


def reason_in(output, name=""):
    """The updater's own result line for the project first, then the error lines of its section."""
    line = re.search(rf"^  RESULT {re.escape(name)}: failed: (.+)$", output, re.M) if name else None
    r = subprocess.run([sys.executable, str(HERE / "fanout_failure_reason.py")], input=output,
                       capture_output=True, text=True)
    blocked = [x.strip() for x in output.splitlines() if "BLOCKED" in x][:1]
    return "; ".join(dict.fromkeys([x for x in [line.group(1) if line else "", r.stdout.strip(), *blocked] if x]))[:700] or "no reason in the updater's output"


def same(reason):
    """A reason without its numbers and hashes, so a repeat is seen as one."""
    return re.sub(r"\b[0-9a-f]{7,40}\b|\d+", "#", reason)


def hand_over(name, reason):
    """Put the reason where linear-worker.sh picks it up first. True when delivered."""
    spec = importlib.util.spec_from_file_location("linear_sync", HERE / "linear-sync.py")
    ls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ls)
    try:
        issue = (ls.graphql(ls.ISSUE_FOR_CLOSE_Q, {"id": HANDOFF_TICKET}) or {}).get("issue") or {}
        body = (f"The fleet sync cannot finish by itself, so fleet-sync-retry.py stopped trying.\n\n"
                f"Where: {name}\n\nReason: {reason}\n\n"
                "Fix the reason. The retry sees a changed updater or project and copies again by itself; "
                "done when the project's files match main.")
        if not issue.get("id"):
            return False
        # A closed or shelved ticket is seen by nobody. One already in work stays there.
        if ((issue.get("state") or {}).get("type") or "") not in ("unstarted", "started"):
            state = ls._state_id(issue, "unstarted", "Todo")
            done = ls.graphql(ls.ISSUE_UPDATE, {"id": issue["id"], "input": {"stateId": state}}) if state else {}
            if not ((done or {}).get("issueUpdate") or {}).get("success"):
                return False
        if not mark_critical():
            return False
        # Last, and only once the rest stands: a hand-over that fails half way is tried again
        # every pass, and a comment cannot be taken back.
        return bool(ls._comment(issue["id"], body))
    except ls.LinearAPIError as e:
        print(f"hand-over not delivered: {e}")
        return False


def mark_critical():
    added = subprocess.run([sys.executable, os.path.expanduser("~/.config/kipi/focus-gate/focus_add.py"), "kipi-system",
                            HANDOFF_TICKET, "the fleet sync cannot finish by itself (fleet-sync-retry.py)"],
                           capture_output=True, text=True)
    return added.returncode == 0


def clear_leftovers(source, registry, name):
    """"" when it ran, else why it did not."""
    r = subprocess.run([sys.executable, str(Path(source) / "fleet-unblock.py"), "--apply", "--skeleton", str(source),
                    "--registry", str(registry), "--only", name], capture_output=True, text=True)
    return "" if r.returncode == 0 else ((r.stderr or r.stdout).strip().splitlines() or [f"exit {r.returncode}"])[-1]


def reset_streak(primary):
    """The 08:00 job counts failed days. A day repaired here is not one of them."""
    out = primary / "q-system" / "output"
    subprocess.run([sys.executable, str(HERE / "lessons_streak.py"), "--file", str(out / "lessons-propagation-streak.json"),
                    "--ledger", str(out / "lessons-propagation-escalations.jsonl"), "bump", "--outcome", "ok"],
                   capture_output=True, text=True)


class Pass:
    """One look at the fleet. Every outside effect is an attribute, so a test replaces it."""

    def __init__(self, source, registry, primary, state_file, now, dry=False):
        self.source, self.registry, self.primary = Path(source), Path(registry), Path(primary)
        self.state_file, self.now, self.dry = Path(state_file), now, dry
        self.update = lambda name: run_updater(self.source, self.registry, name)
        self.unblock = lambda name: clear_leftovers(self.source, self.registry, name)
        self.hand_over, self.daily_seconds = hand_over, daily_job_seconds
        self.reset_streak = lambda: reset_streak(self.primary)
        self.todays_commit = lambda: todays_commit(self.source, day_start(self.now), self.dry)
        self.undelivered = False
        begun = time.monotonic()
        self.clock = lambda: now + dt.timedelta(seconds=time.monotonic() - begun)

    def load(self):
        try:
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
            return state if isinstance(state.get("held"), dict) else {"held": {}}
        except (OSError, ValueError, AttributeError):
            return {"held": {}}   # losing the count costs three more tries, never a skipped project

    def save(self, state):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.state_file.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=1)
        os.replace(tmp, self.state_file)

    def ground(self, row):
        """What a held reason stands on. A change in it is worth one more try."""
        head = git(os.path.expanduser(row["path"]), "rev-parse", "HEAD") if row else ""
        return [git(self.source, "rev-parse", "HEAD:kipi-update.sh"), head]

    def try_one(self, row, held, target):
        """Copy to one project. Returns 'ok', 'busy', 'fleet' or 'failed'."""
        name = row["name"]
        out = self.update(name)
        if holds(row, self.versions):
            held.pop(name, None)
            return "ok"
        if BUSY in out:
            return "busy"
        # Neither the project's section nor its name: the run ended before it got there,
        # and every other project would end the same way.
        whole = f"--- {name} (" not in out and f"{name}:" not in out
        key, reason = (FLEET if whole else name), reason_in(out, name)
        old = held.get(key) or {}
        n = old.get("count", 0) + 1 if old.get("same") == same(reason) else 1
        held[key] = {"same": same(reason), "reason": reason, "count": n, "target": target,
                     "ground": self.ground(None if whole else row), "handed": n > 1 and bool(old.get("handed")),
                     "cleared": n > 1 and bool(old.get("cleared"))}
        return "fleet" if whole else "failed"

    def settle(self, key, row, held, target):
        """A reason seen three times: clear the updater's own leftovers once, else hand it over."""
        h = held.get(key)
        if not h or h["count"] < SAME_REASON_MAX:
            return
        if "exhaust" in h["reason"] and not h["cleared"] and row:
            h["cleared"] = True
            broke = self.unblock(row["name"])
            if self.try_one(row, held, target) == "ok":
                return
            h = held.get(key) or h
            if broke:
                h["reason"] += f"; fleet-unblock.py did not clear it: {broke}"
        if not h["handed"]:
            h["handed"] = bool(self.hand_over(key, h["reason"]))
            self.undelivered |= not h["handed"]

    def waits(self, h, target, row):
        """A held reason with nothing new under it. One not handed over yet is never left waiting."""
        return bool(h) and h["count"] >= SAME_REASON_MAX and h["target"] == target and h["ground"] == self.ground(row)

    def daily_is_near(self):
        now = self.clock()
        return DAILY_HOUR * 60 - QUIET_BEFORE_MIN <= now.hour * 60 + now.minute < DAILY_HOUR * 60

    def run(self):
        if self.daily_is_near():
            return "waiting: the daily run is about to start"
        ran = self.daily_seconds()
        if ran:
            # Never beside it, however long it takes: its fan-out would meet this copy's run
            # marker and fail. Nothing in it ends a hang, so past the limit it is handed over.
            state, today = self.load(), str(day_start(self.now).date())
            if ran >= DAILY_HUNG_S and state.get("hung") != today and not self.dry:
                if self.hand_over(DAILY_JOB, f"the job has been running for more than {DAILY_HUNG_S // 3600} hours, "
                                             "and no project can be copied beside it"):
                    self.save({**state, "hung": today})
                else:
                    self.undelivered = True
            return f"waiting: the daily run is still working ({ran // 60} min)"
        target = self.todays_commit()
        self.versions = wanted_versions(self.source, target)
        if not self.versions:
            raise ValueError(f"no commit to copy in {self.source}")
        rows = read_registry(self.registry)
        if not rows:
            raise ValueError(f"no projects in {self.registry}")
        behind = [r for r in rows if not holds(r, self.versions)]
        state = self.load()
        held = {k: v for k, v in state["held"].items() if k == FLEET or k in {r["name"] for r in behind}}
        if self.dry:
            return f"{len(rows) - len(behind)} of {len(rows)} have {target[:9]} or newer; behind: {', '.join(r['name'] for r in behind) or 'none'}"
        done, words = [], {}
        if self.waits(held.get(FLEET), target, None):
            self.settle(FLEET, None, held, target)      # hands over what was not delivered, once for all of them
            words = {r["name"]: "held" for r in behind}
            self.save({**state, "held": held, "behind": True})
        for row in behind if not words else []:
            name = row["name"]
            if self.waits(held.get(name), target, row):
                self.settle(name, row, held, target)
                words[name] = "held"
                continue
            # Asked again for every project: a pass over the fleet takes longer than the quiet time.
            if self.daily_is_near() or self.daily_seconds():
                break
            words[name] = self.try_one(row, held, target)
            if words[name] == "ok":
                done.append(name)
                held.pop(FLEET, None)
            else:
                key = FLEET if words[name] == "fleet" else name
                self.settle(key, None if key == FLEET else row, held, target)
                if holds(row, self.versions):
                    words[name] = "ok"
                    done.append(name)
            self.save({**state, "held": held, "behind": True})
            if words[name] in ("busy", "fleet"):
                break
        left = [r["name"] for r in behind if r["name"] not in done]
        if not left:
            held.clear()
            if done or state.get("behind"):
                self.reset_streak()
        self.save({**state, "held": held, "behind": bool(left)})
        text = f"{len(rows) - len(left)} of {len(rows)} have {target[:9]} or newer"
        if done:
            text += f"; copied now: {', '.join(done)}"
        for name in left:
            h = held.get(name) or held.get(FLEET) or {}
            text += f"; {name}: {words.get(name, 'not reached')}" + (
                f", {h['count']}x {h['reason']}" + (f", on {HANDOFF_TICKET}" if h["handed"] else "") if h else "")
        return text


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="say which projects are behind and copy nothing")
    a = ap.parse_args(argv)
    primary = primary_checkout(SOURCE)
    registry = primary / "instance-registry.json"
    state = Path.home() / ".local" / "state" / "kipi" / "fleet-sync-retry" / "state.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now().astimezone()
    with open(state.parent / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"{now:%F %T} another retry is running")
            return 0
        p = Pass(SOURCE, registry, primary, state, now, a.dry_run)
        try:
            print(f"{now:%F %T} {p.run()}", flush=True)
        except (ValueError, KeyError, OSError) as e:
            print(f"{now:%F %T} FAILED: {e}", flush=True)
            return 1
    return 1 if p.undelivered else 0


if __name__ == "__main__":
    sys.exit(main())
