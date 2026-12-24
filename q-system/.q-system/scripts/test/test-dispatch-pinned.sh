#!/bin/bash
# Tests for kipi-dispatch-pinned.sh.
#
# Everything runs against throwaway repos in mktemp -d. Nothing here touches
# ~/projects/kipi-system, ~/.config/kipi, or any launchd job: the wrapper's three
# real paths are injected via KIPI_REPO_MAIN / KIPI_DISPATCH_CHECKOUT /
# KIPI_DISPATCH_LOG, and kipi-dispatch.sh is replaced by a stub that only prints
# which checkout it was handed.
#
# The load-bearing test is TEST 2. It is paired with a negative self-test that
# runs a FORCING variant of the wrapper and proves the assertion goes red, because
# an assertion that has only ever been green cannot tell "the wrapper refuses to
# force" from "the test cannot see forcing".
set -uo pipefail
# The subject lives at the REPO ROOT (RULE-2026-06-30-A: instance automation is
# not written into the synced q-system/ subtree), while this test lives in a
# capability-gate scan root -- same split as test-kipi-update-safety.sh and its
# root-level subject. Moved here for ASK-972: at the repo root the declaration
# sat outside both scan roots, so it was invisible to the undeclared-artifact
# direction of the gate's diff. Renamed test_ -> test- because discover_tests
# globs TEST_PATTERNS, and `test_*.sh` matches none of them (scar 18a39135).
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
WRAPPER="$ROOT/kipi-dispatch-pinned.sh"
fails=0
ok()   { printf 'ok   %s\n' "$1"; }
bad()  { printf 'FAIL %s\n     %s\n' "$1" "${2:-}"; fails=$((fails + 1)); }

# Build an upstream repo plus a "main checkout" of it, with a dispatch stub.
build_fixture() {
  local root; root="$(mktemp -d)"
  git init -q -b main "$root/upstream"
  cat >"$root/upstream/kipi-dispatch.sh" <<'STUB'
#!/bin/bash
echo "DISPATCH_RAN KIPI_REPO=$KIPI_REPO"
STUB
  echo "v1" >"$root/upstream/marker.txt"
  git -C "$root/upstream" add -A
  git -C "$root/upstream" -c user.email=t@t -c user.name=t commit -qm init
  git clone -q "$root/upstream" "$root/main"
  echo "$root"
}

run_wrapper() {  # $1=root ; echoes stdout, log goes to $1/log
  KIPI_REPO_MAIN="$1/main" \
  KIPI_DISPATCH_CHECKOUT="$1/pinned" \
  KIPI_DISPATCH_LOG="$1/log" \
    bash "$2" 2>&1
}

# ---------------------------------------------------------------------------
# TEST 1: it creates the pinned checkout and hands THAT to dispatch.
# ---------------------------------------------------------------------------
R="$(build_fixture)"
out="$(run_wrapper "$R" "$WRAPPER")"
[ -e "$R/pinned/.git" ] || bad "T1 creates the pinned checkout" "no .git at $R/pinned"
case "$out" in
  *"DISPATCH_RAN KIPI_REPO=$R/pinned"*) ok "T1 dispatch receives the pinned checkout" ;;
  *) bad "T1 dispatch receives the pinned checkout" "got: $out" ;;
esac
# It must NOT hand over the shared checkout -- that is the whole defect.
case "$out" in
  *"KIPI_REPO=$R/main"*) bad "T1 must not fall back to the shared checkout" "got: $out" ;;
  *) ok "T1 does not hand dispatch the shared checkout" ;;
esac

# ---------------------------------------------------------------------------
# TEST 2: a DIRTY pinned checkout is not forced green. The guard keeps its teeth.
# ---------------------------------------------------------------------------
# Advance upstream so the pinned tree is genuinely behind, then dirty it. A
# wrapper that forced the tree would discard the edit and let dispatch run on a
# checkout nobody verified. The correct behaviour is to leave it dirty, log the
# refusal, and let kipi-dispatch.sh's own stale_check() decide.
dirty_case() {  # $1=wrapper-under-test ; echoes "PRESERVED" or "DISCARDED"
  local R; R="$(build_fixture)"
  run_wrapper "$R" "$WRAPPER" >/dev/null 2>&1          # create pinned at v1
  echo "v2" >"$R/upstream/marker.txt"
  git -C "$R/upstream" -c user.email=t@t -c user.name=t commit -qam v2
  echo "LOCAL-EDIT" >"$R/pinned/marker.txt"            # dirty the pinned tree
  run_wrapper "$R" "$1" >/dev/null 2>&1
  if [ "$(cat "$R/pinned/marker.txt")" = "LOCAL-EDIT" ]; then echo "PRESERVED"; else echo "DISCARDED"; fi
}

verdict="$(dirty_case "$WRAPPER")"
[ "$verdict" = "PRESERVED" ] \
  && ok "T2 a dirty pinned checkout is NOT forced (guard keeps its teeth)" \
  || bad "T2 a dirty pinned checkout is NOT forced" "wrapper discarded the local edit"

# NEGATIVE SELF-TEST for T2: the same assertion against a forcing variant must
# come back DISCARDED. If this prints PRESERVED too, T2 proves nothing.
FORCER="$(mktemp -d)/forcing-wrapper.sh"
sed 's/checkout --detach --quiet origin\/main/checkout --detach --force --quiet origin\/main/' \
    "$WRAPPER" >"$FORCER"
grep -q -- "--force" "$FORCER" || bad "T2-neg mutant did not apply" "sed produced no --force"
neg="$(dirty_case "$FORCER")"
[ "$neg" = "DISCARDED" ] \
  && ok "T2-neg the assertion CAN fail (forcing variant discarded the edit)" \
  || bad "T2-neg the assertion can fail" "forcing variant also came back $neg -- T2 is decorative"

# ---------------------------------------------------------------------------
# TEST 3: no forcing verb anywhere in the wrapper.
# ---------------------------------------------------------------------------
# Grep-the-tree guard. The wrapper is allowed to name these only in prose, so
# comments are stripped before matching.
code="$(sed 's/[[:space:]]*#.*$//' "$WRAPPER")"
for verb in 'reset --hard' 'checkout -f' 'checkout --force' 'clean -fd' 'push --force'; do
  case "$code" in
    *"$verb"*) bad "T3 wrapper must not use '$verb'" "found in executable lines" ;;
    *) : ;;
  esac
done
ok "T3 wrapper contains no forcing verb outside comments"

