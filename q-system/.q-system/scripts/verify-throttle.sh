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
# - Low priority: the run is niced. Measured 2026-12-23 (ASK-7444): nice 15 gave a normal
#   program no more of a core than nice 0 did. The one-run lock is what limits the load.
# - A run that holds the lock past KIPI_VERIFY_HOLD_LIMIT is ended by verify-holder-limit.py,
#   which writes one line to verify-holder-limit.log beside the lock. 2700s (45 min): of 591
#   saved commit checks the median took 19s, 99% under 1048s, and the longest 1411s (23.5 min,
#   2026-12-11, at load over 400). 0 turns the limit off.
# - The one that came first runs first (ASK-7444). Every waiter keeps a file in verify-line/ beside
#   the lock, named by its time of arrival, and holds a flock on it. Only the first live one tries
#   the lock. Before, whoever looked first after a release won: on 2026-12-23 one commit waited 53
#   minutes while one that came 13 minutes earlier ran.
#   Dead waiter: the kernel dropped its flock, so another waiter removes the file.
#   Stopped waiter (Ctrl-Z): it has not touched its file for KIPI_VERIFY_LINE_STALE seconds, so it
#   is passed. It keeps its place for when it wakes.
#   The line only says who may try. verify.flock alone keeps the runs apart, so a mistake in the
#   line can cost a place and can never let two runs through.
# - Copies from before the line try the lock directly. They and the first in line then compete, as
#   all waiters did before. No waiter holds anything a runner needs, so no mix can deadlock.
# - Waiting has no time limit: the limit counts the run, not the line. A caller that wants one sets
#   KIPI_VERIFY_LOCK_WAIT. Past it the waiter exits 75 and prints "verify.sh: COLLISION", the string
#   auto-commit.py reads as "nothing was checked, try later".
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
import fcntl, os, sys, time
lock_path, wait_s, poll_s, nice_n, target = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4], sys.argv[5]
limiter, limit_s = sys.argv[6], sys.argv[7]
stale_s = float(sys.argv[8])
fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
line = os.path.join(os.path.dirname(lock_path), "verify-line")
name = "%020d-%d" % (time.time_ns(), os.getpid())
mine, slip = os.path.join(line, name), None

def stand():
    # Say I am alive. Makes my file, or makes it again under the same name if it was removed:
    # another waiter can see a new file in the instant before its flock and take it for a dead one.
    global slip
    while True:
        try:
            if slip is not None and os.stat(mine).st_ino == os.fstat(slip).st_ino:
                return os.utime(slip)
        except FileNotFoundError:
            pass
        if slip is not None:
            os.close(slip)
        os.makedirs(line, exist_ok=True)
        slip = os.open(mine, os.O_RDWR | os.O_CREAT, 0o644)
        fcntl.flock(slip, fcntl.LOCK_EX)

def standing():
    # Live waiters: how many came before me, and how many there are with me.
    before, total = 0, 1
    for other in os.listdir(line):
        if other == name:
            continue
        path = os.path.join(line, other)
        try:
            probe = os.open(path, os.O_RDONLY)
        except OSError:
            continue
        try:
            fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
            os.unlink(path)  # nobody holds it: its waiter is dead
        except BlockingIOError:
            if time.time() - os.fstat(probe).st_mtime < stale_s:
                total += 1
                before += other < name
        except OSError:
            pass
        finally:
            os.close(probe)
    return before, total

start, told = time.monotonic(), None
while True:
    stand()
    before, total = standing()
    if before == 0:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            pass
    holder = os.pread(fd, 32, 0).decode(errors="replace").strip() or "?"
    if 0 < wait_s <= time.monotonic() - start:
        sys.stderr.write("verify.sh: COLLISION: another verify.sh (pid %s) held the machine lock for %ds; refusing rather than piling on\n" % (holder, wait_s))
        sys.exit(75)
    if told != before:
        # The runner writes its pid when it takes the lock, so the age of the file is its run time.
        sys.stderr.write("verify-throttle: place %d of %d in line (one run per machine). verify.sh pid %s has been running for %d min\n"
                         % (before + 1, total, holder, max(0, time.time() - os.fstat(fd).st_mtime) // 60))
        told = before
    time.sleep(poll_s)
os.ftruncate(fd, 0); os.pwrite(fd, str(os.getpid()).encode(), 0)
try:
    os.unlink(mine)  # out of the line only once the lock is mine
except FileNotFoundError:
    pass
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
# ASK-7444: a run far past its normal time is ended by a watcher that never has the lock fd
# (Popen closes it) and stays in this process group. It is a child, not a parent, so the holder
# is still the verify itself.
if float(limit_s) > 0 and os.path.isfile(limiter):
    import subprocess
    what = "%s %s in %s" % (os.path.basename(target), " ".join(sys.argv[9:]), os.path.basename(os.getcwd()))
    subprocess.Popen([sys.executable, "-I", limiter, str(os.getpid()), limit_s,
                      lock_path, what],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
os.set_inheritable(fd, True)
os.execvp("nice", ["nice", "-n", nice_n, "bash", target] + sys.argv[9:])
' "$state/verify.flock" "${KIPI_VERIFY_LOCK_WAIT:-0}" "${KIPI_VERIFY_LOCK_POLL:-5}" "$nice_n" "$target" \
   "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/verify-holder-limit.py" "${KIPI_VERIFY_HOLD_LIMIT:-2700}" \
   "${KIPI_VERIFY_LINE_STALE:-120}" "$@"
