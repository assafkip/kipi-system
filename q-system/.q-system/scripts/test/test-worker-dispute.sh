#!/usr/bin/env bash
# A rework that finds the review's findings false has an exit (ASK-7814).
#
# WHY THIS EXISTS. PR #1429 round 3 (REQUEST CHANGES at the cap) says a fixture is
# missing that is on main and in the tree at the head. A rework run that reads it
# and finds it false changes no code; its review is refused at the cap; the round
# is not counted; the next tick picks it again. Nothing ended that loop.
#
# WHAT IS PINNED, through dispute_why, capped_rework_why and wip_move_why lifted
# from linear-worker.sh, the real attempts-ledger.py, pr-verdict-lib.sh,
# repo-slug-lib.sh and review-rounds.py, and the real review records of PR #1429
# copied as fixtures (head_sha set to this test's own commit, the one value a test
# cannot reproduce). Stubbed: gh (the PR head) and linear-sync.py (logs the call,
# never reaches Linear). HOME is a temp dir.
#   1. At the cap, verdict at the head, no pick reason yet: the rework runs.
#   2. The rework leaves evidence and no diff: a dispute is recorded (ledger flag
#      keyed by the head) and posted on the issue once.
#   3. After it, the PR is not a pick, and cap-ladder.py is named.
#   4. A new push ends it: the flag is keyed by the old head.
#   5. Below the cap no dispute is recorded (the worker's own review runs).
#   6. A run that left a new commit is not a dispute (the diff wins).
#   7. The call sites: the dispute is asked after .sana-already-done is read, and a
#      disputed run starts no review.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
WORKER="${KIPI_WORKER_UNDER_TEST:-$SCRIPTS/linear-worker.sh}"
FIX="$SCRIPTS/test/fixtures/worker-dispute"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export HOME="$WORK/home"; mkdir -p "$HOME"

for f in attempts_for approved_head_why wip_move_why capped_rework_why dispute_flag dispute_why; do
  body="$(awk -v f="$f" '$0 ~ "^"f"\\(\\) *\\{" {on=1} on {print} on && /^}/ {exit}' "$WORKER")"
  [ -n "$body" ] || { bad "$f() exists in linear-worker.sh"; echo "PASS: $PASS  FAIL: $FAIL"; exit 1; }
  eval "$body"
done
# shellcheck disable=SC1091
. "$SCRIPTS/repo-slug-lib.sh"
# shellcheck disable=SC1091
. "$SCRIPTS/pr-verdict-lib.sh"

SCRIPT_DIR="$SCRIPTS"; LEDGER="$SCRIPTS/attempts-ledger.py"
STATE="$WORK/state"; REVIEWS_DIR="$STATE/pr-reviews"; ATTEMPTS="$STATE/linear-worker-attempts.json"
TARGET_SLUG="assafkip/kipi-system"; TARGET_REPO="$WORK/repo"
REVIEW_MAX_ROUNDS=3; MAX_ATTEMPTS=3; MAX_CONFLICT_ROUNDS=2; MAX_DRIFT_ROUNDS=2
CODEX_OUTAGE_MAX_AGE=86400; KIPI_GH_REPO_ARGS=""; RUNNER_SENTINEL_EXCLUDES=()
say() { echo "$*"; }
SYNC="$WORK/fake-sync.py"
printf 'import sys\nopen(sys.argv[0] + ".calls", "a").write(repr(sys.argv[1:]) + "\\n")\n' > "$SYNC"

TREE="$WORK/tree"
git init -q "$TREE"; git -C "$TREE" config user.email t@t; git -C "$TREE" config user.name t
: > "$TREE/seed"; git -C "$TREE" add seed; git -C "$TREE" commit -q -m seed
HEAD1="$(git -C "$TREE" rev-parse HEAD)"

STUBS="$WORK/bin"; mkdir -p "$STUBS"
cat > "$STUBS/gh" <<'GH'
#!/usr/bin/env bash
case "$*" in
  *headRefName,headRefOid*) printf 'sana/ask-7491-fanout-continuity\t%s\n' "$(cat "$HEAD_FILE")" ;;
  *headRefOid*)             cat "$HEAD_FILE" ;;
  *mergeStateStatus*)       echo CLEAN ;;
