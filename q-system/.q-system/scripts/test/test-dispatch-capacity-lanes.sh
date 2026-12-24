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
#   1 three lanes free, one live run: 3 more start, on 3 different tickets, not the live one
#   2 capacity 0, one live run: none start
#   3 a refused ticket is skipped and the next one starts
#   4 linear-lanes.sh --capacity prints the lane count and starts nothing
#   5 the real selection: free repo first, then the busy one as a parallel lane
#   6 a repo with 0 live and ready tickets gets 2 runs at capacity 2 (ASK-7470)
#   7 a free repo the rotation found empty this tick is not re-entered
#   8 a ticket dispatched this tick is not dispatched again in it, even after its
#     run ended (ASK-7472)
#   9 a repo whose last dry pick answered 0 ready is left out of pick_list for the
#     hour; one that answered 3 is not (ASK-7444 part a)
#   10 past the hour, or after a count above 0, it is asked again
#   12 a 0 counted with this repo's own tickets excluded (a capacity pass, a branch
#      hold here, a live run here) is not remembered; one placed in another repo
#      is (capacity passes included); N8 drops the ledger lookup, N9 the own-repo arm
#   11 parallel-gate refusals cost no lane and the fill moves to the next repo
#      (ASK-7444 part c)
#   16 the real rotation loop hands each pass the issues this tick already
#      dispatched, so a run that ended at once is not started again when the
#      cursor wraps back to its repo (ASK-7472)
#   N1 a gate that ignores capacity starts runs at capacity 0, and case 2 catches it
#   N2 an exclusion that ignores live issues re-picks the live ticket, and case 1 catches it
#   N3 a selection that enters only busy repos (the #1295 shape) starts nothing in a
#      free repo, and case 6 catches it
#   N4 a memory with no expiry, caught by case 10
#   N5 a memory that also keeps counts above 0, caught by case 9
#   N6 a refusal that costs its lane, N7 a refusal that keeps its repo: case 11
#   N12 a rotation loop that does not seed the tick's dispatches, N13 a pick
#       exclusion that ignores the skip list off a capacity pass: case 16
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
export KIPI_LANE_RAM_GB=64   # plenty: CI has no memory_pressure, and only case 19 is about memory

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
  cut_block "$2" '^# --- DEAD RUN:BEGIN' '^# --- DEAD RUN:END ---$' "$WORK/deadblock.sh"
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
    LIVE="$(grep -c . "$WORK/live.txt")"; RESERVED_RUNS="$started"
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
      # DEAD: the run dies at launch, so it is in no live list and the pass exits 5.
      case " ${DEAD:-} " in *" $id "*)
        echo "$id" >> "$WORK/started.txt"; PASS_DISPATCHED="$id"; verdict; exit 5 ;;
      esac
      # FAST_EXIT=1: the run ends at once, so the ticket is ready again and not live.
      [ "${FAST_EXIT:-0}" = "1" ] || echo "$id" >> "$WORK/live.txt"
      echo "$id" >> "$WORK/started.txt"
      PASS_DISPATCHED="$id"; PASS_PID="$$"; verdict; exit 0
    done
    verdict                                          # nothing else ready here
  )
}

scenario() {  # scenario <free gb> [live issues]; default one live run (ASK-1)
  : > "$WORK/live.txt"
  for id in ${2-ASK-1}; do echo "$id" >> "$WORK/live.txt"; done
  : > "$WORK/started.txt"; : > "$WORK/dispatch.log"
  (
    export KIPI_LANE_FREE_GB="$1" KIPI_LANE_FLOOR_GB=6
    PINNED="$WORK"; PASS_FILE="$WORK/pass.verdict"; LOG="$WORK/dispatch.log"
    started=0; started_pids=""; rc=0; ROT_SKIP="${ROT_SKIP:-}"; ROT_DISPATCHED="${ROT_DISPATCHED:-}"
    say() { printf '%s\n' "$*" >> "$LOG"; }
    # shellcheck disable=SC1091
    . "$WORK/sblock.sh"; . "$WORK/deadblock.sh"; . "$WORK/pblock.sh"
    run_capacity_pass() { fake_pass "$1" "$2"; }
    capacity_fill
  )
  paste -sd' ' "$WORK/started.txt"
}

echo "== capacity lanes (dispatch: $DISPATCH, pinned: $PINNED_SH)"
make_blocks "$DISPATCH" "$PINNED_SH"

out="$(scenario 7.2)"
[ "$out" = "ASK-2 ASK-3 ASK-4" ] \
  && ok "1 three lanes free beside one live run starts 3 more, on 3 different tickets, not the live one" \
  || bad "1 capacity 3 with one live run" "started: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log")"

out="$(scenario 6)"
[ -z "$out" ] \
  && ok "2 capacity 0 starts none" \
  || bad "2 capacity 0 starts none" "started: [$out]"

# Since ASK-7444 part c a refusal leaves its REPO out for the tick, so with one repo
# nothing more starts there (case 11 shows the fill moving on to the next repo).
out="$(REFUSE="ASK-2" scenario 7.2)"
[ -z "$out" ] && grep -q '1 refused ticket(s) not counted' "$WORK/dispatch.log" \
  && ok "3 a repo whose ticket the parallel gate refused gets nothing more this tick" \
  || bad "3 a refused ticket's repo is left out" "started: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log")"

mkdir -p "$WORK/hold"; echo held > "$WORK/hold/.kipi-no-dispatch"
cap3="$(KIPI_LANE_FREE_GB=7.2 KIPI_LANE_FLOOR_GB=6 \
        KIPI_LANE_WORKER=/usr/bin/false bash "$LANES" --capacity --repo "$WORK/hold")"
