#!/usr/bin/env bash
# The worker never opens a PR at a head a closed PR already had (ASK-7814).
#
# WHY THIS EXISTS. 2026-12-22 03:59Z, ASK-7323 (fixture worker-log-ask7323):
# "could not push sana/ask-7323", then "1 commit(s) pushed but no PR; opening it",
# then "opened PR #1415" at e9e6e3a8, the remote head. #1415 was the sixth PR
# number on that sha (1355, 1356, 1387, 1408, 1412, 1415): the new commit 6e64cd8f
# never left the tree. In 14 days, 21 successor PRs opened at an unchanged head
# and none merged. cap-ladder.py refuses this in open_from_branch through
# reviewed_head_pr (PR #1413, keyed by all of a ticket's lanes in PR #1430); the
# worker's own opener had no check.
#
# WHAT IS PINNED, through closed_head_why lifted from linear-worker.sh and the REAL
# cap-ladder.py reviewed_head_pr (asked, not copied). Stubbed: gh, answering from
# the real closed-PR list for sana/ask-7323 as it stood before #1415 opened.
#   1. The real case: remote head e9e6e3a8, closed PRs at it: refused, #1412 named.
#   2. The push landed (remote head 6e64cd8f, no closed PR at it): opens.
#   3. gh fails: refused (fail closed: no PR this run, the next run asks again).
#   4. The opener's call site asks closed_head_why before gh pr create.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
WORKER="${KIPI_WORKER_UNDER_TEST:-$SCRIPTS/linear-worker.sh}"
FIX="$SCRIPTS/test/fixtures/worker-closed-head"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
FN="$(awk '/^closed_head_why\(\) \{/ {on=1} on {print} on && /^}/ {exit}' "$WORKER")"
[ -n "$FN" ] || { bad "closed_head_why() exists in linear-worker.sh"; echo "PASS: $PASS  FAIL: $FAIL"; exit 1; }
eval "$FN"
SCRIPT_DIR="$SCRIPTS"; TARGET_SLUG="assafkip/kipi-system"; LOG="$WORK/worker.log"

STUBS="$WORK/bin"; mkdir -p "$STUBS"
cat > "$STUBS/gh" <<'GH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$GH_CALLS"
[ "${GH_FAIL:-0}" = "1" ] && { echo "gh: HTTP 502" >&2; exit 1; }
case "$*" in
  *"branches/sana/ask-7323"*)
    if [ "${NO_BRANCH:-0}" = "1" ]; then echo '{"message":"Branch not found","status":"404"}'; echo "gh: Branch not found (HTTP 404)" >&2; exit 1; fi
    echo sana/ask-7323 ;;
  *"commits/sana/ask-7323"*)
    if [ "${NO_BRANCH:-0}" = "1" ]; then echo "gh: No commit found for SHA: sana/ask-7323 (HTTP 422)" >&2; exit 1; fi
    cat "$REMOTE_HEAD_FILE" ;;
  *"matching-refs/heads/sana/ask-7323"*) echo "refs/heads/sana/ask-7323" ;;
  *"pr list"*"--state closed"*)          cat "$CLOSED_FILE" ;;
esac
exit 0
GH
chmod +x "$STUBS/gh"
export PATH="$STUBS:$PATH" GH_CALLS="$WORK/calls" REMOTE_HEAD_FILE="$WORK/remote" \
       CLOSED_FILE="$FIX/closed-prs-sana-ask-7323-before-1415.json"

echo "== the worker opens no PR at a closed PR's head"
grep -q "could not push sana/ask-7323" "$FIX/worker-log-ask7323-2026-12-22.txt" \
  && grep -q "opened PR #1415" "$FIX/worker-log-ask7323-2026-12-22.txt" \
  && [ "$(python3 -c 'import json,sys;print(sum(r["headRefOid"].startswith("e9e6e3a8") for r in json.load(open(sys.argv[1]))))' "$CLOSED_FILE")" = "5" ] \
  && ok "fixture self-test: the real failed push, the opened #1415, and 5 closed PRs at e9e6e3a8" \
  || bad "fixture self-test: the real ASK-7323 records are in the fixture"

echo e9e6e3a8b4e3c4badac87256a0013e62cb932f4e > "$WORK/remote"
why="$(closed_head_why sana/ask-7323)"; rc=$?
[ "$rc" != "0" ] && case "$why" in *"#1412"*e9e6e3a8*) true ;; *) false ;; esac \
  && ok "1. the real ASK-7323 case is refused, #1412 named" \
  || bad "1. the real ASK-7323 case is refused" "rc=$rc why='$why'"

echo 6e64cd8f00000000000000000000000000000000 > "$WORK/remote"
why="$(closed_head_why sana/ask-7323)"; rc=$?
[ "$rc" = "0" ] && [ -z "$why" ] && ok "2. a pushed new head opens" || bad "2. a pushed new head opens" "rc=$rc why='$why'"

