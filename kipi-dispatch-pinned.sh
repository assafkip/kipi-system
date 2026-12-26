#!/bin/bash
# Run kipi-dispatch.sh from a checkout DEDICATED to it and pinned to origin/main.
#
# THE OUTAGE THIS ENDS (measured 2026-08-06)
# ------------------------------------------
# com.kipi.dispatch sets KIPI_REPO to the shared checkout at
# ~/projects/kipi-system. Interactive agent sessions work in that same checkout,
# so it spends most of its life parked on a feature branch. kipi-dispatch.sh's
# stale_check() then correctly refuses to dispatch:
#
#   2026-08-06T22:24:47Z STALE: origin/main holds 12 commit(s) this checkout
#     lacks (HEAD ba584d2, origin/main 7aa9cdd). Dispatching would run
#     superseded control code and auto-merge the result.
#
# Every 900s tick from 2026-08-05T23:53Z onward aborted there: 1351 minutes of
# total dispatch outage, one page, because the page suppressor mutes a persisting
# condition for 24h (sp-64b8872b). The guard was right every single time. What was
# wrong was pointing it at a checkout that humans park.
#
# WHY A WORKTREE AND NOT A CLONE
# ------------------------------
# `.prd-os/spillover.jsonl` is gitignored (.gitignore:36) and lives physically in
# the shared checkout's working tree. prd_runner resolves it through
# git-common-dir, so every worktree of this repo reaches ONE ledger. A separate
# clone has its own .git, so it would silently fork the spillover ledger into two
# files and the no-orphan-findings gate would go green on half the record.
# A worktree fixes the staleness without splitting any state.
#
# This is safe because the worker never moves TARGET_REPO's HEAD: linear-worker.sh
# cuts every issue tree with `worktree add -B` into $STATE_DIR/worktrees/
# (linear-worker.sh:1064,1092). A dedicated checkout therefore just stays on main.
#
# THIS DOES NOT WEAKEN THE STALE GUARD, AND MUST NOT
# --------------------------------------------------
# The guard exists so dispatch never runs superseded control code. This wrapper
# removes the CAUSE (a parked checkout) and leaves the guard to catch the case
# where removal failed. So the advance below is `checkout --detach origin/main`,
# which REFUSES on a dirty or diverged tree, and never `reset --hard` / `-f` /
# `clean`. If the pinned checkout cannot be advanced, we still exec dispatch and
# let stale_check() refuse on its own terms. A wrapper that forced the tree green
# would clear the symptom and reintroduce exactly the risk the guard was written
# for. test_dispatch_pinned.sh holds that line.
set -uo pipefail

REPO_MAIN="${KIPI_REPO_MAIN:-$HOME/projects/kipi-system}"

# THE CHECKOUT'S DIRECTORY NAME IS LOAD-BEARING, AND NAMING IT "dispatch-checkout"
# SILENTLY KILLED HOME-REPO DISPATCH (ASK-829).
#
# linear-worker.sh resolves which Linear project an issue belongs to like this:
#     KIPI_LINEAR_PROJECT  ->  registry lookup by path  ->  basename $TARGET_REPO
# The pinned checkout is not in instance-registry.json, so resolution fell all the
# way through to basename, which was "dispatch-checkout" -- a name matching no
# Linear project. Every home-repo issue was filtered out:
#
#   MISCONFIG: repo identity 'dispatch-checkout' matches NO Linear project
#   MISCONFIG: every issue would be filtered out, so this run picked nothing
#              for a config reason, not an empty board.
#
# Measured 2026-08-15: 25 ready issues unpickable, while the DISPATCH log said
# only "nothing ready ()" -- indistinguishable from an empty board, because the
# MISCONFIG lines land in linear-worker.log, a different file. Cross-repo was
# unaffected: it passes --repo and resolves through the registry, so only the
# home repo was dead and the fleet looked half-alive.
#
# So the name is DERIVED from the repo's own identity rather than invented. The
# origin URL is the one thing that always knows what this repository is; the
# containing directory does not (KIPI_REPO_MAIN is itself a worktree here, named
# dispatch-main). A machine-local env override would have worked too and is what
# unblocked it on the night; it is not the fix, because a fresh install or a
# re-render of the plist silently reintroduces the filtering.
_repo_ident() {
  local url base
  url="$(git -C "$REPO_MAIN" remote get-url origin 2>/dev/null)" || return 1
  [ -n "$url" ] || return 1
  base="${url##*/}"; base="${base%.git}"
  [ -n "$base" ] || return 1
  printf '%s' "$base"
}
_IDENT="$(_repo_ident || true)"
# Fall back to the old literal ONLY if the remote cannot be read. That is worse
# than useless for project resolution, so it is announced rather than silent.
if [ -z "$_IDENT" ]; then
  _IDENT="dispatch-checkout"
