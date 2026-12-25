#!/usr/bin/env bash
# Pairs with the PER-REPO CONCURRENCY block in kipi-dispatch.sh (sp-e45251f7).
#
# The claim under test: dispatch may run several converges at once ACROSS repos,
# and never puts a SECOND RUN OF ITS OWN into a repo that already has one. That
# is what lets KIPI_DISPATCH_MAX rise above 1 without rebuilding the same-file
# collision the cap was set to 1 to avoid. Founder decision, ASK-811.
#
# READ THAT SCOPE LITERALLY: "a second run OF ITS OWN". The rule binds runs
# DISPATCH LAUNCHED, because the ledger is the only thing that can say which repo
# a run is in. A converge someone starts by hand carries its target repo in an
# ENV VAR, and environment is not in the process table, so no pgrep can attribute
# it. Such a run does not mark its repo busy and dispatch may still enter there.
# A failed ledger write has the same effect, loudly (record_live_run pages).
#
# This header previously said "PREFERS a repo with nothing live", which was true
# of the superseded fallback design and is now wrong; and an earlier version
# claimed "never two in ONE repo", which overstated the guarantee in the other
# direction. Both are recorded because a test file that misdescribes its own
# scope is how a reader concludes the cap is safer than it is.
#
# THIS TEST READS THE REAL SCRIPT, IT DOES NOT RESTATE IT. Both the helper
# functions and the selection loop are cut out of kipi-dispatch.sh by marker and
# sourced. A copy of the logic here would pass forever while the shipped code
# drifted -- which is the failure mode the fixture scar in test-repo-preflight.sh
# is about. If a marker below stops matching, that is a REAL failure: the code
# moved and this test must be re-pointed, not a green to be waved through.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DISPATCH="$(cd "$HERE/../../../.." && pwd)/kipi-dispatch.sh"
[ -f "$DISPATCH" ] || { echo "FATAL: no kipi-dispatch.sh at $DISPATCH" >&2; exit 1; }

PASS=0; FAIL=0
ok()  { echo "  PASS: $*"; PASS=$((PASS+1)); }
bad() { echo "  FAIL: $*"; FAIL=$((FAIL+1)); }

WORK="$(mktemp -d)"
trap 'kill_all_fakes 2>/dev/null; rm -rf "$WORK"' EXIT

# THE NOTIFIER IS STUBBED FOR THE WHOLE SUITE, AND NOT AS A FORMALITY.
# Case 10's fixture carries `pr-review-agent.sh ... --issue` in its argv (via
# exec -a) so that live_converges has a realistic re-review shape to count. It is
# a renamed `sleep` and executes nothing -- but a test that merely LOOKS like it
# can reach the founder's phone is one edit away from actually doing it. Scar
# 2026-08-01: a suite reporting 14/14 green paged the founder twice.
export KIPI_NOTIFY=/usr/bin/true

# --- extract the helpers from the shipped script -----------------------------
HELPERS="$WORK/helpers.sh"
# THE CUT MUST START AT THE TOP OF THE BLOCK, AND THIS HAS BITTEN THREE TIMES.
#   - `/^LIVE_LEDGER=/,/^}$/` ended at the FIRST closing brace: 1 of 3 functions.
#   - `/^live_converges()/` missed the LIVE_PATTERN= assignment one line above it,
#     so every sourced copy died on "LIVE_PATTERN: unbound variable".
# Each time the harness CRASHED and the `cmd && ok || bad` idiom reported the
# crash as a PASS. So the extract is anchored at the first line of the block and
# every symbol the loop needs is asserted present -- a missing one is a loud
# FATAL, never a silent green.
sed -n '/^LIVE_PATTERN=/,/^# --- END PER-REPO CONCURRENCY ---$/p' "$DISPATCH" > "$HELPERS"
for sym in LIVE_PATTERN live_converges LIVE_LEDGER live_repos record_live_run compact_live_ledger; do
  grep -q "$sym" "$HELPERS" \
    || { echo "FATAL: $sym missing from the extract of $DISPATCH" >&2; exit 1; }
done
# A sourced extract that cannot even run is not a test. Prove it executes before
# any case depends on it.
bash -c "set -u; . '$HELPERS'; live_converges >/dev/null" \
  || { echo "FATAL: the extracted helper block does not execute cleanly" >&2; exit 1; }

