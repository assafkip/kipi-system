#!/usr/bin/env bash
# ASK-7920: a run-result row names the outcome, not just pr=none.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$ROOT/q-system/.q-system/scripts/linear-worker.sh}"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }
[ -f "$WORKER" ] || { echo "FATAL: linear-worker.sh not found at $WORKER"; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
lift() { awk -v n="$1" '$0 ~ "^"n"\\(\\) \\{" {on=1} on {print} on && /^}/ {exit}' "$WORKER"; }

SCRIPT_DIR="$WORK/bin"; mkdir -p "$SCRIPT_DIR"
ARGS="$WORK/args"
cat > "$SCRIPT_DIR/run_tokens.py" <<EOF
import sys
open("$ARGS", "a").write(" ".join(sys.argv[1:]) + "\n")
EOF
LOG="$WORK/worker.log"; : > "$LOG"
RUN_RESULTS="$WORK/results.log"; : > "$RUN_RESULTS"
TS() { printf '2026-12-23T00:00:00Z'; }
say() { echo "$(TS) $*" >> "$LOG"; }
SID="0f0e0d0c-0b0a-4909-8807-060504030201"

eval "$(lift record_run_tokens)"
RESULT_FN="$(lift emit_run_result)"
[ -z "$RESULT_FN" ] || eval "$RESULT_FN"
eval "$(lift flush_run_tokens)"

run_flush() { # run_flush <pr> <result>
  : > "$ARGS"; : > "$LOG"; : > "$RUN_RESULTS"
  RUN_TOKENS_SID="$SID"; RUN_TOKENS_ISSUE="ASK-1"; RUN_TOKENS_REPO="o/r"; RUN_RESULT="$2"
  flush_run_tokens "$1"
}

run_flush "" idle
grep -q "run-result ASK-1 session=$SID pr=idle" "$LOG" \
  && ok "an idle run reports pr=idle" || bad "idle was not reported as its own result" "$(cat "$LOG")"
grep -q -- "--ticket ASK-1 --repo o/r --pr \$" "$ARGS" \
  && ok "an idle run's token row keeps an empty PR" || bad "the token row got a fake PR" "$(cat "$ARGS")"
grep -q "run-result ASK-1 session=$SID pr=idle" "$RUN_RESULTS" \
  && ok "the private result file carries the idle row" \
  || bad "the private result file missed the idle row" "$(cat "$RUN_RESULTS")"

run_flush "" already-done
grep -q "run-result ASK-1 session=$SID pr=already-done" "$LOG" \
  && ok "a verified no-op reports already-done" || bad "already-done was not reported" "$(cat "$LOG")"

run_flush "" commit-refused
grep -q "run-result ASK-1 session=$SID pr=commit-refused" "$LOG" \
  && ok "a refused runner commit reports commit-refused" || bad "commit-refused was not reported" "$(cat "$LOG")"

run_flush "" ""
grep -q "run-result ASK-1 session=$SID pr=none" "$LOG" \
  && ok "an unclassified no-PR run keeps the legacy pr=none" || bad "the legacy result changed" "$(cat "$LOG")"

run_flush 4242 stale-result
grep -q "run-result ASK-1 session=$SID pr=4242" "$LOG" \
  && ok "a PR wins over any pending result" || bad "the PR number was lost" "$(cat "$LOG")"
grep -q "run-result ASK-1 session=$SID pr=4242" "$RUN_RESULTS" \
  && ok "the private result file carries the PR row" \
  || bad "the private result file missed the PR row" "$(cat "$RUN_RESULTS")"
cp "$LOG" "$WORK/console-copy"
cat "$WORK/console-copy" >> "$LOG"
[ "$(grep -c "run-result ASK-1 session=$SID pr=4242" "$LOG")" -eq 2 ] \
  && [ "$(grep -c "run-result ASK-1 session=$SID pr=4242" "$RUN_RESULTS")" -eq 1 ] \
  && ok "a copy in the build console is not a second worker result" \
  || bad "a console copy became a worker result" "log=$(cat "$LOG") private=$(cat "$RUN_RESULTS")"

IDLE_FN="$(lift emit_idle_result)"
if [ -n "$IDLE_FN" ]; then
  eval "$IDLE_FN"
  : > "$LOG"; : > "$RUN_RESULTS"; ONLY_ISSUE=""
  emit_idle_result
  grep -q "run-result none session=none pr=idle" "$LOG" \
    && ok "the no-eligible-ticket path emits pr=idle" || bad "the idle row is wrong" "$(cat "$LOG")"
  grep -q "run-result none session=none pr=idle" "$RUN_RESULTS" \
    && ok "the no-eligible-ticket path writes the private result" \
    || bad "the private idle row is missing" "$(cat "$RUN_RESULTS")"
else
  bad "emit_idle_result() is missing from the worker"
fi
if sed -n '/nothing ready\. The DoR/,/exit 0/p' "$WORKER" | grep -q 'emit_idle_result'; then
  ok "the no-eligible exit wires the idle row"
else
  bad "the no-eligible exit does not emit the idle row"
fi
for result in already-done commit-refused no-diff env-halt timeout; do
  grep -q "RUN_RESULT=\"$result\"" "$WORKER" \
    && ok "the worker can report $result" || bad "the worker never reports $result"
done
grep -q 'RUN_RESULT="refused-$REFUSED"' "$WORKER" \
  && ok "the worker can report a scope or capability refusal" \
  || bad "the worker never reports its refusal kind"

EDIT_LEFT_FN="$(lift emit_edit_left_result)"
if [ -z "$EDIT_LEFT_FN" ]; then
  bad "emit_edit_left_result() is missing from the worker"
else
  eval "$(lift emit_private_refusal)"
  eval "$EDIT_LEFT_FN"
  : > "$LOG"; : > "$RUN_RESULTS"
  COMMIT_REFUSED_OUT='🥊 verify: verify.sh failed on the STAGED snapshot
not a check
🥊 pytest: tests failed'
  emit_edit_left_result "ASK-2" "commit refused by verify,pytest" "/tmp/ASK-2"
  [ "$(grep -c '^🥊 verify:' "$RUN_RESULTS")" -eq 1 ] \
    && [ "$(grep -c '^🥊 pytest:' "$RUN_RESULTS")" -eq 1 ] \
    && ! grep -q '^not a check$' "$RUN_RESULTS" \
    && ok "the private refusal keeps the refused checks" \
    || bad "the private refusal lost its refusing checks" "$(cat "$RUN_RESULTS")"
  [ "$(grep -c 'edits left in /tmp/ASK-2' "$RUN_RESULTS")" -eq 1 ] \
    && ok "the private refusal carries the edits-left row" \
    || bad "the private refusal has no edits-left row" "$(cat "$RUN_RESULTS")"
  grep -q 'edits left in /tmp/ASK-2' "$LOG" \
    && bad "the private refusal was written to the console" "$(cat "$LOG")" \
    || ok "the private refusal stays out of the console"
fi
grep -q 'emit_edit_left_result "\$issue" "\$reason" "\$tree"' "$WORKER" \
  && ok "the final stash failure writes the private refusal" \
  || bad "the failed stash does not write the private refusal"

echo "test-worker-run-result: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]