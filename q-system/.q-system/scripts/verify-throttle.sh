#!/usr/bin/env bash
# verify-throttle.sh <verify.sh> [args...]
# Runs verify.sh one at a time per machine, at low CPU priority.
#
# why (2026-12-16): four agent lanes ran `verify.sh --staged` at once. Each run
# starts its own pytest and its own LUAR voice-model workers, so the machine sat
# at a load average of 430 to 490, the founder's machine was unusable, and every
# commit check ran past its deadline (rc=124, twice per lane). Founder: "Your work
# is jamming the CPU for the machine. How can we throttle this?"
#
# - One run at a time: a kernel flock on ~/.local/state/kipi/verify.flock. The python
#   that takes it then execs the verify in place, and the fd is inherited, so the
#   verify and everything it starts hold the lock. The kernel drops it when the last
#   of them dies, so there is no stale-lock takeover to race (review of #1261 r1: an
#   rmdir-based takeover let two runs through in 3 of 8 tries).
# - Low priority: the run is niced, so the founder's apps win the CPU.
# - Waiting has no time limit (ASK-7444). A commit refused after 60 minutes in line was read as
#   red code and sent to a paid rework. A caller that wants a limit sets KIPI_VERIFY_LOCK_WAIT;
#   past it the waiter exits 75 and prints "verify.sh: COLLISION", the string auto-commit.py
#   reads as "nothing was checked, try later".
# - So a run that hangs has to end, and the waiter is the one that ends it: a run that holds the
#   lock past KIPI_VERIFY_HOLD_LIMIT while somebody waits. 2700s (45 min): of 591 saved commit
#   checks the longest took 23.5 min, at load over 400. 0 turns it off. On 2026-12-23 one run held
#   the lock for more than three hours and every commit on the machine waited.
#   Not a watcher beside the run (PR #1551 r1 to r3): one that dies, or that misses a process
#   whose parent is gone, leaves the lock held with nobody to free it. Whoever waits is alive.
#   Each ended run is one line in verify-ended.log beside the lock. verify.sh reads it to tell its
#   caller "nothing was checked" instead of a failure.
# - CI is exempt: a CI runner is its own machine. Nested runs are exempt (the
#   KIPI_VERIFY_THROTTLED flag), so verify calling verify never deadlocks.
set -u
target=$1; shift
export KIPI_VERIFY_THROTTLED=1
nice_n=${KIPI_VERIFY_NICE:-15}
if [ -n "${CI:-}" ] || ! command -v python3 >/dev/null 2>&1; then
  exec nice -n "$nice_n" bash "$target" "$@"
fi
state=${KIPI_VERIFY_LOCK_DIR:-$HOME/.local/state/kipi}
mkdir -p "$state"
# verify.flock, not verify.lock: r1 of this change left verify.lock as a directory
# on any machine that ran it (review of #1261 r2), and open() on a directory raises.
exec python3 -I -c '
import fcntl, os, shutil, signal, subprocess, sys, time
lock_path, wait_s, poll_s, nice_n, target = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4], sys.argv[5]
limit_s = float(sys.argv[6])
fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
start, told = time.monotonic(), False
ended = None  # the run I told to end: (which run, its processes, when)
why_not = None

def output(*cmd):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=60).stdout

def run_now():
    # Which run has the lock: it writes its pid and its parent when it takes it.
    return os.pread(fd, 32, 0).decode(errors="replace").strip(), os.fstat(fd).st_mtime_ns

def holders():
    # {pid: command} of all that hold the lock, asked from the kernel: whoever has the file open for
    # writing, without the waiters. A waiter is this program, so its command names the lock file. A
    # run and what it started do not, and this is true for older copies of this script as well.
    pids, pid = [], ""
    for ln in output(shutil.which("lsof") or "/usr/sbin/lsof", "-n", "-P", "-w", "-F", "pa", lock_path).splitlines():
        if ln[:1] == "p":
            pid = ln[1:]
        elif ln == "au":
            pids.append(pid)
    rows = output("ps", "-ww", "-o", "pid=,command=", "-p", ",".join(pids)).splitlines() if pids else []
    rows = [ln.split(None, 1) for ln in rows]
    return {int(r[0]): r[1] for r in rows if len(r) == 2 and lock_path not in r[1]}

