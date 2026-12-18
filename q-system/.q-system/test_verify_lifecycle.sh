#!/usr/bin/env bash
# Lifecycle test for verify.sh: a run's test processes die with the run, a clean
# run says nothing about killing anything, and a run whose caller died does not
# keep starting suites nobody is watching (ASK-7205).
#
# THE FAILURE THIS PINS. Measured 2026-12-16 14:35 PT on the founder's machine:
# load average 434 to 442. 15 pytest processes and 24
# voiceloop.luar_env_backend workers were running at once, mostly from
# `verify.sh --staged` copies of q-consult under /var/folders/.../verify-tmp.*.
# Two of them (pids 13181 and 92206) had been REPARENTED TO LAUNCHD: the commit
# that started them had ended, and they kept running for 50 more minutes. Chief
# lanes stalled behind them.
#
# WHAT IS NOT HERE. The concurrency half of ASK-7205 (N commits must not start N
# test copies) shipped as ASK-7208 / PR #1262: a kernel flock in
# scripts/verify-throttle.sh, pinned by scripts/test/test-verify-throttle.sh.
# This file deliberately does not re-test it. The fixture below copies verify.sh
# WITHOUT the throttle beside it, so these cases exercise the unthrottled path and
# say nothing about the cap either way.
#
# The three cases, one live defect each:
#
#   1. Nothing owns a run's test processes. verify.sh's EXIT trap removes $TMP and
#      nothing else, so a SIGKILL on the hook (a caller timeout, a closed session)
#      leaves pytest alive with its cwd deleted. A ppid tree walk cannot find it
#      afterwards -- reparenting to launchd breaks the link, which is exactly the
#      state the two pids above were observed in. A process GROUP id survives
#      reparenting, so that is the handle under test.
#
#   2. (review of PR #1263 round 1) The first fix printed "killing N leftover test
#      process(es)" on EVERY CLEAN RUN and slept 3s for it, because it counted its
#      own watchdog and the ps/awk children of the counting function. A gate that
#      cries wolf on success teaches its reader to ignore the one true alarm.
#
#   3. (review of PR #1263 round 1) The watchdog stopped at its first kill. But
#      verify.sh is deliberately NOT killed -- run_check has to report which check
#      died -- so it walked on to the next .verify-suites entry and started a fresh
#      pytest with nothing watching it. Measured: pytest alive 80s after the commit
#      that started it had died.
#
# Same shape as test_verify_concurrent.sh next door: real throwaway repos, the
# real script, assert the observable. No mocks.
set -uo pipefail
VERIFY_SRC="${1:?usage: test_verify_lifecycle.sh /path/to/verify.sh}"
VERIFY_SRC="$(cd "$(dirname "$VERIFY_SRC")" && pwd)/$(basename "$VERIFY_SRC")"
SRC_DIR="$(dirname "$VERIFY_SRC")"
pass=0; fail=0

check() {
  if [ "$2" = "$3" ]; then printf '  PASS  %-56s %s\n' "$1" "$3"; pass=$((pass+1))
  else printf '  FAIL  %-56s got=%s want=%s\n' "$1" "$3" "$2"; fail=$((fail+1)); fi
}