fi
PINNED="${KIPI_DISPATCH_CHECKOUT:-$HOME/.local/state/kipi/dispatch/$_IDENT}"
LOG="${KIPI_DISPATCH_LOG:-$HOME/.config/kipi/dispatch.log}"

say() { printf '%s %s\n' "$(date -u +%FT%TZ)" "pinned: $*" >>"$LOG" 2>/dev/null || true; }

# A SILENT exit 0 IS THE FAILURE MODE THIS FILE EXISTS TO END (codex major, r1).
# Every refusal below returns 0 so launchd records a clean run -- which is right,
# because a nonzero exit would make launchd throttle a job that is behaving
# correctly. But a clean launchd record plus a line in a log nobody reads is
# exactly the shape of the 22.5h outage above: dispatch stopped, and the only
# evidence was a file. So a refusal RAISES AN ALERT, and the log line stops being
# the only copy.
#
# WHERE THAT ALERT ACTUALLY GOES (corrected, sp-d9212e22). An earlier version of
# this comment -- mine -- said it "reaches the founder's phone". It does not.
# slack-notify.sh keeps its name for ~30 callers but its header is explicit:
# "THE FLEET ALERT PATH. Files a Linear ticket for Sana. Pages nobody." Nothing
# in it sends to Slack. That is the founder's stated routing, not a degradation:
# things needing attention go to Sana. Saying "pages the founder" in a comment
# would set the wrong expectation about who is watching at 3am.
NOTIFY="${KIPI_NOTIFY:-$REPO_MAIN/q-system/.q-system/scripts/slack-notify.sh}"

# AND IT PAGES ONCE, NOT 96 TIMES A DAY (codex major, PR #122 r2).
#
# These refusals are PERSISTENT by nature: a checkout that cannot be created at
# 09:00 still cannot be created at 09:15. Paging every 900s tick is 96 identical
# Slack lines a day, which does not inform the operator, it trains them to swipe
# the alert away. An alert nobody reads is the same outcome as no alert, reached
# more expensively -- so the dedupe is part of the fix, not a polish pass on it.
#
# 24h, matching the suppressor kipi-dispatch.sh already applies to its own
# persisting conditions, so the two do not disagree about how loud a stuck state
# should be.
#
# DELIBERATELY SIMPLER THAN kipi-dispatch.sh's page_once. That one carries a
# lock because several dispatchers can evaluate one key at once. This runs as a
# single launchd job that exec's within seconds, so there is no second writer to
# race; a lock here would be machinery defending against a caller that does not
# exist. What it keeps is the part that matters: an orphaned marker must age out
# rather than mute the key forever.
PAGE_TTL="${KIPI_DISPATCH_PAGE_TTL:-86400}"
page() {
  local key="$1" msg="$2" mark now last
  mark="$(dirname "$LOG")/pinned-paged-$key"
  now="$(date -u +%s)"
  if [ -f "$mark" ]; then
    last="$(cat "$mark" 2>/dev/null || echo 0)"
    case "$last" in ''|*[!0-9]*) last=0 ;; esac
    # Still inside the window: log it, stay quiet. The log always has every
    # occurrence; only the phone is rate-limited.
    if [ $((now - last)) -lt "$PAGE_TTL" ]; then
      say "page suppressed ($key): already sent $(( (now - last) / 60 ))m ago"
      return 0
    fi
  fi
  # ONLY A DELIVERED PAGE BURNS THE WINDOW (codex major, PR #122 r3).
  #
  # Round 2 stamped the marker after the send ATTEMPT and the comment claimed
  # that protected a down notifier. It did not: "after the attempt" is not "on
  # success", so a Slack outage wrote a 24h mute and the dispatch outage went
  # unreported for a day after the notifier came back. That is the same
  # comment-says-one-thing-code-does-another shape this session already fixed in
  # the fleet drift detector, rebuilt here by the fix for the previous finding.
  #
  # So the exit status decides. A notifier that is absent or fails leaves NO
  # marker, and the next tick 900s later tries again. The cost of getting this
  # wrong is asymmetric: an extra page is noise, a swallowed page is the silent
  # outage the whole file exists to end.
  if [ ! -f "$NOTIFY" ]; then
    say "page NOT sent ($key): no notifier at $NOTIFY -- not recording a dedupe window"
    return 0
  fi
  if bash "$NOTIFY" "$msg" >/dev/null 2>&1; then
    printf '%s' "$now" > "$mark" 2>/dev/null || true
  else
    say "page FAILED to send ($key): leaving the window open so the next tick retries"
  fi
}

