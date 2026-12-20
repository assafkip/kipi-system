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
#   N1 a gate that ignores capacity starts runs at capacity 0, and case 2 catches it
#   N2 an exclusion that ignores live issues re-picks the live ticket, and case 1 catches it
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
  for sym in capacity_lanes_free capacity_lane_gate capacity_pick_exclude; do
    grep -q "^$sym()" "$WORK/dblock.sh" || { echo "FATAL: $sym missing from the CAPACITY-LANE block"; exit 1; }
  done
  for sym in run_capacity_pass capacity_fill; do
    grep -q "^$sym()" "$WORK/pblock.sh" || { echo "FATAL: $sym missing from the CAPACITY FILL block"; exit 1; }
  done
}

# One dispatcher capacity pass: the real gate and exclusion, a stub pick and launch.
QUEUE="ASK-1 ASK-2 ASK-3 ASK-4 ASK-5"
fake_pass() {  # fake_pass <skip repos> <skip issues>
  (
    export KIPI_DISPATCH_CAPACITY_LANE=1 KIPI_DISPATCH_LANE_SKIP_ISSUES="$2"
    REPO="$ROOT"; LOG="$WORK/dispatch.log"
    say() { printf '%s\n' "$*" >> "$LOG"; }
    live_issues_in() { paste -sd, "$WORK/live.txt"; }
    PASS_ENTERED=""; PASS_DISPATCHED=""; PASS_PID=""; PASS_REFUSED=""
    verdict() { printf 'entered=%s repos=1 dispatched=%s pid=%s refused=%s\n' \
                  "$PASS_ENTERED" "$PASS_DISPATCHED" "$PASS_PID" "$PASS_REFUSED" > "$PASS_FILE"; }
    # shellcheck disable=SC1091
    . "$WORK/dblock.sh"
    LIVE="$(grep -c . "$WORK/live.txt")"
    capacity_lane_gate || exit 0                     # no verdict: the loop stops
    case " $1 " in *" kipi-system "*) verdict; exit 0 ;; esac   # no busy repo left
    TARGET_NAME=kipi-system; TARGET_PATH="$WORK/kipi-system"; PASS_ENTERED="$TARGET_NAME"
    excl=" $(capacity_pick_exclude "") "
    for id in $QUEUE; do
      case "$excl" in *" $id "*) continue ;; esac
      case " ${REFUSE:-} " in *" $id "*) PASS_REFUSED="$id"; verdict; exit 0 ;; esac
      echo "$id" >> "$WORK/live.txt"; echo "$id" >> "$WORK/started.txt"
      PASS_DISPATCHED="$id"; PASS_PID="$$"; verdict; exit 0
    done
    verdict                                          # nothing else ready here
  )
}

scenario() {  # scenario <free gb> <load per core>; one live run (ASK-1)
  echo ASK-1 > "$WORK/live.txt"; : > "$WORK/started.txt"; : > "$WORK/dispatch.log"
  (
    export KIPI_LANE_FREE_GB="$1" KIPI_LANE_FLOOR_GB=6 KIPI_LANE_LOAD_PER_CORE="$2" KIPI_LANE_MEM_GB=8
    PINNED="$WORK"; PASS_FILE="$WORK/pass.verdict"; LOG="$WORK/dispatch.log"
    started=0; started_pids=""; rc=0
    say() { printf '%s\n' "$*" >> "$LOG"; }
    # shellcheck disable=SC1091
    . "$WORK/pblock.sh"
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

out="$(REFUSE="ASK-2" scenario 7.2 0.1)"
[ "$out" = "ASK-3 ASK-4" ] \
  && ok "3 a ticket the parallel gate refused is skipped and the next ones start" \
  || bad "3 a refused ticket is skipped" "started: [$out]"

mkdir -p "$WORK/hold"; echo held > "$WORK/hold/.kipi-no-dispatch"
cap3="$(KIPI_LANE_FREE_GB=7.2 KIPI_LANE_FLOOR_GB=6 KIPI_LANE_LOAD_PER_CORE=0.1 KIPI_LANE_MEM_GB=8 \
        KIPI_LANE_WORKER=/usr/bin/false bash "$LANES" --capacity --repo "$WORK/hold")"
cap0="$(KIPI_LANE_FREE_GB=7.2 KIPI_LANE_FLOOR_GB=6 KIPI_LANE_LOAD_PER_CORE=2.0 KIPI_LANE_MEM_GB=8 \
        bash "$LANES" --capacity)"
[ "$cap3" = "3" ] && [ "$cap0" = "0" ] \
  && ok "4 linear-lanes.sh --capacity prints the lane count (3, 0) and starts nothing" \
  || bad "4 linear-lanes.sh --capacity" "got [$cap3] and [$cap0]"

# Case 5 runs the REAL repo selection (PR #1295 review r1: fake_pass stubs it).
# Cut from the shipped script: the selection loop and the parallel-lane fallback.
sed -n '/^LIVE_REPOS="\$(live_repos)"$/,/^# --- END REPO SELECTION ---$/p' "$DISPATCH" > "$WORK/sel.sh"
sed -n '/^SHARED_LANE=0$/,/^fi$/p' "$DISPATCH" > "$WORK/fallback.sh"
grep -q 'KIPI_DISPATCH_LANE_SKIP_REPOS' "$WORK/sel.sh" && grep -q 'SHARED_LANE=1' "$WORK/fallback.sh" \
  || { echo "FATAL: the selection loop or its fallback moved; re-point case 5"; exit 1; }
select_repo() {  # select_repo <capacity lane 0|1> <skip repos>; alpha is free, kipi-system is busy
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
s_cap="$(select_repo 1 "")"; s_skip="$(select_repo 1 kipi-system)"; s_rot="$(select_repo 0 "")"
[ "$s_cap" = "TARGET=kipi-system SHARED_LANE=1" ] \
  && [ "$s_skip" = "TARGET= SHARED_LANE=0" ] && [ "$s_rot" = "TARGET=alpha SHARED_LANE=0" ] \
  && ok "5 the real selection: a capacity pass takes the busy repo as a parallel lane, skips it once done, and the rotation still takes the free repo" \
  || bad "5 the real selection" "capacity: [$s_cap]; skipped: [$s_skip]; rotation: [$s_rot]"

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

echo "== $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