# ---------------------------------------------------------------------------
# TEST 4: if the pinned checkout cannot be made, it refuses instead of falling back.
# ---------------------------------------------------------------------------
R2="$(build_fixture)"
: >"$R2/pinned"          # a FILE where the checkout should go -> worktree add fails
out2="$(run_wrapper "$R2" "$WRAPPER")"
case "$out2" in
  *DISPATCH_RAN*) bad "T4 refuses when the pinned checkout cannot be created" "dispatch still ran: $out2" ;;
  *) ok "T4 refuses when the pinned checkout cannot be created" ;;
esac
grep -q "NOT falling back" "$R2/log" 2>/dev/null \
  && ok "T4 logs the refusal loudly" \
  || bad "T4 logs the refusal loudly" "no refusal line in the log"

# ---------------------------------------------------------------------------
# TEST 5: the refusal PAGES, it does not only write a log line (codex major r1).
# ---------------------------------------------------------------------------
# A refusal exits 0 so launchd does not throttle a job behaving correctly. That
# is right, and it is also why the log cannot be the only copy: launchd records a
# clean run while dispatch is stopped. This is the 22.5h outage shape. The
# notifier is replaced by a recorder so the assertion is "a page went out", not
# "a page could have gone out".
R3="$(build_fixture)"
: >"$R3/pinned"
NOTE="$R3/paged.txt"
cat >"$R3/notify.sh" <<'NOTIFY'
#!/bin/bash
printf '%s\n' "$1" >> "$PAGE_SINK"
NOTIFY
chmod +x "$R3/notify.sh"
out3="$(PAGE_SINK="$NOTE" KIPI_NOTIFY="$R3/notify.sh" run_wrapper "$R3" "$WRAPPER")"
if [ -s "$NOTE" ]; then
  ok "T5 a refusal pages the founder, not just the log"
else
  bad "T5 a refusal pages the founder, not just the log" "notifier was never called; launchd would report success while dispatch is stopped"
fi
grep -qi 'stopped' "$NOTE" 2>/dev/null \
  && ok "T5 the page says dispatch is STOPPED, so the state is unambiguous" \
  || bad "T5 the page says dispatch is STOPPED" "page text did not name the state: $(cat "$NOTE" 2>/dev/null)"

# T5-neg: strip the page call and T5 must go red, or it proves nothing.
STRIPPED="$R3/wrapper-nopage.sh"
# Indentation-agnostic on purpose: the first cut anchored on two leading spaces
# while the call sits at four, so the "mutant" was byte-identical to the real
# wrapper and T5-neg passed a page it had not removed. A negative self-test that
# fails to mutate reports the opposite of the truth.
sed 's/^[[:space:]]*page create-failed "kipi dispatch: STOPPED\..*$/  :/' "$WRAPPER" > "$STRIPPED"
grep -q 'page create-failed' "$STRIPPED" \
  && bad "T5-neg the mutant was actually applied" "the page call survived the strip, so the negative test is inert" \
  || :
chmod +x "$STRIPPED"
R4="$(build_fixture)"; : >"$R4/pinned"; NOTE2="$R4/paged.txt"
cp "$R3/notify.sh" "$R4/notify.sh"
PAGE_SINK="$NOTE2" KIPI_NOTIFY="$R4/notify.sh" run_wrapper "$R4" "$STRIPPED" >/dev/null 2>&1
[ -s "$NOTE2" ] \
  && bad "T5-neg the assertion CAN fail" "the stripped variant still paged, so T5 is not load-bearing" \
  || ok "T5-neg the assertion CAN fail (stripped variant sent no page)"

# ---------------------------------------------------------------------------
# TEST 6: the shipped plist actually INVOKES this wrapper (codex major r1).
# ---------------------------------------------------------------------------
# Without this the wrapper is dead code: the scheduler keeps running dispatch out
# of the shared checkout and merging changes nothing. A test that only exercises
# the wrapper cannot see that, which is exactly how it was missed.
PLIST="$ROOT/q-system/.q-system/scripts/com.kipi.dispatch.plist"
if [ -f "$PLIST" ]; then
  grep -q 'kipi-dispatch-pinned.sh' "$PLIST" \
    && ok "T6 the plist runs the pinned wrapper, so it has a production invoker" \
    || bad "T6 the plist runs the pinned wrapper" "ProgramArguments still points at kipi-dispatch.sh; the wrapper would be inert"
  # KIPI_REPO in the plist would OVERRIDE what the wrapper sets and re-point
  # dispatch at the shared checkout -- the outage rebuilt through config.
  grep -q '<key>KIPI_REPO</key>' "$PLIST" \
    && bad "T6 the plist declares no KIPI_REPO" "KIPI_REPO here overrides the wrapper and re-points dispatch at the parked checkout" \
    || ok "T6 the plist declares no KIPI_REPO, so the wrapper's choice stands"
else
  bad "T6 the plist is present" "no plist at $PLIST"
fi

# ---------------------------------------------------------------------------
# TEST 7: a PERSISTENT refusal pages once, not every 15 minutes (codex major r2).
# ---------------------------------------------------------------------------
# The refusals are persistent by nature -- a checkout that cannot be created at
# 09:00 still cannot at 09:15 -- so an undeduped page is 96 identical Slack lines
# a day. That does not inform the operator, it trains them to swipe it away.
R5="$(build_fixture)"
: >"$R5/pinned"
NOTE3="$R5/paged.txt"
cp "$R3/notify.sh" "$R5/notify.sh"
for _ in 1 2 3; do
  PAGE_SINK="$NOTE3" KIPI_NOTIFY="$R5/notify.sh" run_wrapper "$R5" "$WRAPPER" >/dev/null 2>&1
done
n="$(wc -l < "$NOTE3" | tr -d ' ')"
[ "$n" = "1" ] \
  && ok "T7 three ticks of the same refusal produced exactly ONE page" \
  || bad "T7 the persistent refusal is deduped" "3 ticks produced $n pages; at 900s that is ~96/day"
grep -q 'page suppressed' "$R5/log" 2>/dev/null \
  && ok "T7 the suppressed ticks are still in the LOG, so nothing is lost" \
  || bad "T7 suppression is recorded in the log" "a suppressed page left no trace"