# A recovery clears the markers, so the NEXT time this breaks it pages
# immediately instead of inheriting a stale 24h window from the last outage.
clear_page_marks() { rm -f "$(dirname "$LOG")"/pinned-paged-* 2>/dev/null || true; }

# Fetch in the MAIN checkout: the worktree shares its object store, so one fetch
# updates origin/main for both. A failure here is not fatal -- stale_check() runs
# its own fetch and has a documented fail-open path for offline.
git -C "$REPO_MAIN" fetch --quiet origin main 2>/dev/null || say "fetch failed, continuing"

if [ ! -e "$PINNED/.git" ]; then
  mkdir -p "$(dirname "$PINNED")" 2>/dev/null || true
  if ! git -C "$REPO_MAIN" worktree add --detach "$PINNED" origin/main >>"$LOG" 2>&1; then
    say "could not create the pinned checkout at $PINNED -- NOT falling back to the shared checkout"
    # Deliberately not exec'ing dispatch against $REPO_MAIN here. Falling back to
    # the parked checkout is what this change exists to stop, and a fallback would
    # make the outage silent again instead of loud.
    page create-failed "kipi dispatch: STOPPED. The pinned checkout at $PINNED could not be created, and dispatch will not fall back to the shared checkout. No issues are being worked. Do: run \`git -C $REPO_MAIN worktree add --detach $PINNED origin/main\` and read the error."
    exit 0
  fi
  say "created pinned checkout at $PINNED"
fi

# REFUSES rather than forces. See the header. One function, because the fill
# loops below advance again when a pass reports STALE (ASK-7444).
advance_pinned() { git -C "$PINNED" checkout --detach --quiet origin/main 2>>"$LOG"; }
ADVANCE_OK=1
if ! advance_pinned; then
  ADVANCE_OK=0
  say "could not advance $PINNED to origin/main (dirty or diverged); dispatch's stale guard will refuse"
fi

if [ ! -f "$PINNED/kipi-dispatch.sh" ]; then
  say "no kipi-dispatch.sh in $PINNED -- refusing"
  page no-dispatch "kipi dispatch: STOPPED. $PINNED exists but holds no kipi-dispatch.sh, so there is nothing to run. No issues are being worked. Do: inspect that checkout, or remove it and let the next tick rebuild it."
  exit 0
fi

# Everything the wrapper is responsible for succeeded. Clear the suppressors so a
# FUTURE break pages at once rather than inheriting this outage's 24h window.
clear_page_marks

