#!/usr/bin/env bash
# ASK-7444: the dispatcher adds runs to a busy repo while linear-lanes.sh says the
# machine has a lane left. Founder, 2026-12-19: concurrency "as long as the CPU
# doesn't get overly worked".
#
# THIS TEST READS THE SHIPPED CODE, IT DOES NOT RESTATE IT. Three real pieces run:
#   - linear-lanes.sh --capacity, the one lane formula, fed by its own KIPI_LANE_*
#     seams (free 7.2 GB over a 6 GB floor = 3 lanes; load 2.0 per core = 0);
#   - the CAPACITY-LANE block cut out of kipi-dispatch.sh (the gate and the pick
#     exclusion), sourced;
#   - the CAPACITY FILL block cut out of kipi-dispatch-pinned.sh (the loop that
#     reads each pass verdict), sourced.
# Stubbed: the worker's pick (a fixed ready queue, honouring the exclusion list),
# the launch (a line appended to a fake live list), and the selection of the busy
# repo. A missing marker is a FATAL, never a silent green: the code moved.
#
# Cases:
#   1 capacity 3, one live run: 2 more start, on 2 different tickets, not the live one
#   2 capacity 0, one live run: none start
#   3 a refused ticket is skipped and the next one starts
#   4 linear-lanes.sh --capacity prints the lane count and starts nothing
#   5 the real selection: free repo first, then the busy one as a parallel lane
#   6 a repo with 0 live and ready tickets gets 2 runs at capacity 2 (ASK-7470)
#   7 a free repo the rotation found empty this tick is not re-entered
#   8 a ticket dispatched this tick is not dispatched again in it, even after its
#     run ended (ASK-7472)
#   11 parallel-gate refusals cost no lane and the fill moves to the next repo
#      (ASK-7444 part c)
#   N1 a gate that ignores capacity starts runs at capacity 0, and case 2 catches it
#   N2 an exclusion that ignores live issues re-picks the live ticket, and case 1 catches it
#   N3 a selection that enters only busy repos (the #1295 shape) starts nothing in a
#      free repo, and case 6 catches it
#   N6 a refusal that costs its lane, N7 a refusal that keeps its repo: case 11
#
# REF HATCH: KIPI_DISPATCH_UNDER_TEST / KIPI_PINNED_UNDER_TEST point at other copies,
# so the pre-fix scripts can be watched to FAIL.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
DISPATCH="${KIPI_DISPATCH_UNDER_TEST:-$ROOT/kipi-dispatch.sh}"
PINNED_SH="${KIPI_PINNED_UNDER_TEST:-$ROOT/kipi-dispatch-pinned.sh}"
LANES="$ROOT/q-system/.q-system/scripts/linear-lanes.sh"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/cap-lanes.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
export KIPI_NOTIFY=/usr/bin/true
export KIPI_LANE_LOG_DIR="$WORK/lanes-log"

cut_block() {  # cut_block <file> <begin regex> <end regex> <out>
  sed -n "/$2/,/$3/p" "$1" > "$4"
  [ -s "$4" ] || { echo "FATAL: no block $2 in $1 (the code moved; re-point this test)"; exit 1; }
}

make_blocks() {  # make_blocks <dispatch file> <pinned file>
  cut_block "$1" '^# --- CAPACITY-LANE:BEGIN' '^# --- CAPACITY-LANE:END ---$' "$WORK/dblock.sh"
  cut_block "$2" '^# --- CAPACITY FILL:BEGIN' '^# --- CAPACITY FILL:END ---$' "$WORK/pblock.sh"
  # The fill loop calls stale_readvance (ASK-7444 part b); cut it too, so the loop
  # runs the shipped helper and not a "command not found".
  cut_block "$2" '^# --- STALE READVANCE:BEGIN' '^# --- STALE READVANCE:END ---$' "$WORK/sblock.sh"
  # The REAL repo selection (PR #1295 review r1: a stubbed selection proved nothing
  # about which repo a capacity pass enters). The loop and the parallel-lane fallback.
  cut_block "$1" '^LIVE_REPOS="\$(live_repos)"$' '^# --- END REPO SELECTION ---$' "$WORK/sel.sh"
  cut_block "$1" '^SHARED_LANE=0$' '^fi$' "$WORK/fallback.sh"
  for sym in capacity_lanes_free capacity_lane_gate capacity_pick_exclude; do
    grep -q "^$sym()" "$WORK/dblock.sh" || { echo "FATAL: $sym missing from the CAPACITY-LANE block"; exit 1; }
  done
  for sym in run_capacity_pass capacity_fill; do
    grep -q "^$sym()" "$WORK/pblock.sh" || { echo "FATAL: $sym missing from the CAPACITY FILL block"; exit 1; }
  done
  grep -q 'KIPI_DISPATCH_LANE_SKIP_REPOS' "$WORK/sel.sh" && grep -q 'SHARED_LANE=1' "$WORK/fallback.sh" \
    || { echo "FATAL: the selection loop or its fallback moved; re-point this test"; exit 1; }
}