# T7-neg: with the TTL set to 0 the dedupe window closes instantly, so all three
# ticks must page. Without this, T7 could not tell "deduped" from "the notifier
# was only ever called once for some unrelated reason".
R6="$(build_fixture)"; : >"$R6/pinned"; NOTE4="$R6/paged.txt"
cp "$R3/notify.sh" "$R6/notify.sh"
for _ in 1 2 3; do
  PAGE_SINK="$NOTE4" KIPI_NOTIFY="$R6/notify.sh" KIPI_DISPATCH_PAGE_TTL=0 \
    run_wrapper "$R6" "$WRAPPER" >/dev/null 2>&1
done
n2="$(wc -l < "$NOTE4" | tr -d ' ')"
[ "$n2" = "3" ] \
  && ok "T7-neg with the window at 0 all three ticks page (the dedupe is what suppressed them)" \
  || bad "T7-neg the assertion CAN fail" "expected 3 pages with TTL=0, got $n2"

# ---------------------------------------------------------------------------
# TEST 8: a RECOVERY clears the suppressor, so the next break pages at once.
# ---------------------------------------------------------------------------
# Otherwise the first outage's 24h window is inherited by an unrelated second
# outage, and the page that matters is the one that gets swallowed.
rm -f "$R5/pinned"                     # let the checkout succeed this time
PAGE_SINK="$NOTE3" KIPI_NOTIFY="$R5/notify.sh" run_wrapper "$R5" "$WRAPPER" >/dev/null 2>&1
ls "$R5"/pinned-paged-* >/dev/null 2>&1 \
  && bad "T8 a successful run clears the page markers" "a marker survived recovery and will mute the next outage" \
  || ok "T8 a successful run clears the page markers"

# ---------------------------------------------------------------------------
# TEST 9: a FAILED notification must not burn the dedupe window (codex major r3).
# ---------------------------------------------------------------------------
# Round 2 stamped the marker after the send ATTEMPT, so a Slack outage wrote a
# 24h mute and the dispatch outage stayed unreported for a day after the notifier
# recovered. The notifier here always exits non-zero, then recovers.
R7="$(build_fixture)"; : >"$R7/pinned"; NOTE5="$R7/paged.txt"
cat >"$R7/notify-broken.sh" <<'BROKEN'
#!/bin/bash
exit 1
BROKEN
chmod +x "$R7/notify-broken.sh"
PAGE_SINK="$NOTE5" KIPI_NOTIFY="$R7/notify-broken.sh" run_wrapper "$R7" "$WRAPPER" >/dev/null 2>&1
ls "$R7"/pinned-paged-* >/dev/null 2>&1 \
  && bad "T9 a failed send leaves no dedupe marker" "the window was burned by a page that never arrived" \
  || ok "T9 a failed send leaves no dedupe marker"

# Now the notifier recovers. The very next tick must page, not inherit a mute.
cp "$R3/notify.sh" "$R7/notify.sh"
PAGE_SINK="$NOTE5" KIPI_NOTIFY="$R7/notify.sh" run_wrapper "$R7" "$WRAPPER" >/dev/null 2>&1
[ -s "$NOTE5" ] \
  && ok "T9 the first tick after the notifier recovers DOES page" \
  || bad "T9 the first tick after recovery pages" "the outage stayed silent after the notifier came back"

# T9-neg: stamp unconditionally (the round-2 shape) and T9 must go red.
R2SHAPE="$R7/wrapper-r2.sh"
sed 's|^  if bash "\$NOTIFY" "\$msg" >/dev/null 2>&1; then$|  bash "$NOTIFY" "$msg" >/dev/null 2>\&1; if true; then|' \
  "$WRAPPER" > "$R2SHAPE"
chmod +x "$R2SHAPE"
grep -q 'if true; then' "$R2SHAPE" \
  || bad "T9-neg the mutant was actually applied" "the unconditional-stamp variant was not produced"
R8="$(build_fixture)"; : >"$R8/pinned"
cp "$R7/notify-broken.sh" "$R8/notify-broken.sh"
KIPI_NOTIFY="$R8/notify-broken.sh" run_wrapper "$R8" "$R2SHAPE" >/dev/null 2>&1
ls "$R8"/pinned-paged-* >/dev/null 2>&1 \
  && ok "T9-neg the round-2 shape DOES burn the window (T9 is load-bearing)" \
  || bad "T9-neg the assertion CAN fail" "the mutant behaved like the fix, so T9 proves nothing"

# ---------------------------------------------------------------------------
# TEST 10: FILL EVERY FREE REPO (ASK-4008, D29). One tick runs a pass per
# rotation repo and stops on the pass verdict. The stub answers per pass from
# FILL_MODE, as kipi-dispatch.sh's pass_verdict_write would.
# ---------------------------------------------------------------------------
# T10 counts the ROTATION passes. The capacity passes that follow them (ASK-7444)
# are pinned by test-dispatch-capacity-lanes.sh, so they are switched off here;
# left on, every count below grew by up to 8 stub passes.
export KIPI_DISPATCH_LANE_PASSES=0
build_fill_fixture() {
  local root; root="$(mktemp -d)"
  git init -q -b main "$root/upstream"
  cat >"$root/upstream/kipi-dispatch.sh" <<'STUB'
#!/bin/bash
echo "DISPATCH_RAN pass=$KIPI_DISPATCH_PASS file=${KIPI_DISPATCH_PASS_FILE:+set} reserved=${KIPI_DISPATCH_RESERVED_RUNS:-}"
v() { printf '%s\n' "$1" > "$KIPI_DISPATCH_PASS_FILE"; }
case "${FILL_MODE:-}:$KIPI_DISPATCH_PASS" in
  all:*)        v "entered=r$KIPI_DISPATCH_PASS repos=3 dispatched=ASK-$KIPI_DISPATCH_PASS" ;;
  noverdict:2)  : ;;
  noverdict:*)  v "entered=r$KIPI_DISPATCH_PASS repos=3 dispatched=" ;;
  empty:*)      v "entered= repos=3 dispatched=" ;;
  fail:*)       exit 1 ;;
  many:*)       v "entered=r$KIPI_DISPATCH_PASS repos=99 dispatched=" ;;
esac
exit 0
STUB
  git -C "$root/upstream" add -A
  git -C "$root/upstream" -c user.email=t@t -c user.name=t commit -qm init
  git clone -q "$root/upstream" "$root/main"
  echo "$root"
}
fill_runs() { printf '%s\n' "$1" | grep -c '^DISPATCH_RAN'; }

