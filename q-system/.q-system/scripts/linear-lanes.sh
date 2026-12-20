#!/usr/bin/env bash
# linear-lanes.sh: drain independent issues through concurrent linear-worker.sh
# runs, one worktree per lane (RULE-2026-12-19-DRAIN, ASK-7417).
#
# The lane count is measured, never fixed. Before every new lane:
#   - free disk must hold the worktree-disk-floor floor (5 GB by default) plus
#     0.4 GB for each lane the reading allows;
#   - the 1-minute load average per core must be under 1.5;
#   - free plus inactive memory must be over 2 GB.
#
# Existing guards are reused: worktree-disk-floor.py supplies the disk reading
# and floor, verify-throttle.sh already serializes each lane's verify.sh, and
# the pacer's .kipi-no-dispatch hold is honoured before any launch. A founder
# hold in the same file stops every new lane too.
#
# Usage:
#   linear-lanes.sh [--repo PATH] [--worker PATH] [--hold-file PATH]
#                   [--log-dir DIR] [ASK-123 ...]
#   linear-lanes.sh --capacity
#
# --capacity prints the measured lane count (lane_capacity below) and exits. It
# starts nothing. kipi-dispatch.sh reads it before each extra run in a busy repo
# (ASK-7444), so the dispatcher reuses this formula instead of keeping a copy.
#
# With no issue ids, the worker's --ready-json pick list feeds the queue. With
# ids, exactly those are offered, in order. A lane exits when the offered queue
# is exhausted or no measured lane can start. A hold never kills a running lane;
# it stops new ones and lets the active ones finish.
#
# Test seams: KIPI_LANE_FREE_GB, KIPI_LANE_FLOOR_GB, KIPI_LANE_LOAD_PER_CORE,
# KIPI_LANE_MEM_GB, KIPI_LANE_WORKER, KIPI_LANE_HOLD_FILE, KIPI_LANE_LOG_DIR,
# KIPI_LANE_POLL.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
WORKER="${KIPI_LANE_WORKER:-$SCRIPT_DIR/linear-worker.sh}"
TARGET_REPO="${KIPI_LANE_REPO:-${KIPI_TARGET_REPO:-}}"
HOLD_FILE="${KIPI_LANE_HOLD_FILE:-}"
LOG_DIR="${KIPI_LANE_LOG_DIR:-${KIPI_STATE_DIR:-$HOME/.config/kipi}/linear-lanes}"
POLL="${KIPI_LANE_POLL:-1}"

usage() {
  sed -n '2,30p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

QUEUE=()
CAPACITY_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --capacity) CAPACITY_ONLY=1 ;;
    --repo) shift; TARGET_REPO="${1:-}" ;;
    --worker) shift; WORKER="${1:-}" ;;
    --hold-file) shift; HOLD_FILE="${1:-}" ;;
    --log-dir) shift; LOG_DIR="${1:-}" ;;
    -h|--help) usage; exit 0 ;;
    --) shift; while [ $# -gt 0 ]; do QUEUE+=("$1"); shift; done ;;
    -*) echo "linear-lanes: unknown arg: $1" >&2; exit 1 ;;
    *) QUEUE+=("$1") ;;
  esac
  shift || true
done

[ -n "$TARGET_REPO" ] || TARGET_REPO="$ROOT"
[ -n "$HOLD_FILE" ] || HOLD_FILE="$TARGET_REPO/.kipi-no-dispatch"
mkdir -p "$LOG_DIR" 2>/dev/null || true
RUN_LOG="$LOG_DIR/linear-lanes.log"
SEEN_DIR="$(mktemp -d "${TMPDIR:-/tmp}/linear-lanes.XXXXXX")" || exit 1

TS() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "$(TS) $*" | tee -a "$RUN_LOG"; }

ACTIVE=""
cleanup() { rm -rf "$SEEN_DIR" 2>/dev/null || true; }
trap cleanup EXIT
trap 'STOP=1; for pair in $ACTIVE; do kill -TERM "${pair%%:*}" 2>/dev/null || true; done' TERM INT

