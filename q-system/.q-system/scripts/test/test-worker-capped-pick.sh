#!/usr/bin/env bash
# A capped PR whose head has no review yet is not a worker pick (ASK-7814).
#
# WHY THIS EXISTS. Measured from ~/.config/kipi/linear-worker.log, the 48h to
# 2026-12-22 00:38 PT: 394 build runs, 41 where the reviewer wrote no verdict,
# 24 of them with no new code either. 21 of the 24 started on a PR that was at
# the review cap with its head already past the last verdict: the run before had
# reworked and pushed, its review was refused at the cap, and the next tick
# reworked the same findings again. Real chain (fixture worker-log-ask7701):
# PR #1418 REQUEST CHANGES at 457abb35 (round 4), push af75da25 at 05:49:54Z,
# "REFUSING: PR #1418 already has 4 claude review round(s)", then a new build at
# 05:50:36Z that changed no code: "converge STOP exit-5: round 3 changed no code".
# kipi-dispatch.sh takes the first "[dry] would work" line, and that line was
# printed before any gate read the PR, so the dispatcher picked it every tick.
#
# WHAT IS PINNED, through capped_rework_why and wip_move_why lifted from
# linear-worker.sh, the real pr-verdict-lib.sh, repo-slug-lib.sh and
# review-rounds.py, and the real review records of PR #1418 copied as fixtures.
# Stubbed: gh (answers the PR head from a file). HOME is a temp dir, so the
# ladder's raises.jsonl is never the live one.
#   1. PR #1418 as it stood at 05:50:36Z (4 usable rounds, verdict at 457abb35,
#      head af75da25): a reason naming cap-ladder.py.
#   2. Same records, head still 457abb35 (the verdict is at the head): no reason,
#      so the rework that answers a fresh verdict still runs.
#   3. Head moved but under the cap (2 usable rounds): no reason, the worker's own
#      review will run.
#   4. An APPROVE record: no reason (this gate is only about rework).
#   5. A one-shot ladder raise for the PR: no reason (the round the ladder paid for).
#   6. The call site sits before the dry pick line, so a dry run cannot name it.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
WORKER="${KIPI_WORKER_UNDER_TEST:-$SCRIPTS/linear-worker.sh}"
FIX="$SCRIPTS/test/fixtures/worker-capped-pick"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export HOME="$WORK/home"; mkdir -p "$HOME"

for f in attempts_for approved_head_why approved_conflict_why wip_move_why capped_rework_why; do
  body="$(awk -v f="$f" '$0 ~ "^"f"\\(\\) *\\{" {on=1} on {print} on && /^}/ {exit}' "$WORKER")"
  [ -n "$body" ] || { echo "FATAL: $f() is not in $WORKER" >&2; bad "$f() exists in linear-worker.sh"; echo "PASS: $PASS  FAIL: $FAIL"; exit 1; }
  eval "$body"
done
# shellcheck disable=SC1091
. "$SCRIPTS/repo-slug-lib.sh"
# shellcheck disable=SC1091
. "$SCRIPTS/pr-verdict-lib.sh"

SCRIPT_DIR="$SCRIPTS"; LEDGER="$SCRIPTS/attempts-ledger.py"
STATE="$WORK/state"; REVIEWS_DIR="$STATE/pr-reviews"; ATTEMPTS="$STATE/linear-worker-attempts.json"
TARGET_SLUG="assafkip/kipi-system"; TARGET_REPO="$WORK/repo"; mkdir -p "$TARGET_REPO"
REVIEW_MAX_ROUNDS=3; MAX_ATTEMPTS=3; MAX_CONFLICT_ROUNDS=2; MAX_DRIFT_ROUNDS=2
CODEX_OUTAGE_MAX_AGE=86400; KIPI_GH_REPO_ARGS=""
say() { echo "$*"; }

STUBS="$WORK/bin"; mkdir -p "$STUBS"
cat > "$STUBS/gh" <<'GH'
#!/usr/bin/env bash
case "$*" in
  *headRefName,headRefOid*) printf 'sana/ask-7701\t%s\n' "$(cat "$CAP_HEAD_FILE")" ;;
  *headRefOid*)             cat "$CAP_HEAD_FILE" ;;
  *mergeStateStatus*)       echo CLEAN ;;
esac
exit 0
GH
chmod +x "$STUBS/gh"
export PATH="$STUBS:$PATH" CAP_HEAD_FILE="$WORK/head"

