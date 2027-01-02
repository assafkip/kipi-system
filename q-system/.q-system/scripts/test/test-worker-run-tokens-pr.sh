#!/usr/bin/env bash
# The worker's run-tokens row carries the PR the run ended with (ASK-6415).
#
# WHY THIS EXISTS. Measured 2026-12-04: ~/.local/state/kipi/run-tokens.jsonl had
# 217 rows and pr="" on all 217. record_run_tokens read $PR_NUM right after the
# run, and step 5 assigns $PR_NUM about 600 lines later, so the field was empty by
# construction and cost per merged PR could not be computed. A test that only
# checked the field EXISTS would have passed on all 217 broken rows.
#
# Functions are lifted out of linear-worker.sh by name; run_tokens.py is replaced
# by a stub that records its argv in a temp dir. No network, no runner, no live
# run-tokens file.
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
KIPI_RUN_TOKENS_FILE="$WORK/run-tokens.jsonl"
TS() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "$(TS) $*" >> "$LOG"; }
SID="0f0e0d0c-0b0a-4909-8807-060504030201"

eval "$(lift record_run_tokens)"
RESULT_FN="$(lift emit_run_result)"
[ -z "$RESULT_FN" ] || eval "$RESULT_FN"
FLUSH="$(lift flush_run_tokens)"
if [ -n "$FLUSH" ]; then eval "$FLUSH"; else bad "flush_run_tokens() is missing from the worker"; fi

# 1. The row written for a run carries the PR the run ended with. Step 5's
#    $PR_NUM is NOT in scope at record time, so the pr has to arrive as an argument.
unset PR_NUM
if [ -n "$FLUSH" ]; then
  RUN_TOKENS_SID="$SID"; RUN_TOKENS_ISSUE="ASK-1"; RUN_TOKENS_REPO="o/r"
  flush_run_tokens 4242
else
  record_run_tokens "$SID" ASK-1 o/r 4242
fi
grep -q -- "--session $SID --ticket ASK-1 --repo o/r --pr 4242\$" "$ARGS" 2>/dev/null \
  && ok "the token row carries the PR number" \
  || bad "the token row dropped the PR number" "argv: $(cat "$ARGS" 2>/dev/null)"

# 2. One row per run: a second flush with nothing pending writes nothing.
: > "$ARGS"
[ -n "$FLUSH" ] && flush_run_tokens 4242
[ ! -s "$ARGS" ] && ok "a flush with nothing pending writes no row" \
  || bad "a flush with nothing pending wrote a second row" "argv: $(cat "$ARGS")"

# 3. A run with no PR still writes its row, with an empty pr, and logs pr=none.
: > "$ARGS"
if [ -n "$FLUSH" ]; then
  RUN_TOKENS_SID="$SID"; RUN_TOKENS_ISSUE="ASK-2"; RUN_TOKENS_REPO="o/r"
  flush_run_tokens ""
fi
grep -q -- "--ticket ASK-2 --repo o/r --pr \$" "$ARGS" 2>/dev/null \
  && ok "a run with no PR still writes its row" || bad "a run with no PR wrote no row"
grep -q "run-result ASK-2 session=$SID pr=none" "$LOG" \
  && ok "the run-result line names session and pr" || bad "no run-result line for a run with no PR"

# 4. Wiring: primary_run must not write the row itself (that is the bug), and the
#    flush after step 5 must pass $PR_NUM.
PRIMARY="$(awk '/^  primary_run\(\) \{/{on=1} on{print} on && /^  \}/{exit}' "$WORKER")"
if grep -q 'record_run_tokens' <<<"$PRIMARY"; then
  bad "primary_run still writes the token row before the PR is known"
elif [ -z "$PRIMARY" ]; then
  bad "could not lift primary_run from the worker"
else
  ok "primary_run leaves the row pending"
fi
# ORDER, not presence (PR #993 review round 1): a flush moved above the block
# where the worker opens the PR itself keeps the text and drops pr on the 12 of
# 52 runs that PR is opened for. So the flush must come after the LAST $PR_NUM
# assignment, and before the next issue starts.
FLUSH_AT="$(grep -n '^  flush_run_tokens "\$PR_NUM"$' "$WORKER" | cut -d: -f1)"
# Any assignment form, quoted or not (PR #993 review round 2), and the `done`
# that closes the issue loop itself, not the last one in the file.
LAST_ASSIGN="$(grep -nE '^[[:space:]]*PR_NUM=' "$WORKER" | tail -1 | cut -d: -f1)"
LOOP_START="$(grep -n '^while IFS= read -r ISSUE; do$' "$WORKER" | head -1 | cut -d: -f1)"
LOOP_END="$(awk -v s="${LOOP_START:-0}" 'NR > s && /^done$/ {print NR; exit}' "$WORKER")"
if [ -n "$FLUSH_AT" ] && [ -n "$LAST_ASSIGN" ] && [ "$FLUSH_AT" -gt "$LAST_ASSIGN" ] \
   && [ "$FLUSH_AT" -lt "$LOOP_END" ]; then
  ok "step 5 flushes the row with \$PR_NUM after the last PR_NUM assignment"
else
  bad "the \$PR_NUM flush is missing or runs before the PR is final" \
      "flush line ${FLUSH_AT:-none}, last PR_NUM assignment ${LAST_ASSIGN:-none}, loop end ${LOOP_END:-none}"
fi
# The loop is the right side of a pipe: a flush after `done` runs in the parent
# shell and never sees the pending row, so the last one must be inside the body.
if [ "$(sed -n "$((LOOP_END - 1))p" "$WORKER")" = '  flush_run_tokens "$PR_NUM"' ] \
   && ! sed -n "$((LOOP_END + 1)),\$p" "$WORKER" | grep -q '^flush_run_tokens'; then
  ok "the last flush is inside the loop body, not after done"
else
  bad "the end-of-iteration flush is missing or sits after done (a dead flush)"
fi
grep -q 'say "run-duration \$ISSUE .*session=\${RUN_SID:-none}' "$WORKER" \
  && ok "the run-duration line carries the session id" || bad "the run-duration line has no session id"

echo "test-worker-run-tokens-pr: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