is_num() {
  case "${1:-}" in
    ''|*[!0-9.]*|*.*.*) return 1 ;;
    *) return 0 ;;
  esac
}

# -> "<free_gb> <floor_gb>", or nothing when the existing guard cannot answer.
disk_reading() {
  local free="${KIPI_LANE_FREE_GB:-}" floor="${KIPI_LANE_FLOOR_GB:-}"
  if [ -n "$free" ]; then
    [ -n "$floor" ] || floor=5
    if is_num "$free" && is_num "$floor"; then
      printf '%s %s\n' "$free" "$floor"
      return 0
    fi
    return 1
  fi
  local line rc
  line="$(python3 "$SCRIPT_DIR/worktree-disk-floor.py" --check </dev/null 2>/dev/null)"
  rc=$?
  [ "$rc" -eq 2 ] && return 1
  free="$(printf '%s\n' "$line" | sed -n 's/^disk-floor: \([0-9][0-9.]*\) GB free, floor \([0-9][0-9.]*\) GB.*/\1/p' | head -1)"
  floor="$(printf '%s\n' "$line" | sed -n 's/^disk-floor: \([0-9][0-9.]*\) GB free, floor \([0-9][0-9.]*\) GB.*/\2/p' | head -1)"
  if is_num "$free" && is_num "$floor"; then
    printf '%s %s\n' "$free" "$floor"
    return 0
  fi
  return 1
}

load_per_core() {
  local value="${KIPI_LANE_LOAD_PER_CORE:-}"
  if [ -n "$value" ]; then
    is_num "$value" || return 1
    printf '%s\n' "$value"
    return 0
  fi
  python3 - <<'PY'
import os
try:
    cores = os.cpu_count() or 1
    print("%.4f" % (os.getloadavg()[0] / cores))
except Exception:
    raise SystemExit(1)
PY
}

free_inactive_gb() {
  local value="${KIPI_LANE_MEM_GB:-}"
  if [ -n "$value" ]; then
    is_num "$value" || return 1
    printf '%s\n' "$value"
    return 0
  fi
  if command -v vm_stat >/dev/null 2>&1; then
    local pagesize
    pagesize="$(sysctl -n hw.pagesize 2>/dev/null || echo 4096)"
    vm_stat 2>/dev/null | awk -v ps="$pagesize" '
      /Pages free/     { f = $3 }
      /Pages inactive/ { i = $3 }
      END {
        gsub(/\./, "", f); gsub(/\./, "", i)
        if (f == "" || i == "") exit 1
        printf "%.4f\n", (f + i) * ps / 1073741824
      }'
    return $? 
  fi
  if [ -r /proc/meminfo ]; then
    awk '/^MemFree:/{f=$2} /^Inactive:/{i=$2}
         END { if (f == "" || i == "") exit 1
               printf "%.4f\n", (f + i) / 1048576 }' /proc/meminfo
    return $?
  fi
  return 1
}

# -> how many lanes this reading allows in total. 0 on any unreadable guard.
lane_capacity() {
  local reading free floor load mem
  reading="$(disk_reading)" || { echo 0; return 0; }
  read -r free floor <<<"$reading"
  load="$(load_per_core)" || { echo 0; return 0; }
  mem="$(free_inactive_gb)" || { echo 0; return 0; }
  is_num "$free" && is_num "$floor" && is_num "$load" && is_num "$mem" || { echo 0; return 0; }
  awk -v free="$free" -v floor="$floor" -v lpc="$load" -v mem="$mem" 'BEGIN {
    if (lpc >= 1.5 || mem <= 2) { print 0; exit }
    n = int((free - floor) / 0.4)
    if (n < 0) n = 0
    print n
  }'
}

# Before the hold file and the queue: a capacity read claims, holds and
# launches nothing (ASK-7444).
if [ "$CAPACITY_ONLY" = "1" ]; then
  lane_capacity
  exit 0
fi

active_count() {
  local n=0 pair
  for pair in $ACTIVE; do n=$((n + 1)); done
  printf '%s\n' "$n"
}