cap0="$(KIPI_LANE_FREE_GB=6 KIPI_LANE_FLOOR_GB=6 \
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
out="$(scenario 6.9 "")"
[ "$out" = "ASK-1 ASK-2" ] \
  && ok "6 a repo with 0 live and ready tickets gets 2 runs at capacity 2, on 2 different tickets" \
  || bad "6 a free repo with ready tickets at capacity 2" "started: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log")"

# Case 7: a repo the rotation already entered this tick and found nothing in is not
# entered again (kipi-dispatch-pinned.sh hands that list over as ROT_SKIP).
out="$(ROT_SKIP=kipi-system scenario 6.9 "")"
[ -z "$out" ] \
  && ok "7 a free repo the rotation found empty this tick is not re-entered" \
  || bad "7 the rotation's empty repos are skipped" "started: [$out]"

# Case 8 (ASK-7472). Measured 2026-12-20: the rotation dispatched ASK-7413 at
# 07:08, its run ended, and a capacity pass dispatched it again at 07:12:48: two
# daily-budget slots in one tick. Here every run ends at once (FAST_EXIT) and the
# rotation already dispatched ASK-1.
out="$(FAST_EXIT=1 ROT_DISPATCHED=ASK-1 scenario 6.9 "")"
[ "$out" = "ASK-2 ASK-3 ASK-4 ASK-5" ] \
  && ok "8 a ticket dispatched this tick (by the rotation or a capacity pass) is not dispatched again in it" \
  || bad "8 one dispatch per ticket per tick" "started: [$out]"

# Cases 9 and 10 (ASK-7444 part a): the REAL pick_list and the EMPTY-REPO MEMORY
# block, cut out of kipi-dispatch.sh. Measured 2026-12-21: 292 of 607 passes in 24 h
# asked a repo with nothing ready. Stubbed: the rotation, preflight (passes), pacer.
picklist() {  # picklist <dispatch file> <now>; prints the rotation names pick_list keeps
  local f="$1"
  cut_block "$f" '^# --- EMPTY-REPO MEMORY:BEGIN' '^# --- EMPTY-REPO MEMORY:END ---$' "$WORK/empty.sh"
  sed -n '/^pick_list() {$/,/^}$/p' "$f" > "$WORK/picklist.sh"
  grep -q 'empty_repo_recent' "$WORK/picklist.sh" || { echo "FATAL: pick_list no longer reads the empty-repo memory"; exit 1; }
  grep -q 'empty_repo_note "$TARGET_NAME" "$READY_N"' "$f" || { echo "FATAL: the nothing-ready exit no longer writes the empty-repo memory"; exit 1; }
  grep -q 'empty_repo_count_is_whole "$TARGET_PATH" $PICK_EXCLUDE' "$f" || { echo "FATAL: the writer no longer checks the exclusion list"; exit 1; }
  KIPI_DISPATCH_NOW="$2" bash -c '
    set -uo pipefail
    W="$1"; REPO=/repos/home; HOME="$W"; PREFLIGHT="$W/preflight-pass.sh"
    printf "exit 0\n" > "$PREFLIGHT"
    KIPI_DISPATCH_EMPTY_FILE="$W/empty.tsv"
    say() { printf "%s\n" "$*" >> "$W/dispatch.log"; }
    rotation() { printf "home\t/repos/home\t\nalpha\t/repos/alpha\t\nbeta\t/repos/beta\t\n"; }
    pacer_pause_file() { return 1; }; refusal_note() { :; }
    repair_turn_file() { [ "$1" = "${TURN_AT:-}" ]; }
    . "$2"; . "$3"
    pick_list | cut -f1 | paste -sd" " -
  ' _ "$WORK" "$WORK/empty.sh" "$WORK/picklist.sh"
}
note() {  # note <dispatch file> <name> <count> <now>: the real writer
  KIPI_DISPATCH_NOW="$4" bash -c '
    HOME="$1"; KIPI_DISPATCH_EMPTY_FILE="$1/empty.tsv"; say() { :; }
    . "$2"; empty_repo_note "$3" "$4"' _ "$WORK" "$WORK/empty.sh" "$2" "$3"
}
empty_cases() {  # empty_cases <dispatch file>; prints the three rotations, |-joined
  rm -f "$WORK/empty.tsv"; local a b c
  picklist "$1" 1000 >/dev/null                      # cuts the blocks
  note "$1" alpha 0 1000; note "$1" beta 3 1000
  a="$(picklist "$1" 1600)"                           # 10 min later
  b="$(picklist "$1" 4700)"                           # past the hour
  note "$1" alpha 2 4700; note "$1" alpha 0 4700; note "$1" alpha 5 4800
  c="$(picklist "$1" 4900)"                           # alpha has tickets again
  printf '%s|%s|%s' "$a" "$b" "$c"
}
out="$(empty_cases "$DISPATCH")"
[ "${out%%|*}" = "home beta" ] \
  && ok "9 a repo that answered 0 ready is left out for the hour; one that answered 3 is not" \
  || bad "9 the empty-repo skip" "rotations: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log" | tail -c 300)"
[ "$out" = "home beta|home alpha beta|home alpha beta" ] \
  && ok "10 past the hour, or once it answers a count above 0, the repo is asked again" \
  || bad "10 the empty-repo memory expires and is cleared" "rotations: [$out]"