RF="$(build_fill_fixture)"
outf="$(FILL_MODE=all run_wrapper "$RF" "$WRAPPER")"
[ "$(fill_runs "$outf")" = "3" ] && grep -q 'fill: 3 pass(es) this tick' "$RF/log" \
  && ok "T10a a tick runs one pass per rotation repo (3 of 3) and logs it" \
  || bad "T10a one pass per rotation repo" "runs: $(fill_runs "$outf"); out: $(printf '%s' "$outf" | tr '\n' '|')"
grep -q 'file=set' <<<"$outf" \
  && ok "T10b each pass is handed the verdict file" \
  || bad "T10b each pass is handed the verdict file" "$(printf '%s' "$outf" | tr '\n' '|')"
[ "$(printf '%s\n' "$outf" | grep -o 'reserved=[0-9]*' | tr '\n' ' ')" = "reserved=0 reserved=1 reserved=2 " ] \
  && ok "T10g each pass is told how many runs this tick already started (0, 1, 2)" \
  || bad "T10g the reservation count" "$(printf '%s' "$outf" | tr '\n' '|')"
outf="$(FILL_MODE=noverdict run_wrapper "$RF" "$WRAPPER")"
[ "$(fill_runs "$outf")" = "2" ] \
  && ok "T10c a pass that writes no verdict (it stopped before the turn) ends the tick" \
  || bad "T10c no verdict stops the loop" "runs: $(fill_runs "$outf")"
outf="$(FILL_MODE=empty run_wrapper "$RF" "$WRAPPER")"
[ "$(fill_runs "$outf")" = "1" ] \
  && ok "T10d a pass that entered no repo (none free) ends the tick" \
  || bad "T10d an empty entered stops the loop" "runs: $(fill_runs "$outf")"
outf="$(FILL_MODE=fail run_wrapper "$RF" "$WRAPPER")"; frc=$?
FILL_MODE=fail run_wrapper "$RF" "$WRAPPER" >/dev/null 2>&1; frc=$?
[ "$(fill_runs "$outf")" = "1" ] && [ "$frc" = "1" ] \
  && ok "T10e a failed pass ends the tick and its exit code is handed on" \
  || bad "T10e a failed pass stops with its code" "runs: $(fill_runs "$outf") rc: $frc"
outf="$(FILL_MODE=many KIPI_DISPATCH_FILL_MAX=5 run_wrapper "$RF" "$WRAPPER")"
[ "$(fill_runs "$outf")" = "5" ] \
  && ok "T10f the loop never runs past KIPI_DISPATCH_FILL_MAX" \
  || bad "T10f the fill ceiling holds" "runs: $(fill_runs "$outf")"
# T10-neg: the one-pass wrapper (exec, before ASK-4008) runs once, so T10a can fail.
ONEPASS="$RF/one-pass-wrapper.sh"
python3 - "$WRAPPER" "$ONEPASS" <<'PY'
import sys, re
src = open(sys.argv[1]).read()
i = src.index("# --- FILL EVERY FREE REPO")
src = src[:i] + 'exec env KIPI_REPO="$PINNED" bash "$PINNED/kipi-dispatch.sh" "$@"\n'
open(sys.argv[2], "w").write(src)
PY
outf="$(FILL_MODE=all run_wrapper "$RF" "$ONEPASS")"
[ "$(fill_runs "$outf")" = "1" ] \
  && ok "T10-neg the one-pass wrapper runs once, so T10a is load-bearing" \
  || bad "T10-neg the mutant behaves like the fix" "runs: $(fill_runs "$outf")"

# ---------------------------------------------------------------------------
# TEST 11: A MERGE MID-TICK (ASK-7444 part b). Measured 2026-12-21: 4 ticks and 15
# passes lost in 24 h to a PR that merged while the tick ran. The stub plays a
# merge (a commit on upstream, fetched into main, so origin/main moves under the
# pinned tree) and answers stale=1 the way kipi-dispatch.sh's stale_check does
# whenever HEAD lacks origin/main commits.
#   once:   pass 2 sees one merge; the wrapper advances and runs pass 2 again.
#   always: every pass sees a new merge; the wrapper retries twice, then stops.
# ---------------------------------------------------------------------------
build_stale_fixture() {
  local root; root="$(mktemp -d)"
  git init -q -b main "$root/upstream"
  cat >"$root/upstream/kipi-dispatch.sh" <<'STUB'
#!/bin/bash
echo "DISPATCH_RAN pass=$KIPI_DISPATCH_PASS retry=${KIPI_DISPATCH_STALE_RETRY:-}"
merge() {
  date +%s%N >> "$STALE_UP/f.txt"
  git -C "$STALE_UP" -c user.email=t@t -c user.name=t commit -q -am merged
  git -C "$STALE_MAIN" fetch -q origin
}
case "${STALE_MODE:-}:$KIPI_DISPATCH_PASS" in
  once:2) [ -e "$STALE_UP/.merged" ] || { touch "$STALE_UP/.merged"; merge; } ;;
  dirty:2) [ -e "$STALE_UP/.merged" ] || { touch "$STALE_UP/.merged"; echo local >> "$KIPI_REPO/f.txt"; merge; } ;;
  always:*) merge ;;
esac
if [ "$(git -C "$KIPI_REPO" rev-list --count HEAD..origin/main)" -gt 0 ]; then
  printf 'stale=1 entered= repos=0 dispatched=\n' > "$KIPI_DISPATCH_PASS_FILE"; exit 0
fi
printf 'entered=r%s repos=3 dispatched=\n' "$KIPI_DISPATCH_PASS" > "$KIPI_DISPATCH_PASS_FILE"
STUB
  echo one > "$root/upstream/f.txt"
  git -C "$root/upstream" add -A
  git -C "$root/upstream" -c user.email=t@t -c user.name=t commit -qm init
  git clone -q "$root/upstream" "$root/main"
  echo "$root"
}
stale_run() {  # stale_run <mode> <wrapper>; a fresh fixture in RS, the output in outs
  RS="$(build_stale_fixture)"
  outs="$(STALE_MODE="$1" STALE_UP="$RS/upstream" STALE_MAIN="$RS/main" run_wrapper "$RS" "$2")"
}
stale_run once "$WRAPPER"
[ "$(fill_runs "$outs")" = "4" ] && grep -q 'running the pass again (1 of 2)' "$RS/log" \
  && [ "$(git -C "$RS/pinned" rev-parse HEAD)" = "$(git -C "$RS/upstream" rev-parse HEAD)" ] \
  && ok "T11a a merge mid-tick advances the pinned checkout and the tick goes on (3 passes, 1 re-run)" \
  || bad "T11a a merge mid-tick" "runs: $(fill_runs "$outs"); out: $(printf '%s' "$outs" | tr '\n' '|'); log: $(tr '\n' '|' < "$RS/log")"