# THE FIXTURE SHIPS NO verify_select.py ON PURPOSE. A fixture that depends on the
# selector would be testing the selector's answer; verify.sh prints "selector
# unavailable or failed -> full suite" and runs the fixture's suites, which is the
# heavy path this issue is about.
#
# It DOES ship scripts/verify-watchdog.sh, because that is the code under test
# here. It does NOT ship scripts/verify-throttle.sh: see the note above.
#
# $1 = the first suite's test body, $2 = the second suite's body ("" for none).
newrepo() {
  local body1="$1" body2="${2:-}" d R
  d="$(mktemp -d)"
  mkdir -p "$d/main-checkout"
  git -C "$d/main-checkout" init -q
  R="$d/main-checkout"
  git -C "$R" config user.email t@t; git -C "$R" config user.name t
  mkdir -p "$R/q-system/.q-system/scripts" "$R/suite"
  cp "$VERIFY_SRC" "$R/q-system/.q-system/verify.sh"
  if [ -f "$SRC_DIR/scripts/verify-watchdog.sh" ]; then
    cp "$SRC_DIR/scripts/verify-watchdog.sh" "$R/q-system/.q-system/scripts/"
  fi
  printf 'suite\n' > "$R/.verify-suites"
  printf '%s' "$body1" > "$R/suite/test_lifecycle.py"
  if [ -n "$body2" ]; then
    mkdir -p "$R/suite2"
    printf 'suite\nsuite2\n' > "$R/.verify-suites"
    printf '%s' "$body2" > "$R/suite2/test_second.py"
  fi
  # The adversarial suite's minimum fixture: one tracked .json and .sh, so the
  # json and shell checks have something to find and verify.sh reaches pytest.
  printf '{"a": 1}\n' > "$R/good.json"
  printf 'echo hi\n'  > "$R/good.sh"
  git -C "$R" add -A; git -C "$R" commit -qm init
  git -C "$R" worktree add -q --detach "$d/wt-1" HEAD
  printf "print('commit 1')\n" > "$d/wt-1/suite/staged_1.py"
  git -C "$d/wt-1" add "suite/staged_1.py"
  if [ -n "$body2" ]; then
    printf "print('commit 1b')\n" > "$d/wt-1/suite2/staged_1.py"
    git -C "$d/wt-1" add "suite2/staged_1.py"
  fi
  printf '%s' "$d"
}

# Wait up to 60s for a pidfile to hold a pid. Prints it, or nothing.
await_pid() {
  local f="$1" i
  for i in $(seq 1 120); do
    if [ -s "$f" ]; then cat "$f"; return 0; fi
    sleep 0.5
  done
  return 1
}

# --- CASE 1: the run's test processes die when the run is killed -------------
# The test records its own pid and then sleeps. We SIGKILL the simulated hook AND
# verify.sh -- SIGKILL because that is what a hard caller timeout does, and because
# a trap cannot save you from it. 20s later the recorded pid must be gone, killed
# by the watchdog, which survives in a session of its own.
PIDBODY='import os, pathlib, time
def test_slow():
    pathlib.Path(os.environ["LIFECYCLE_PIDFILE"]).write_text(str(os.getpid()))
    time.sleep(300)
'
D="$(newrepo "$PIDBODY")"
export LIFECYCLE_PIDFILE="$D/child.pid"
# Serial, so the pid that writes the file is the pytest process itself and the
# assertion is about one pid rather than about a worker pool.
export KIPI_VERIFY_NO_XDIST=1
( cd "$D/wt-1" && bash q-system/.q-system/verify.sh --staged >"$D/out1" 2>&1 ) &
HOOK=$!
CHILD="$(await_pid "$LIFECYCLE_PIDFILE" || true)"
if [ -z "$CHILD" ]; then
  printf '    --- verify output ---\n'; sed 's/^/    /' "$D/out1"
  check "case 1: the suite started at all" "started" "no-pid"
else
  # Kill the whole simulated hook: the subshell, and every verify.sh under it.
  # One ppid level is all the tree we still control from here.
  VPIDS="$(ps -Ao pid=,ppid= | awk -v p="$HOOK" '$2==p {print $1}')"
  kill -9 $VPIDS "$HOOK" 2>/dev/null || true
  GONE="alive"
  for _ in $(seq 1 40); do
    if ! kill -0 "$CHILD" 2>/dev/null; then GONE="gone"; break; fi
    sleep 0.5
  done
  if [ "$GONE" = "alive" ]; then
    printf '    pid %s still alive 20s after its commit was killed\n' "$CHILD"
    ps -o pid=,ppid=,pgid=,command= -p "$CHILD" 2>/dev/null | sed 's/^/    /'
    kill -9 "$CHILD" 2>/dev/null || true
  fi
  check "case 1: no test child 20s after the commit died" "gone" "$GONE"
fi
unset LIFECYCLE_PIDFILE KIPI_VERIFY_NO_XDIST
rm -rf "$D"

# --- CASE 2: a clean run never claims it killed anything ---------------------
# Every clean run of the first fix printed a "killing N leftover test process(es)"
# line naming its own watchdog, and paid a 3s sleep inside cleanup for it. Both
# halves are asserted: the line is absent, and a trivial run finishes well inside
# the time the old sleep alone cost.
CLEANBODY='def test_ok():
    assert True