def end_run():
    global ended
    run = run_now()
    held_s = time.time() - run[1] / 1e9
    if held_s < limit_s:
        return
    them = holders()
    if not them or run_now() != run:  # it ended by itself while I looked
        return
    who = (run[0].split() or ["0"]) + ["0"]
    root = int(who[0])
    if ended is None or ended[0] != run:
        # The line comes before the signal: verify.sh looks for it when its check dies. No line
        # (a full disk), no signal: the next look tries again.
        what = "ended a run after %d min, limit %d min: %s" % (held_s // 60, limit_s // 60, "; ".join(
            "%d %s" % (p, c[-100:]) for p, c in sorted(them.items())[:8]))
        with open(os.path.join(os.path.dirname(lock_path), "verify-ended.log"), "a") as fh:
            fh.write("%d %s %s %s %s\n" % (time.time(), who[0], who[1], time.strftime("%Y-%m-%dT%H:%M:%S%z"), what))
        ended = (run, set(them), time.monotonic())
        sys.stderr.write("verify-throttle: %s\n" % what[:300])
        sig, mine = signal.SIGTERM, set(them) - {root} or {root}
    elif time.monotonic() - ended[2] < 120:
        # The run itself has two minutes to say why and to clean up, with what it starts for that.
        sig, mine = signal.SIGKILL, (set(them) & ended[1]) - {root}
    else:
        sig, mine = signal.SIGKILL, set(them)
    for p in mine:
        try:
            os.kill(p, sig)
        except OSError:
            pass

while True:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
    except BlockingIOError:
        holder = (run_now()[0].split() or ["?"])[0]
        if limit_s > 0:
            try:
                end_run()
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                if why_not != str(e):  # once, not at every look
                    why_not = str(e)
                    sys.stderr.write("verify-throttle: could not end the run that holds the lock: %s\n" % e)
        if 0 < wait_s <= time.monotonic() - start:
            sys.stderr.write("verify.sh: COLLISION: another verify.sh (pid %s) held the machine lock for %ds; refusing rather than piling on\n" % (holder, wait_s))
            sys.exit(75)
        if not told:
            sys.stderr.write("verify-throttle: waiting for verify.sh pid %s to finish (one run per machine)\n" % holder)
            told = True
        time.sleep(poll_s)
os.ftruncate(fd, 0); os.pwrite(fd, ("%d %d" % (os.getpid(), os.getppid())).encode(), 0)
# The lock holder IS the verify: the fd survives exec, and every process the verify
# starts from bash inherits it, so the kernel frees the lock only when the last of
# them dies. Same pid, same process group as the caller, no handler, no wait.
# why (review of #1261 r2, r3): r2 held the lock in a separate python, so a TERM to
# python freed it while verify ran on. r3 moved verify into its own session and
# killed it from a signal handler; the handler deadlocked in child.wait() and the
# session was out of reach of the TERM -group, 5s, KILL -group in linear-worker.sh,
# so verify survived the job kill with the lock free. No apostrophes in this block:
# it is one single-quoted bash string. RCA:
# q-system/output/rca/rca-verify-throttle-three-rounds-2026-12-16.md
os.set_inheritable(fd, True)
os.execvp("nice", ["nice", "-n", nice_n, "bash", target] + sys.argv[7:])
' "$state/verify.flock" "${KIPI_VERIFY_LOCK_WAIT:-0}" "${KIPI_VERIFY_LOCK_POLL:-5}" "$nice_n" "$target" \
   "${KIPI_VERIFY_HOLD_LIMIT:-2700}" "$@"
