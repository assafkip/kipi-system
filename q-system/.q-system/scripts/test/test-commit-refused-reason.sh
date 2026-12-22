#!/usr/bin/env bash
# A refused runner commit names its check in the attempts ledger (ASK-7560).
#
# The worker's own commit_runner_edits and no-PR bump_attempt line are lifted
# from the script under test, so the same cases run against a worker from before
# ASK-7748: there the recorded reason is still "(no output)". On current main
# the named check is already recorded, and a hook with no 🥊 line keeps the lib's
# truthful "no lefthook summary" reason.
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$SCRIPTS/linear-worker.sh}"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL + 1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }
[ -f "$WORKER" ] || { echo "FATAL: linear-worker.sh not found at $WORKER"; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
LOG="$WORK/worker.log"; : > "$LOG"; export LOG
lift() { awk -v n="$1" '$0 ~ "^"n"\\(\\) \\{" {on=1} on {print} on && /^}/ {exit}' "$WORKER"; }
# The sentinel list is built by a loop on main (ASK-7806) and was one populated
# assignment before it. Lift whichever form the worker under test carries.
sentinel_defs() {
  if grep -q '^RUNNER_DISPATCH_CLEARED=' "$WORKER"; then
    local block
    block="$(sed -n '/^RUNNER_DISPATCH_CLEARED=/,/^unset _s$/p' "$WORKER")"
    printf '%s\n' "$block" | grep -q '^unset _s$' || return 1
    printf '%s\n' "$block"
  else
    local line
    line="$(grep '^RUNNER_SENTINEL_EXCLUDES=(' "$WORKER")"
    printf '%s\n' "$line" | grep -q ':(exclude)' || return 1
    printf '%s\n' "$line"
  fi
}
LIB="$WORK/lib.sh"
{
  echo 'TS() { date -u +%Y-%m-%dT%H:%M:%SZ; }'
  echo 'say() { echo "$(TS) $*" | tee -a "$LOG"; }'
  sentinel_defs || { echo "FATAL: could not lift the sentinel list from $WORKER" >&2; exit 1; }
  for f in commit_runner_edits bump_attempt; do
    body="$(lift "$f")"
    [ -n "$body" ] || { echo "FATAL: could not lift $f() from $WORKER" >&2; exit 1; }
    printf '%s\n' "$body"
  done
} > "$LIB"
# shellcheck disable=SC1090
. "$LIB"
# shellcheck disable=SC1090
. "$SCRIPTS/no-pr-reason-lib.sh"

LEDGER="$SCRIPTS/attempts-ledger.py"
ATTEMPTS="$WORK/linear-worker-attempts.json"
ISSUE=ASK-811
BRANCH=sana/ask-811
COMMIT_REFUSED_WHY=""

TREE="$WORK/tree"
git init -q "$TREE"
git -C "$TREE" config user.email t@t
git -C "$TREE" config user.name t
echo base > "$TREE/seed"
git -C "$TREE" add seed
git -C "$TREE" commit -q -m seed
mkdir -p "$TREE/.git/hooks"
git -C "$TREE" config core.hooksPath "$TREE/.git/hooks"
echo "edited by the runner" > "$TREE/runner-output.txt"

why_of() {
  python3 -c 'import json,sys
try:
    print(json.load(open(sys.argv[1])).get(sys.argv[2], {}).get("why", ""))
except Exception:
    pass' "$ATTEMPTS" "$ISSUE" 2>/dev/null
}
# Run the worker's own no-PR ledger line, lifted by text so this test follows
# the shipped expression. A stub bump_attempt is not used: the real one writes
# the attempts ledger through attempts-ledger.py.
REASON_LINE="$(grep -F 'bump_attempt "$ISSUE" "' "$WORKER" \
  | grep -F 'opened no PR on $BRANCH (no output)' | head -1 | sed 's/^[[:space:]]*//')"
[ -n "$REASON_LINE" ] || bad "could not find the worker's no-PR bump_attempt line"
record_reason() { ( eval "$REASON_LINE" ); }

refuse_with() { # refuse_with <hook-body>
  printf '%s\n' "$1" > "$TREE/.git/hooks/pre-commit"
  chmod +x "$TREE/.git/hooks/pre-commit"
  COMMIT_REFUSED_WHY=""
  commit_runner_edits "$TREE" "$ISSUE" "runner edits"
  COMMIT_RC=$?
}

# 1. A lefthook-style 🥊 summary names its check.
refuse_with '#!/bin/sh
echo "🥊 linear-identity: refused"
exit 1'
[ "$COMMIT_RC" = "2" ] && ok "the fake hook refused the commit" \
  || bad "the fake hook refused the commit" "rc=$COMMIT_RC log=$(tail -5 "$LOG")"
[ "$COMMIT_REFUSED_WHY" = "commit refused by linear-identity" ] \
  && ok "commit_runner_edits names the refusing check" \
  || bad "commit_runner_edits names the refusing check" "why='$COMMIT_REFUSED_WHY'"
record_reason
[ "$(why_of)" = "commit refused by linear-identity" ] \
  && ok "the attempts-ledger reason is exactly 'commit refused by linear-identity'" \
  || bad "the attempts-ledger reason is exactly 'commit refused by linear-identity'" "why='$(why_of)'"

# 2. No 🥊 summary at all: keep the lib's truthful no-summary reason.
refuse_with '#!/bin/sh
echo "plain hook says no"
exit 1'
[ "$COMMIT_RC" = "2" ] && ok "a plain hook refusal also returns 2" \
  || bad "a plain hook refusal also returns 2" "rc=$COMMIT_RC"
[ "$COMMIT_REFUSED_WHY" = "commit refused by a pre-commit hook (no lefthook summary)" ] \
  && ok "a hook with no 🥊 line keeps the no-lefthook-summary reason" \
  || bad "a hook with no 🥊 line keeps the no-lefthook-summary reason" "why='$COMMIT_REFUSED_WHY'"
record_reason
[ "$(why_of)" = "commit refused by a pre-commit hook (no lefthook summary)" ] \
  && ok "the ledger records the no-lefthook-summary reason" \
  || bad "the ledger records the no-lefthook-summary reason" "why='$(why_of)'"

echo "PASS: $PASS  FAIL: $FAIL"
[ "$FAIL" -eq 0 ]
