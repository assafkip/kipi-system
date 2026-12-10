#!/bin/bash
# ASK-4511. Two pins on pr-review-agent.sh, sliced out of the real script:
#   1. KIPI_REVIEW_TIMEOUT overrides the per-run cap (default 2400, a bad value
#      falls back to the default instead of becoming a cap of zero or a crash).
#   2. The reviewer prompt bounds test runs. Scar: two of two Opus fallback
#      reviews on a repo whose review tree has no venv were killed at the cap
#      after the model ran that repo's WHOLE suite six times, re-slicing the
#      same output through tail, grep and grep -c. The transcript showed the
#      same command re-run to read a different piece of its output.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT="$HERE/../pr-review-agent.sh"
T="$(mktemp -d)"
fail=0
check() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fail=1; fi; }

# --- 1. the cap ---
# From the first TIMEOUT_SECONDS assignment up to the NOTIFY= line that follows.
awk '/^TIMEOUT_SECONDS=/{on=1} /^NOTIFY=/{exit} on{print}' "$AGENT" > "$T/cap.sh"
check "the cap block was found" '[ -s "$T/cap.sh" ]'
cap() { env -i PATH="$PATH" "$@" bash -c 'source "$1" 2>/dev/null; echo "$TIMEOUT_SECONDS"' _ "$T/cap.sh"; }
check "default cap is 2400"                   '[ "$(cap)" = 2400 ]'
check "KIPI_REVIEW_TIMEOUT=600 sets the cap"  '[ "$(cap KIPI_REVIEW_TIMEOUT=600)" = 600 ]'
check "a non-number falls back to 2400"       '[ "$(cap KIPI_REVIEW_TIMEOUT=soon)" = 2400 ]'
check "zero falls back to 2400"               '[ "$(cap KIPI_REVIEW_TIMEOUT=0)" = 2400 ]'
check "empty falls back to 2400"              '[ "$(cap KIPI_REVIEW_TIMEOUT=)" = 2400 ]'
check "1 second falls back to 2400 (floor)"   '[ "$(cap KIPI_REVIEW_TIMEOUT=1)" = 2400 ]'
check "299 falls back to 2400 (floor)"        '[ "$(cap KIPI_REVIEW_TIMEOUT=299)" = 2400 ]'
check "300 is accepted (floor edge)"          '[ "$(cap KIPI_REVIEW_TIMEOUT=300)" = 300 ]'
check "the floor says why on stderr"          'env -i PATH="$PATH" KIPI_REVIEW_TIMEOUT=2 bash -c "source \"$T/cap.sh\"" 2>&1 | grep -q "below the 300s floor"'
# Scar: the slice above stops at NOTIFY=, so a later assignment would override the
# cap at runtime while every check above stayed green. No assignment may follow it.
later="$(awk '/^NOTIFY=/{on=1} on && /(^|[^A-Za-z_])TIMEOUT_SECONDS=/{print NR": "$0}' "$AGENT")"
check "no TIMEOUT_SECONDS assignment after the cap block" '[ -z "$later" ]'

# --- 2. the prompt ---
awk '/^PROMPT="You are reviewing pull request/{on=1} on{print} on && /^END FINDINGS"$/{exit}' "$AGENT" > "$T/prompt.sh"
check "the prompt block was found" '[ -s "$T/prompt.sh" ]'
PROMPT="$(env -i PATH="$PATH" bash -c 'source "$1"; printf "%s" "$PROMPT"' _ "$T/prompt.sh")"
check "prompt keeps the whole suite out of the review" \
  'printf "%s" "$PROMPT" | grep -qi "whole suite runs in" && printf "%s" "$PROMPT" | grep -qi "not here"'
check "prompt limits a command to one run and says to read the saved output" \
  'printf "%s" "$PROMPT" | grep -qi "run each command once" && printf "%s" "$PROMPT" | grep -q "TMPDIR"'
check "prompt says a missing venv is not a reason to hunt for one" \
  'printf "%s" "$PROMPT" | grep -qi "no virtualenv"'

# --- 3. the review bar (ASK-6627, rca-ask6627-prs-never-converge-2026-12-09.md) ---
# 0 of 101 reviews returned zero findings while the prompt said "A bar this high
# ALWAYS finds something". These pin the replacement contract.
check "prompt says zero findings is a normal result and approves it" \
  'printf "%s" "$PROMPT" | grep -qi "no findings is a normal, expected result"'
check "prompt drops nits" 'printf "%s" "$PROMPT" | grep -q "Nits are not reported"'
check "prompt drops issues that existed before the PR" \
  'printf "%s" "$PROMPT" | grep -qi "existed before this PR"'
check "prompt reports a repeated mistake once, as a pattern" \
  'printf "%s" "$PROMPT" | grep -qi "report it once as a pattern"'
# Replay pass 1 (2026-12-09) on #1067: the reviewer filed "exits 0 after doing
# nothing" as a minor, and dropped a second live copy of the failure the PR fixes
# as pre-existing. Both were real and merged as fixes.
check "prompt makes success reported for skipped work a major" \
  'printf "%s" "$PROMPT" | grep -q "exits 0 or prints a clean" && printf "%s" "$PROMPT" | grep -q "summary after it skipped or failed its work is a major"'
check "prompt counts a live copy of the fixed failure as an incomplete fix" \
  'printf "%s" "$PROMPT" | grep -q "an incomplete fix: the PR says it fixes a failure"'
# Pass 2 of the ASK-6627 replay: the reviewer saw stall-sweep.py read the same
# crashed guard as "not archived" and left it out because the PR title named only
# the rearm sweep. The merged PR fixed that site one round later.
check "prompt scopes an incomplete fix by the failure, not the title" \
  'printf "%s" "$PROMPT" | grep -q "the failure sets the scope, not the title"'
check "prompt keeps the search wide and narrows only the report" \
  'printf "%s" "$PROMPT" | grep -q "report, not on how far you look"'
check "prompt carries no booster words" \
  '! printf "%s" "$PROMPT" | grep -qE "ALWAYS|MUST|CRITICAL|NEVER|IMPORTANT|bar this high|non-negotiable"'
# The round and delta rules are spliced into the prompt; hold them to the same bar.
RULES="$(awk '/^ROUND_RULE=""$/{on=1} on{print} /^# Said to the engine on every round/{exit}' "$AGENT")"
check "the round and delta rule block was found" '[ -n "$RULES" ]'
check "later rounds never reopen a closed finding" \
  'printf "%s" "$RULES" | grep -qi "rejected with a reason, is closed"'
check "round and delta rules carry no booster words" \
  '! printf "%s" "$RULES" | grep -v "^ *#" | grep -qE "ALWAYS|MUST|CRITICAL|binding|non-negotiable"'

find "$T" -mindepth 1 -delete 2>/dev/null; rmdir "$T" 2>/dev/null
exit "$fail"