stale_run always "$WRAPPER"
[ "$(fill_runs "$outs")" = "3" ] && grep -q 'after 2 re-advance(s); ending the tick' "$RS/log" \
  && [ "$(printf '%s\n' "$outs" | grep -o 'retry=[01]' | tr '\n' ' ')" = "retry=1 retry=1 retry=0 " ] \
  && ok "T11b at most 2 re-advances a tick, and the pass after the last one is told no retry is left (it pages)" \
  || bad "T11b the re-advance cap" "runs: $(fill_runs "$outs"); out: $(printf '%s' "$outs" | tr '\n' '|')"
# T11c (PR #1362 r1 major): a re-advance that cannot move the checkout (a dirty
# tree) must not leave the stale page suppressed: the pass is run once more, told
# no retry is left (retry=0), which is the pass that pages.
stale_run dirty "$WRAPPER"
[ "$(printf '%s\n' "$outs" | grep -o 'retry=[01]' | tr '\n' ' ')" = "retry=1 retry=1 retry=0 " ] \
  && grep -q 'could not advance (dirty or diverged); running the pass once more so it pages' "$RS/log" \
  && grep -q 'cannot advance and the pass has paged; ending the tick' "$RS/log" \
  && ok "T11c a checkout that cannot re-advance gets one more pass told no retry is left (it pages), then the tick ends" \
  || bad "T11c a failed re-advance pages" "out: $(printf '%s' "$outs" | tr '\n' '|'); log: $(tr '\n' '|' < "$RS/log")"
# Mutants: no re-advance at all (T11a must go red); a cap of 5 (T11b must go red).
python3 - "$WRAPPER" "$RF/no-readvance.sh" "$RF/cap5.sh" "$RF/silent.sh" <<'PY'
import sys
src = open(sys.argv[1]).read()
a = '  case "$verdict" in stale=1*) ;; *) return 1 ;; esac\n'
b = '[ "$stale_retries" -ge "$STALE_RETRY_MAX" ]'
assert a in src and b in src, "the STALE READVANCE lines moved; re-point T11-neg"
open(sys.argv[2], "w").write(src.replace(a, '  return 1\n', 1))
open(sys.argv[3], "w").write(src.replace(b, '[ "$stale_retries" -ge 5 ]', 1))
c = '  ADVANCE_OK=0\n  say "origin/main moved mid-tick and $PINNED could not advance (dirty or diverged); running the pass once more so it pages"\n  return 0\n'
assert c in src, "the failed re-advance lines moved; re-point T11-neg3"
open(sys.argv[4], "w").write(src.replace(c, '  say "origin/main moved mid-tick and $PINNED could not advance (dirty or diverged); running the pass once more so it pages"\n  return 1\n', 1))
PY
stale_run once "$RF/no-readvance.sh"
[ "$(fill_runs "$outs")" = "2" ] \
  && ok "T11-neg1 a wrapper with no re-advance ends the tick at the merge, so T11a is load-bearing" \
  || bad "T11-neg1 the no-re-advance mutant behaves like the fix" "runs: $(fill_runs "$outs")"
stale_run always "$RF/cap5.sh"
[ "$(fill_runs "$outs")" != "3" ] \
  && ok "T11-neg2 a cap of 5 runs $(fill_runs "$outs") passes, so T11b is load-bearing" \
  || bad "T11-neg2 the cap-5 mutant behaves like the fix" "runs: $(fill_runs "$outs")"
stale_run dirty "$RF/silent.sh"
[ "$(printf '%s\n' "$outs" | grep -o 'retry=[01]' | tr '\n' ' ')" != "retry=1 retry=1 retry=0 " ] \
  && ok "T11-neg3 a failed re-advance that just ends the tick never runs a retry=0 pass, so T11c is load-bearing" \
  || bad "T11-neg3 the silent mutant behaves like the fix" "out: $(printf '%s' "$outs" | tr '\n' '|')"

# ---------------------------------------------------------------------------
# TEST 12: THE REPOS TAKE TURNS (ASK-7470). Measured 2026-12-23, 3:58 to 4:20 PM PT:
# 4 tickets started, all 4 in one repo, while two other repos had ready tickets. The
# rotation moved its cursor only for a FREE repo, so with a run live in every repo
# each pass asked the same one. The pass below is a stub around the REAL rotation,
# cursor and repo selection, cut out of kipi-dispatch.sh.
#   q/<repo>  ready tickets there;  live  repos with a run;  lanes  free lanes
#   ends/<repo>  its runs end at once, so it is free again on the next pass
# ---------------------------------------------------------------------------
build_turn_fixture() {
  local root; root="$(build_fixture)"
  cat >"$root/upstream/kipi-dispatch.sh" <<'STUB'
#!/bin/bash
D="$TURN_DIR"; REPO=/none
say() { :; }
fleet_candidates() { local r; for r in $(cat "$D/repos"); do printf '%s\t/r/%s\t\n' "$r" "$r"; done; }
eval "$(sed -n '/^cursor_set() {/,/^}/p;/^cursor_get() {/,/^}/p;/^rotation() {/,/^}/p' "$TURN_REAL")"
CAPACITY_LANE="${KIPI_DISPATCH_CAPACITY_LANE:-0}"; lanes="$(cat "$D/lanes")"
[ "$CAPACITY_LANE" != 1 ] || [ "$lanes" -gt 0 ] || exit 0
PICKS="$(rotation)"; LIVE_REPOS="$(sed 's|^|/r/|' "$D/live")"
TARGET_NAME=""; SHARED_PATH=""; SHARED_NAME=""; SHARED_LANE=0; SLOT_TAKEN=0
eval "$(sed -n '/^while IFS=.*read -r PNAME PPATH/,/^PICKEOF$/p' "$TURN_REAL")"
[ -n "$TARGET_NAME" ] || { [ -n "$SHARED_PATH" ] && { TARGET_NAME="$SHARED_NAME"; SHARED_LANE=1; }; }
v() { printf 'entered=%s repos=%s dispatched=%s pid=\n' "$TARGET_NAME" "$(grep -c . "$D/repos")" "$1" > "$KIPI_DISPATCH_PASS_FILE"; }
[ -n "$TARGET_NAME" ] || { v ""; exit 0; }
eval "$(grep -E '^\[ "\$SLOT_TAKEN" .*cursor_set "\$TARGET_NAME"' "$TURN_REAL")"
echo "$TARGET_NAME" >> "$D/asked"
n="$(cat "$D/q/$TARGET_NAME")"
[ "$n" -gt 0 ] || { v ""; exit 0; }
echo $((n - 1)) > "$D/q/$TARGET_NAME"
[ "$CAPACITY_LANE" != 1 ] || echo $((lanes - 1)) > "$D/lanes"
[ -e "$D/ends/$TARGET_NAME" ] || echo "$TARGET_NAME" >> "$D/live"
echo "$TARGET_NAME" >> "$D/started"
v "ASK-$(grep -c . "$D/started")"
STUB
  git -C "$root/upstream" add -A
  git -C "$root/upstream" -c user.email=t@t -c user.name=t commit -qm turns
  git -C "$root/main" pull -q
  mkdir -p "$root/t/q" "$root/t/ends"; : > "$root/t/live"; : > "$root/t/asked"; : > "$root/t/started"
  echo "$root"
}
turn_set() {  # turn_set <root> <lanes> <repo:ready:busy|free|ends>...
  local root="$1" row r n st; echo "$2" > "$root/t/lanes"; shift 2
  for row in "$@"; do
    IFS=: read -r r n st <<<"$row"
    echo "$r" >> "$root/t/repos"; echo "$n" > "$root/t/q/$r"
    case "$st" in busy) echo "$r" >> "$root/t/live" ;; ends) : > "$root/t/ends/$r" ;; esac
  done
}
turn_tick() {  # turn_tick <root> <wrapper>; T10 switched the capacity passes off, this needs them
  KIPI_DISPATCH_LANE_PASSES=64 TURN_DIR="$1/t" TURN_REAL="${TURN_FROM:-$ROOT/kipi-dispatch.sh}" KIPI_DISPATCH_CURSOR="$1/t/${TURN_CURSOR:-cursor}" \
    run_wrapper "$1" "$2" >/dev/null
}
seq_of() { tr '\n' ' ' < "$1/t/$2"; }