# Case 12 (PR #1361 r1 major): a 0 counted with this repo's own tickets excluded is
# not "empty". The REAL empty_repo_count_is_whole, with a hold file of two rows.
whole() {  # whole <dispatch file>; prints y/n for seven passes
  picklist "$1" 1000 >/dev/null
  printf 'ASK-50\t900\t/repos/alpha\nASK-51\t900\t/repos/beta\nASK-52\t900\t\n' > "$WORK/held.tsv"
  printf '123\tASK-60\t/repos/beta\n124\tASK-61\t/repos/alpha\n' > "$WORK/live.tsv"
  bash -c '
    BRANCH_REFUSED_FILE="$1/held.tsv"; LIVE_LEDGER="$1/live.tsv"; say() { :; }; . "$2"
    t() { if empty_repo_count_is_whole "$@"; then printf y; else printf n; fi; }
    CAPACITY_LANE=0 t /repos/alpha
    CAPACITY_LANE=1 t /repos/alpha ASK-60
    CAPACITY_LANE=0 t /repos/alpha ASK-51
    CAPACITY_LANE=0 t /repos/alpha ASK-51 ASK-50
    CAPACITY_LANE=0 t /repos/alpha ASK-52
    CAPACITY_LANE=0 t /repos/alpha ASK-99
    CAPACITY_LANE=1 t /repos/alpha ASK-61' _ "$WORK" "$WORK/empty.sh"
}
out="$(whole "$DISPATCH")"
[ "$out" = "yyynnnn" ] \
  && ok "12 a 0 is remembered only when every excluded id is placed in another repo (hold file or live ledger), capacity passes included" \
  || bad "12 the exclusion guard" "answers (none, capacity with another repo's live run, other repo's hold, own hold, unplaced hold, unknown id, capacity with own live run): [$out]"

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
    . "$WORK/sblock.sh"; . "$WORK/deadblock.sh"; . "$1"
    LANE_PASSES=2
    run_capacity_pass() {
      echo "${pass_label:-$lane}" >> "$WORK/labels.txt"
      local r n
      for r in r1 r2 r3; do case " $1 " in *" $r "*) continue ;; esac; break; done
      case " $1 " in *" $r "*) echo "entered= repos=0" > "$PASS_FILE"; return 0 ;; esac   # every repo done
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
[ "$out" = "r3-t3 r3-t5|1 2 3 4 5" ] \
  && ok "11 two refusals cost no lane and the fill moves to the next repo: r3 gets both lanes (labels distinct)" \
  || bad "11 parallel-gate refusals and LANE_PASSES" "started|labels: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log")"

# Case 13 (ASK-7444, founder ruling 2026-12-21: no caps, keep the work in progress
# low). The lanes are the limit, not a pass count: with the default LANE_PASSES a
# repo that keeps starting runs gets one per pass until a pass finds no capacity.
# Measured 2026-12-22: 10 of 64 ticks in 24h stopped at the old 8 with lanes free.
capacity_only_fill() {  # capacity_only_fill <pinned block file> <free lanes>; prints runs started
  : > "$WORK/started.txt"; : > "$WORK/dispatch.log"
  (
    unset KIPI_DISPATCH_LANE_PASSES
    PINNED="$WORK"; PASS_FILE="$WORK/pass.verdict"; LOG="$WORK/dispatch.log"
    started=0; started_pids=""; rc=0; ROT_SKIP=""; ROT_DISPATCHED=""
    say() { printf '%s\n' "$*" >> "$LOG"; }
    # shellcheck disable=SC1091
    . "$WORK/sblock.sh"; . "$WORK/deadblock.sh"; . "$1"
    FREE="$2"
    run_capacity_pass() {
      if [ "$(grep -c . "$WORK/started.txt")" -ge "$FREE" ]; then : > "$PASS_FILE"; return 0; fi
      echo run >> "$WORK/started.txt"
      printf 'entered=r1 repos=1 dispatched=ASK-%s pid=1\n' "$(grep -c . "$WORK/started.txt")" > "$PASS_FILE"
    }
    capacity_fill
  )
  grep -c . "$WORK/started.txt"
}
out="$(capacity_only_fill "$WORK/pblock.sh" 12)"
[ "$out" = "12" ] \
  && ok "13 12 free lanes and a repo that keeps starting: 12 runs, no pass cap below the lanes" \
  || bad "13 the pass count is a cap below the lanes" "started $out of 12; log: $(tr '\n' '|' < "$WORK/dispatch.log")"

# --- negative self-tests: each mutant must make a case above go red ----------
echo "== mutants"
sed 's/if \[ "\$LANES_FREE" -gt 0 \]; then/if true; then/' "$DISPATCH" > "$WORK/mut-gate.sh"
if cmp -s "$DISPATCH" "$WORK/mut-gate.sh"; then
  bad "N1 the capacity mutant could not be made (the gate line moved)"
else
  make_blocks "$WORK/mut-gate.sh" "$PINNED_SH"
  out="$(scenario 6)"
  [ -n "$out" ] \
    && ok "N1 a gate that ignores capacity starts runs at capacity 0 ($out), so case 2 is load-bearing" \
    || bad "N1 the capacity mutant behaves like the fix" "started: [$out]"
fi

sed 's/extra="\$(live_issues_in "\$TARGET_PATH" | tr .,. . .) /extra="/' "$DISPATCH" > "$WORK/mut-excl.sh"
if cmp -s "$DISPATCH" "$WORK/mut-excl.sh"; then
  bad "N2 the exclusion mutant could not be made (the exclusion line moved)"
