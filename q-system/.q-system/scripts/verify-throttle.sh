#!/usr/bin/env bash
# verify-throttle.sh <verify.sh> [args...]
# Runs verify.sh one at a time per machine, at low CPU priority.
#
# why (2026-12-16): four agent lanes ran `verify.sh --staged` at once. Each run
# starts its own pytest and its own LUAR voice-model workers, so the machine sat
# at a load average of 430 to 490, the founder's machine was unusable, and every
# commit check ran past its deadline (rc=124, twice per lane). Founder: "Your work
# is jamming the CPU for the machine. How can we throttle this?"
#
# - One run at a time: a mkdir lock under ~/.local/state/kipi. A lock whose
#   holder pid is dead is stale and is taken over.
# - Low priority: the run is niced, so the founder's apps win the CPU.
# - CI is exempt: a CI runner is its own machine. Nested runs are exempt (the
#   KIPI_VERIFY_THROTTLED flag), so verify calling verify never deadlocks.
set -u
target=$1; shift
export KIPI_VERIFY_THROTTLED=1
nice_n=${KIPI_VERIFY_NICE:-15}
if [ -n "${CI:-}" ]; then
  exec nice -n "$nice_n" bash "$target" "$@"
fi
state=${KIPI_VERIFY_LOCK_DIR:-$HOME/.local/state/kipi}
lock="$state/verify.lock"
wait_s=${KIPI_VERIFY_LOCK_WAIT:-3600}
mkdir -p "$state"
start=$SECONDS
announced=0
until mkdir "$lock" 2>/dev/null; do
  holder=$(cat "$lock/pid" 2>/dev/null || true)
  if [ -n "$holder" ] && ! kill -0 "$holder" 2>/dev/null; then
    rm -f "$lock/pid"; rmdir "$lock" 2>/dev/null; continue
  fi
  if [ $((SECONDS - start)) -ge "$wait_s" ]; then
    echo "verify-throttle: another verify.sh (pid ${holder:-?}) held the machine lock for ${wait_s}s; refusing rather than piling on" >&2
    exit 75
  fi
  if [ "$announced" = 0 ]; then
    echo "verify-throttle: waiting for verify.sh pid ${holder:-?} to finish (one run per machine)" >&2
    announced=1
  fi
  sleep 5
done
echo $$ > "$lock/pid"
trap 'rm -f "$lock/pid"; rmdir "$lock" 2>/dev/null' EXIT
nice -n "$nice_n" bash "$target" "$@"