# Each case prints one line, so the same case runs against the fix and a break of it.
turns_alternate() {  # two busy repos with work and 4 free lanes, then a second tick with 1
  local r; r="$(build_turn_fixture)"
  turn_set "$r" 4 a:9:busy b:9:busy
  turn_tick "$r" "$1"; echo 1 > "$r/t/lanes"; echo / >> "$r/t/started"; turn_tick "$r" "$1"
  seq_of "$r" started; rm -rf "$r"
}
turns_empty() {  # b is the one free repo and has nothing; a and c have work, 4 free lanes
  local r; r="$(build_turn_fixture)"
  turn_set "$r" 4 a:9:busy b:0:free c:9:busy
  turn_tick "$r" "$1"
  printf '%s| b asked %s, lanes left %s' "$(seq_of "$r" started)" "$(grep -c '^b$' "$r/t/asked")" "$(cat "$r/t/lanes")"
  rm -rf "$r"
}
turns_ends() {  # every run in a ends at once, so a is always the free repo
  local r; r="$(build_turn_fixture)"
  turn_set "$r" 4 a:9:ends b:9:busy c:9:busy
  turn_tick "$r" "$1"; seq_of "$r" started; rm -rf "$r"
}
turns_uneven() {  # how many uneven lines the log has when every run in a ends at once
  local r; r="$(build_turn_fixture)"
  turn_set "$r" 4 a:9:ends b:9:busy c:9:busy
  turn_tick "$r" "$1"   # python, as the class reads it: GNU grep -E has no \d and counts 0
  python3 -c 'import re,sys; print(sum(bool(re.search(sys.argv[1], l)) for l in open(sys.argv[2])))' "$UNEVEN_RE" "$r/log"
  rm -rf "$r"
}
turns_state() {  # turns_state <wrapper> <missing|garbage|folder|unwritable>: first start and count
  local r TURN_CURSOR=""; r="$(build_turn_fixture)"
  turn_set "$r" 2 a:9:busy b:9:busy
  case "$2" in garbage) printf 'no such repo\n\001' > "$r/t/cursor" ;; folder) mkdir "$r/t/cursor" ;;
    unwritable) TURN_CURSOR=lanes/cursor ;; esac   # lanes is a file, so nothing can be written there
  turn_tick "$r" "$1"
  printf '%s %s' "$(head -1 "$r/t/started")" "$(grep -c . "$r/t/started")"; rm -rf "$r"
}
WANT_ALT="a b a b a b / a b a "
WANT_EMPTY="c a c a | b asked 2, lanes left 0"
WANT_ENDS="a a b c a b "
got="$(turns_alternate "$WRAPPER")"
[ "$got" = "$WANT_ALT" ] && ok "T12a two repos with work alternate, and the next tick goes on after the last start: $got" \
  || bad "T12a the repos take turns" "started: [$got] want [$WANT_ALT]"
got="$(turns_empty "$WRAPPER")"
[ "$got" = "$WANT_EMPTY" ] && ok "T12b a repo with nothing to start gives its turn away and no lane is lost: $got" \
  || bad "T12b an empty repo costs no lane" "started: [$got] want [$WANT_EMPTY]"
got="$(turns_ends "$WRAPPER")"
[ "$got" = "$WANT_ENDS" ] && ok "T12c a repo whose runs end at once waits until the others had a turn: $got" \
  || bad "T12c a free repo does not take every turn" "started: [$got] want [$WANT_ENDS]"
# T12e the symptom line of problem class C23, matched with the ledger's own pattern.
UNEVEN_RE="$(python3 -c 'import json,sys
print(next(c for c in json.load(open(sys.argv[1]))["classes"] if c["id"]=="C23")["symptom"][0]["re"])' "$ROOT/q-system/.q-system/problem-classes.json")"
got="$(turns_uneven "$WRAPPER")"
[ -n "$UNEVEN_RE" ] && [ "$got" = 0 ] && ok "T12e even turns print no uneven line" || bad "T12e even turns print no uneven line" "[$got]"
for st in missing garbage folder unwritable; do
  got="$(turns_state "$WRAPPER" "$st")"
  [ "$got" = "a 4" ] && ok "T12d turn state $st: it starts from the first repo and fills every lane" \
    || bad "T12d turn state $st" "first and count: [$got] want [a 4]"
