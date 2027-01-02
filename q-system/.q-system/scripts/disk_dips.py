#!/usr/bin/env python3
"""Who held the memory when free disk fell, and the lowest reading of the day (ASK-7562).

why: on 2026-12-24 free disk fell from 8.0 to 4.4 GB in one minute because macOS made
swap files, and nothing said which programs asked for the memory. A look every five
minutes misses a dip that lasts 20 seconds, so this one looks every five seconds.

    disk_dips.py watch [--minutes N]   the sampler (com.kipi.disk-dips runs it for good)
    disk_dips.py lowest [--hours 24]   the lowest free-disk reading and its time
    disk_dips.py dips [--hours 24]     each dip: what grew, and which job started it

`lowest` exits 0 at 5 GB or more, 1 under it, 2 when the record has holes. A sampler that
stood still must never read as a good day.
"""
import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict, deque

STATE = os.environ.get("KIPI_DISK_DIPS_DIR") or os.path.expanduser("~/.local/state/kipi/disk-dips")
VOLUME = "/System/Volumes/Data" if os.path.isdir("/System/Volumes/Data") else "/"
FLOOR_GB = 5.0        # the fleet's stop, worktree-disk-floor.py
EVERY_S = 5
WINDOW_S = 60         # kept before and after a dip
MAX_GAP_S = 15        # a dip can last 20 s: a minute with a longer blind spot proves nothing
FALL_GB = 1.0         # one swap file is 1 GB
KEEP_DAYS = 8
TRIM_EVERY_S = 86400   # old rows are dropped once a day
MIN_COVER = 0.95
WORDS = 260
BIG_MB = 700          # a single process this large is written down once, dip or not

try:
    _libc = ctypes.CDLL(None, use_errno=True)
    _libc.proc_pid_rusage, _libc.sysctlbyname
except (OSError, AttributeError):   # Linux CI has neither: resident size only
    _libc = None


def footprint(pid):
    """Memory a process owns, in bytes, with its compressed and swapped part. None: not ours to read.
    Resident size alone hides exactly what went to swap."""
    if _libc is None:
        return None
    buf = (ctypes.c_uint64 * 64)()
    if _libc.proc_pid_rusage(pid, 0, ctypes.byref(buf)):
        return None
    return buf[9]     # rusage_info_v0: 16 byte uuid, then ri_phys_footprint as the 8th counter


def sysctl_raw(name, size):
    if _libc is None:
        return None
    buf, n = ctypes.create_string_buffer(size), ctypes.c_size_t(size)
    return buf.raw[:n.value] if _libc.sysctlbyname(name.encode(), buf, ctypes.byref(n), None, 0) == 0 else None


COUNTERS = (("level", "kern.memorystatus_level"), ("free_pages", "vm.page_free_count"),
            ("purgeable", "vm.page_purgeable_count"), ("cache", "vm.vm_page_external_count"),
            ("cache_min", "vm.vm_page_filecache_min"))


def machine():
    s = os.statvfs(VOLUME)
    row = {"free": round(s.f_bavail * s.f_frsize / 1e9, 2)}
    raw = sysctl_raw("vm.swapusage", 32)
    if raw:
        total, _, used = (int.from_bytes(raw[i:i + 8], "little") for i in (0, 8, 16))
        row["swap_files"], row["swap"] = round(total / 1e9, 2), round(used / 1e9, 2)
    for key, name in COUNTERS:     # what linear-lanes.sh decides on, so a dip can be replayed
        raw = sysctl_raw(name, 8)
        if raw:
            row[key] = int.from_bytes(raw, "little")
    return row


def table():
    """pid -> (ppid, resident bytes, age as ps prints it, command)."""
    out = subprocess.run(["ps", "-axww", "-o", "pid=,ppid=,rss=,etime=,command="],
                         capture_output=True, text=True, errors="replace", timeout=30).stdout
    rows = {}
    for line in out.splitlines():
        p = line.split(None, 4)
        if len(p) == 5 and p[0].isdigit():
            rows[int(p[0])] = (int(p[1]), int(p[2]) * 1024, p[3], p[4][:2000])
    return rows


def labels():
    out = subprocess.run(["launchctl", "list"], capture_output=True, text=True, timeout=30).stdout
    return {int(p[0]): p[2] for p in (l.split("\t") for l in out.splitlines()) if len(p) == 3 and p[0].isdigit()}


KINDS = (("opencode", r"\bopencode\b.*\brun\b"), ("codex", r"(^|/)codex\b"), ("pytest", r"\bpytest\b"),
         ("claude app", r"/Claude\.app/"), ("claude", r"(^|/)claude( |$)"), ("chrome", r"Google Chrome"),
         ("mcp server", r"\bmcp\b|-mcp|mcp-server|/mcp/"), ("slack", r"/Slack\.app/"))