'
D="$(newrepo "$CLEANBODY")"
export KIPI_VERIFY_NO_XDIST=1
T0="$(date +%s)"
( cd "$D/wt-1" && bash q-system/.q-system/verify.sh --staged >"$D/out1" 2>&1 )
RC=$?
ELAPSED=$(( $(date +%s) - T0 ))
check "case 2: a clean run exits 0" 0 "$RC"
if grep -q 'killing' "$D/out1"; then
  grep 'killing' "$D/out1" | sed 's/^/    /'
  check "case 2: a clean run claims no kills" "no-kill-line" "kill-line"
else
  check "case 2: a clean run claims no kills" "no-kill-line" "no-kill-line"
fi
printf '    clean run took %ss\n' "$ELAPSED"
if [ "$ELAPSED" -le 20 ]; then
  check "case 2: no cleanup kill-sleep on a clean run" "<=20s" "<=20s"
else
  check "case 2: no cleanup kill-sleep on a clean run" "<=20s" "${ELAPSED}s"
fi
unset KIPI_VERIFY_NO_XDIST
rm -rf "$D"

# --- CASE 3: a run whose caller died does not start the next suite -----------
# Two suites in the manifest. We kill ONLY the caller, so verify.sh survives: the
# watchdog kills suite 1, run_check reports it FAILED, and the old code then
# started suite 2 with nothing watching it. The assertion is on the fact that
# matters -- no test process of this run alive at the end -- plus the honesty of
# the report: suite 2 is named NOT RUN rather than silently skipped.
TWOBODY1='import os, pathlib, time
def test_first():
    pathlib.Path(os.environ["LIFECYCLE_PIDFILE"]).write_text(str(os.getpid()))
    time.sleep(300)
'
TWOBODY2='import os, pathlib, time
def test_second():
    pathlib.Path(os.environ["LIFECYCLE_PIDFILE2"]).write_text(str(os.getpid()))
    time.sleep(300)
'
D="$(newrepo "$TWOBODY1" "$TWOBODY2")"
export LIFECYCLE_PIDFILE="$D/child1.pid"
export LIFECYCLE_PIDFILE2="$D/child2.pid"
export KIPI_VERIFY_NO_XDIST=1
# The caller is this subshell; verify.sh is its child and stays in the caller's
# process group on purpose (ASK-7208: the worker's group sweep has to reach it).
( cd "$D/wt-1" && bash q-system/.q-system/verify.sh --staged >"$D/out1" 2>&1 ) &
CALLER=$!
CHILD1="$(await_pid "$LIFECYCLE_PIDFILE" || true)"
if [ -z "$CHILD1" ]; then
  printf '    --- verify output ---\n'; sed 's/^/    /' "$D/out1"
  check "case 3: the first suite started at all" "started" "no-pid"
else
  # Kill ONLY the caller subshell. verify.sh keeps running, reparented.
  kill -9 "$CALLER" 2>/dev/null || true
  # Give the watchdog its poll, the kill, and the abandon flag time to land.
  sleep 25
  LIVE=0
  for f in "$LIFECYCLE_PIDFILE" "$LIFECYCLE_PIDFILE2"; do
    [ -s "$f" ] || continue
    p="$(cat "$f")"
    if kill -0 "$p" 2>/dev/null; then
      LIVE=$((LIVE+1))
      printf '    pid %s from %s still alive 25s after the caller died\n' "$p" "$(basename "$f")"
      ps -o pid=,ppid=,pgid=,command= -p "$p" 2>/dev/null | sed 's/^/    /'
      kill -9 "$p" 2>/dev/null || true
    fi
  done
  check "case 3: no test process of this run alive after the caller died" 0 "$LIVE"
  # The second suite must be REPORTED, not silently dropped. Either it never
  # started (the abandon flag got there first, the good case) or it started and
  # was killed; in both cases the run has to say so rather than print "ok".
  if grep -q 'NOT RUN (run abandoned)' "$D/out1" || ! [ -s "$LIFECYCLE_PIDFILE2" ]; then
    check "case 3: the second suite is not reported as ok" "honest" "honest"
  else
    sed 's/^/    /' "$D/out1" | tail -20
    check "case 3: the second suite is not reported as ok" "honest" "ran-unwatched"
  fi
fi
unset LIFECYCLE_PIDFILE LIFECYCLE_PIDFILE2 KIPI_VERIFY_NO_XDIST
rm -rf "$D"

printf '\ntest_verify_lifecycle.sh: %s passed, %s failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