export KIPI_DISPATCH_LIVE_LEDGER="$WORK/live.tsv"
# HERMETIC COUNTING. live_converges() scans the machine-wide process table, so a
# real pr-review-agent running in another terminal counted as a fixture and the
# counting cases went red against correct code. Every fixture below carries the
# FIXTURETAG marker and the counter is scoped to it, so this suite measures only
# processes it started.
export KIPI_DISPATCH_LIVE_PATTERN="FIXTURETAG converge"
# shellcheck disable=SC1090
. "$HELPERS"

# A stand-in for a converge run: a real process whose argv carries `--issue N`,
# so the pid-reuse guard has something true to match on. `sleep` alone would not
# carry the issue id and every guard below would read as a false negative.
#
# STDOUT AND STDERR GO TO /dev/null, AND THAT IS NOT TIDINESS. This function is
# called inside `$( )`, so a backgrounded child inheriting the substitution pipe
# keeps it open and the substitution blocks until the child exits -- a 60s hang
# per spawn, which is what the first run of this file did. Detaching the fds is
# what makes the pid readable immediately.
spawn_fake_converge() {
  # NOT `converge.sh` IN THE ARGV (PR #1216, validate run on 0076c49c). The
  # capability gate runs suites concurrently, and every OTHER dispatch suite counts
  # with the default pattern `converge\.sh --issue` over the global process table.
  # A fake named converge.sh here read there as a live run: disk-floor case 4 and
  # fill-verdict case 2 hit "skip: 1 converge run(s) live" and went red. This name
  # still matches this suite's own FIXTURETAG pattern and the `--issue N` identity
  # check, and matches nobody else's.
  bash -c 'exec -a "FIXTURETAG converge-fixture --issue '"$1"' --max-rounds 3" sleep 60' >/dev/null 2>&1 &
  echo $! >> "$WORK/pids"
  echo $!
}

# live_converges() reads the GLOBAL process table, so any fake left behind by an
# earlier case is counted by a later one. That is not a nit: cases 9 and 10 read
# counts, and a leftover turns a correct implementation red (observed -- case 9
# saw "4 live, 1 attributed" from three stragglers). Every spawn is registered
# above and reaped here, so each counting case starts from a known floor.
kill_all_fakes() {
  [ -f "$WORK/pids" ] || return 0
  while read -r fp; do kill "$fp" 2>/dev/null || true; done < "$WORK/pids"
  : > "$WORK/pids"
  # Give the table a moment to actually drop them, or the next count races.
  for _ in 1 2 3 4 5; do
    [ "$(pgrep -f 'FIXTURETAG.*--issue' 2>/dev/null | grep -c . || true)" = "0" ] && break
    sleep 1
  done
}

echo "== 1. a live run in one repo does not hide the others =="
PID_A="$(spawn_fake_converge ASK-100)"
record_live_run "$PID_A" "ASK-100" "/repos/alpha"
OUT="$(live_repos)"
grep -qxF -- "/repos/alpha" <<<"$OUT" \
  && ok "the repo holding a live run is reported" \
  || bad "a live run was not attributed to its repo (got: $OUT)"
grep -qxF -- "/repos/beta" <<<"$OUT" \
  && bad "a repo with NO live run was reported as busy" \
  || ok "a repo with no live run is absent"

echo "== 2. the selection loop SKIPS a busy repo and picks the next (the throughput win) =="
# The real loop, cut from the shipped script by its own marker comment.
LOOPF="$WORK/loop.sh"
sed -n '/^LIVE_REPOS="\$(live_repos)"$/,/^# --- END REPO SELECTION ---$/p' "$DISPATCH" > "$LOOPF"
# Ending the cut at PICKEOF stopped one line short of the fallback, so the suite
# tested a loop that could never fall back and blamed the code. Assert both
# halves are present -- the skip AND the fallback.
for sym in 'a free repo goes first' 'no free repo this cycle'; do
  grep -q "$sym" "$LOOPF" \
    || { echo "FATAL: '$sym' missing from the selection-loop extract of $DISPATCH" >&2; exit 1; }
done

run_selection() {
  PICKS="$1" bash -c '
    set -uo pipefail
    say() { echo "SAY: $*"; }
    export KIPI_DISPATCH_LIVE_LEDGER="'"$KIPI_DISPATCH_LIVE_LEDGER"'"
    . "'"$HELPERS"'"
    TARGET_NAME=""
    . "'"$LOOPF"'"
    echo "PICKED=$TARGET_NAME SHARED=$SHARED_NAME"
  '
}
SEL="$(run_selection "$(printf 'alpha\t/repos/alpha\nbeta\t/repos/beta\n')")"
grep -q 'PICKED=beta' <<<"$SEL" \
  && ok "alpha is busy, so beta is dispatched -- the fleet does not stall" \
  || bad "the busy repo was not skipped to the next one (got: $SEL)"
