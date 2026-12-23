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
#   2026-12-11, at load over 400). A waiter gives up at 3600s. 0 turns the limit off.
# - A live holder past KIPI_VERIFY_LOCK_WAIT exits 75 and prints
#   "verify.sh: COLLISION", the string auto-commit.py already reads as transient.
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
fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o644)
start, told = time.monotonic(), False
while True:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
    except BlockingIOError:
        holder = os.pread(fd, 32, 0).decode(errors="replace").strip() or "?"
        if time.monotonic() - start >= wait_s:
            sys.stderr.write("verify.sh: COLLISION: another verify.sh (pid %s) held the machine lock for %ds; refusing rather than piling on\n" % (holder, wait_s))
            sys.exit(75)
        if not told:
            sys.stderr.write("verify-throttle: waiting for verify.sh pid %s to finish (one run per machine)\n" % holder)
            told = True
        time.sleep(poll_s)
os.ftruncate(fd, 0); os.pwrite(fd, str(os.getpid()).encode(), 0)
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
    what = "%s %s in %s" % (os.path.basename(target), " ".join(sys.argv[8:]), os.path.basename(os.getcwd()))
    subprocess.Popen([sys.executable, "-I", limiter, str(os.getpid()), limit_s,
                      os.path.join(os.path.dirname(lock_path), "verify-holder-limit.log"), what],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
os.set_inheritable(fd, True)
os.execvp("nice", ["nice", "-n", nice_n, "bash", target] + sys.argv[8:])
' "$state/verify.flock" "${KIPI_VERIFY_LOCK_WAIT:-3600}" "${KIPI_VERIFY_LOCK_POLL:-5}" "$nice_n" "$target" \
   "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/verify-holder-limit.py" "${KIPI_VERIFY_HOLD_LIMIT:-2700}" "$@"