# One dispatcher capacity pass over ONE repo, kipi-system: the real gate, the real
# selection and the real exclusion. Stubbed: the pick (QUEUE in order, minus the
# exclusion) and the launch (a line in live.txt, which also makes the repo busy).
QUEUE="ASK-1 ASK-2 ASK-3 ASK-4 ASK-5"
fake_pass() {  # fake_pass <skip repos> <skip issues>
  (
    export KIPI_DISPATCH_CAPACITY_LANE=1 KIPI_DISPATCH_LANE_SKIP_ISSUES="$2" KIPI_DISPATCH_LANE_SKIP_REPOS="$1"
    REPO="$ROOT"; LOG="$WORK/dispatch.log"
    say() { printf '%s\n' "$*" >> "$LOG"; }
    live_issues_in() { paste -sd, "$WORK/live.txt"; }
    live_repos() { [ -s "$WORK/live.txt" ] && echo "$WORK/kipi-system"; return 0; }
    PASS_ENTERED=""; PASS_DISPATCHED=""; PASS_PID=""; PASS_REFUSED=""
    verdict() { printf 'entered=%s repos=1 dispatched=%s pid=%s refused=%s\n' \
                  "$PASS_ENTERED" "$PASS_DISPATCHED" "$PASS_PID" "$PASS_REFUSED" > "$PASS_FILE"; }
    # shellcheck disable=SC1091
    . "$WORK/dblock.sh"
    LIVE="$(grep -c . "$WORK/live.txt")"
    capacity_lane_gate || exit 0                     # no verdict: the loop stops
    PICKS="$(printf 'kipi-system\t%s\n' "$WORK/kipi-system")"
    TARGET_NAME=""; TARGET_PATH=""
    # shellcheck disable=SC1091
    . "$WORK/sel.sh"; . "$WORK/fallback.sh"
    [ -n "$TARGET_NAME" ] || { verdict; exit 0; }    # no repo to enter: the loop stops
    PASS_ENTERED="$TARGET_NAME"
    excl=" $(capacity_pick_exclude "") "
    for id in $QUEUE; do
      case "$excl" in *" $id "*) continue ;; esac
      case " ${REFUSE:-} " in *" $id "*) PASS_REFUSED="$id"; verdict; exit 0 ;; esac
      # FAST_EXIT=1: the run ends at once, so the ticket is ready again and not live.
      [ "${FAST_EXIT:-0}" = "1" ] || echo "$id" >> "$WORK/live.txt"
      echo "$id" >> "$WORK/started.txt"
      PASS_DISPATCHED="$id"; PASS_PID="$$"; verdict; exit 0
    done
    verdict                                          # nothing else ready here
  )
}

scenario() {  # scenario <free gb> <load per core> [live issues]; default one live run (ASK-1)
  : > "$WORK/live.txt"
  for id in ${3-ASK-1}; do echo "$id" >> "$WORK/live.txt"; done
  : > "$WORK/started.txt"; : > "$WORK/dispatch.log"
  (
    export KIPI_LANE_FREE_GB="$1" KIPI_LANE_FLOOR_GB=6 KIPI_LANE_LOAD_PER_CORE="$2" KIPI_LANE_MEM_GB=8
    PINNED="$WORK"; PASS_FILE="$WORK/pass.verdict"; LOG="$WORK/dispatch.log"
    started=0; started_pids=""; rc=0; ROT_SKIP="${ROT_SKIP:-}"; ROT_DISPATCHED="${ROT_DISPATCHED:-}"
    say() { printf '%s\n' "$*" >> "$LOG"; }
    # shellcheck disable=SC1091
    . "$WORK/sblock.sh"; . "$WORK/pblock.sh"
    run_capacity_pass() { fake_pass "$1" "$2"; }
    capacity_fill
  )
  paste -sd' ' "$WORK/started.txt"
}