esac
exit 0
GH
chmod +x "$STUBS/gh"
export PATH="$STUBS:$PATH" HEAD_FILE="$WORK/head"

world() {  # world <usable-rounds> <head-sha>
  rm -rf "$STATE" "$SYNC.calls"; mkdir -p "$REVIEWS_DIR"
  printf '{"ASK-7491": {"count": 1, "rounds": 3}}\n' > "$ATTEMPTS"
  local n=0 f
  for f in "$FIX"/assafkip_kipi-system__pr-1429-*.md; do
    n=$((n + 1)); [ "$n" -le "$1" ] && cp "$f" "$REVIEWS_DIR/"
  done
  python3 - "$FIX/assafkip_kipi-system__pr-1429.verdict.json" "$REVIEWS_DIR/assafkip_kipi-system__pr-1429.verdict.json" "$2" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["head_sha"] = sys.argv[3]
json.dump(d, open(sys.argv[2], "w"))
PY
  printf '%s\n' "$2" > "$WORK/head"
}
EVIDENCE='major 1 (fixture missing): git cat-file -e HEAD:q-system/.q-system/scripts/test/fixtures/fanout-failure-2026-12-21.log; echo rc=$? -> rc=0'

echo "== a disputed review at the cap has an exit"
grep -q "fanout-failure-2026-12-21.log" "$FIX/assafkip_kipi-system__pr-1429-20261221-233656.md" \
  && [ "$(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(d["verdict"],d["round"])' "$FIX/assafkip_kipi-system__pr-1429.verdict.json")" = "REQUEST CHANGES 3" ] \
  && ok "fixture self-test: the real round-3 record and its fixture finding" \
  || bad "fixture self-test: PR #1429 round 3 is in the fixture"

world 3 "$HEAD1"
why="$(capped_rework_why ASK-7491 1429)"
[ -z "$why" ] && ok "1. at the cap with the verdict at the head, the rework runs" || bad "1. the first rework was refused" "$why"

line="$(dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE")"; rc=$?
REC="$REVIEWS_DIR/assafkip_kipi-system__pr-1429.verdict.json"
flag="$(python3 "$LEDGER" "$ATTEMPTS" get ASK-7491 "$(dispute_flag "$HEAD1" "$REC")" "")"
calls="$(grep -c . "$SYNC.calls" 2>/dev/null || echo 0)"
[ "$rc" = "0" ] && [ "$flag" = "True" ] && [ "$calls" = "1" ] && grep -q "cat-file" "$SYNC.calls" \
  && case "$line" in *cap-ladder.py*) true ;; *) false ;; esac \
  && ok "2. the dispute is recorded, keyed by the head, and posted once with the evidence" \
  || bad "2. the dispute is recorded" "rc=$rc flag=$flag calls=$calls line=$line"

why="$(capped_rework_why ASK-7491 1429)"
case "$why" in *disputed*cap-ladder.py*) ok "3. a disputed head is not a pick, cap-ladder.py named" ;;
  *) bad "3. a disputed head is not a pick" "got: '$why'" ;; esac

# 3b. The consumer's round: a different reviewer reviews the SAME head and asks for
# changes. That is a new verdict the rework has not seen, so the hold ends
# (PR #1447 round 2, second seat).
cp "$REC" "$WORK/rec.keep"
python3 - "$REC" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
d.update(engine="codex", reviewed_by="codex-second-reviewer", ts="2026-12-22T11:00:00Z", round=4)
json.dump(d, open(sys.argv[1], "w"))
PY
why="$(capped_rework_why ASK-7491 1429)"
[ -z "$why" ] && ok "3b. a new review of the same head is reworked, not held" || bad "3b. the dispute held a review it never saw" "$why"
cp "$WORK/rec.keep" "$REC"

