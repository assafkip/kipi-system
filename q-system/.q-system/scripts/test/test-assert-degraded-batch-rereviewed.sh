#!/usr/bin/env bash
# Pairs with: q-system/.q-system/scripts/assert-degraded-batch-rereviewed.sh (ASK-445).
#
# WHY THIS EXISTS. The asserter shipped on PR #255 with no test of its own, and
# the Codex reviewer's remaining minor on that PR was aimed at exactly the hole a
# test would have caught: "the assertion accepts missing or non-Codex reviewed_by
# values as successful Codex re-reviews" (assert-degraded-batch-rereviewed.sh:87).
# A record whose `reviewed_by` key is absent printed as `-`, `-` matched no entry
# on the claude denylist, and the row read PASS -- so a verdict record naming
# NOBODY counted as proof that a second lab reviewed the code.
#
# IT DRIVES THE SHIPPED SCRIPT, NOT A COPY. Every case runs the real
# assert-degraded-batch-rereviewed.sh with KIPI_PR_REVIEW_DIR pointed at a
# fixture tree, which is the same env var pr-review-agent.sh writes through. A
# copy of the predicate re-implemented here would be the second-reader drift the
# asserter's own header warns about.
#
# THE FIXTURES ARE BUILT, NOT INVENTED. Record paths come from repo-slug-lib.sh's
# verdict_record_path resolver -- the one the asserter reads through -- so a change
# to the naming rule breaks this suite instead of silently aiming it at files
# nothing reads (fable-discipline: verify against a copy, with a negative
# self-test).
#
# HONEST BOUNDARY: this suite checks the asserter's PREDICATE and EXIT CODES. It
# says nothing about whether the live records under ~/.config/kipi/pr-reviews are
# real, which is what the asserter itself is for.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(cd "$HERE/.." && pwd)"
ASSERTER="$SCRIPTS/assert-degraded-batch-rereviewed.sh"
# shellcheck source=/dev/null
. "$SCRIPTS/repo-slug-lib.sh"

SLUG="test_batch-repo"
BATCH_PRS="114 115 116 117 118 123 112"

pass=0
fail=0

ok() { echo "  PASS $1"; pass=$((pass + 1)); }
no() { echo "  FAIL $1"; fail=$((fail + 1)); }

# write_record <dir> <pr> <json-body>
write_record() {
  local dir="$1" pr="$2" body="$3"
  mkdir -p "$dir"
  printf '%s' "$body" > "$(verdict_record_write_path "$dir" "$SLUG" "$pr")"
}

good_record() {
  printf '{"pr": %s, "degraded": false, "engine": "codex", "reviewed_by": "gpt-5.6-sol", "verdict": "APPROVE"}' "$1"
}

# build_tree <dir> -> seven good codex records, one per batch PR
build_tree() {
  local dir="$1" pr
  for pr in $BATCH_PRS; do
    write_record "$dir" "$pr" "$(good_record "$pr")"
  done
}

# run_asserter <dir> -> prints combined output, returns the asserter's exit code
run_asserter() {
  KIPI_PR_REVIEW_DIR="$1" KIPI_REVIEW_SLUG="$SLUG" \
    bash "$ASSERTER" 2>&1
}

# case <name> <mutate-fn> <want-exit> [want-substring]
case_run() {
  local name="$1" mutate="$2" want_exit="$3" want_sub="${4:-}"
  local dir out rc
  dir="$(mktemp -d)"
  build_tree "$dir"
  "$mutate" "$dir"
  out="$(run_asserter "$dir")"
  rc=$?
  if [ "$rc" != "$want_exit" ]; then
    no "$name: want exit $want_exit, got $rc"
    printf '%s\n' "$out" | sed 's/^/        /'
    rm -r "$dir"
    return
  fi
  if [ -n "$want_sub" ] && ! printf '%s' "$out" | grep -qF "$want_sub"; then
    no "$name: exit $rc correct but output lacks '$want_sub'"
    printf '%s\n' "$out" | sed 's/^/        /'
    rm -r "$dir"
    return
  fi
  ok "$name (exit $rc)"
  rm -r "$dir"
}

echo "ASK-445 asserter predicate suite ($ASSERTER)"
echo

# CONTROL FIRST, because a probe that can only say FAIL is not a result. Seven
# healthy codex records must reach exit 2 -- the "every PR passes, coverage still
# incomplete" state -- and never 1.
mutate_none() { :; }
case_run "control: seven healthy codex records reach the coverage-incomplete state" \
  mutate_none 2 "0 failing"

# THE CODEX MINOR, HALF ONE. A record with no reviewed_by key at all.
mutate_missing_reviewed_by() {
  write_record "$1" 116 '{"pr": 116, "degraded": false, "engine": "codex", "verdict": "APPROVE"}'
}
case_run "a record with NO reviewed_by key is not a re-review" \
  mutate_missing_reviewed_by 1 "#116"

# THE CODEX MINOR, HALF ONE (empty-string variant). pr-review-agent.sh derives
# reviewed_by from \$CODEX_MODEL, which is empty when the model probe fails, so
# this shape is reachable rather than hypothetical.
mutate_empty_reviewed_by() {
  write_record "$1" 117 '{"pr": 117, "degraded": false, "engine": "codex", "reviewed_by": "", "verdict": "APPROVE"}'
}
case_run "a record with an EMPTY reviewed_by is not a re-review" \
  mutate_empty_reviewed_by 1 "#117"

# THE CODEX MINOR, HALF TWO. A healthy review from an engine that is not codex.
# Caught on the `engine` FLAG, not on a model-name allowlist: engine is a value
# this repo's own scripts choose, so matching it exactly cannot go stale the day
# a vendor renames a model, which is the false-RED risk the asserter's header
# refuses an allowlist over.
mutate_other_engine() {
  write_record "$1" 118 '{"pr": 118, "degraded": false, "engine": "gemini", "reviewed_by": "gemini-3-pro", "verdict": "APPROVE"}'
}
case_run "a healthy review from a non-codex engine is not a Codex re-review" \
  mutate_other_engine 1 "#118"

# CONTROLS for the two predicates that already worked, so a regression in them
# shows up here rather than in production.
mutate_claude_reviewer() {
  write_record "$1" 123 '{"pr": 123, "degraded": false, "engine": "codex", "reviewed_by": "claude-opus-5", "verdict": "APPROVE"}'
}
case_run "control: reviewed_by a claude model still fails" \
  mutate_claude_reviewer 1 "#123"

mutate_degraded() {
  write_record "$1" 114 '{"pr": 114, "degraded": true, "engine": "codex", "reviewed_by": "claude-opus-5", "verdict": "APPROVE"}'
}
case_run "control: a degraded record still fails" \
  mutate_degraded 1 "still degraded"

mutate_remove_record() {
  rm "$(verdict_record_write_path "$1" "$SLUG" 112)"
}
case_run "control: a missing record still fails" \
  mutate_remove_record 1 "no codex verdict record"

echo
echo "RESULT: $pass passing, $fail failing"
[ "$fail" -eq 0 ] || exit 1
exit 0