echo "== capacity lanes (dispatch: $DISPATCH, pinned: $PINNED_SH)"
make_blocks "$DISPATCH" "$PINNED_SH"

out="$(scenario 7.2 0.1)"
[ "$out" = "ASK-2 ASK-3" ] \
  && ok "1 capacity 3 with one live run starts 2 more, on 2 different tickets, not the live one" \
  || bad "1 capacity 3 with one live run" "started: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log")"

out="$(scenario 7.2 2.0)"
[ -z "$out" ] \
  && ok "2 capacity 0 starts none" \
  || bad "2 capacity 0 starts none" "started: [$out]"

# Since ASK-7444 part c a refusal leaves its REPO out for the tick, so with one repo
# nothing more starts there (case 11 shows the fill moving on to the next repo).
out="$(REFUSE="ASK-2" scenario 7.2 0.1)"
[ -z "$out" ] && grep -q '1 parallel-gate refusal(s) not counted' "$WORK/dispatch.log" \
  && ok "3 a repo whose ticket the parallel gate refused gets nothing more this tick" \
  || bad "3 a refused ticket's repo is left out" "started: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log")"

mkdir -p "$WORK/hold"; echo held > "$WORK/hold/.kipi-no-dispatch"
cap3="$(KIPI_LANE_FREE_GB=7.2 KIPI_LANE_FLOOR_GB=6 KIPI_LANE_LOAD_PER_CORE=0.1 KIPI_LANE_MEM_GB=8 \
        KIPI_LANE_WORKER=/usr/bin/false bash "$LANES" --capacity --repo "$WORK/hold")"
cap0="$(KIPI_LANE_FREE_GB=7.2 KIPI_LANE_FLOOR_GB=6 KIPI_LANE_LOAD_PER_CORE=2.0 KIPI_LANE_MEM_GB=8 \
        bash "$LANES" --capacity)"
[ "$cap3" = "3" ] && [ "$cap0" = "0" ] \
  && ok "4 linear-lanes.sh --capacity prints the lane count (3, 0) and starts nothing" \
  || bad "4 linear-lanes.sh --capacity" "got [$cap3] and [$cap0]"

# Case 5: the real selection over two repos, alpha free and kipi-system busy.
select_repo() {  # select_repo <capacity lane 0|1> <skip repos>
  PICKS="$(printf 'alpha\t/repos/alpha\nkipi-system\t/repos/ks\n')" \
  CAPACITY_LANE="$1" KIPI_DISPATCH_LANE_SKIP_REPOS="$2" bash -c '
    set -uo pipefail
    say() { :; }
    live_repos() { echo /repos/ks; }
    TARGET_NAME=""; TARGET_PATH=""
    . "$0"; . "$1"
    echo "TARGET=$TARGET_NAME SHARED_LANE=$SHARED_LANE"
  ' "$WORK/sel.sh" "$WORK/fallback.sh"
}
s_cap="$(select_repo 1 "")"; s_free_done="$(select_repo 1 alpha)"
s_both="$(select_repo 1 "alpha kipi-system")"; s_rot="$(select_repo 0 "")"
[ "$s_cap" = "TARGET=alpha SHARED_LANE=0" ] && [ "$s_free_done" = "TARGET=kipi-system SHARED_LANE=1" ] \
  && [ "$s_both" = "TARGET= SHARED_LANE=0" ] && [ "$s_rot" = "TARGET=alpha SHARED_LANE=0" ] \
  && ok "5 the real selection: a capacity pass takes a free repo first, then the busy one as a parallel lane, skips both once done; the rotation is unchanged" \
  || bad "5 the real selection" "capacity: [$s_cap]; alpha done: [$s_free_done]; both done: [$s_both]; rotation: [$s_rot]"