grep -q 'a free repo goes first' <<<"$SEL" \
  && ok "the skip states WHY, so the log explains the decision" \
  || bad "the skip was silent"

echo "== 3. a LONE busy repo is never a free pick, only a parallel-lane CANDIDATE =="
# ASK-811 (2026-08-15) held one run per repo because dispatch could not see files.
# RULE-2026-12-15-PARALLEL (ASK-7123) supersedes it in part: the busy repo is
# remembered as SHARED_NAME, and a second run starts there only after
# parallel_eligibility.py rules the pick independent (that gate is tested in
# q-system/.q-system/tests/test_parallel_eligibility.py). The loop itself must
# still never hand the busy repo out as an ordinary TARGET.
SEL_ONE="$(run_selection "$(printf 'alpha\t/repos/alpha\n')")"
grep -q 'PICKED=alpha' <<<"$SEL_ONE" \
  && bad "the busy repo came out as an ordinary pick, bypassing the parallel gate (got: $SEL_ONE)" \
  || ok "alpha alone and busy yields no ordinary pick"
grep -q 'SHARED=alpha' <<<"$SEL_ONE" \
  && ok "alpha is offered as a parallel-lane candidate, so the gate gets asked" \
  || bad "the busy repo was not offered for a parallel lane (got: $SEL_ONE)"
grep -q 'no free repo this cycle' <<<"$SEL_ONE" \
  && ok "the idle cycle says WHY, so it is a deferral and not a silent stall" \
  || bad "the idle cycle was silent" "an operator cannot tell it from a hang (got: $SEL_ONE)"
SEL_FREE="$(run_selection "$(printf 'alpha\t/repos/alpha\nbeta\t/repos/beta\n')")"
grep -q 'PICKED=beta SHARED=alpha' <<<"$SEL_FREE" \
  && ok "a free repo still wins over a parallel lane in a busy one" \
  || bad "the free repo did not win (got: $SEL_FREE)"

echo "== 4. MUTATION: break the skip and case 2 must go RED =="
MUT="$WORK/loop-mutant.sh"
sed 's/^    continue$/    :/' "$LOOPF" > "$MUT"
MUT_OUT="$(PICKS="$(printf 'alpha\t/repos/alpha\nbeta\t/repos/beta\n')" bash -c '
  set -uo pipefail
  say() { echo "SAY: $*"; }
  export KIPI_DISPATCH_LIVE_LEDGER="'"$KIPI_DISPATCH_LIVE_LEDGER"'"
  . "'"$HELPERS"'"
  TARGET_NAME=""
  . "'"$MUT"'"
  echo "PICKED=$TARGET_NAME"
')"
grep -q 'PICKED=alpha' <<<"$MUT_OUT" \
  && ok "with the skip removed the busy repo IS picked -- case 2 is load-bearing" \
  || bad "the mutant behaved identically, so case 2 proves nothing (got: $MUT_OUT)"

echo "== 5. a DEAD run does not hold its repo hostage =="
kill "$PID_A" 2>/dev/null; wait "$PID_A" 2>/dev/null
live_repos | grep -qxF -- "/repos/alpha" \
  && bad "a dead converge still blocks its repo -- dispatch would starve forever" \
  || ok "the dead run is reaped on read, so the repo frees itself"

echo "== 6. PID REUSE: a live pid that is not this converge does not hold the repo =="
# The pid is alive, but its argv carries a DIFFERENT issue. Both halves of the
# guard must agree, or a recycled pid pins a repo permanently.
PID_C="$(spawn_fake_converge ASK-999)"
record_live_run "$PID_C" "ASK-777" "/repos/gamma"
live_repos | grep -qxF -- "/repos/gamma" \
  && bad "a pid whose argv names another issue was accepted as this run" \
  || ok "pid liveness alone is not enough; the issue must match too"
kill "$PID_C" 2>/dev/null; wait "$PID_C" 2>/dev/null

echo "== 7. path matching is EXACT, not substring =="
PID_D="$(spawn_fake_converge ASK-200)"
record_live_run "$PID_D" "ASK-200" "/repos/foo"
SEL2="$(run_selection "$(printf 'foobar\t/repos/foo-bar\n')")"
grep -q 'PICKED=foobar' <<<"$SEL2" \
  && ok "/repos/foo being busy does not suppress /repos/foo-bar" \
  || bad "a prefix match starved an unrelated repo (got: $SEL2)"
kill "$PID_D" 2>/dev/null; wait "$PID_D" 2>/dev/null