done
# One break per decision. Each must turn its case red, or that case proves nothing.
python3 - "$WRAPPER" "$RF" "$ROOT/kipi-dispatch.sh" <<'PY'
import sys
src, disp = open(sys.argv[1]).read(), open(sys.argv[3]).read()
line = '[ "$SLOT_TAKEN" = "1" ] || cursor_set "$TARGET_NAME"\n'
assert disp.count(line) == 1, "the dispatcher's cursor line moved; re-point T12-neg"
# no-cursor is the line as it was before ASK-7470.
for name, new in {
    "no-cursor": line.replace('|| c', '|| [ "$SHARED_LANE" = "1" ] || [ "${CAPACITY_LANE:-0}" = "1" ] || c'),
    "write-stops": line.replace('NAME"\n', 'NAME" || exit 0\n'),
}.items():
    open(f"{sys.argv[2]}/dispatch-{name}.sh", "w").write(disp.replace(line, new, 1))
breaks = {
    "no-wait": ('"$skip_repos${had_turn:+ $had_turn}"', '"$skip_repos"'),
    "no-round": ('      [ -n "$had_turn" ] || break\n', '      break\n'),
    "ask-again": ('  [ "$asked_before" = "0" ] || break\n', ''),
}
for name, (a, b) in breaks.items():
    assert src.count(a) == 1, f"the line for the break {name} moved; re-point T12-neg"
    open(f"{sys.argv[2]}/turn-{name}.sh", "w").write(src.replace(a, b, 1))
PY
turn_neg() {  # turn_neg <break> <case it must turn red> <what the fix gives> <what the break gives>
  [ -n "$4" ] && [ "$4" != "$3" ] && ok "T12-neg $1: $2 goes red: $4" \
    || bad "T12-neg $1 behaves like the fix" "[$4]"
}
turn_neg no-cursor T12a "$WANT_ALT" "$(TURN_FROM="$RF/dispatch-no-cursor.sh"; turns_alternate "$WRAPPER")"
turn_neg no-wait T12c "$WANT_ENDS" "$(turns_ends "$RF/turn-no-wait.sh")"
turn_neg no-wait T12e 0 "$(turns_uneven "$RF/turn-no-wait.sh")"
turn_neg no-round T12a "$WANT_ALT" "$(turns_alternate "$RF/turn-no-round.sh")"
turn_neg ask-again T12b "$WANT_EMPTY" "$(turns_empty "$RF/turn-ask-again.sh")"
turn_neg write-stops "T12d unwritable" "a 4" "$(TURN_FROM="$RF/dispatch-write-stops.sh"; turns_state "$WRAPPER" unwritable)"

# ---------------------------------------------------------------------------
# TEST 13: ONE TICKET THAT DOES NOT START LEAVES ITS REPO IN THE TICK (ASK-7444). The replay
# of 2026-12-24T15:32Z: the pick offered ASK-7444, the branch guard refused it, the verdict said
# "entered" alone, and the tick ended with 10 lanes free and 120 ready tickets. The pass is a stub
# around the REAL verdict writer and every REAL exit between the pick and the launch.
#   q/<repo>  its ready tickets in order;  why/<ticket>  what stops it: live branch red review
# ---------------------------------------------------------------------------
build_refusal_fixture() {
  local root; root="$(build_fixture)"
  cat >"$root/upstream/kipi-dispatch.sh" <<'STUB'
#!/bin/bash
D="$TURN_DIR"; LOG=/dev/null; REPO=/none; TARGET_PATH=/none; REDRIVE=r; REVIEW_REDRIVE=v
say() { echo "$*" >> "$D/said"; }
eval "$(sed -n '/^PASS_ENTERED=""; /,/^turn_lock() {/p' "$TURN_REAL" | sed '$d')"
[ "${KIPI_DISPATCH_CAPACITY_LANE:-0}" != 1 ] || [ "$(cat "$D/lanes")" -gt 0 ] || exit 0
trap pass_verdict_write EXIT
PASS_REPOS="$(grep -c . "$D/repos")"
for r in $(cat "$D/repos"); do   # the cursor's order: the repo asked last goes to the end
  case " ${KIPI_DISPATCH_LANE_SKIP_REPOS:-} " in *" $r "*) ;; *) PASS_ENTERED="$r"; break ;; esac
done
[ -n "$PASS_ENTERED" ] || exit 0
{ grep -vx "$PASS_ENTERED" "$D/repos"; echo "$PASS_ENTERED"; } > "$D/repos.new"; mv "$D/repos.new" "$D/repos"
NEXT=""
for t in $(cat "$D/q/$PASS_ENTERED"); do
  case " ${KIPI_DISPATCH_LANE_SKIP_ISSUES:-} " in *" $t "*) ;; *) NEXT="$t"; break ;; esac