why="$(GH_FAIL=1 closed_head_why sana/ask-7323)"; rc=$?
[ "$rc" != "0" ] && [ -n "$why" ] && ok "3. a gh fault opens nothing and says so" || bad "3. a gh fault fails closed" "rc=$rc why='$why'"

# 3c. A first push that failed leaves no remote branch: gh answers 404. That is
# not a fault (PR #1440 second seat): no PR can open, gh pr create fails as it
# always did, and the run is charged. Reading it as a fault parked it forever.
why="$(NO_BRANCH=1 closed_head_why sana/ask-7323)"; rc=$?
[ "$rc" = "0" ] && [ -z "$why" ] && ok "3c. no remote branch is no closed head (charged as before, never env_halt)" \
  || bad "3c. a missing remote branch is not a fault" "rc=$rc why='$why'"

mkdir -p "$WORK/broken"; printf 'raise ImportError("fixture: a ladder that cannot load")\n' > "$WORK/broken/cap-ladder.py"
why="$(SCRIPT_DIR="$WORK/broken" closed_head_why sana/ask-7323)"; rc=$?
[ "$rc" != "0" ] && [ -n "$why" ] && ok "3b. a ladder that cannot load opens nothing and says so" || bad "3b. a broken ladder fails closed" "rc=$rc why='$why'"

OPENER="$(awk '/^  elif \[ -z "\$PR_NUM" \]; then$/ {on=1} on {print} on && /^  fi$/ {exit}' "$WORKER")"
before="$(printf '%s\n' "$OPENER" | grep -n 'closed_head_why "\$BRANCH"' | head -1 | cut -d: -f1)"
create="$(printf '%s\n' "$OPENER" | grep -n 'gh pr create' | head -1 | cut -d: -f1)"
guard="$(printf '%s\n' "$OPENER" | grep -cxF '    if [ "${AHEAD:-0}" -gt 0 ] && ! CLOSED_WHY="$(closed_head_why "$BRANCH")"; then')"
[ -n "$before" ] && [ -n "$create" ] && [ "$before" -lt "$create" ] && [ "$guard" = "1" ] \
  && ok "4. the opener asks closed_head_why first and creates only on a clean answer" \
  || bad "4. the opener asks closed_head_why before gh pr create" "$OPENER"

# 5. The reason travels (PR #1440 second seat, major): the charged why names the
# closed head, and converge's router (the real no-pr-reason-lib.sh) reads it as
# closed-head, never no-diff ("the run left no edits").
ACCT="$(awk '/^    elif \[ -n "\$CLOSED_HEAD_FAULT" \]; then$/ {on=1} on {print} on && /requeue_issue "\$ISSUE" cap "run exited 0/ {exit}' "$WORKER")"
grep -qF 'bump_attempt "$ISSUE" "${COMMIT_REFUSED_WHY:-${CLOSED_HEAD_WHY:-${STANDIN_WHY:-run exited 0 but opened no PR on $BRANCH (its output is in the attempts ledger)}}}"' <<<"$ACCT" \
  && ok "5a. the charged why is the closed-head reason when there is one" \
  || bad "5a. the no-PR charge carries CLOSED_HEAD_WHY" "$ACCT"
# shellcheck disable=SC1091
. "$SCRIPTS/no-pr-reason-lib.sh"
echo e9e6e3a8b4e3c4badac87256a0013e62cb932f4e > "$WORK/remote"
real="no PR opened: $(closed_head_why sana/ask-7323)"
route="$(no_pr_route "$real")"
[ "${route%%$'\t'*}" = "closed-head" ] && ok "5b. converge routes the real reason as closed-head" \
  || bad "5b. the closed-head reason routes as closed-head" "'$real' -> '${route%%$'\t'*}'"
# 6. A failed read is the machine's: env_halt is claimed and no attempt is charged.
awk '/CLOSED_HEAD_FAULT" \]; then/ {on=1} on && /elif SHAPE_KEY/ {exit} on {print}' <<<"$ACCT" > "$WORK/fault-arm"
grep -q 'claim-flag "$ISSUE" env_halt' "$WORK/fault-arm" && ! grep -q 'bump_attempt' "$WORK/fault-arm" \
  && grep -qF 'case "$CLOSED_WHY" in *"already had head"*) ;; *) CLOSED_HEAD_FAULT=1 ;; esac' "$WORKER" \
  && ok "6. a failed closed-head read charges nothing and claims env_halt" \
  || bad "6. the fault arm" "$(cat "$WORK/fault-arm")"

echo "PASS: $PASS  FAIL: $FAIL"
[ "$FAIL" = 0 ]