echo "== 8. compaction drops dead rows and keeps live ones =="
PID_E="$(spawn_fake_converge ASK-300)"
record_live_run "$PID_E" "ASK-300" "/repos/live"
record_live_run "999999" "ASK-301" "/repos/dead"
compact_live_ledger
grep -qF -- "/repos/live" "$KIPI_DISPATCH_LIVE_LEDGER" \
  && ok "compaction keeps the live row" \
  || bad "compaction dropped a LIVE run, which would let a second run into that repo"
grep -qF -- "/repos/dead" "$KIPI_DISPATCH_LIVE_LEDGER" \
  && bad "compaction kept a dead row, so the ledger grows without bound" \
  || ok "compaction drops the dead row"
kill "$PID_E" 2>/dev/null; wait "$PID_E" 2>/dev/null

kill_all_fakes   # cases 9 and 10 read COUNTS; start them from a known floor
echo "== 9. an UNATTRIBUTED live run does NOT stall the fleet =="
# An earlier cut halted the whole cycle when pgrep exceeded the attributed count.
# That broke test-dispatch-liveness 6a (it exited before the per-issue duplicate
# guard could fire) and turned one hand-run converge into a fleet-wide stall.
# Unattributed simply means "not known-busy".
PID_H="$(spawn_fake_converge ASK-500)"       # live, deliberately NOT recorded
SEL_U="$(run_selection "$(printf 'beta\t/repos/beta\n')")"
grep -q 'PICKED=beta' <<<"$SEL_U" \
  && ok "a run this script never launched does not stop an unrelated repo" \
  || bad "an unattributed run stalled the fleet (got: $SEL_U)"
kill "$PID_H" 2>/dev/null; wait "$PID_H" 2>/dev/null

kill_all_fakes
echo "== 10. dispatch's OWN re-review child counts; a stranger's review does NOT =="
# Widening the pgrep pattern to catch re-reviews stopped dispatch in production:
#   2026-08-14T23:46:15Z skip: 5 converge run(s) live, cap 3
# with ZERO converges -- all five were an interactive session's pr-review-agent
# processes. pgrep cannot tell dispatch's child from anyone else's, so the two
# populations are counted from the two sources that can: converges by pgrep,
# re-reviews by the LEDGER, which only dispatch writes.
spawn_fake_rereview() {
  bash -c 'exec -a "FIXTURETAG bash /x/pr-review-agent.sh 163 --issue '"$1"' --post" sleep 60' >/dev/null 2>&1 &
  echo $! >> "$WORK/pids"
  echo $!
}
BASE="$(live_converges)"; BASE="${BASE:-0}"

# A stranger's review: live, matching pr-review-agent, but NOT in the ledger.
PID_X="$(spawn_fake_rereview ASK-900)"
sleep 1
STRANGER="$(live_converges)"; STRANGER="${STRANGER:-0}"
[ "$STRANGER" -eq "$BASE" ] \
  && ok "a review this dispatch never launched does NOT count ($BASE unchanged)" \
  || bad "an unrelated review counted against the cap ($BASE -> $STRANGER)" \
        "this is the 5-live-0-converges production stall"

# The same process, once ATTRIBUTED to dispatch, does count.
record_live_run "$PID_X" "ASK-900" "/repos/rr"
MINE="$(live_converges)"; MINE="${MINE:-0}"
[ "$MINE" -gt "$BASE" ] \
  && ok "dispatch's own re-review child DOES count ($BASE -> $MINE)" \
  || bad "a dispatch-launched re-review escaped the cap" "it spends a claude -p pair unbounded"
kill "$PID_X" 2>/dev/null; wait "$PID_X" 2>/dev/null

echo "== 10b. one converge run counts once, whatever subshells it has open =="
# The real shape: bash forks for a $(...), and each fork shows the same command line.
mkdir -p "$WORK/fx"
printf '#!/bin/bash\nx="$( (sleep 20; echo a) | cat; echo done)"\n' > "$WORK/fx/converge.sh"
count_fx() { ( . "$HELPERS"; LIVE_PATTERN="^bash $WORK/fx/converge[.]sh --issue"; LIVE_LEDGER=/dev/null; live_converges ); }
bash "$WORK/fx/converge.sh" --issue ASK-901 & FX1=$!
bash "$WORK/fx/converge.sh" --issue ASK-902 & FX2=$!
sleep 1
ONCE="$(count_fx)"; FORKS="$(pgrep -f "$WORK/fx/converge[.]sh --issue" | grep -c .)"
[ "$ONCE" = "2" ] && ok "two runs count as 2" || bad "two runs count as 2" "got $ONCE"
[ "$FORKS" -gt 2 ] && ok "a count of every match says $FORKS, so the case is load-bearing" || bad "the fixture opens no subshell" "got $FORKS"
pkill -f "$WORK/fx/converge[.]sh" 2>/dev/null; wait "$FX1" "$FX2" 2>/dev/null