else
  make_blocks "$WORK/mut-excl.sh" "$PINNED_SH"
  out="$(scenario 7.2)"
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
  out="$(scenario 6.9 "")"
  [ -z "$out" ] \
    && ok "N3 a selection that enters only busy repos starts nothing in a free repo, so case 6 is load-bearing" \
    || bad "N3 the busy-only mutant behaves like the fix" "started: [$out]"
fi
# N4: a memory that never expires. N5: a memory that also remembers a count above 0.
sed 's/\[ \$((now - at)) -lt "\$EMPTY_REPO_TTL_S" \]/true/' "$DISPATCH" > "$WORK/mut-ttl.sh"
sed 's/if \[ "\$2" = "0" \]; then printf/if true; then printf/' "$DISPATCH" > "$WORK/mut-any.sh"
if cmp -s "$DISPATCH" "$WORK/mut-ttl.sh" || cmp -s "$DISPATCH" "$WORK/mut-any.sh"; then
  bad "N4/N5 the empty-repo mutants could not be made (the lines moved)"
else
  out="$(empty_cases "$WORK/mut-ttl.sh")"
  [ "$out" != "home beta|home alpha beta|home alpha beta" ] \
    && ok "N4 a memory with no expiry keeps alpha out past the hour ($out), so case 10 is load-bearing" \
    || bad "N4 the no-expiry mutant behaves like the fix" "rotations: [$out]"
  out="$(empty_cases "$WORK/mut-any.sh")"
  [ "${out%%|*}" != "home beta" ] \
    && ok "N5 a memory that keeps any count skips beta, which has 3 ready ($out), so case 9 is load-bearing" \
    || bad "N5 the any-count mutant behaves like the fix" "rotations: [$out]"
fi

# N8: the live-ledger lookup dropped. N9: the own-repo arm dropped.
sed 's/"\${LIVE_LEDGER:-\/dev\/null}"/\/dev\/null/' "$DISPATCH" > "$WORK/mut-cap.sh"
sed 's/grep -qxF -e "\$target" -e .?. \&\& return 1/false/' "$DISPATCH" > "$WORK/mut-own.sh"
if cmp -s "$DISPATCH" "$WORK/mut-cap.sh" || cmp -s "$DISPATCH" "$WORK/mut-own.sh"; then
  bad "N8/N9 the exclusion-guard mutants could not be made (the lines moved)"
else
  out="$(whole "$WORK/mut-cap.sh")"
  [ "$out" != "yyynnnn" ] && ok "N8 a guard that cannot read the live ledger answers [$out], so case 12 is load-bearing" \
    || bad "N8 the no-ledger mutant behaves like the fix" "[$out]"
  out="$(whole "$WORK/mut-own.sh")"
  [ "$out" != "yyynnnn" ] && ok "N9 a guard that ignores this repo's holds answers [$out], so case 12 is load-bearing" \
    || bad "N9 the own-hold mutant behaves like the fix" "[$out]"
fi

# Case 14 (ASK-7444): one refusal is not the repo's answer. The real gate, the real
# parallel_eligibility.py and the real fill over one repo. ASK-1 is live in a.py. ASK-2 and ASK-3
# want a.py too, ASK-4 and ASK-5 want b.py, ASK-6 wants c.py. Asked one after the other: 4 and 6.
cut_block "$DISPATCH" '^# --- PARALLEL-LANE GATE:BEGIN' '^# --- PARALLEL-LANE GATE:END ---$' "$WORK/gate.sh"
python3 - "$WORK/issues.json" <<'J'
import json, sys
f = {1: "a", 2: "a", 3: "a", 4: "b", 5: "b", 6: "c"}
json.dump({f"ASK-{n}": {"description": f"Fix `{x}.py`."} for n, x in f.items()}, open(sys.argv[1], "w"))
J
echo '{"refuse_worktree_below_gb": 0}' > "$WORK/floor.json"
ask_on() {  # ask_on <gate block>; prints the tickets started
  local gate="$1"
  echo ASK-1 > "$WORK/live.txt"; : > "$WORK/started.txt"; : > "$WORK/dispatch.log"
  (
    export KIPI_WORKTREE_REAPER_CONFIG="$WORK/floor.json"
    PINNED="$WORK"; PASS_FILE="$WORK/pass.verdict"; LOG="$WORK/dispatch.log"; LANE_PASSES=8
    started=0; started_pids=""; rc=0; ROT_SKIP=""; ROT_DISPATCHED=""
    say() { printf '%s\n' "$*" >> "$LOG"; }
    # shellcheck disable=SC1091
    . "$WORK/sblock.sh"; . "$WORK/deadblock.sh"; . "$WORK/pblock.sh"
    LANE_PASSES=8
    run_capacity_pass() (
      : > "$PASS_FILE"
      case " $1 " in *" ks "*) echo "entered= repos=0" > "$PASS_FILE"; exit 0 ;; esac
      REPO="$ROOT"; SHARED_LANE=1; CAPACITY_LANE=1; TARGET_PATH=/repos/ks; TARGET_NAME=ks
      PARALLEL_ISSUES_JSON="$WORK/issues.json"; READY_IDS_FILE="$WORK/ready.ids"
      PASS_ENTERED=ks; PASS_DISPATCHED=""; PASS_REFUSED=""; PASS_ASK_ON=""; PASS_REPOS=1; PASS_PID=""
      KIPI_DISPATCH_PASS_FILE="$PASS_FILE"
      live_issues_in() { paste -sd, "$WORK/live.txt"; }
      . "$gate"; . "$WORK/verdict.sh"
      NEXT=""; : > "$READY_IDS_FILE"
      for id in ASK-2 ASK-3 ASK-4 ASK-5 ASK-6; do
        case " $2 " in *" $id "*) continue ;; esac
        [ -n "$NEXT" ] || NEXT="$id"
        printf '%s ' "$id" >> "$READY_IDS_FILE"
      done
      [ -n "$NEXT" ] || { PASS_ENTERED=""; pass_verdict_write; exit 0; }
      if parallel_lane_gate; then
        PASS_DISPATCHED="$NEXT"; echo "$NEXT" >> "$WORK/live.txt"; echo "$NEXT" >> "$WORK/started.txt"
      fi
      pass_verdict_write
    )
    capacity_fill
  )
  paste -sd' ' "$WORK/started.txt"
}
sed -n '/^pass_verdict_write() {/,/^}/p' "$DISPATCH" > "$WORK/verdict.sh"
make_blocks "$DISPATCH" "$PINNED_SH"
out="$(ask_on "$WORK/gate.sh")"
[ "$out" = "ASK-4 ASK-6" ] \
  && ok "14 after a refusal the tick asks the repo's next independent ticket: [$out]" \
  || bad "14 the repo's next ticket after a refusal" "started: [$out]; log: $(tr '\n' '|' < "$WORK/dispatch.log")"