# Case 6 (ASK-7470): a repo with NO live run and ready tickets. Measured 2026-12-20:
# kipi-system's run ended mid-tick, the capacity passes only entered busy repos,
# and 25 ready tickets got nothing.
out="$(scenario 6.9 0.1 "")"
[ "$out" = "ASK-1 ASK-2" ] \
  && ok "6 a repo with 0 live and ready tickets gets 2 runs at capacity 2, on 2 different tickets" \
  || bad "6 a free repo with ready tickets at capacity 2" "started: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log")"

# Case 7: a repo the rotation already entered this tick and found nothing in is not
# entered again (kipi-dispatch-pinned.sh hands that list over as ROT_SKIP).
out="$(ROT_SKIP=kipi-system scenario 6.9 0.1 "")"
[ -z "$out" ] \
  && ok "7 a free repo the rotation found empty this tick is not re-entered" \
  || bad "7 the rotation's empty repos are skipped" "started: [$out]"

# Case 8 (ASK-7472). Measured 2026-12-20: the rotation dispatched ASK-7413 at
# 07:08, its run ended, and a capacity pass dispatched it again at 07:12:48: two
# daily-budget slots in one tick. Here every run ends at once (FAST_EXIT) and the
# rotation already dispatched ASK-1.
out="$(FAST_EXIT=1 ROT_DISPATCHED=ASK-1 scenario 6.9 0.1 "")"
[ "$out" = "ASK-2 ASK-3 ASK-4 ASK-5" ] \
  && ok "8 a ticket dispatched this tick (by the rotation or a capacity pass) is not dispatched again in it" \
  || bad "8 one dispatch per ticket per tick" "started: [$out]"

# Case 11 (ASK-7444 part c). Measured 2026-12-21: 10 ticks ended with the 8 passes
# used and up to 27 lanes free, 45 of 80 passes parallel-gate refusals. Three repos
# in rotation order: r1 and r2 refuse every ticket, r3 starts whatever it is offered.
# LANE_PASSES=2. The REAL capacity_fill runs; run_capacity_pass is the stub.
refusal_fill() {  # refusal_fill <pinned block file>; prints the runs started and the pass labels
  : > "$WORK/started.txt"; : > "$WORK/labels.txt"; : > "$WORK/dispatch.log"
  (
    PINNED="$WORK"; PASS_FILE="$WORK/pass.verdict"; LOG="$WORK/dispatch.log"
    started=0; started_pids=""; rc=0; ROT_SKIP=""; ROT_DISPATCHED=""
    say() { printf '%s\n' "$*" >> "$LOG"; }
    # shellcheck disable=SC1091
    . "$WORK/sblock.sh"; . "$1"
    LANE_PASSES=2
    run_capacity_pass() {
      echo "${pass_label:-$lane}" >> "$WORK/labels.txt"
      local r n
      for r in r1 r2 r3; do case " $1 " in *" $r "*) continue ;; esac; break; done
      case " $1 " in *" $r "*) : > "$PASS_FILE"; return 0 ;; esac   # every repo done
      n="$r-t$(grep -c . "$WORK/labels.txt")"
      if [ "$r" = "r3" ]; then
        echo "$n" >> "$WORK/started.txt"
        printf 'entered=%s repos=3 dispatched=ASK-%s pid=1\n' "$r" "$(grep -c . "$WORK/labels.txt")" > "$PASS_FILE"
      else
        printf 'entered=%s repos=3 dispatched= pid= refused=ASK-9%s\n' "$r" "$(grep -c . "$WORK/labels.txt")" > "$PASS_FILE"
      fi
    }
    capacity_fill
  )
  printf '%s|%s' "$(paste -sd' ' "$WORK/started.txt")" "$(paste -sd' ' "$WORK/labels.txt")"
}
out="$(refusal_fill "$WORK/pblock.sh")"
[ "$out" = "r3-t3 r3-t4|1 2 3 4" ] \
  && ok "11 two refusals cost no lane and the fill moves to the next repo: r3 gets both lanes (labels distinct)" \
  || bad "11 parallel-gate refusals and LANE_PASSES" "started|labels: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log")"