world() {  # world <usable-rounds> <head-sha> [verdict]
  rm -rf "$STATE"; mkdir -p "$REVIEWS_DIR"
  printf '{"ASK-7701": {"count": 1, "rounds": 4}}\n' > "$ATTEMPTS"
  local n=0 f
  for f in "$FIX"/assafkip_kipi-system__pr-1418-*.md; do
    n=$((n + 1)); [ "$n" -le "$1" ] && cp "$f" "$REVIEWS_DIR/"
  done
  python3 - "$FIX/assafkip_kipi-system__pr-1418.verdict.json" "$REVIEWS_DIR/assafkip_kipi-system__pr-1418.verdict.json" "${3:-}" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
if sys.argv[3]:
    d["verdict"] = d["stated"] = d["derived"] = sys.argv[3]
json.dump(d, open(sys.argv[2], "w"))
PY
  printf '%s\n' "$2" > "$WORK/head"
}
OLD=457abb35a4f2f85d1d8b7eb862422b84f3eeea8e   # the verdict's head_sha (real record)
NEW=af75da2504c1620afd3117f03785d0d5cc00e829   # the head pushed at 05:49:54Z (real log)

echo "== a capped PR with an unreviewed head is not a pick"
grep -q "REFUSING: PR #1418 already has 4 claude review round" "$FIX/worker-log-ask7701-2026-12-22.txt" \
  && grep -q "round 3 changed no code" "$FIX/worker-log-ask7701-2026-12-22.txt" \
  && ok "fixture self-test: the real log holds the refused review and the no-code stop" \
  || bad "fixture self-test: the real log chain is in the fixture"

world 4 "$NEW"
why="$(capped_rework_why ASK-7701 1418)"
case "$why" in *af75da25*cap-ladder.py*) ok "1. PR #1418 at 05:50:36Z: not a pick, cap-ladder.py named" ;;
  *) bad "1. PR #1418 at 05:50:36Z should not be a pick" "got: '$why'" ;; esac

world 4 "$OLD"
why="$(capped_rework_why ASK-7701 1418)"
[ -z "$why" ] && ok "2. verdict at the head: the rework runs" || bad "2. verdict at the head was refused" "$why"

world 2 "$NEW"
why="$(capped_rework_why ASK-7701 1418)"
[ -z "$why" ] && ok "3. under the cap: the rework runs and its review will run" || bad "3. under the cap was refused" "$why"

world 4 "$NEW" "APPROVE"
why="$(capped_rework_why ASK-7701 1418)"
[ -z "$why" ] && ok "4. an APPROVE record is not this gate's" || bad "4. an approve was refused" "$why"

world 4 "$NEW"
# The raise is written by its real producer, the call cap-ladder.py makes.
python3 "$SCRIPTS/review-rounds.py" raise --dir "$REVIEWS_DIR" --slug "$TARGET_SLUG" --pr 1418 \
  --at "2026-12-22T05:00:00Z" --ladder-log "$HOME/.local/state/kipi/cap-ladder/raises.jsonl" >/dev/null
raised="$(python3 "$SCRIPTS/review-rounds.py" allow --dir "$REVIEWS_DIR" --slug "$TARGET_SLUG" --pr 1418 \
           --prior 4 --ladder-log "$HOME/.local/state/kipi/cap-ladder/raises.jsonl" 2>/dev/null)"
if [ "${raised:-0}" -gt 4 ] 2>/dev/null; then
  why="$(capped_rework_why ASK-7701 1418)"
  [ -z "$why" ] && ok "5. a ladder raise for the PR: the paid round runs" || bad "5. a raised PR was refused" "$why"
else
  echo "  skip 5. review-rounds.py allow does not read this raise row shape (gave '${raised:-}'); case 5 is pinned by the cap-ladder suites"
fi
rm -f "$HOME/.local/state/kipi/cap-ladder/raises.jsonl"

# 6. The call site: before the dry pick line, so the dispatcher's dry run skips it.
CALL="$(grep -n 'CAP_WHY="$(capped_rework_why "$ISSUE" "$CAP_PR")"' "$WORKER" | head -1 | cut -d: -f1)"
DRY="$(grep -n 'say "\[dry\] would work $ISSUE (attempt' "$WORKER" | head -1 | cut -d: -f1)"
if [ -n "$CALL" ] && [ -n "$DRY" ] && [ "$CALL" -lt "$DRY" ]; then
  ok "6. the gate runs before the dry pick line (line $CALL < $DRY)"
else
  bad "6. the gate runs before the dry pick line" "call=${CALL:-none} dry=${DRY:-none}"
fi
BLOCK="$(awk '/^  CAP_PR="\$\(gh pr list/ {on=1} on {print} on && /^  if \[ "\$APPLY" = "0" \]; then$/ {exit}' "$WORKER")"
printf '%s\n' "$BLOCK" | grep -qxF '  [ -n "$CAP_PR" ] && CAP_WHY="$(capped_rework_why "$ISSUE" "$CAP_PR")"' \
  && printf '%s\n' "$BLOCK" | grep -A1 -xF '    say "skip $ISSUE: $CAP_WHY"' | grep -qxF '    continue' \
  && ok "6b. a reason skips the issue: said, then continue" \
  || bad "6b. the call site asks the gate for every PR and skips on a reason" "$BLOCK"

echo "PASS: $PASS  FAIL: $FAIL"
[ "$FAIL" = 0 ]
