#!/usr/bin/env bash
# An approved PR is never closed for WIP, mergeable or not (ASK-7814).
#
# WHY THIS EXISTS. wip_move_why asked approved_head_why first, which needs gate 10
# (approved at the head AND clean). An approved head that went DIRTY fell through
# to the review-cap test and came back kind cap, whose exit is close-requeue.
# Real case: PR #1428, APPROVE recorded at 2616012f, head 2616012f, 4 of 3 rounds,
# closed by the WIP release at 1:12 AM PT 2026-12-22 ("Kind: cap"); the rerun paid
# for a build and its PR #1452 was refused at the cap. The same close took
# consulting #1048 at 1:56 AM PT.
#
# WHAT IS REAL: wip_move_why and the helpers it calls, lifted from the worker;
# pr-verdict-lib.sh, repo-slug-lib.sh, attempts-ledger.py, review-rounds.py. The
# verdict record is #1428's, reduced to the fields read. The round count is four
# real review prose files copied under #1428's key. Stubbed: gh (head and merge
# state from files). HOME and the state dir are temp dirs.
#
# RED ON origin/main: KIPI_WORKER_UNDER_TEST=<origin/main copy> makes case 1 come
# back kind cap.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
WORKER="${KIPI_WORKER_UNDER_TEST:-$SCRIPTS/linear-worker.sh}"
REVFIX="$SCRIPTS/test/fixtures/worker-capped-pick"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export HOME="$WORK/home"; mkdir -p "$HOME"

for f in attempts_for approved_head_why approved_conflict_why restack_conflicted wip_move_why unreviewed_reason \
         ladder_owner_why conflict_rounds_for drift_rounds_for; do
  body="$(awk -v f="$f" '$0 ~ "^"f"\\(\\) *\\{" {on=1; first=NR} on {print} on && (/^}/ || (NR == first && /\}[[:space:]]*$/)) {exit}' "$WORKER")"
  # approved_conflict_why is new; on origin/main it is absent and wip_move_why never calls it.
  if [ -z "$body" ]; then case "$f" in approved_conflict_why|restack_conflicted) continue ;; esac; bad "$f() exists in the worker"; exit 1; fi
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
CODEX_OUTAGE_MAX_AGE=86400; KIPI_GH_REPO_ARGS=""; LOG="$WORK/worker.log"
say() { echo "$*"; }

STUBS="$WORK/bin"; mkdir -p "$STUBS"
cat > "$STUBS/gh" <<'GH'
#!/usr/bin/env bash
case "$*" in
  *headRefName,headRefOid*) printf 'sana/ask-7564\t%s\n' "$(cat "$W/head")" ;;
  *headRefOid*)             cat "$W/head" ;;
  *mergeStateStatus*)       cat "$W/merge" ;;
esac
exit 0
GH
chmod +x "$STUBS/gh"
export PATH="$STUBS:$PATH" W="$WORK/w"

REC=2616012f500cf608fa2944779337f737e3cad846    # #1428's verdict head_sha (real record)
MOVED=80ea885709a3ed8b284aab861f6cf6024f05a429  # the rebuild's head on the same branch (real)
world() {  # world <verdict> <head> <merge>
  rm -rf "$STATE" "$W"; mkdir -p "$REVIEWS_DIR" "$W"
  printf '{"ASK-7564": {"count": 1}}\n' > "$ATTEMPTS"
  printf '{"pr": "1428", "verdict": "%s", "head_sha": "%s", "usable": true}\n' "$1" "$REC" \
    > "$REVIEWS_DIR/assafkip_kipi-system__pr-1428.verdict.json"
  local n=0 f
  for f in "$REVFIX"/*.md; do
    cp "$f" "$REVIEWS_DIR/assafkip_kipi-system__pr-1428-2026122${n}-000000.md"; n=$((n + 1))
  done
  printf '%s' "$2" > "$W/head"; printf '%s' "$3" > "$W/merge"
}

echo "== an approved PR at its head stays with its movers"
world APPROVE "$REC" DIRTY
got="$(wip_move_why ASK-7564 1428)"
case "$got" in approved\|*) ok "1. #1428 as closed at 1:12 AM PT (APPROVE at its head, DIRTY, 4 of 3 rounds): kind approved, a wait" ;;
  *) bad "1. #1428 approved at its head and DIRTY is not a close" "got: $got" ;; esac

world APPROVE "$REC" CLEAN
got="$(wip_move_why ASK-7564 1428)"
case "$got" in approved\|*) ok "2. approved at its head and clean: kind approved (unchanged)" ;;
  *) bad "2. approved and clean" "got: $got" ;; esac

world APPROVE "$MOVED" DIRTY
got="$(wip_move_why ASK-7564 1428)"
case "$got" in cap\|*) ok "3. control: the head moved past the approval, at the cap: kind cap (unchanged)" ;;
  *) bad "3. control: a moved head at the cap stays cap" "got: $got" ;; esac

world "REQUEST CHANGES" "$REC" DIRTY
got="$(wip_move_why ASK-7564 1428)"
case "$got" in cap\|*) ok "4. control: REQUEST CHANGES at its head, DIRTY, at the cap: kind cap (unchanged)" ;;
  *) bad "4. control: changes asked at the cap stays cap" "got: $got" ;; esac

world APPROVE "" DIRTY
got="$(wip_move_why ASK-7564 1428)"
case "$got" in approved\|*) bad "5. an unreadable head is never read as approved" "got: $got" ;;
  *) ok "5. an unreadable head is not read as approved" ;; esac

world APPROVE "$REC" DIRTY
printf '{"pr": "1428", "verdict": "APPROVE", "usable": true}\n' > "$REVIEWS_DIR/assafkip_kipi-system__pr-1428.verdict.json"
got="$(wip_move_why ASK-7564 1428)"
case "$got" in approved\|*) bad "6. a record with no head_sha is never read as approved at the head" "got: $got" ;;
  *) ok "6. a record with no head_sha is not read as approved at the head" ;; esac

# 7 and 8 (ASK-7444): pr-owner.py's free merge hit a text conflict at this head. Its own
# next step is the worker's rebase round, so the PR is judged like any other; at the
# review cap it is not offered, because nobody may review the head a round would push.
restack() {  # restack <head>: pr-owner's record of a conflicted merge, in its own shape
  printf '{"restacks": {"assafkip/kipi-system#1428": {"at": 1, "head": "%s", "main": "m", "outcome": "conflicted", "refusals": 0}}}\n' "$1" > "$WORK/pr-owner.json"
}
export KIPI_PR_OWNER_STATE="$WORK/pr-owner.json"
world APPROVE "$REC" DIRTY; restack "$REC"
got="$(wip_move_why ASK-7564 1428)"
case "$got" in approved\|*) ok "7. a text conflict at the review cap: still approved, no round is offered" ;;
  *) bad "7. approved, conflicted and capped is not offered" "got: $got" ;; esac
mkdir -p "$WORK/older"; mv "$REVIEWS_DIR"/*-2026122[01]-000000.md "$WORK/older/"   # 2 of 3 rounds left
got="$(wip_move_why ASK-7564 1428)"
[ -z "$got" ] && ok "8. a text conflict under the cap: a rebase round is offered" \
  || bad "8. approved and conflicted has a mover" "got: $got"
restack "$MOVED"
got="$(wip_move_why ASK-7564 1428)"
case "$got" in approved\|*) ok "8b. a conflict recorded at another head: the free merge goes first" ;;
  *) bad "8b. an old conflict record" "got: $got" ;; esac

echo "PASS: $PASS  FAIL: $FAIL"
[ "$FAIL" -eq 0 ]
