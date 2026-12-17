#!/usr/bin/env bash
# Lifecycle test for verify.sh: a run's children die with it, and N commits do
# not start N test copies at once (ASK-7205).
#
# THE FAILURE THIS PINS. Measured 2026-12-16 14:35 PT on the founder's machine:
# load average 434 to 442. 15 pytest processes and 24
# voiceloop.luar_env_backend workers were running at once, mostly from
# `verify.sh --staged` copies of q-consult under /var/folders/.../verify-tmp.*.
# Two of them (pids 13181 and 92206) had been REPARENTED TO LAUNCHD: the commit
# that started them had ended, and they kept running for 50 more minutes. Chief
# lanes stalled behind them. Founder ruling the same day: "nothing should be
# running the full tests."
#
# Two independent defects, one per case below:
#
#   1. No run owns its children. verify.sh's EXIT trap removes $TMP and nothing
#      else, so a SIGKILL on the hook (a caller timeout, a closed session) leaves
#      pytest and its xdist workers alive with their cwd deleted. A ppid tree
#      walk cannot find them afterwards -- reparenting to launchd breaks the
#      link, which is exactly the state the two pids above were observed in. The
#      process GROUP id survives reparenting, so that is the handle under test.
#
#   2. Nothing caps concurrency. Every commit on the machine starts its own
#      snapshot and its own `-n $(cpu_count)` xdist fan-out, so four commits
#      meant ~40 test processes on a 10-core box.
#
# Same shape as test_verify_concurrent.sh next door: real throwaway repos, the
# real script, assert the observable. No mocks.
set -uo pipefail
VERIFY_SRC="${1:?usage: test_verify_lifecycle.sh /path/to/verify.sh}"
VERIFY_SRC="$(cd "$(dirname "$VERIFY_SRC")" && pwd)/$(basename "$VERIFY_SRC")"
pass=0; fail=0

check() {
  if [ "$2" = "$3" ]; then printf '  PASS  %-52s %s\n' "$1" "$3"; pass=$((pass+1))
  else printf '  FAIL  %-52s got=%s want=%s\n' "$1" "$3" "$2"; fail=$((fail+1)); fi
}

NCPU="$(python3 -c 'import os; print(os.cpu_count() or 1)')"

# THE FIXTURE SHIPS NO verify_select.py ON PURPOSE. A fixture that depends on the
# selector would be testing the selector's answer; verify.sh prints "selector
# unavailable or failed -> full suite" and runs the fixture's one suite, which is
# the heavy path this issue is about.
#
# $1 = how many worktrees (one per simulated commit), $2 = the test body.
newrepo() {
  local n="$1" body="$2" d i
  d="$(mktemp -d)"
  mkdir -p "$d/main-checkout"
  git -C "$d/main-checkout" init -q
  local R="$d/main-checkout"
  git -C "$R" config user.email t@t; git -C "$R" config user.name t
  mkdir -p "$R/q-system/.q-system" "$R/suite"
  cp "$VERIFY_SRC" "$R/q-system/.q-system/verify.sh"
  printf 'suite\n' > "$R/.verify-suites"
  printf '%s' "$body" > "$R/suite/test_lifecycle.py"
  # The adversarial suite's minimum fixture: one tracked .json and .sh, so the
  # json and shell checks have something to find and verify.sh reaches pytest.
  printf '{"a": 1}\n' > "$R/good.json"
  printf 'echo hi\n'  > "$R/good.sh"
  git -C "$R" add -A; git -C "$R" commit -qm init
  for i in $(seq 1 "$n"); do
    git -C "$R" worktree add -q --detach "$d/wt-$i" HEAD
    printf "print('commit %s')\n" "$i" > "$d/wt-$i/suite/staged_$i.py"
    git -C "$d/wt-$i" add "suite/staged_$i.py"
  done
  printf '%s' "$d"
}

# --- CASE 1: the run's children die when the run is killed ------------------
# The test records its own pid and then sleeps. We SIGKILL the hook (its parent
# shell) and verify.sh itself -- SIGKILL because that is what a hard caller
# timeout does, and because a trap cannot save you from it. 10 s later the
# recorded pid must be gone.
PIDBODY='import os, pathlib, time
def test_slow():
    pathlib.Path(os.environ["LIFECYCLE_PIDFILE"]).write_text(str(os.getpid()))
    time.sleep(300)