# --- FILL EVERY FREE REPO (ASK-4008, D29) -------------------------------------
# One pass of kipi-dispatch.sh enters one repo. On 2026-11-08 that capped the
# fleet at one dispatch per 15-minute tick, 4 an hour across 7 repos, while runs
# took 4 to 13 minutes, and the founder asked whether the limit "actually stops
# us". It did not need to. So each tick runs a pass per rotation repo, each a full
# and fresh run with every guard: the turn lock, preflight, one run per repo, the
# memory gate, the daily count. The 900s tick stays, so GAP_MINUTES and the lock
# timeouts keep their meaning.
#
# THE LOOP STOPS ON THE PASS VERDICT, NOT ON A GUESS. Each pass writes one line to
# PASS_FILE from its turn lock EXIT trap (pass_verdict_write in kipi-dispatch.sh):
# the repo it entered and how many repos the rotation holds. No verdict means the
# pass stopped before taking the turn (daily cap, memory gate, stale checkout, a
# busy turn): stop. An empty "entered" means no free repo: stop. A non-zero exit
# is an infra failure: stop and hand the code on. Otherwise run the next pass,
# until the passes reach the rotation size or FILL_MAX.
PASS_FILE="$(dirname "$LOG")/dispatch-pass.verdict"
FILL_MAX="${KIPI_DISPATCH_FILL_MAX:-16}"
# --- STALE READVANCE:BEGIN (ASK-7444) -----------------------------------------
# The advance above runs once, at tick start, and a tick runs 10 to 32 minutes. A
# PR that merged inside it made the next pass's stale_check refuse, which ended
# the tick: 4 ticks and 15 passes lost in 24 h (measured 2026-12-21), and the
# fleet's own merges are what trigger it, so it grows with throughput. A pass that
# says stale=1 is re-run after one more advance, at most STALE_RETRY_MAX times a
# tick, so a checkout that cannot advance (dirty, diverged) still ends the tick and
# the guard keeps its teeth: the re-run pass checks freshness again itself.
STALE_RETRY_MAX="${KIPI_DISPATCH_STALE_RETRY_MAX:-2}"
stale_retries=0
# A retry is offered only while the checkout CAN advance: a pass told "retry left"
# does not page, so offering one to a checkout that cannot move would silence the
# stale-checkout page every tick (PR #1362 r1, major).
stale_retry_left() {
  if [ "${ADVANCE_OK:-0}" = "1" ] && [ "$stale_retries" -lt "$STALE_RETRY_MAX" ]; then echo 1; else echo 0; fi
}
stale_readvance() {  # -> 0 when the pass just run said stale=1 and the checkout moved again
  case "$verdict" in stale=1*) ;; *) return 1 ;; esac
  # The pass was told no retry was left, so it paged itself: end the tick.
  [ "${ADVANCE_OK:-0}" = "1" ] || { say "the pinned checkout cannot advance and the pass has paged; ending the tick"; return 1; }
  if [ "$stale_retries" -ge "$STALE_RETRY_MAX" ]; then
    say "origin/main moved again mid-tick after $stale_retries re-advance(s); ending the tick"
    return 1
  fi
  stale_retries=$((stale_retries + 1))
  if advance_pinned; then
    say "origin/main moved mid-tick: advanced $PINNED to $(git -C "$PINNED" rev-parse --short HEAD 2>/dev/null), running the pass again ($stale_retries of $STALE_RETRY_MAX)"
    return 0
  fi
  # Run the pass once more, told no retry is left, so its own stale-checkout page
  # goes out through page_once as it did before this block existed.
  ADVANCE_OK=0
  say "origin/main moved mid-tick and $PINNED could not advance (dirty or diverged); running the pass once more so it pages"
  return 0
}
# --- STALE READVANCE:END ---
# One line per turn (ASK-7470). kipi-dispatch.sh moves the turn itself, under its lock;
# this only says which repo had it. A third start in a row with no other repo asked is the
# symptom line of problem class C23; "entered=" with no name means all were asked.
TURN_REPO=""; TURN_ROW=0
turn_log() {
  local v repo disp
  v="$(cat "$PASS_FILE" 2>/dev/null)"
  repo="$(printf '%s' "$v" | sed -n 's/.*entered=\([^ ]*\).*/\1/p')"
  if [ -z "$repo" ]; then case "$v" in entered=*) TURN_ROW=0 ;; esac; return 0; fi
  [ "$repo" = "$TURN_REPO" ] || { TURN_REPO="$repo"; TURN_ROW=0; }
  disp="$(printf '%s' "$v" | sed -n 's/.*dispatched=\(ASK-[0-9]*\).*/\1/p')"
  say "turn: $repo started ${disp:-nothing}"
  [ -n "$disp" ] || return 0
  TURN_ROW=$((TURN_ROW + 1))
  [ "$TURN_ROW" -lt 3 ] || say "turn: uneven: $repo started $TURN_ROW runs in a row and no other repo was asked"
}
# --- DEAD RUN:BEGIN (ASK-7444) ------------------------------------------------
# A run that dies at launch (kipi-dispatch.sh exit 5) says little about the next ticket,
# and it ended the whole tick 12 times from 2026-12-05 to 12-23: on 12-23 one failed read
# of a PR cost a tick with 2 lanes free. The tick goes on and does not offer that ticket
# again. TWO IN A ROW, with no run that stayed up between them, is the machine and not a
# ticket: the tick ends, so a broken machine costs two launches, not one per ready ticket.
dead_before=0
tick_goes_on() {  # reads and sets rc; reads the pass's verdict
  if [ "$rc" = "5" ] && [ "$dead_before" = "0" ]; then
    dead_before=1; rc=0
    started=$((started - 1))  # the loop counts every dispatched ticket; this one holds no lane
    say "the run died at launch; the tick goes on with the other tickets"
    return 0
  fi
  [ "$rc" = "0" ] || return 1
  if grep -q 'dispatched=ASK-' "$PASS_FILE" 2>/dev/null; then dead_before=0; fi
  return 0
}
# --- DEAD RUN:END ---
# EVERY gh UNDER A TICK GOES THROUGH gh_read.py (ASK-7444), so a read GitHub refuses says so in
# every script the tick starts, and each call is counted by its caller. One line a tick shows it.
# Only with a real gh on PATH: without one, kipi-dispatch.sh looks for it and pages, and this
# file under the name gh would hide that it is missing.
if [ -x "$PINNED/q-system/.q-system/scripts/ghbin/gh" ] && command -v gh >/dev/null 2>&1; then
  export PATH="$PINNED/q-system/.q-system/scripts/ghbin:$PATH"
  say "$(python3 "$PINNED/q-system/.q-system/scripts/gh_read.py" --report 2>&1 | tail -1)"
  # A job GitHub did not start runs again from here once GitHub starts jobs again; no push would do it.
  while IFS= read -r gh_line; do say "$gh_line"; done \
    < <(python3 "$PINNED/q-system/.q-system/scripts/gh_read.py" --rerun 2>&1)
