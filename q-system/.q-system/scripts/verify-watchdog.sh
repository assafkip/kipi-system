#!/usr/bin/env bash
# verify-watchdog.sh <rundir> <verify_pid> <caller_pid> <deadline_s> <grace_s>
#
# Kills the test process groups a verify.sh run recorded, when that run has been
# abandoned: its caller is gone, or it passed its deadline. Started by verify.sh
# and IN A SESSION OF ITS OWN (ASK-7205).
#
# WHY ITS OWN SESSION, AND WHY verify.sh IS NOT IN ONE. Three different things
# kill a verify run, and the containment has to survive all three:
#
#   1. A caller timeout SIGKILLs verify.sh alone. No EXIT trap runs, so this
#      watchdog is the only thing left that knows what to kill.
#   2. linear-worker.sh ends a job with TERM, 5s, KILL on the job's whole process
#      GROUP (ASK-7208 round 3, rca-verify-throttle-three-rounds-2026-12-16.md).
#      verify.sh must stay IN that group or it survives the job that started it,
#      which is the bug that RCA fixed. So verify.sh is never re-exec'd under
#      setsid -- and this watchdog therefore cannot be a plain child of it, because
#      a child shares the group and the same sweep kills the watchdog too.
#   3. An ordinary exit. Nothing is alive and nothing is printed.
#
# So: verify.sh stays in the caller's group (case 2 reaches it), each heavy check
# is launched into a session of its own and its pgid is recorded (a pgid survives
# reparenting to launchd; a ppid tree walk does not), and this watchdog sits
# outside the caller's group so a group sweep cannot take it with them.
#
# The checks being in their own sessions means a group sweep no longer reaches
# THEM directly, so verify.sh traps TERM/INT/HUP as well as EXIT and kills the
# recorded groups from the handler. Case 2 is then covered twice over: by that
# handler during the worker's 5s grace, and by this watchdog if the KILL lands
# first.
set -uo pipefail
RUNDIR="${1:?rundir}"
VERIFY_PID="${2:?verify pid}"
CALLER_PID="${3:?caller pid}"
DEADLINE_S="${4:?deadline seconds}"
GRACE_S="${5:?grace seconds}"

REG="$RUNDIR/pgids"
SENTINEL="$RUNDIR/done"
UNTIL=$(( $(date +%s) + DEADLINE_S ))
ABANDONED=0
STOP_AT=0

# Kill every recorded group that still has a live member. SILENT when none do,
# which is every clean run: a check that finished left an empty group behind.
# (Review of #1263 r1: the previous shape printed "killing N leftover test
# process(es)" on EVERY clean run, naming its own watchdog and the ps/awk children
# of the counting function itself, and paid a 3s sleep for it. A gate that cries
# wolf on success teaches its reader to ignore the one true alarm.)
kill_recorded() {
  local why="$1" live="" g
  [ -f "$REG" ] || return 0
  while IFS= read -r g; do
    case "$g" in ''|*[!0-9]*) continue ;; esac
    # `kill -0 -<pgid>` succeeds while any member of the group is alive, and asks
    # the kernel instead of parsing ps, so it cannot miscount the shell-outs this
    # function itself forks (ASK-7205: a victim COUNT of 6 read as success while
    # the one pytest that mattered lived on).
    if kill -0 -"$g" 2>/dev/null; then live="$live $g"; fi
  done < "$REG"
  [ -n "$live" ] || return 0
  echo "verify.sh: killing leftover test process group(s) [$live ]: $why" >&2
  for g in $live; do kill -TERM -"$g" 2>/dev/null || true; done
  sleep 3
  for g in $live; do
    if kill -0 -"$g" 2>/dev/null; then kill -KILL -"$g" 2>/dev/null || true; fi
  done
  # One more TERM/KILL round is pointless: anything still alive after SIGKILL is
  # unkillable (uninterruptible I/O), and a loop would never end.
  return 0
}

while :; do
  [ -e "$SENTINEL" ] && break
  why=""
  # WATCH verify.sh's OWN PPID, NOT `kill -0 $caller`. A killed parent that nobody
  # has reaped yet is a ZOMBIE, and `kill -0` on a zombie SUCCEEDS -- measured
  # 2026-12-16, where the watchdog sat watching a dead commit for the full 10s of
  # the reproducer and killed nothing. A parent that exits reparents its children
  # immediately, zombie entry or not, so a CHANGED ppid is the fact that is
  # actually true at that moment. An empty answer means verify.sh itself is gone
  # without leaving the sentinel, which is the SIGKILL case and wants the same kill.
  now_parent="$(ps -o ppid= -p "$VERIFY_PID" 2>/dev/null | tr -d ' ' || true)"
  if [ -z "$now_parent" ] || [ "$now_parent" != "$CALLER_PID" ]; then
    why="the commit that started this run is gone (was pid $CALLER_PID)"
  elif [ "$(date +%s)" -ge "$UNTIL" ]; then
    why="the run passed its ${DEADLINE_S}s deadline"
  fi
  if [ -n "$why" ]; then
    # THE ABANDON FLAG IS WRITTEN BEFORE THE KILL, so it is already there when
    # verify.sh's run_check next looks (see _verify_abandoned in verify.sh).
    if [ "$ABANDONED" -eq 0 ]; then
      printf '%s' "$why" > "$RUNDIR/abandoned" 2>/dev/null || true
      ABANDONED=1
      STOP_AT=$(( $(date +%s) + GRACE_S ))
    fi
    kill_recorded "$why"
  fi
  # NEVER STOP AT THE FIRST KILL (review of #1263 r1). verify.sh is deliberately
  # not killed -- its run_check has to report which check died -- so after one
  # kill it walks on to the next .verify-suites entry and starts another pytest.
  # A watchdog that broke out here left every later suite unwatched: measured 80s
  # of live pytest after the commit that started it had died. It keeps sweeping
  # the registry until the abandon flag has stopped the run or the grace expires.
  if [ "$ABANDONED" -eq 1 ] && [ "$(date +%s)" -ge "$STOP_AT" ]; then break; fi
  sleep 2
done
# ONLY WHEN THE RUN ENDED ON PURPOSE. The abandon flag lives in this directory and
# verify.sh's run_check reads it before every remaining check; removing the
# directory while an abandoned verify.sh is still walking .verify-suites would
# clear that flag and let it start fresh checks with the watchdog already gone --
# the round-1 defect of #1263 by another route. An abandoned rundir is an empty
# directory, and verify.sh reaps yesterday's on its next run.
if [ -e "$SENTINEL" ]; then
  rm -rf "$RUNDIR" 2>/dev/null || true
fi