: > "$TREE/fix"; git -C "$TREE" add fix; git -C "$TREE" commit -q -m fix
HEAD2="$(git -C "$TREE" rev-parse HEAD)"
python3 - "$REVIEWS_DIR/assafkip_kipi-system__pr-1429.verdict.json" "$HEAD2" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["head_sha"] = sys.argv[2]; json.dump(d, open(sys.argv[1], "w"))
PY
printf '%s\n' "$HEAD2" > "$WORK/head"
why="$(capped_rework_why ASK-7491 1429)"
[ -z "$why" ] && ok "4. a new head with a fresh verdict ends the dispute hold" || bad "4. the dispute outlived its head" "$why"

world 2 "$HEAD2"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
[ "$rc" != "0" ] && [ ! -s "$SYNC.calls" ] && [ -z "$(python3 "$LEDGER" "$ATTEMPTS" get ASK-7491 "$(dispute_flag "$HEAD2" "$REVIEWS_DIR/assafkip_kipi-system__pr-1429.verdict.json")" "")" ] \
  && ok "5. below the cap no dispute is recorded" || bad "5. below the cap a dispute was recorded" "rc=$rc"

world 3 "$HEAD1"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
[ "$rc" != "0" ] && [ ! -s "$SYNC.calls" ] && ok "6. a run that left a new commit is not a dispute" || bad "6. a diff was recorded as a dispute" "rc=$rc"

world 3 "$HEAD2"
: > "$TREE/uncommitted-edit"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
rm -f "$TREE/uncommitted-edit"
[ "$rc" != "0" ] && [ ! -s "$SYNC.calls" ] && ok "6b. a run that left uncommitted edits is not a dispute" || bad "6b. a dirty tree was recorded as a dispute" "rc=$rc"

# 6c. Linear refused the evidence: no dispute, no flag (PR #1447 round 1, major).
world 3 "$HEAD2"
printf 'import sys\nsys.exit(1)\n' > "$WORK/failing-sync.py"
SYNC_KEEP="$SYNC"; SYNC="$WORK/failing-sync.py"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
SYNC="$SYNC_KEEP"
[ "$rc" != "0" ] && [ -z "$(python3 "$LEDGER" "$ATTEMPTS" get ASK-7491 "$(dispute_flag "$HEAD2" "$REVIEWS_DIR/assafkip_kipi-system__pr-1429.verdict.json")" "")" ] \
  && ok "6c. evidence that did not post records no dispute" || bad "6c. a failed post still recorded a dispute" "rc=$rc"
# 6d. The ledger write did not land: no dispute.
world 3 "$HEAD2"
LEDGER_KEEP="$LEDGER"; LEDGER_REAL="$LEDGER"
cat > "$WORK/ledger-shim.py" <<PY
import subprocess, sys
if len(sys.argv) > 2 and sys.argv[2] == "claim-flag":
    sys.exit(2)
sys.exit(subprocess.call([sys.executable, "$LEDGER_REAL"] + sys.argv[1:]))
PY
LEDGER="$WORK/ledger-shim.py"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
LEDGER="$LEDGER_KEEP"
[ "$rc" != "0" ] && ok "6d. a flag that did not land records no dispute" || bad "6d. a failed flag write still returned a dispute" "rc=$rc"

CALL="$(grep -n 'DISPUTED="$(dispute_why "$ISSUE" "$EXISTING_PR" "$TREE" "$ALREADY_DONE_WHY")"' "$WORKER" | head -1 | cut -d: -f1)"
READ="$(grep -n 'ALREADY_DONE_WHY="$(head -c 6000 "$TREE/.sana-already-done"' "$WORKER" | head -1 | cut -d: -f1)"
REV="$(awk '/^    if \[ -n "\$DISPUTED" \]; then$/ {on=1} on {print} on && /^    fi$/ {exit}' "$WORKER")"
[ -n "$CALL" ] && [ -n "$READ" ] && [ "$CALL" -gt "$READ" ] \
  && printf '%s\n' "$REV" | grep -q 'REVIEW_RC=0' && printf '%s\n' "$REV" | grep -q 'else' \
  && printf '%s\n' "$REV" | grep -q '\$REVIEWER_CMD "\$PR_NUM"' \
  && ok "7. the dispute is asked after the file is read, and a disputed run starts no review" \
  || bad "7. the call sites" "call=${CALL:-none} read=${READ:-none}"

echo "PASS: $PASS  FAIL: $FAIL"
[ "$FAIL" = 0 ]
