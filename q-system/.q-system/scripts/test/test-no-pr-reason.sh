#!/usr/bin/env bash
# ASK-7748: every worker run that ends with no PR carries one reason, and the
# reason routes to something that acts.
#
# The fixtures are bytes the real worker log carried on 2026-12-21, not shapes
# written from memory:
#   ergo-invalid-request.out  one Ergo build through OpenCode, 16:41Z, ASK-7604.
#                             Every Ergo build failed this way from 16:18Z; it
#                             reproduced on "Reply ok" in an empty dir, so it is
#                             the route refusing. It was charged to 12 tickets.
#   lefthook-refusal.out      the summary of a refused runner commit (ASK-7574,
#                             14:18Z) plus a linear-identity refusal (04:29Z).
#
# Read-only: the libs are pure functions over strings. No ledger, no Linear.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(cd "$HERE/.." && pwd)"
FIX="$HERE/fixtures/no-pr-reason"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

# shellcheck source=../env-failure-lib.sh
. "$SCRIPTS/env-failure-lib.sh"
# shellcheck source=../no-pr-reason-lib.sh
. "$SCRIPTS/no-pr-reason-lib.sh"

# The fixture spells ESC as the four characters \x1b: a raw escape byte in a
# diff makes pr-review-agent.sh refuse to fetch the PR (PR #1340, exit 9).
# Decoded back to the real byte here, so the lib reads what the log carried.
ERGO="$(sed $'s/\\\\x1b/\033/g' "$FIX/ergo-invalid-request.out")"
grep -q $'\033' <<<"$ERGO" || fail "fixture decode produced no ESC byte; the ANSI strip would go untested"
[ -n "$ERGO" ] || fail "fixture ergo-invalid-request.out is empty"

# 1. The route refusing is the machine's failure: hold, do not charge the ticket.
is_environmental "$ERGO" \
  || fail "the real Ergo refusal was not read as environmental, so each ticket is charged and converge stops at a bare exit-7"
ok "the real Ergo 'request is not valid' output holds the ticket instead of charging it"

# 2. Only the closed marker leaves the Mac (ASK-3980), and with no colour codes.
m="$(environmental_marker "$ERGO")"
[ "$m" = "Error: undefined: The model returned the following errors: The provided request is not valid" ] \
  || fail "environmental_marker gave '$(printf '%s' "$m" | cat -v)', want the plain marker"
ok "the marker sent to Linear is the closed phrase, without ANSI escapes"

# 3. NEGATIVE: an agent that ran and quoted the sentence is not an outage.
quoted="$(printf '%s\n' 'Fixed the Bedrock retry. The error we saw was:' \
  'Error: undefined: The model returned the following errors: The provided request is not valid' \
  'Tests: 4 passed.')"
is_environmental "$quoted" && fail "agent prose quoting the refusal halted the fleet"
ok "a transcript that quotes the refusal is not read as the machine refusing"

# 4. NEGATIVE: a per-request model error must not halt the fleet on one ticket.
toolong="$(printf '%s' "$ERGO" | sed 's/The provided request is not valid/Input is too long for requested model/')"
is_environmental "$toolong" && fail "a per-request model error was read as route-wide"
ok "a per-request model error (input too long) is charged, not held"

# 5. NEGATIVE: the banner alone, with no marker, is not an outage.
banner="$(printf '%s' "$ERGO" | grep -v 'Error:')"
is_environmental "$banner" && fail "OpenCode's banner alone was read as the machine refusing"
ok "OpenCode's banner and the breaker's DRY line alone are not an outage"

# 6. A refused commit names the checks that refused it, not lefthook's banner.
REF="$(cat "$FIX/lefthook-refusal.out")"
got="$(refusing_checks "$REF")"
[ "$got" = "linear-identity,pytest" ] || fail "refusing_checks gave '$got', want 'linear-identity,pytest'"
ok "refusing_checks names linear-identity and pytest from the real summary"
[ "$(commit_refused_why "$REF")" = "commit refused by linear-identity,pytest" ] \
  || fail "commit_refused_why gave '$(commit_refused_why "$REF")'"
case "$(commit_refused_why "plain hook said no")" in
  "commit refused by a pre-commit hook (no lefthook summary)") ;;
  *) fail "a refusal with no lefthook summary must still name a reason" ;;
esac
ok "a refusal with no lefthook summary still gets a named reason"

