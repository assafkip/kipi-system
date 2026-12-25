#!/usr/bin/env bash
# ASK-7417: the lane launcher is sized by the machine, not by a fixed number.
#
# The cases drive the real launcher with only its readings and worker stubbed:
#   1. 5.3 GB free (floor 5 GB) starts no lane;
#   2. 6.3 GB free starts exactly 3 lanes before any finishes;
#   3. load 80 on 10 cores stops no lane, and without --start nothing starts;
#   4. a founder .kipi-no-dispatch hold and a pacer hold each stop every lane;
#   5. a mutant with the disk term removed starts a lane at 5.3 GB, so these
#      cases fail on it;
#   6. memory that new runs would push into swap counts as disk.
set -uo pipefail
export KIPI_LANE_RAM_GB=64   # plenty, so only case 6 is about memory

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
LANES="${KIPI_LANES_UNDER_TEST:-$SCRIPTS/linear-lanes.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }
n() { { grep -c . "$1" 2>/dev/null || echo 0; } | head -1; }

[ -f "$LANES" ] || { echo "FATAL: launcher not found at $LANES"; exit 1; }
WORK="$(mktemp -d)"
LANES_PID=""
cleanup() {
  [ -n "$LANES_PID" ] && kill -TERM "$LANES_PID" 2>/dev/null || true
  [ -n "$LANES_PID" ] && wait "$LANES_PID" 2>/dev/null || true
  rm -rf "$WORK" 2>/dev/null || true
}
trap cleanup EXIT

mkdir -p "$WORK/starts" "$WORK/logs"
cat > "$WORK/worker" <<'EOF'
#!/usr/bin/env bash
id=""
while [ $# -gt 0 ]; do
  case "$1" in
    --issue) id="${2:-}"; shift ;;
  esac
  shift || true
done
[ -n "$id" ] || exit 2
echo "START $id" >> "$CALLS"
touch "$STARTS/$id"
while [ ! -e "$RELEASE" ]; do sleep 0.05; done
echo "END $id" >> "$CALLS"
exit 0
EOF
chmod +x "$WORK/worker"

export CALLS="$WORK/calls.txt" STARTS="$WORK/starts" RELEASE="$WORK/release"
export KIPI_LANE_WORKER="$WORK/worker"
export KIPI_LANE_FLOOR_GB=5
export KIPI_LANE_LOG_DIR="$WORK/logs"
export KIPI_LANE_POLL=0.1
export KIPI_LANE_HOLD_FILE="$WORK/no-hold"