def program(cmd):
    head = cmd[:WORDS]
    for name, rx in KINDS:
        if re.search(rx, head):
            return name
    script = re.search(r"([\w.-]+\.(?:py|sh|js|mjs|ts))\b", head)
    if script:
        return script.group(1)
    app = re.search(r"/([^/]+)\.app/", head)
    if app and app.group(1) != "Python":
        return app.group(1)
    return os.path.basename(cmd.split()[0])[:30]


class Jobs:
    """The job each process came from. Remembered from the first look: when the parent ends, the
    process hangs under launchd and nothing in ps says any more who started it."""

    def __init__(self):
        self.known, self.names, self.asked = {}, {}, 0.0
        self.roots, self.unsure = {}, set()

    def update(self, rows, now):
        for pid in [p for p in self.known if p not in rows]:
            del self.known[pid], self.roots[pid]
        self.ask_again(now)
        for pid in rows:
            if pid in self.known or pid < 2:      # launchd itself is nobody's job
                continue
            path, p = [], pid
            while p in rows and p > 1 and p not in self.known and len(path) < 40:
                path.append(p)
                p = rows[p][0]
            if p in self.known:
                job, root = self.known[p], self.roots[p]
            else:
                root = path[-1] if path else pid
                if root not in self.names and not self.ask(now):
                    self.unsure.add(root)      # started after the last list of jobs
                job = self.names.get(root) or "no job: " + program(rows[root][3])
            for q in reversed(path or [pid]):
                task = re.search(r"/worktrees/(ask-\d+)|(?:pull request #|pr-review-agent\.sh |--pr[ =])(\d+)", rows[q][3])
                if task and " > " not in job:
                    job += " > " + (task.group(1) or "PR " + task.group(2))
                self.known[q], self.roots[q] = job, root
        return self.known

    def ask(self, now):
        if now - self.asked <= 20:
            return False
        self.asked, self.names = now, labels()
        return True

    def ask_again(self, now):
        """A job seen between two lists was called "no job" for its whole life (PR 1733, first read)."""
        if not self.unsure or not self.ask(now):
            return
        for pid, root in self.roots.items():
            if root in self.unsure and root in self.names:
                _, mark, task = self.known[pid].partition(" > ")
                self.known[pid] = self.names[root] + mark + task
        self.unsure.clear()


def look(jobs, now):
    rows = table()
    names = jobs.update(rows, now)
    by_prog, by_job, single = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0]), []
    for pid, (ppid, rss, age, cmd) in rows.items():
        own = footprint(pid)
        size = rss if own is None else own
        prog = program(cmd)
        for box, key in ((by_prog, prog), (by_job, names.get(pid, "system"))):
            box[key][0] += size
            box[key][1] += 1
        single.append((size, pid, prog, names.get(pid, "system"), age, rss, ppid == 1, cmd[:WORDS]))
    single.sort(reverse=True)

    def top(box):
        return {k: [round(v[0] / 1e6), v[1]] for k, v in sorted(box.items(), key=lambda x: -x[1][0])[:25]}
    return {"programs": top(by_prog), "jobs": top(by_job),
            "largest": [{"mb": round(s / 1e6), "resident_mb": round(r / 1e6), "pid": p, "program": g, "job": j,
                         "age": a, "parent_gone": o, "command": c} for s, p, g, j, a, r, o, c in single[:20]]}


def append(name, row):
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, name), "a") as fh:
        fh.write(json.dumps(row, separators=(",", ":")) + "\n")


def read(name, since):
    rows = []
    try:
        with open(os.path.join(STATE, name), errors="replace") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                    if row["t"] >= since:
                        rows.append(row)
                except (ValueError, KeyError, TypeError):
                    continue      # a line cut off by a full disk is no reading
    except OSError:
        pass
    return rows


def trim(now):
    for name in ("free.jsonl", "dips.jsonl", "big.jsonl"):
        path = os.path.join(STATE, name)
        rows = read(name, now - KEEP_DAYS * 86400)
        if rows:
            with open(path + ".new", "w") as fh:
                fh.writelines(json.dumps(r, separators=(",", ":")) + "\n" for r in rows)
            os.replace(path + ".new", path)


def is_dip(window, was_low=False, floor=FLOOR_GB, fall=FALL_GB):
    """The last reading went under the floor, or is a swap file's worth under the best of the minute before.

    was_low: free disk was under the floor already. Without it a low hour with no change at all left 55
    records, 165 MB a day, on the very disk that was full (second reader of PR 1733)."""
    free = window[-1]["free"]
    return (free < floor and not was_low) or max(r["free"] for r in window) - free >= fall


def save(name, row):
    try:
        append(name, row)
    except OSError as e:      # the disk is full: the next minute tries again
        print("disk-dips: not written: %s" % e, file=sys.stderr, flush=True)


def note_big(row, seen):
    """One line per process that passes BIG_MB: the 1.6 GB Python of 2026-12-24 lived six seconds
    and its name was never read."""
    for p in row.get("largest", ()):
        key = (p["pid"], p["program"])
        if p["mb"] >= BIG_MB and key not in seen:
            seen.add(key)
            save("big.jsonl", {"t": row["t"], "free": row.get("free"), **p})


