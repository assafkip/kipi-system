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
# THE VERIFY RUNS IN THIS SHELL'S ENVIRONMENT, NOT THE SHIM'S (ASK-7205, found
# while fixing the same leak one layer down). The python3 below comes from PATH,
# and a python3 on PATH is often a SHIM -- a venv wrapper, an asdf/pyenv shim, a
# conda stub -- that EXPORTS variables and then execs the real interpreter. This
# script execs verify.sh THROUGH that interpreter, so every such export became
# verify.sh's own environment for the whole run: its interpreter pick, every
# check, and the env -0 snapshot verify.sh takes for its own launcher, which is
# therefore powerless here because it runs after the shim.
# Measured shape of the same leak one layer down: test_verify_adversarial.sh went
# 64 passed / 0 failed to 62 / 2 when the launcher did this.
# `-I` does not help: it stops the interpreter reading PYTHON* for its own
# startup and leaves the variables in os.environ, which is what exec passes on.
# The snapshot is taken HERE, after KIPI_VERIFY_THROTTLED is exported and before
# any python exists; the child restores it verbatim and unlinks it. A snapshot
# that cannot be written leaves today's behaviour rather than refusing: this
# script's job is to throttle, never to become a new way for the floor to say no.
envf=""
if env -0 > "$state/.verify-env.$$" 2>/dev/null; then envf="$state/.verify-env.$$"; fi
# verify.flock, not verify.lock: r1 of this change left verify.lock as a directory
# on any machine that ran it (review of #1261 r2), and open() on a directory raises.
exec python3 -I -c '
import fcntl, os, sys, time
lock_path, wait_s, poll_s, nice_n, target, envf = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4], sys.argv[5], sys.argv[6]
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
os.set_inheritable(fd, True)
argv = ["nice", "-n", nice_n, "bash", target] + sys.argv[7:]
# The snapshot the caller took before this interpreter existed. Restored verbatim
# so a python3 shim on PATH cannot add anything to the environment the verify is
# graded in. Unlinked first: the exec never returns, so this is the only chance.
env = {}
if envf:
    try:
        with open(envf, "rb") as fh:
            raw = fh.read()
        os.unlink(envf)
        for item in raw.split(b"\0"):
            if not item:
                continue
            key, sep, value = item.partition(b"=")
            if sep:
                env[key] = value
    except OSError:
        env = {}
if env:
    os.execvpe(argv[0], argv, env)
os.execvp(argv[0], argv)
' "$state/verify.flock" "${KIPI_VERIFY_LOCK_WAIT:-3600}" "${KIPI_VERIFY_LOCK_POLL:-5}" "$nice_n" "$target" "$envf" "$@"