# 7. Every reason maps to a class and a named consumer; unknown is called a defect.
while IFS='|' read -r why want; do
  r="$(no_pr_route "$why")"
  [ "${r%%$'\t'*}" = "$want" ] || fail "no_pr_route '$why' -> '${r%%$'\t'*}', want '$want'"
  [ -n "${r#*$'\t'}" ] || fail "no_pr_route '$why' named no consumer"
done <<'EOF'
commit refused by pytest|commit-refused
claude run failed rc=1; commit refused by linear-identity|commit-refused
claude run failed rc=1|run-failed
run exited 0 but opened no PR on sana/ask-1 (no output)|no-diff
refused by the worker: the spec is not executable as written|refused-spec
|unrecorded
something new|unrecorded
no PR opened: the change is too big and the cut failed, see the WARN line above|cut-failed
no PR opened: the order's check refused, see the road verify line|order-refused
EOF
ok "each no-PR reason maps to one class with a named consumer"

# 8. Wiring: the writer and the reader source the same lib.
grep -q 'no-pr-reason-lib.sh' "$SCRIPTS/linear-worker.sh" || fail "linear-worker.sh does not source no-pr-reason-lib.sh"
grep -q 'no-pr-reason-lib.sh' "$SCRIPTS/converge.sh"      || fail "converge.sh does not source no-pr-reason-lib.sh"
grep -q 'COMMIT_REFUSED_WHY="$(commit_refused_why' "$SCRIPTS/linear-worker.sh" \
  || fail "the worker no longer records why its commit was refused"
ok "wiring: worker writes and converge reads the same vocabulary"

# 9. THE SHAPE RULE (ASK-7806): the same no-PR fault on 3 different tickets inside
# an hour is the machine's. Reasons are the ledger whys the real worker wrote.
[ "$(fault_shape_key "commit refused by verify")" = "commit-refused:verify" ] || fail "key for a verify refusal: '$(fault_shape_key "commit refused by verify")'"
[ "$(fault_shape_key "commit refused by verify, then after one rework pass commit refused by pytest")" = "commit-refused:verify" ] \
  || fail "a rework-pass why must key on its first refusal"
[ "$(fault_shape_key "claude run failed rc=1")" = "run-failed:rc=1" ] || fail "key for rc=1: '$(fault_shape_key "claude run failed rc=1")'"
[ -z "$(fault_shape_key "run exited 0 but opened no PR on sana/ask-1 (no output)")" ] || fail "a no-diff run must not be counted as a machine fault"
[ -z "$(fault_shape_key "claude run failed rc=143")" ] && [ -z "$(fault_shape_key "claude run failed rc=137")" ] \
  || fail "a run killed by the worker clock (rc=143/137) must not be counted as a machine fault"
ok "fault_shape_key keys refusals by check and failures by exit code, and skips no-diff"
SH="$(mktemp -d)"; trap 'rm -rf "$SH"' EXIT
T=1766350000
fault_shape_seen "$SH" ASK-1 commit-refused:verify "$T" && fail "one ticket is not a shape"
fault_shape_seen "$SH" ASK-1 commit-refused:verify "$((T+60))" && fail "the same ticket twice is not a shape"
fault_shape_seen "$SH" ASK-2 commit-refused:pytest "$((T+90))" && fail "a different fault does not add to the count"
fault_shape_seen "$SH" ASK-2 commit-refused:verify "$((T+120))" && fail "two tickets are not a shape"
fault_shape_seen "$SH" ASK-3 commit-refused:verify "$((T+180))" || fail "three different tickets inside an hour must read as the machine's"
ok "the third different ticket with the same fault inside the hour is held; same ticket or other fault is not"
SH2="$(mktemp -d)"
fault_shape_seen "$SH2" ASK-1 run-failed:rc=1 "$T"
fault_shape_seen "$SH2" ASK-2 run-failed:rc=1 "$((T+1800))"
fault_shape_seen "$SH2" ASK-3 run-failed:rc=1 "$((T+3700))" && fail "a fault older than the window still counted"
rm -rf "$SH2"
ok "a fault outside the hour does not count"
grep -q 'fault_shape_seen "$STATE_DIR" "$ISSUE"' "$SCRIPTS/linear-worker.sh" || fail "the worker does not ask the shape rule before charging"
ok "wiring: the worker asks the shape rule at its charge sites"

echo "PASS: $PASS/$PASS no-PR reason checks"