def watch(minutes, clock=time.time, sleep=time.sleep):
    start, jobs, window, dip, minute, trimmed = clock(), Jobs(), deque(), None, None, 0.0
    seen, last, low = set(), None, False
    while True:
        now = clock()
        row = {"t": round(now, 1)}
        try:
            row.update(machine())
            row.update(look(jobs, now))
            note_big(row, seen)
        except (OSError, subprocess.SubprocessError, ValueError) as e:
            row["error"] = str(e)[:200]
        if "free" in row:
            if minute and int(now // 60) != int(minute["t"] // 60):
                save("free.jsonl", minute)
                minute = None
            minute = minute or {"t": row["t"], "free": row["free"], "n": 0, "gap": 0}
            # the first reading of a run cannot say how long nobody looked before it
            minute["gap"] = max(minute["gap"], 60 if last is None else round(now - last, 1))
            last = now
            if row["free"] <= minute["free"]:
                minute.update({k: v for k, v in row.items() if k not in ("programs", "jobs", "largest", "error")})
            minute["n"] += 1
            window.append(row)
            while window and window[0]["t"] < now - WINDOW_S:
                window.popleft()
            if dip is None and is_dip(window, low):
                dip = {"t": row["t"], "samples": list(window)}
            elif dip:
                dip["samples"].append(row)
                if now - dip["t"] >= WINDOW_S:
                    dip["low"] = min(s["free"] for s in dip["samples"])
                    save("dips.jsonl", dip)
                    dip = None
                    window.clear()
            # it ends half a GB above the floor, so a reading that swings around the floor is one dip
            low = row["free"] < FLOOR_GB + (0.5 if low else 0)
        if now - trimmed > TRIM_EVERY_S:
            trimmed = now
            try:
                trim(now)
            except OSError:
                pass
        if minutes and now - start >= minutes * 60:
            if minute:
                save("free.jsonl", minute)
            return 0
        sleep(EVERY_S)


def stamp(t):
    return time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(t))


def watched(row):
    """No blind spot over MAX_GAP_S in this minute. Rows from before "gap" need 8 readings."""
    return row.get("gap", 120.0 / max(row.get("n", 1), 1)) <= MAX_GAP_S


def lowest(hours, now=None):
    now = now or time.time()
    rows = read("free.jsonl", now - hours * 3600)
    if not rows:
        print("NO READING in the last %g hours: the sampler com.kipi.disk-dips is not running" % hours)
        return 2
    low = min(rows, key=lambda r: r["free"])
    cover = min(1.0, len({int(r["t"] // 60) for r in rows if watched(r)}) / (hours * 60.0))
    print("lowest free disk of the last %g hours: %.1f GB at %s (swap in use %s GB; %d minutes under %g GB; "
          "readings cover %.0f%% of the time)" % (hours, low["free"], stamp(low["t"]), low.get("swap"),
                                                  sum(r["free"] < FLOOR_GB for r in rows), FLOOR_GB, cover * 100))
    if low["free"] < FLOOR_GB:
        return 1
    if cover < MIN_COVER:
        print("NOT PROVEN: the record has holes")
        return 2
    return 0


def grown(samples, box):
    """What took memory between the best and the lowest reading of a dip, largest first."""
    low = min(range(len(samples)), key=lambda i: samples[i]["free"])
    high = max(range(low + 1), key=lambda i: samples[i]["free"])
    a, b = samples[high].get(box, {}), samples[low].get(box, {})
    diff = {k: b.get(k, [0, 0])[0] - a.get(k, [0, 0])[0] for k in set(a) | set(b)}
    return samples[high], samples[low], sorted(diff.items(), key=lambda x: -x[1])


def dips(hours, now=None):
    for d in read("dips.jsonl", (now or time.time()) - hours * 3600):
        high, low, _ = grown(d["samples"], "programs")
        print("\n%s  free %.1f -> %.1f GB in %d s, swap files %s -> %s GB" % (
            stamp(low["t"]), high["free"], low["free"], low["t"] - high["t"], high.get("swap_files"), low.get("swap_files")))
        for box in ("programs", "jobs"):
            _, _, diff = grown(d["samples"], box)
            print("  %s grew: %s" % (box, ", ".join("%s +%d MB" % x for x in diff[:6] if x[1] > 20) or "none"))
            print("  %s held: %s" % (box, ", ".join("%s %d MB (%d)" % (k, v[0], v[1])
                                                    for k, v in list(low.get(box, {}).items())[:8])))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("watch", "lowest", "dips"))
    ap.add_argument("--minutes", type=float, default=0)
    ap.add_argument("--hours", type=float, default=24)
    a = ap.parse_args(argv)
    return watch(a.minutes) if a.what == "watch" else (lowest if a.what == "lowest" else dips)(a.hours)


if __name__ == "__main__":
    sys.exit(main())
