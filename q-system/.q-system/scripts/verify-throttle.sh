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
# - One run at a time: a kernel flock on ~/.local/state/kipi/verify.lock, held by
#   the python that runs the child. The kernel drops it when the holder dies, so
#   there is no stale-lock takeover to race (review of #1261 r1: an rmdir-based
#   takeover let two runs through in 3 of 8 tries).
# - Low priority: the run is niced, so the founder's apps win the CPU.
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
import fcntl, os, signal, subprocess, sys, time
lock_path, wait_s, poll_s, nice_n, target = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4], sys.argv[5]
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
# The child runs in its own process group. A signal to this holder takes the whole
# group down BEFORE the lock is released, so the next run never starts on top of an
# orphaned verify (review of #1261 r2).
child = subprocess.Popen(["nice", "-n", nice_n, "bash", target] + sys.argv[6:], start_new_session=True)
def _stop(signum, _frame):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(child.pid, sig)
        except (ProcessLookupError, PermissionError):
            break  # macOS gives EPERM, not ESRCH, for a group with only zombies left
        try:
            child.wait(timeout=10)
            break
        except subprocess.TimeoutExpired:
            continue
        except Exception:
            break
    sys.exit(128 + signum)
for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    signal.signal(s, _stop)
sys.exit(child.wait())
' "$state/verify.flock" "${KIPI_VERIFY_LOCK_WAIT:-3600}" "${KIPI_VERIFY_LOCK_POLL:-5}" "$nice_n" "$target" "$@"