'
D="$(newrepo 1 "$PIDBODY")"
export LIFECYCLE_PIDFILE="$D/child.pid"
export KIPI_VERIFY_SLOT_DIR="$D/slots"
# Serial, so the pid that writes the file is the pytest process itself and the
# assertion is about one pid rather than about a worker pool.
export KIPI_VERIFY_NO_XDIST=1
( cd "$D/wt-1" && bash q-system/.q-system/verify.sh --staged >"$D/out1" 2>&1 ) &
HOOK=$!
CHILD=""
for _ in $(seq 1 120); do
  if [ -s "$LIFECYCLE_PIDFILE" ]; then CHILD="$(cat "$LIFECYCLE_PIDFILE")"; break; fi
  sleep 0.5
done
if [ -z "$CHILD" ]; then
  printf '    --- verify output ---\n'; sed 's/^/    /' "$D/out1"
  check "case 1: the suite started at all" "started" "no-pid"
else
  # Kill the whole simulated hook: the subshell, and every verify.sh under it.
  # One ppid level is all the tree we still control from here.
  VPIDS="$(ps -Ao pid=,ppid= | awk -v p="$HOOK" '$2==p {print $1}')"
  kill -9 $VPIDS "$HOOK" 2>/dev/null || true
  sleep 10
  if kill -0 "$CHILD" 2>/dev/null; then
    printf '    pid %s still alive 10s after its commit was killed\n' "$CHILD"
    ps -o pid=,ppid=,command= -p "$CHILD" 2>/dev/null | sed 's/^/    /'
    check "case 1: no test child 10s after the commit died" "gone" "alive"
    kill -9 "$CHILD" 2>/dev/null || true
  else
    check "case 1: no test child 10s after the commit died" "gone" "gone"
  fi
fi
unset LIFECYCLE_PIDFILE KIPI_VERIFY_NO_XDIST KIPI_VERIFY_SLOT_DIR
rm -rf "$D"

# --- CASE 2: concurrent runs are capped ------------------------------------
# Four commits at once with the cap at 2. Each test marks itself present, samples
# how many peers are present, and the sampled MAXIMUM must never exceed the cap.
# All four still exit 0: a busy machine delays a commit, it never fails one.
CONCBODY='import os, pathlib, time
D = pathlib.Path(os.environ["LIFECYCLE_CONC_DIR"])
def test_conc():
    me = D / ("run-%d" % os.getpid())
    me.write_text("x")
    try:
        for i in range(16):
            n = len(list(D.glob("run-*")))
            (D / ("sample-%d-%d" % (os.getpid(), i))).write_text(str(n))
            time.sleep(0.25)
    finally:
        me.unlink()
'
D="$(newrepo 4 "$CONCBODY")"
export LIFECYCLE_CONC_DIR="$D/conc"
export KIPI_VERIFY_SLOT_DIR="$D/slots"
export KIPI_VERIFY_MAX_CONCURRENT=2
export KIPI_VERIFY_NO_XDIST=1
mkdir -p "$LIFECYCLE_CONC_DIR"
RCS=()
for i in 1 2 3 4; do
  ( cd "$D/wt-$i" && bash q-system/.q-system/verify.sh --staged >"$D/out$i" 2>&1 ) &
  RCS+=($!)
done
ALLOK=0
for p in "${RCS[@]}"; do wait "$p" || ALLOK=1; done
check "case 2: all four capped runs exit 0" 0 "$ALLOK"
if [ "$ALLOK" != 0 ]; then
  for i in 1 2 3 4; do printf '    --- run %s ---\n' "$i"; sed 's/^/    /' "$D/out$i"; done
fi
PEAK=0
for f in "$LIFECYCLE_CONC_DIR"/sample-*; do
  [ -f "$f" ] || continue
  v="$(cat "$f")"
  [ "$v" -gt "$PEAK" ] && PEAK="$v"
done
if [ "$PEAK" -le 2 ] && [ "$PEAK" -gt 0 ]; then
  check "case 2: peak concurrent suites <= cap of 2" "<=2" "<=2"