sed 's/; PASS_ASK_ON=1$//' "$WORK/gate.sh" > "$WORK/mut-gate.sh"
out="$(ask_on "$WORK/mut-gate.sh")"
if cmp -s "$WORK/gate.sh" "$WORK/mut-gate.sh" || [ "$out" = "ASK-4 ASK-6" ]; then
  bad "N10 a gate that leaves the repo after one refusal behaves like the fix" "[$out]"
else
  ok "N10 a gate that leaves the repo after one refusal starts [${out:-none}], so case 14 is load-bearing"
fi

# N6: a refusal that still costs its lane. N7: a refusal that keeps its repo.
python3 - "$WORK/pblock.sh" "$WORK/mut-count.sh" "$WORK/mut-keep.sh" <<'MUT'
import sys
s = open(sys.argv[1]).read()
a = '        refusals=$((refusals + 1)); lane=$((lane - 1))\n'
b = '    skip_repos="${skip_repos:+$skip_repos }$entered"\n    if [ -n "$refused" ]; then\n'
assert a in s and b in s, "the part c lines moved; re-point N6/N7"
open(sys.argv[2], "w").write('        refusals=$((refusals + 1))\n'.join(s.rsplit(a, 1)))
open(sys.argv[3], "w").write(s.replace(b, '    [ -n "$refused" ] || skip_repos="${skip_repos:+$skip_repos }$entered"\n    if [ -n "$refused" ]; then\n', 1))
MUT
out="$(refusal_fill "$WORK/mut-count.sh")"
[ "${out%%|*}" != "r3-t3 r3-t5" ] \
  && ok "N6 a refusal that costs its lane starts [${out%%|*}] in r3, so case 11 is load-bearing" \
  || bad "N6 the counting mutant behaves like the fix" "[$out]"
out="$(refusal_fill "$WORK/mut-keep.sh")"
[ "${out%%|*}" != "r3-t3 r3-t5" ] \
  && ok "N7 a refusal that keeps its repo starts [${out%%|*}] in r3, so case 11 is load-bearing" \
  || bad "N7 the keep-repo mutant behaves like the fix" "[$out]"

# 15. PR #1530 round 1: a run started this tick is in the disk reading once its worktree is
# there. ASK-1 and ASK-2 have one, ASK-3 has none yet; 3 lanes measured leave 2.
free_with() {  # free_with <dispatch file>
  cut_block "$1" '^# --- CAPACITY-LANE:BEGIN' '^# --- CAPACITY-LANE:END ---$' "$WORK/cap.sh"
  mkdir -p "$WORK/trees/ask-1/.git" "$WORK/trees/ask-2/.git"
  printf '11\tASK-1\t/r\n12\tASK-2\t/r\n13\tASK-3\t/r\n' > "$WORK/runs.tsv"
  (
    export KIPI_LANE_FREE_GB=7.2 KIPI_LANE_FLOOR_GB=6
    REPO="$ROOT"
    # shellcheck disable=SC1091
    . "$WORK/cap.sh"
    LIVE=3; RESERVED_RUNS=3; LIVE_LEDGER="$WORK/runs.tsv"; LANES_SH="$LANES"
    KIPI_DISPATCH_TREES="$WORK/trees"; KIPI_DISPATCH_RESERVED_PIDS="11 12 13"
    capacity_lanes_free
  )
}
out="$(free_with "$DISPATCH")"
[ "$out" = "2" ] && ok "15 only the started run with no worktree yet is subtracted: 3 measured, 2 free" || bad "15 one of three subtracted" "[$out]"
grep -v 'starting=$((starting - 1))' "$DISPATCH" > "$WORK/mut-twice.sh"
out="$(free_with "$WORK/mut-twice.sh")"
[ "$out" = "0" ] && ok "N11 a count that keeps every started run says $out free, so case 15 is load-bearing" || bad "N11 the double count behaves like the fix" "[$out]"