# --- negative self-tests: each mutant must make a case above go red ----------
echo "== mutants"
sed 's/if \[ "\$LANES_FREE" -gt 0 \]; then/if true; then/' "$DISPATCH" > "$WORK/mut-gate.sh"
if cmp -s "$DISPATCH" "$WORK/mut-gate.sh"; then
  bad "N1 the capacity mutant could not be made (the gate line moved)"
else
  make_blocks "$WORK/mut-gate.sh" "$PINNED_SH"
  out="$(scenario 7.2 2.0)"
  [ -n "$out" ] \
    && ok "N1 a gate that ignores capacity starts runs at capacity 0 ($out), so case 2 is load-bearing" \
    || bad "N1 the capacity mutant behaves like the fix" "started: [$out]"
fi

sed 's/extra="\$(live_issues_in "\$TARGET_PATH" | tr .,. . .) /extra="/' "$DISPATCH" > "$WORK/mut-excl.sh"
if cmp -s "$DISPATCH" "$WORK/mut-excl.sh"; then
  bad "N2 the exclusion mutant could not be made (the exclusion line moved)"
else
  make_blocks "$WORK/mut-excl.sh" "$PINNED_SH"
  out="$(scenario 7.2 0.1)"
  case " $out " in
    *" ASK-1 "*) ok "N2 an exclusion that ignores live issues re-picks the live ASK-1 ($out), so case 1 is load-bearing" ;;
    *) bad "N2 the exclusion mutant behaves like the fix" "started: [$out]" ;;
  esac
fi

# N3: the #1295 shape, a capacity pass that enters only busy repos.
python3 - "$DISPATCH" "$WORK/mut-busy.sh" <<'MUT'
import sys
s = open(sys.argv[1]).read()
anchor = '    case " ${KIPI_DISPATCH_LANE_SKIP_REPOS:-} " in *" $PNAME "*) continue ;; esac\n'
busy = ('    if [ -z "$LIVE_REPOS" ] || ! printf \'%s\\n\' "$LIVE_REPOS" | grep -qxF -- "$PPATH"; then\n'
        '      continue\n    fi\n')
open(sys.argv[2], "w").write(s.replace(anchor, anchor + busy, 1) if anchor in s else s)
MUT
if cmp -s "$DISPATCH" "$WORK/mut-busy.sh"; then
  bad "N3 the busy-only mutant could not be made (the skip line moved)"
else
  make_blocks "$WORK/mut-busy.sh" "$PINNED_SH"
  out="$(scenario 6.9 0.1 "")"
  [ -z "$out" ] \
    && ok "N3 a selection that enters only busy repos starts nothing in a free repo, so case 6 is load-bearing" \
    || bad "N3 the busy-only mutant behaves like the fix" "started: [$out]"
fi

# N6: a refusal that still costs its lane. N7: a refusal that keeps its repo.
python3 - "$WORK/pblock.sh" "$WORK/mut-count.sh" "$WORK/mut-keep.sh" <<'MUT'
import sys
s = open(sys.argv[1]).read()
a = '        refusals=$((refusals + 1)); lane=$((lane - 1))\n'
b = '    skip_repos="${skip_repos:+$skip_repos }$entered"\n    if [ -n "$refused" ]; then\n'
assert a in s and b in s, "the part c lines moved; re-point N6/N7"
open(sys.argv[2], "w").write(s.replace(a, '        refusals=$((refusals + 1))\n', 1))
open(sys.argv[3], "w").write(s.replace(b, '    [ -n "$refused" ] || skip_repos="${skip_repos:+$skip_repos }$entered"\n    if [ -n "$refused" ]; then\n', 1))
MUT
out="$(refusal_fill "$WORK/mut-count.sh")"
[ "${out%%|*}" != "r3-t3 r3-t4" ] \
  && ok "N6 a refusal that costs its lane starts [${out%%|*}] in r3, so case 11 is load-bearing" \
  || bad "N6 the counting mutant behaves like the fix" "[$out]"
out="$(refusal_fill "$WORK/mut-keep.sh")"
[ "${out%%|*}" != "r3-t3 r3-t4" ] \
  && ok "N7 a refusal that keeps its repo starts [${out%%|*}] in r3, so case 11 is load-bearing" \
  || bad "N7 the keep-repo mutant behaves like the fix" "[$out]"

echo "== $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