next_id() {
  local id
  NEXT_ID=""
  while [ "${#QUEUE[@]}" -gt 0 ]; do
    id="${QUEUE[0]}"
    QUEUE=("${QUEUE[@]:1}")
    [ -n "$id" ] || continue
    [ -e "$SEEN_DIR/$id" ] && continue
    NEXT_ID="$id"
    return 0
  done
  return 1
}

refresh_queue() {
  local ids
  ids="$(bash "$WORKER" --ready-json ${TARGET_REPO:+--repo "$TARGET_REPO"} 2>>"$RUN_LOG" \
        | python3 -c 'import json,sys
try:
    d = json.load(sys.stdin)
except Exception:
    raise SystemExit(1)
for row in d.get("ready", []):
    ident = row.get("id") or ""
    if ident:
        print(ident)' 2>>"$RUN_LOG")" || return 1
  QUEUE=()
  while IFS= read -r id; do
    [ -n "$id" ] && QUEUE+=("$id")
  done <<<"$ids"
  return 0
}

launch_lane() {
  local id="$1" log="$LOG_DIR/linear-lane-$1.log"
  local -a cmd=(bash "$WORKER" --apply --issue "$id")
  [ -n "$TARGET_REPO" ] && cmd+=(--repo "$TARGET_REPO")
  printf '\n===== lane %s %s =====\n' "$id" "$(TS)" >>"$log"
  "${cmd[@]}" >>"$log" 2>&1 &
  local pid=$!
  ACTIVE="${ACTIVE:+$ACTIVE }$pid:$id"
  : >"$SEEN_DIR/$id"
  say "lane start $id pid=$pid active=$(active_count) log=$log"
}

ACTIVE=""
STOP=0
AUTO=0
FAILED=0  # any lane that exits non-zero makes the whole run exit 1 (PR #1284 review)
[ "${#QUEUE[@]}" -eq 0 ] && AUTO=1
LAST_REFRESH=0

while :; do
  NEW_ACTIVE=""
  for pair in $ACTIVE; do
    pid="${pair%%:*}"
    id="${pair#*:}"
    if kill -0 "$pid" 2>/dev/null; then
      NEW_ACTIVE="${NEW_ACTIVE:+$NEW_ACTIVE }$pair"
    else
      rc=0
      wait "$pid" 2>/dev/null || rc=$?
      say "lane done $id pid=$pid rc=$rc"
      [ "$rc" -eq 0 ] || FAILED=1
    fi
  done
  ACTIVE="$NEW_ACTIVE"

  if [ -f "$HOLD_FILE" ]; then
    if [ "$STOP" -eq 0 ]; then
      say "hold: $HOLD_FILE is present ($(head -c 160 "$HOLD_FILE" 2>/dev/null | tr '\n' ' ')); no new lanes"
    fi
    STOP=1
  fi

  if [ "$STOP" -eq 0 ]; then
    if [ "$AUTO" -eq 1 ] && [ "${#QUEUE[@]}" -eq 0 ]; then
      now="$(date +%s)"
      if [ $((now - LAST_REFRESH)) -ge 30 ]; then
        LAST_REFRESH="$now"
        refresh_queue || say "queue: could not read the worker's --ready-json pick list"
      fi
    fi

    id=""
    if next_id; then
      id="$NEXT_ID"
    fi
    if [ -n "$id" ]; then
      capacity="$(lane_capacity)"
      running="$(active_count)"
      if [ "$capacity" -gt "$running" ]; then
        launch_lane "$id"
        continue
      fi
      # No capacity now. Put the id back for after an active lane finishes.
      QUEUE=("$id" "${QUEUE[@]}")
      if [ "$running" -eq 0 ]; then
        say "no lanes: capacity=$capacity (load<1.5, mem>2GB and disk floor+0.4GB/lane required); $id waits"
        break
      fi
    elif [ "$(active_count)" -eq 0 ]; then
      break
    fi
  elif [ "$(active_count)" -eq 0 ]; then
    break
  fi

  sleep "$POLL"
done

[ "$FAILED" -eq 0 ] || say "one or more lanes failed; exiting 1"
exit "$FAILED"