# Case 16 (ASK-7472): the rotation loop itself, not just capacity_fill. The
# rotation starts ASK-1, its run ends at once, and the cursor wraps back to A on
# pass 3. The real rotation loop, the real selection and the real pick exclusion
# run; only the pick and the launch are stubbed.
rotation_tick() {  # rotation_tick <pinned file>; prints the tickets started
  local dir="$WORK/rotation"
  rm -rf "$dir"; mkdir -p "$dir/A" "$dir/B" "$dir/Z"
  : > "$dir/started.txt"; : > "$dir/env.log"; : > "$dir/dispatch.log"
  printf '%s\n' "$dir/Z" > "$dir/live-repos.txt"
  cp "$WORK/dblock.sh" "$WORK/sel.sh" "$dir/"
  cat > "$dir/kipi-dispatch.sh" <<'STUB'
#!/bin/bash
set -uo pipefail
W="${ROT_WORK:?}"
P="${KIPI_DISPATCH_PASS:-?}"
PASS_FILE="${KIPI_DISPATCH_PASS_FILE:?}"
say() { printf 'pass %s: %s\n' "$P" "$*" >> "$W/dispatch.log"; }
printf 'pass=%s skip_issues=[%s]\n' "$P" "${KIPI_DISPATCH_LANE_SKIP_ISSUES:-}" >> "$W/env.log"
PASS_ENTERED=""; PASS_DISPATCHED=""; PASS_PID=""; PASS_REFUSED=""
verdict() { printf 'entered=%s repos=3 dispatched=%s pid=%s refused=%s\n' \
  "$PASS_ENTERED" "$PASS_DISPATCHED" "$PASS_PID" "$PASS_REFUSED" > "$PASS_FILE"; }
# The run pass 1 started has ended, so A is free and ASK-1 is ready again.
live_issues_in() { :; }
live_repos() { cat "$W/live-repos.txt" 2>/dev/null; return 0; }
LIVE=1; RESERVED_RUNS="${KIPI_DISPATCH_RESERVED_RUNS:-0}"
REPO="${KIPI_REPO:-$PWD}"
. "$W/dblock.sh"
capacity_lane_gate || exit 0
case "$P" in
  1) ORDER="A B Z" ;;
  2) ORDER="B Z A" ;;
  *) ORDER="Z A B" ;;
esac
PICKS="$(for r in $ORDER; do printf '%s\t%s\n' "$r" "$W/$r"; done)"
TARGET_NAME=""; TARGET_PATH=""
. "$W/sel.sh"
[ -n "${TARGET_NAME:-}" ] || { verdict; exit 0; }
PASS_ENTERED="$TARGET_NAME"
EXCL="$(capacity_pick_exclude "")"
case "$TARGET_NAME" in
  A) QUEUE="ASK-1 ASK-9" ;;
  B) QUEUE="ASK-2" ;;
  Z) QUEUE="ASK-3" ;;
  *) QUEUE="" ;;
esac
for id in $QUEUE; do
  case " $EXCL " in *" $id "*) continue ;; esac
  printf '%s\n' "$id" >> "$W/started.txt"
  PASS_DISPATCHED="$id"; PASS_PID="$$"
  verdict; exit 0
done
verdict
STUB
  sed -n '/^TURN_REPO=""; TURN_ROW=0$/,/^done$/p' "$1" > "$dir/loop.sh"
  [ -s "$dir/loop.sh" ] || { echo "FATAL: the rotation loop moved in $1"; exit 1; }
  (
    export ROT_WORK="$dir"
    printf 'echo 9\n' > "$dir/lanes.sh"; export KIPI_DISPATCH_LANES_SH="$dir/lanes.sh"  # room is not what case 16 is about
    PINNED="$dir"; PASS_FILE="$dir/pass.verdict"; LOG="$dir/dispatch.log"
    FILL_MAX=16; ADVANCE_OK=0
    unset KIPI_DISPATCH_CAPACITY_LANE KIPI_DISPATCH_LANE_SKIP_ISSUES
    say() { printf '%s\n' "$*" >> "$LOG"; }
    . "$WORK/sblock.sh"
    . "$WORK/deadblock.sh"
    . "$dir/loop.sh"
  )
  paste -sd' ' "$dir/started.txt"
}
out="$(rotation_tick "$PINNED_SH")"
[ "$out" = "ASK-1 ASK-2 ASK-9" ] \
  && ok "16 a rotation pass does not re-dispatch a ticket an earlier pass started this tick" \
  || bad "16 one dispatch per ticket across the rotation" "started: [$out]; env: $(tr '\n' '|' < "$WORK/rotation/env.log")"

sed 's/KIPI_DISPATCH_LANE_SKIP_ISSUES="\$ROT_DISPATCHED"/KIPI_DISPATCH_LANE_SKIP_ISSUES=""/' "$PINNED_SH" > "$WORK/mut-rotseed.sh"
if cmp -s "$PINNED_SH" "$WORK/mut-rotseed.sh"; then
  bad "N12 the rotation-seeding mutant could not be made (the env line moved)"
else
  out="$(rotation_tick "$WORK/mut-rotseed.sh")"
  [ "$out" = "ASK-1 ASK-2 ASK-1" ] \
    && ok "N12 a rotation loop that does not seed the tick's dispatches re-starts ASK-1 ($out), so case 16 is load-bearing" \
    || bad "N12 the rotation-seeding mutant behaves like the fix" "started: [$out]"
fi

python3 - "$DISPATCH" "$WORK/mut-rotpick.sh" <<'MUT'
import sys
s = open(sys.argv[1]).read()
a = '  local base="$1" extra="${KIPI_DISPATCH_LANE_SKIP_ISSUES:-}"\n'
assert a in s, "the skip-list line moved; re-point N13"
open(sys.argv[2], "w").write(s.replace(a, '  local base="$1" extra=""\n', 1))
MUT
if cmp -s "$DISPATCH" "$WORK/mut-rotpick.sh"; then
  bad "N13 the rotation-exclusion mutant could not be made (the skip line moved)"