echo "== 11. a FAILED ledger write is loud, not silently successful =="
# An unwritten row silently disables per-repo exclusion for that repo. Point the
# ledger at an unwritable path and require a non-zero return plus a said reason.
SAID="$WORK/said.txt"
RC_OUT="$(
  KIPI_DISPATCH_LIVE_LEDGER=/dev/null/impossible/live.tsv bash -c '
    set -uo pipefail
    say()  { echo "SAY: $*" >> "'"$SAID"'"; }
    page() { echo "PAGE: $*" >> "'"$SAID"'"; }
    export KIPI_DISPATCH_LIVE_LEDGER=/dev/null/impossible/live.tsv
    . "'"$HELPERS"'"
    record_live_run 1234 ASK-700 /repos/delta && echo "RETURNED_OK" || echo "RETURNED_FAIL"
  '
)"
grep -q RETURNED_FAIL <<<"$RC_OUT" \
  && ok "an unwritable ledger returns failure instead of a silent success" \
  || bad "a failed ledger write reported success" "per-repo exclusion would be off with nothing saying so"
grep -q 'LEDGER WRITE FAILED' "$SAID" 2>/dev/null \
  && ok "the failure is said, so the log names it" \
  || bad "the ledger failure is logged" "no reason recorded"
grep -q '^PAGE:' "$SAID" 2>/dev/null \
  && ok "the failure pages, because a disabled guard is not a log-only event" \
  || bad "the ledger failure pages" "nobody would learn the guard went blind"

kill_all_fakes
echo "== 12. an issue id is matched WHOLE: ASK-10 is not ASK-100 (codex minor) =="
# A plain substring match let a live ASK-100 converge satisfy the identity check
# for a dead ASK-10 row, marking the wrong repo busy until the real run exited.
PID_P="$(spawn_fake_converge ASK-100)"
record_live_run "$PID_P" "ASK-10" "/repos/prefix"     # DIFFERENT issue, same prefix
live_repos | grep -qxF -- "/repos/prefix" \
  && bad "ASK-10 accepted an ASK-100 process" "a prefix collision marks the wrong repo busy" \
  || ok "ASK-10 does not accept an ASK-100 process"

# T12-neg: the exact id must still match, or the guard rejects everything.
record_live_run "$PID_P" "ASK-100" "/repos/exact"
live_repos | grep -qxF -- "/repos/exact" \
  && ok "T12-neg the exact id still matches (the guard did not go blind)" \
  || bad "T12-neg the assertion CAN fail" "bounding the match broke legitimate identity"
kill "$PID_P" 2>/dev/null; wait "$PID_P" 2>/dev/null

echo "== 13. live_issues_in names every LIVE issue in ONE repo (RULE-2026-12-15-PARALLEL) =="
# The parallel-lane gate compares the pick against this list. A missing issue
# reads as "nothing to conflict with", so the list must be complete for the repo
# and must not borrow issues from another repo or a dead row.
PID_Q="$(spawn_fake_converge ASK-300)"; PID_R="$(spawn_fake_converge ASK-301)"
PID_S="$(spawn_fake_converge ASK-302)"; PID_T="$(spawn_fake_converge ASK-303)"
record_live_run "$PID_Q" "ASK-300" "/repos/lane"
record_live_run "$PID_R" "ASK-301" "/repos/lane"
record_live_run "$PID_S" "ASK-302" "/repos/other"
record_live_run "$PID_T" "ASK-303" "/repos/lane"
kill "$PID_T" 2>/dev/null; wait "$PID_T" 2>/dev/null
GOT="$(live_issues_in /repos/lane)"
[ "$GOT" = "ASK-300,ASK-301" ] \
  && ok "both live issues in /repos/lane, none from /repos/other, not the dead ASK-303" \
  || bad "live_issues_in /repos/lane gave '$GOT', want 'ASK-300,ASK-301'"
kill "$PID_Q" "$PID_R" "$PID_S" 2>/dev/null; wait "$PID_Q" "$PID_R" "$PID_S" 2>/dev/null

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" -eq 0 ] || exit 1
echo "PASS: dispatch-per-repo-concurrency"