fi
pass=0; rc=0; started=0; started_pids=""
# Repos the rotation entered this tick and found nothing to start in. The capacity
# passes skip them, so an idle repo costs one pass a tick, not two (ASK-7470).
ROT_SKIP=""
# Issues this tick already dispatched. The capacity passes never offer them again
# this tick, even once their run has ended (ASK-7472). Measured 2026-12-20: the
# rotation started ASK-7413 at 07:08, its run ended, and a capacity pass started it
# again at 07:12:48, two daily-budget slots for one ticket in one tick.
# A ticket that a pass refused is in it too: the repo is asked again, for another one.
ROT_DISPATCHED=""
# Repos the rotation started a run in. The capacity passes ask the others first.
ROT_STARTED=""
while :; do
  pass=$((pass + 1))
  rm -f "$PASS_FILE" 2>/dev/null || true
  # KIPI_DISPATCH_RESERVED_RUNS and _PIDS: the runs this tick already started, which
  # the lane count subtracts until their worktree is on the disk it reads.
  env KIPI_REPO="$PINNED" KIPI_DISPATCH_PASS_FILE="$PASS_FILE" KIPI_DISPATCH_PASS="$pass" \
      KIPI_DISPATCH_RESERVED_RUNS="$started" KIPI_DISPATCH_RESERVED_PIDS="$started_pids" \
      KIPI_DISPATCH_LANE_SKIP_ISSUES="$ROT_DISPATCHED" \
      KIPI_DISPATCH_STALE_RETRY="$(stale_retry_left)" \
    bash "$PINNED/kipi-dispatch.sh" "$@"
  rc=$?
  tick_goes_on || break
  verdict="$(cat "$PASS_FILE" 2>/dev/null)"
  if stale_readvance; then pass=$((pass - 1)); continue; fi
  turn_log
  entered="$(printf '%s' "$verdict" | sed -n 's/.*entered=\([^ ]*\).*/\1/p')"
  repos="$(printf '%s' "$verdict" | sed -n 's/.*repos=\([0-9]*\).*/\1/p')"
  case "$verdict" in
    *dispatched=ASK-*)
      started=$((started + 1))
      run_pid="$(printf '%s' "$verdict" | sed -n 's/.* pid=\([0-9][0-9]*\).*/\1/p')"
      [ -z "$run_pid" ] || started_pids="${started_pids:+$started_pids }$run_pid" ;;
  esac
  # Back at a repo this rotation already asked: no other repo is free. The capacity
  # passes ask the busy ones, by turns. Measured 2026-12-23: 3 passes of about 2
  # minutes each went to one free repo that had nothing to start.
  asked_before=0
  case " $ROT_SKIP $ROT_STARTED " in *" ${entered:-/} "*) asked_before=1 ;; esac
  case "$verdict" in
    *dispatched=ASK-*)
      ROT_STARTED="${ROT_STARTED:+$ROT_STARTED }$entered"
      d="$(printf '%s' "$verdict" | sed -n 's/.*dispatched=\(ASK-[0-9]*\).*/\1/p')"
      [ -z "$d" ] || ROT_DISPATCHED="${ROT_DISPATCHED:+$ROT_DISPATCHED }$d" ;;
    *" ask_on=1"*)  # one ticket did not start; the repo has others (ASK-7444)
      ROT_DISPATCHED="${ROT_DISPATCHED:+$ROT_DISPATCHED }$(printf '%s' "$verdict" | sed -n 's/.*refused=\(ASK-[-,ASK0-9]*\).*/\1/p' | tr ',' ' ')" ;;
    *) [ -z "$entered" ] || ROT_SKIP="${ROT_SKIP:+$ROT_SKIP }$entered" ;;
  esac
  [ -n "$entered" ] || break
  [ "$asked_before" = "0" ] || break
  [ "$pass" -lt "${repos:-1}" ] || break
  [ "$pass" -lt "$FILL_MAX" ] || break