else
  make_blocks "$WORK/mut-rotpick.sh" "$PINNED_SH"
  out="$(rotation_tick "$PINNED_SH")"
  [ "$out" = "ASK-1 ASK-2 ASK-1" ] \
    && ok "N13 an exclusion that ignores the skip list off a capacity pass re-starts ASK-1 ($out), so case 16 is load-bearing" \
    || bad "N13 the rotation-exclusion mutant behaves like the fix" "started: [$out]"
fi

# 18. A rotation pass holds on the same count (RULE-2026-12-23-MEMISDISK). When the disk
# cannot be read it goes on, because nothing would clear a hold there.
printf 'echo 0\n' > "$WORK/none.sh"
rotation_gate() {  # rotation_gate <FLOOR_RC>
  cut_block "$DISPATCH" '^# --- CAPACITY-LANE:BEGIN' '^# --- CAPACITY-LANE:END ---$' "$WORK/cap.sh"
  ( REPO="$ROOT"; LIVE=0; RESERVED_RUNS=0; KIPI_DISPATCH_LANES_SH="$WORK/none.sh"; KIPI_DISPATCH_CAPACITY_LANE=0; FLOOR_RC="$1"
    say() { :; }; memory_cause() { :; }
    # shellcheck disable=SC1091
    . "$WORK/cap.sh"; capacity_lane_gate && echo "went on" )
}
out="$(rotation_gate 0)/$(rotation_gate 2)"
[ "$out" = "/went on" ] && ok "18 a rotation pass with no lane free stops; with an unreadable disk it goes on" || bad "18 the rotation pass asks the lane count" "[$out]"

# 19. PR #1547 round 1, major: one tick, 12 GB of disk, 5 GB of memory free. Every start puts its
# 0.4 GB tree on the disk at once and takes 0.1 GB of memory so far, so the memory reading stands still.
burst() {  # burst <dispatch file> -> runs started in one tick
  cut_block "$1" '^# --- CAPACITY-LANE:BEGIN' '^# --- CAPACITY-LANE:END ---$' "$WORK/cap.sh"
  (
    export KIPI_LANE_FLOOR_GB=5 KIPI_LANE_RAM_GB=5 KIPI_LANE_PS_TABLE="$WORK/burst.ps"
    REPO="$ROOT"; KIPI_DISPATCH_CAPACITY_LANE=1; KIPI_DISPATCH_TREES="$WORK/burst"; LIVE_LEDGER="$WORK/burst.tsv"
    say() { :; }; memory_cause() { :; }
    # shellcheck disable=SC1091
    . "$WORK/cap.sh"
    LANES_SH="$LANES"; : > "$LIVE_LEDGER"; : > "$KIPI_LANE_PS_TABLE"
    n=0; KIPI_DISPATCH_RESERVED_PIDS=""
    while [ "$n" -lt 40 ]; do
      LIVE=$n; RESERVED_RUNS=$n
      KIPI_LANE_FREE_GB="$(awk -v n="$n" 'BEGIN { print 12 - 0.4 * n }')"; export KIPI_LANE_FREE_GB
      capacity_lane_gate || break
      n=$((n + 1)); pid=$((500 + n))
      mkdir -p "$KIPI_DISPATCH_TREES/ask-$pid/.git"
      printf '%s\tASK-%s\t/r\n' "$pid" "$pid" >> "$LIVE_LEDGER"
      printf '%s 1 97656\n' "$pid" >> "$KIPI_LANE_PS_TABLE"
      KIPI_DISPATCH_RESERVED_PIDS="$KIPI_DISPATCH_RESERVED_PIDS $pid"
    done
    echo "$n"
  )
}
out="$(burst "$DISPATCH")"
[ "$out" = "8" ] && ok "19 one tick starts the 8 runs its first count allowed" || bad "19 a tick starts what its first count allowed" "[$out]"
sed 's/KIPI_LANE_STARTED_PIDS="$seen" //' "$DISPATCH" > "$WORK/mut-owed.sh"
out="$(burst "$WORK/mut-owed.sh")"
[ "$out" = "17" ] && ok "N20 a count that forgets the memory of started runs starts $out, so case 19 is load-bearing" || bad "N20 the burst behaves like the fix" "[$out]"

# 20 to 22. A run that dies at launch (ASK-7759, 2026-12-23) ended the tick with lanes free.
make_blocks "$DISPATCH" "$PINNED_SH"
out="$(DEAD="ASK-2" scenario 6.9)"
[ "$out" = "ASK-2 ASK-3 ASK-4" ] && ok "20 one run that dies at launch: the tick goes on and the dead run holds no lane" || bad "20 a dead run ends the tick or holds a lane" "[$out]"
out="$(DEAD="ASK-2 ASK-3" scenario 8.9)"
[ "$out" = "ASK-2 ASK-3" ] && ok "21 two in a row end the tick: that is the machine" || bad "21 two dead runs in a row" "[$out]"
out="$(DEAD="ASK-2 ASK-4" scenario 8.9)"
[ "$out" = "ASK-2 ASK-3 ASK-4 ASK-5" ] && ok "22 two dead runs with a live one between them do not" || bad "22 two dead runs apart" "[$out]"