else
  printf '    peak concurrent suites: %s (cap 2)\n' "$PEAK"
  check "case 2: peak concurrent suites <= cap of 2" "<=2" "$PEAK"
fi
unset LIFECYCLE_CONC_DIR KIPI_VERIFY_MAX_CONCURRENT KIPI_VERIFY_NO_XDIST KIPI_VERIFY_SLOT_DIR
rm -rf "$D"

# --- CASE 3: a 3-commit burst stays inside the machine ----------------------
# The founder's number is a load average under 40. THE ASSERTION IS THE PROCESS
# COUNT, NOT THE LOAD, and that is deliberate: a 1-minute load average has a
# ~60 s time constant and a baseline this test does not control (the machine read
# 28.95 while this was being written, with nothing of ours running), so a bare
# load assertion would be green or red for reasons that have nothing to do with
# verify.sh. Peak simultaneous test processes IS what drove 28 to 440, so that is
# what is gated; the load average is printed next to it as context.
#
# The bound: the cap times the per-run worker budget, plus 2 for the collector
# processes. With xdist on, verify.sh divides the cores by the cap, so the whole
# machine's verify fan-out is ~one worker per core however many commits land.
# 24 tests, not one: xdist spreads them over its workers, so the marker count is
# the real machine-wide fan-out (runs x workers) and not just the number of runs.
BURSTBODY='import os, pathlib, time
import pytest
D = pathlib.Path(os.environ["LIFECYCLE_CONC_DIR"])
@pytest.mark.parametrize("k", range(24))
def test_burst(k):
    me = D / ("run-%d" % os.getpid())
    me.write_text("x")
    try:
        for i in range(4):
            n = len(list(D.glob("run-*")))
            (D / ("sample-%d-%d-%d" % (os.getpid(), k, i))).write_text(str(n))
            time.sleep(0.25)
    finally:
        me.unlink()
'
D="$(newrepo 3 "$BURSTBODY")"
export LIFECYCLE_CONC_DIR="$D/conc"
export KIPI_VERIFY_SLOT_DIR="$D/slots"
export KIPI_VERIFY_MAX_CONCURRENT=2
mkdir -p "$LIFECYCLE_CONC_DIR"
BASELINE="$(uptime | sed 's/.*load averages*: *//' | awk '{print $1}' | tr -d ,)"
RCS=()
for i in 1 2 3; do
  ( cd "$D/wt-$i" && bash q-system/.q-system/verify.sh --staged >"$D/out$i" 2>&1 ) &
  RCS+=($!)
done
PEAKLOAD="$BASELINE"
while :; do
  alive=0
  for p in "${RCS[@]}"; do kill -0 "$p" 2>/dev/null && alive=1; done
  [ "$alive" = 1 ] || break
  l="$(uptime | sed 's/.*load averages*: *//' | awk '{print $1}' | tr -d ,)"
  PEAKLOAD="$(python3 -c "print(max($PEAKLOAD, $l))")"
  sleep 1
done
for p in "${RCS[@]}"; do wait "$p" 2>/dev/null; done
PEAK=0
for f in "$LIFECYCLE_CONC_DIR"/sample-*; do
  [ -f "$f" ] || continue
  v="$(cat "$f")"
  [ "$v" -gt "$PEAK" ] && PEAK="$v"
done
BOUND=$(( (NCPU / 2) * 2 + 2 ))
printf '    3-commit burst: peak test processes %s (bound %s), load %s -> %s (baseline not ours)\n' \
  "$PEAK" "$BOUND" "$BASELINE" "$PEAKLOAD"
if [ "$PEAK" -gt 0 ] && [ "$PEAK" -le "$BOUND" ]; then
  check "case 3: 3-commit burst peak test processes <= bound" "<=$BOUND" "<=$BOUND"
else
  check "case 3: 3-commit burst peak test processes <= bound" "<=$BOUND" "$PEAK"
fi
unset LIFECYCLE_CONC_DIR KIPI_VERIFY_MAX_CONCURRENT KIPI_VERIFY_SLOT_DIR
rm -rf "$D"

printf '\ntest_verify_lifecycle.sh: %s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