done
[ "$pass" -le 1 ] || say "fill: $pass pass(es) this tick"

# --- CAPACITY FILL:BEGIN (ASK-7444) ------------------------------------------
# The rotation above gives each FREE repo one pass. A repo with a live run gets
# nothing more, so 25 ready kipi-system tickets drained at about 4 an hour
# (measured 2026-12-19). These passes add runs to busy repos while
# linear-lanes.sh says the machine has a lane left; kipi-dispatch.sh checks that
# capacity itself on every pass (CAPACITY-LANE block) and exits with no verdict
# when none is left, which ends this loop.
#   dispatched=ASK-n  a run started. That repo waits until the others were asked, then a
#                     new round begins (ASK-7470).
#   refused=ASK-n     the parallel gate turned that ticket down: leave that repo out
#                     for this tick and offer the next repo. The pass is free.
#   refused=ASK-n,ASK-m ask_on=1  the same, but the list holds every ticket there that
#                     cannot start now: keep the repo, its next pick is another one.
#   entered=R only    R had nothing else to start; leave R out for this tick.
#   no entered        no repo left to ask: a new round, or stop when no repo had a turn.
#   no verdict        no capacity: stop.
# Every pass counts the free lanes again, less this tick's runs that have no worktree yet.
# LANE_PASSES IS A LOOP GUARD, NOT A CAP (ASK-7444, founder ruling 2026-12-21:
# "we don't need these caps ... keep the number of tickets being worked low"). The
# number of runs in work is held by the lanes: every pass asks linear-lanes.sh for
# capacity with this tick's runs reserved, and none left ends the loop. At 8 it was a
# second, lower ceiling: 10 of 64 ticks in the 24h to 2026-12-22 08:50Z ended with all
# 8 passes spent, starting 4 to 6 runs while lanes were still free. 64 is above the
# 34 lanes ever measured free plus FILL_MAX refusals, so it binds only if a pass
# stops lowering capacity, which is a bug the guard keeps from spinning.
LANE_PASSES="${KIPI_DISPATCH_LANE_PASSES:-64}"
run_capacity_pass() {  # run_capacity_pass <skip repos> <skip issues> [dispatch args...]
  local skip_repos="$1" skip_issues="$2"
  shift 2
  env KIPI_REPO="$PINNED" KIPI_DISPATCH_PASS_FILE="$PASS_FILE" KIPI_DISPATCH_PASS="cap${pass_label:-$lane}" \
      KIPI_DISPATCH_RESERVED_RUNS="$started" KIPI_DISPATCH_RESERVED_PIDS="$started_pids" \
      KIPI_DISPATCH_CAPACITY_LANE=1 KIPI_DISPATCH_LANE_SKIP_REPOS="$skip_repos" \
      KIPI_DISPATCH_LANE_SKIP_ISSUES="$skip_issues" KIPI_DISPATCH_STALE_RETRY="$(stale_retry_left)" \
    bash "$PINNED/kipi-dispatch.sh" "$@"
  local pass_rc=$?
  turn_log
  return "$pass_rc"
}
capacity_fill() {  # capacity_fill [dispatch args...]; sets rc, started, started_pids
  local skip_repos="${ROT_SKIP:-}" skip_issues="${ROT_DISPATCHED:-}" verdict entered disp refused run_pid lane_started=0 refusals=0
  # The repos that started a run in this round. The cursor alone is not enough: a free
  # repo goes before a busy one, so a repo whose runs end at once would win every pass.
  local had_turn="${ROT_STARTED:-}" rounds=0
  lane=0
  while [ "$lane" -lt "$LANE_PASSES" ]; do
    lane=$((lane + 1))
    # pass: the dispatcher's pass label, distinct across refused passes and rounds, where
    # `lane` is the count against LANE_PASSES.
    pass_label="$((lane + refusals + rounds))"
    rm -f "$PASS_FILE" 2>/dev/null || true
    run_capacity_pass "$skip_repos${had_turn:+ $had_turn}" "$skip_issues" "$@"
    rc=$?
    tick_goes_on || break
    verdict="$(cat "$PASS_FILE" 2>/dev/null)"
    if stale_readvance; then lane=$((lane - 1)); continue; fi
    entered="$(printf '%s' "$verdict" | sed -n 's/.*entered=\([^ ]*\).*/\1/p')"
    disp="$(printf '%s' "$verdict" | sed -n 's/.*dispatched=\(ASK-[0-9]*\).*/\1/p')"
    refused="$(printf '%s' "$verdict" | sed -n 's/.*refused=\(ASK-[-,ASK0-9]*\).*/\1/p' | tr ',' ' ')"
    if [ -n "$disp" ]; then
      started=$((started + 1)); lane_started=$((lane_started + 1))
      had_turn="${had_turn:+$had_turn }$entered"
      skip_issues="${skip_issues:+$skip_issues }$disp"
      run_pid="$(printf '%s' "$verdict" | sed -n 's/.* pid=\([0-9][0-9]*\).*/\1/p')"
      [ -z "$run_pid" ] || started_pids="${started_pids:+$started_pids }$run_pid"
      continue
    fi
    if [ -z "$entered" ]; then
      # "entered=" with no name: there is capacity, and no repo is left in this round.
      case "$verdict" in entered=*) ;; *) break ;; esac
      [ -n "$had_turn" ] || break
      had_turn=""; rounds=$((rounds + 1)); lane=$((lane - 1))
      continue
    fi
    # Every ticket that cannot start is named, so the repo stays (ASK-7444). FILL_MAX bounds it; past
    # that the repo is left out as below.
    case "$verdict" in *" ask_on=1"*)
      if [ "$refusals" -lt "${FILL_MAX:-16}" ]; then
        skip_issues="${skip_issues:+$skip_issues }$refused"
        refusals=$((refusals + 1)); lane=$((lane - 1))
        continue
      fi ;;
    esac
    # A PARALLEL-GATE REFUSAL IS FREE AND MOVES ON (ASK-7444 part c). Measured
    # 2026-12-20 to 12-21: 10 ticks ended with LANE_PASSES used up and 2 to 27 lanes
    # free, 45 of their 80 passes refusals ("share files", "declares no files"),
    # most in ASK_AI_consultant, whose file-less tickets were offered one by one
    # while every repo behind it waited. The repo is left out for the tick (that is
    # what bounds the loop: each refusal removes one repo), and the refused pass
    # gives its lane back. FILL_MAX still caps the refusals a tick can spend.
    skip_repos="${skip_repos:+$skip_repos }$entered"
    if [ -n "$refused" ]; then
      skip_issues="${skip_issues:+$skip_issues }$refused"
      if [ "$refusals" -lt "${FILL_MAX:-16}" ]; then
        refusals=$((refusals + 1)); lane=$((lane - 1))
      fi
    fi
  done
  say "capacity fill: $lane_started extra run(s) in $lane pass(es), $refusals refused ticket(s) not counted, $rounds new round(s) not counted"
}
# --- CAPACITY FILL:END ---
# The markers are load-bearing: test-dispatch-capacity-lanes.sh cuts this block
# out and sources it.
lane=0
[ "$rc" = "0" ] && capacity_fill "$@"
exit "$rc"