# 23. THE REPAIR TURN (ASK-7444): the refusal's mark gives its repo the next pass, once, ahead of
# what the rotation chose. The reviewer's own line writes the mark. Real slug reader, real git remotes.
for r in ks alpha; do git init -q "$WORK/turn/$r"; git -C "$WORK/turn/$r" remote add origin "https://github.com/o/$r.git"; done
mark() { sed -n '/repair-turns" \\$/,/|| true$/p' "$ROOT/q-system/.q-system/scripts/pr-review-agent.sh" > "$WORK/mark.sh"
  HOME="$WORK/turn" REVIEW_SLUG="$1" bash "$WORK/mark.sh"; }
turn() {  # turn <dispatch file> <slot taken> <live paths>: the target of two passes, and the marks left
  sed -n '/^REPAIR_TURNS=/,/^}/p' "$1" > "$WORK/turnfile.sh"
  cut_block "$1" '^# --- REPAIR TURN:BEGIN' '^# --- REPAIR TURN:END' "$WORK/turnblock.sh"
  HOME="$WORK/turn" REPO="$ROOT" LIVE_REPOS="$3" SLOT_TAKEN="$2" W="$WORK" bash -c '
    set -uo pipefail; unset KIPI_SLUG_REGISTRY KIPI_DISPATCH_TARGETS; say() { :; }; . "$W/turnfile.sh"
    PICKS="$(printf "%s\t%s\n" alpha "$W/turn/alpha" ks "$W/turn/ks")"
    for p in 1 2; do TARGET_NAME=alpha; TARGET_PATH="$W/turn/alpha"; SHARED_LANE=0; . "$W/turnblock.sh"
      printf "%s:%s " "$TARGET_NAME" "$SHARED_LANE"; done; ls "$HOME/.config/kipi/repair-turns" | tr "\n" " "'
}
mark o/ks; out="$(turn "$DISPATCH" 0 "")"
[ "$out" = "ks:0 alpha:0 " ] && ok "23a the refused repo goes first, once" || bad "23a the refused repo goes first, once" "[$out]"
mark o/ks; out="$(turn "$DISPATCH" 0 "$WORK/turn/ks")"
[ "$out" = "ks:1 alpha:0 " ] && ok "23b a busy repo gets it through the shared-files gate" || bad "23b busy repo" "[$out]"
mark o/ks; out="$(turn "$DISPATCH" 1 "")"
[ "$out" = "alpha:0 alpha:0 o__ks " ] && ok "23c the urgent slot goes first and the mark waits" || bad "23c urgent slot" "[$out]"
rm -f "$WORK/turn/.config/kipi/repair-turns/"*; mark o/other; out="$(turn "$DISPATCH" 0 "")"
[ "$out" = "alpha:0 alpha:0 o__other " ] && ok "23d another repo's mark moves nothing" || bad "23d another repo's mark" "[$out]"
turn_breaks() {  # each break must change 23a or 23b
  local n e want live
  while IFS='~' read -r n live want e; do
    sed "$e" "$DISPATCH" > "$WORK/turn-broken.sh"; rm -f "$WORK/turn/.config/kipi/repair-turns/"*; mark o/ks
    out="$(turn "$WORK/turn-broken.sh" 0 "${live:+$WORK/turn/ks}")"
    if cmp -s "$DISPATCH" "$WORK/turn-broken.sh"; then bad "23-neg $n" "the break did not apply"
    elif [ "$out" = "$want" ]; then bad "23-neg $n" "still [$out]"; else ok "23-neg $n goes red"; fi
  done <<'EOF'
mark kept~~ks:0 alpha:0 ~s/rm -f "\$TURN_FILE" 2>.dev.null/true/
gate skipped~busy~ks:1 alpha:0 ~s/then SHARED_LANE=1; fi$/then :; fi/
turn ignored~~ks:0 alpha:0 ~s/^if \[ "\$SLOT_TAKEN" = "0" \]; then$/if false; then/
EOF
}
turn_breaks

# A repo remembered as empty is asked again when a refusal waits there.
: > "$WORK/empty.tsv"; note "$DISPATCH" alpha 0 1000
out="$(picklist "$DISPATCH" 1600)|$(TURN_AT=/repos/alpha picklist "$DISPATCH" 1600)"
[ "$out" = "home beta|home alpha beta" ] && ok "23e the empty-repo memory does not hide a waiting repair" \
  || bad "23e empty-repo memory" "[$out]"

# 24. A repair that the shared-files gate refuses keeps its repo in the tick, with no list of ready
# tickets beside it (the board was not read).
out="$(sed -n '/^parallel_lane_gate() {/,/^}/p' "$DISPATCH" > "$WORK/gate24.sh"; printf 'import sys; sys.exit(1)\n' > "$WORK/no.py"
  W="$WORK" bash -c 'set -uo pipefail; say() { :; }; live_issues_in() { :; }; LOG=/dev/null; PARALLEL_PY="$W/no.py"
    SHARED_LANE=1; CAPACITY_LANE=1; TARGET_PATH=/r; TARGET_NAME=ks; READY_IDS_FILE=""; . "$W/gate24.sh"
    for r in "" ASK-9; do NEXT=ASK-9; REVIEW_NEXT="$r"; PASS_ASK_ON=0; parallel_lane_gate; printf "%s:%s " "$PASS_REFUSED" "$PASS_ASK_ON"; done')"
[ "$out" = "ASK-9:0 ASK-9:1 " ] && ok "24 a refused repair keeps its repo" || bad "24 a refused repair keeps its repo" "[$out]"

echo "== $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