done
[ -n "$NEXT" ] || exit 0
echo "$NEXT" >> "$D/asked"
why="$(cat "$D/why/$NEXT" 2>/dev/null)"
REDRIVE_NEXT=""; REDRIVE_SIG=""; REDRIVE_SHA=s; REVIEW_NEXT=""; REVIEW_ACTION=""; REVIEW_PR=1; REVIEW_SHA=s
case "$why" in red*) REDRIVE_NEXT="$NEXT"; REDRIVE_SIG=x ;; review*) REVIEW_NEXT="$NEXT"; REVIEW_ACTION=rework ;; esac
ps() { [ "$why" != live ] || echo "bash converge.sh --issue $NEXT"; }
python3() { echo "$*" >> "$D/spent"; [ "$why" != red ] && [ "$why" != review ]; }   # mark-dispatched: another run has the attempt
branch_guard() { case "$why" in *branch) return 1 ;; esac; }
branch_refused_record() { :; }
eval "$(sed -n '/^PS_SNAPSHOT=/,/^fi$/p;/^if ! branch_guard; then/,/^fi$/p' "$TURN_REAL")"
eval "$(sed -n '/^if \[ -n "\$REDRIVE_SIG" \] && /,/^fi$/p;/^if \[ -n "\$REVIEW_ACTION" \] && \[ "\$NEXT" = "\$REVIEW_NEXT" \]; then/,/^fi$/p' "$TURN_REAL")"
[ "${KIPI_DISPATCH_CAPACITY_LANE:-0}" != 1 ] || echo $(($(cat "$D/lanes") - 1)) > "$D/lanes"
PASS_DISPATCHED="$NEXT"; echo "$NEXT" >> "$D/started"
STUB
  git -C "$root/upstream" add -A
  git -C "$root/upstream" -c user.email=t@t -c user.name=t commit -qm refusals
  git -C "$root/main" pull -q
  mkdir -p "$root/t/q" "$root/t/why"; : > "$root/t/started"; : > "$root/t/asked"; : > "$root/t/said"
  echo "$root"
}
refusal_tick() {  # refusal_tick <wrapper> <what stops the first ticket>: what started, and the lanes left
  local r; r="$(build_refusal_fixture)"
  printf 'k\na\nb\n' > "$r/t/repos"; echo 3 > "$r/t/lanes"; : > "$r/t/q/a"; : > "$r/t/q/b"
  echo "ASK-7444 ASK-11 ASK-12 ASK-13 ASK-14" > "$r/t/q/k"; echo "$2" > "$r/t/why/ASK-7444"
  turn_tick "$r" "$1"
  printf '%s| lanes left %s, ASK-7444 asked %s' "$(seq_of "$r" started)" "$(cat "$r/t/lanes")" \
    "$(grep -cx ASK-7444 "$r/t/asked")"
  [ -z "${SPENT_LOG:-}" ] || cat "$r/t/spent" > "$SPENT_LOG" 2>/dev/null
  rm -rf "$r"
}
refusal_flood() {  # every one of 40 tickets in k is refused, and a has two that start
  local r n; r="$(build_refusal_fixture)"
  printf 'k\na\n' > "$r/t/repos"; echo 3 > "$r/t/lanes"; echo "ASK-501 ASK-502" > "$r/t/q/a"
  for n in $(seq 101 140); do echo branch > "$r/t/why/ASK-$n"; printf 'ASK-%s ' "$n"; done > "$r/t/q/k"
  turn_tick "$r" "$1"
  n="$(grep -c '^ASK-1' "$r/t/asked")"
  [ "$n" -le 20 ] && n="20 at most" ; printf '%s| k asked %s' "$(seq_of "$r" started)" "$n"; rm -rf "$r"
}
WANT_REF="ASK-11 ASK-12 ASK-13 | lanes left 0, ASK-7444 asked 1"
for why in branch live red review; do
  got="$(refusal_tick "$WRAPPER" "$why")"
  [ "$got" = "$WANT_REF" ] && ok "T13a a first ticket that does not start ($why) leaves its repo in the tick: $got" \
    || bad "T13a $why" "[$got] want [$WANT_REF]"
done
# A REPAIR THAT ITS BRANCH REFUSES (ASK-7444). On 2026-12-24 at 9:19 AM PT the red-CI redrive offered
# ASK-6847, its branch was refused, and the tick ended with 6 lanes free and 7 red PRs waiting. So the
# same exit is asked with a ticket that a redrive offered, and that attempt is spent once.
spent_tick() {  # spent_tick <dispatcher> <shape>: refusal_tick, and the attempts it spent
  local log="$RF/spent.$2"; : > "$log"
  printf '%s, spent: %s' "$(TURN_FROM="$1"; SPENT_LOG="$log"; refusal_tick "$WRAPPER" "$2")" \
    "$(grep -o '^[rv] mark-dispatched --issue ASK-7444' "$log" | sort | uniq -c | tr -s ' ' | tr '\n' ';')"
}
WANT_SPENT_red="$WANT_REF, spent:  1 r mark-dispatched --issue ASK-7444;"
WANT_SPENT_review="$WANT_REF, spent:  1 v mark-dispatched --issue ASK-7444;"
for why in red review; do
  want="WANT_SPENT_$why"; got="$(spent_tick "$ROOT/kipi-dispatch.sh" "$why-branch")"
  [ "$got" = "${!want}" ] && ok "T13c a $why redrive whose branch is refused leaves its repo in the tick, its attempt spent once" \
    || bad "T13c $why" "[$got] want [${!want}]"
done
WANT_FLOOD="ASK-501 ASK-502 | k asked 20 at most"
got="$(refusal_flood "$WRAPPER")"
[ "$got" = "$WANT_FLOOD" ] && ok "T13b 40 refused tickets end after FILL_MAX, and the other repo gets its turns: $got" \
  || bad "T13b refusals are bounded" "[$got] want [$WANT_FLOOD]"
python3 - "$WRAPPER" "$RF" "$ROOT/kipi-dispatch.sh" <<'PY'
import re
import sys
src, disp = open(sys.argv[1]).read(), open(sys.argv[3]).read()
word = r"\n *ticket_not_started\n"
assert len(re.findall(word, disp)) == 4, "the exits that name one ticket changed; re-point T13"
at = [m.span() for m in re.finditer(word, disp)]
for name, (a, b) in zip(("live", "branch", "red", "review"), at):   # one exit goes silent again
    open(f"{sys.argv[2]}/dispatch-mute-{name}.sh", "w").write(disp[:a] + "\n" + disp[b:])
line = '    *" ask_on=1"*)  # one ticket did not start'
assert src.count(line) == 1, "the rotation's ask_on line moved; re-point T13-neg"
open(f"{sys.argv[2]}/turn-deaf.sh", "w").write(src.replace(line, '    *" never=1"*)  #'))
PY
for why in live branch red review; do
  turn_neg "mute-$why" "T13a $why" "$WANT_REF" "$(TURN_FROM="$RF/dispatch-mute-$why.sh"; refusal_tick "$WRAPPER" "$why")"
done
python3 - "$RF" "$ROOT/kipi-dispatch.sh" <<'PY'
import re
import sys
disp = open(sys.argv[2]).read()
a, b = re.search(r"^if ! branch_guard; then\n(  if .*?^  fi\n)", disp, re.S | re.M).span(1)
assert disp[a:b].count("mark-dispatched") == 2, "the refused branch spends attempts elsewhere; re-point T13c-neg"
open(f"{sys.argv[1]}/dispatch-unspent.sh", "w").write(disp[:a] + disp[b:])
PY
for why in red review; do
  want="WANT_SPENT_$why"
  turn_neg "mute-branch" "T13c $why" "${!want}" "$(spent_tick "$RF/dispatch-mute-branch.sh" "$why-branch")"
  turn_neg "unspent" "T13c $why" "${!want}" "$(spent_tick "$RF/dispatch-unspent.sh" "$why-branch")"
done
turn_neg deaf "T13a branch" "$WANT_REF" "$(refusal_tick "$RF/turn-deaf.sh" branch)"

[ "$fails" -eq 0 ] && { echo "PASS: dispatch-pinned"; exit 0; }
echo "FAIL: $fails check(s)"; exit 1