start_lanes() {  # start_lanes <ids...>, background
  : > "$CALLS"
  rm -f "$STARTS"/* "$RELEASE" 2>/dev/null || true
  KIPI_LANE_FREE_GB="$FREE_GB" bash "$LANES" --start "$@" > "$WORK/run.out" 2>&1 &
  LANES_PID=$!
}

stop_lanes() {
  touch "$RELEASE"
  wait "$LANES_PID" 2>/dev/null
  LANES_PID=""
}

started_count() { { grep -c '^START ' "$CALLS" 2>/dev/null || echo 0; } | head -1; }

# --- 1: 5.3 GB free against a 5 GB floor, 0.4 GB per lane ------------------
FREE_GB=5.3
: > "$CALLS"; rm -f "$STARTS"/* "$RELEASE" 2>/dev/null || true
touch "$RELEASE"   # a mutant that starts a lane must fail, not hang the suite
KIPI_LANE_FREE_GB="$FREE_GB" bash "$LANES" --start ASK-7417-A ASK-7417-B > "$WORK/run.out" 2>&1
rc=$?
if [ "$rc" = "0" ] && [ "$(started_count)" = "0" ]; then
  ok "5.3 GB free starts 0 lanes"
else
  bad "5.3 GB free starts 0 lanes" "rc=$rc starts=$(started_count) out=$(cat "$WORK/run.out")"
fi

# --- 2: 6.3 GB free, three lanes -------------------------
FREE_GB=6.3
start_lanes ASK-7417-A ASK-7417-B ASK-7417-C ASK-7417-D ASK-7417-E
DEADLINE=$((SECONDS + 15))
while [ "$(started_count)" -lt 3 ] && [ "$SECONDS" -lt "$DEADLINE" ]; do sleep 0.05; done
sleep 0.5
if [ "$(started_count)" = "3" ]; then
  ok "6.3 GB free starts exactly 3 lanes"
else
  bad "6.3 GB free starts exactly 3 lanes" "starts=$(started_count) out=$(cat "$WORK/run.out")"
fi
stop_lanes
if [ "$(started_count)" = "5" ]; then
  ok "the remaining ids run as the first lanes finish"
else
  bad "the remaining ids run as the first lanes finish" "starts=$(started_count) out=$(cat "$WORK/run.out")"
fi

# --- 3b: load never stops a lane (RULE-2026-12-23-NOLOADSTOP). Load 80 on 10 cores is given
# both ways the count ever read it: the old seam, and os.getloadavg through a python3 shim.
mkdir -p "$WORK/py"
printf 'import os\nos.getloadavg = lambda: (80.0, 80.0, 80.0)\nos.cpu_count = lambda: 10\n' > "$WORK/py/sitecustomize.py"
got="$(PYTHONPATH="$WORK/py" KIPI_LANE_FREE_GB=6.3 bash "$LANES" --capacity)/$(KIPI_LANE_LOAD_PER_CORE=8 KIPI_LANE_FREE_GB=6.3 bash "$LANES" --capacity)"
if [ "$got" = "3/3" ]; then
  ok "load 80 on 10 cores with disk for 3 lanes gives 3"
else
  bad "load 80 on 10 cores with disk for 3 lanes gives 3" "got $got"
fi

# --- 6: memory counts as disk (RULE-2026-12-23-MEMISDISK). 12 GB of disk is 7 over the floor.
# With 5 GB of memory free, 8 runs need 3.2 of disk and 3.8 of swap; a ninth needs 8.5.
# With no memory reading every run counts in full: 4 runs need 6.0, a fifth 7.5.
cap_at() { KIPI_LANE_FREE_GB=12 KIPI_LANE_RAM_GB="$1" bash "${2:-$LANES}" --capacity; }
printf '#!/bin/sh\nexit 1\n' > "$WORK/sysctl"; chmod +x "$WORK/sysctl"
got="$(cap_at 64)/$(cap_at 5)/$(KIPI_LANE_RAM_GB= KIPI_LANE_FREE_GB=12 PATH="$WORK:$PATH" bash "$LANES" --capacity)"
if [ "$got" = "17/8/4" ]; then
  ok "12 GB of disk: 17 lanes with memory free, 8 with 5 GB free, 4 when memory cannot be read"
else
  bad "short memory lowers the count" "got $got, want 17/8/4"
fi
sed 's/swap = (n + 1) \* run - ram;/swap = 0;/' "$LANES" > "$SCRIPTS/.lanes-mut-$$.sh"
got="$(cap_at 5 "$SCRIPTS/.lanes-mut-$$.sh")"; rm -- "$SCRIPTS/.lanes-mut-$$.sh"
[ "$got" = "17" ] && ok "mutant: a count that ignores memory gives 17, so case 6 can go red" || bad "case 6 mutant" "got $got"

# --- 6a: the reading itself (ASK-7562). Pages of 16 KB as on 2026-12-24 at 12:14: 31452 free, 112
# purgeable, 141207 of file cache under the 157722 macOS keeps. That is 0.52 GB: 5 runs need 2.0 of
# disk and 4.98 of swap, a sixth 8.5. memory_pressure called it 43% free (7.4 GB), which gives 9.
# With 300000 pages of cache 142278 can go: 2.85 GB, and the sixth fits.
mkdir "$WORK/mem"
printf '#!/bin/sh\necho "System-wide memory free percentage: 43%%"\n' > "$WORK/mem/memory_pressure"
printf '#!/bin/sh\ncase "$*" in *filecache_min*) printf "16384\\n31452\\n112\\n%%s\\n157722\\n" "$CACHE" ;; *) echo 17179869184 ;; esac\n' > "$WORK/mem/sysctl"
chmod +x "$WORK/mem/memory_pressure" "$WORK/mem/sysctl"
real_at() { CACHE="$1" KIPI_LANE_RAM_GB= KIPI_LANE_FREE_GB=12 PATH="$WORK/mem:$PATH" bash "$LANES" --capacity; }
got="$(real_at 141207)/$(real_at 300000)"
[ "$got" = "5/6" ] && ok "memory in use by programs is not counted as free" \
  || bad "the memory reading" "got $got, want 5/6 (9 is memory_pressure's number)"

# --- 6b: a run just started owes the memory it has not taken. 11 holds 0.1 GB (owes 1.0), 12 and
# its child hold 1.1 (owes 0), 13 ended (owes 0). 5 GB free becomes 4: 7 runs, not 8.
printf '11 1 97656\n12 1 500000\n21 12 600000\n99 1 900000\n' > "$WORK/ps.table"
owed_at() { KIPI_LANE_FREE_GB=12 KIPI_LANE_RAM_GB=5 KIPI_LANE_PS_TABLE="$WORK/ps.table" KIPI_LANE_STARTED_PIDS="$1" bash "$LANES" --capacity; }
got="$(owed_at "")/$(owed_at "12 13")/$(owed_at "11 12 13")"
[ "$got" = "8/8/7" ] && ok "a run just started is charged the memory it has not taken, and only that" \
  || bad "memory owed by started runs" "got $got, want 8/8/7"

# --- 3c: without --start nothing starts, with ids or without ------------------
printf '#!/bin/bash\ncase "$*" in *--ready-json*) echo "{\\"ready\\": [{\\"id\\": \\"ASK-7417-R\\"}]}" ;; *) echo "START $*" >> "%s" ;; esac\n' "$CALLS" > "$WORK/worker-ready"
: > "$CALLS"
out="$(KIPI_LANE_WORKER="$WORK/worker-ready" KIPI_LANE_FREE_GB=6.3 bash "$LANES" 2>&1; \
       KIPI_LANE_WORKER="$WORK/worker-ready" KIPI_LANE_FREE_GB=5.5 bash "$LANES" ASK-7417-A ASK-7417-B 2>&1)"
if [ "$(started_count)" = "0" ] && grep -q "capacity: 3 lane" <<<"$out" && grep -q "plan: ASK-7417-R would start" <<<"$out" \
   && grep -q "plan: ASK-7417-A would start" <<<"$out" && grep -q "plan: ASK-7417-B would wait" <<<"$out"; then
  ok "without --start it prints the capacity and the plan and starts nothing"
else
  bad "without --start nothing starts" "starts=$(started_count) out=$out"
fi

# --- 4: both hold writers stop every lane ----------------------------------
for text in "FOUNDER HOLD: no dispatch until the Ergo route is proven" \
            "PACER usage pause (usage-pacer.py): account at 70%"; do
  printf '%s\n' "$text" > "$WORK/hold"
  FREE_GB=6.3
  : > "$CALLS"; rm -f "$STARTS"/* "$RELEASE" 2>/dev/null || true
  touch "$RELEASE"
  KIPI_LANE_FREE_GB="$FREE_GB" \
    KIPI_LANE_HOLD_FILE="$WORK/hold" bash "$LANES" --start ASK-7417-A ASK-7417-B > "$WORK/run.out" 2>&1
  if [ "$(started_count)" = "0" ]; then
    ok "hold ('${text%%:*}') stops every lane"
  else
    bad "hold ('${text%%:*}') stops every lane" "starts=$(started_count) out=$(cat "$WORK/run.out")"
  fi
done

# --- 5: the disk term must have teeth --------------------------------------
MUT="$WORK/linear-lanes-mutant.sh"
sed 's/^    print n$/    print 99/' "$LANES" > "$MUT"
if cmp -s "$LANES" "$MUT"; then
  bad "the disk-term mutant was created" "sed did not change the launcher"
else
  : > "$CALLS"; rm -f "$STARTS"/* "$RELEASE" 2>/dev/null || true
  touch "$RELEASE"
  KIPI_LANE_FREE_GB=5.3 \
    bash "$MUT" --start ASK-7417-A > "$WORK/mutant.out" 2>&1
  if [ "$(started_count)" -gt 0 ]; then
    ok "a mutant that drops the disk term starts a lane at 5.3 GB, so this test fails on it"
  else
    bad "the disk-term mutant escaped: no lane started at 5.3 GB" "out=$(cat "$WORK/mutant.out")"
  fi
fi

# 6. A failed lane makes the run exit non-zero (PR #1284 review, major 1).
printf 'exit 1\n' > "$WORK/worker-fail"; printf 'exit 0\n' > "$WORK/worker-ok"
rc=0
KIPI_LANE_WORKER="$WORK/worker-fail" KIPI_LANE_FREE_GB=10 KIPI_LANE_POLL=0.01 \
  bash "$LANES" --start ASK-9001 >/dev/null 2>&1 || rc=$?
[ "$rc" -ne 0 ] && ok "a lane that exits 1 makes the launcher exit non-zero" \
  || bad "a lane that exits 1 makes the launcher exit non-zero" "rc=$rc"
rc=0
KIPI_LANE_WORKER="$WORK/worker-ok" KIPI_LANE_FREE_GB=10 KIPI_LANE_POLL=0.01 \
  bash "$LANES" --start ASK-9002 >/dev/null 2>&1 || rc=$?
[ "$rc" -eq 0 ] && ok "all lanes exiting 0 leaves the launcher at 0" \
  || bad "all lanes exiting 0 leaves the launcher at 0" "rc=$rc"

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]