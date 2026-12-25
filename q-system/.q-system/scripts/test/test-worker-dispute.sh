#!/usr/bin/env bash
# A rework that finds the review's findings false has an exit (ASK-7814).
#
# Everything is synthetic and written in this test's temp dir. next_actor reads
# the dispute flag; dispute_why copies the builder's .sana-dispute.json beside
# the reviews and keeps it out of the worker's commit. No fixture directory is
# needed.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
WORKER="${KIPI_WORKER_UNDER_TEST:-$SCRIPTS/linear-worker.sh}"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }

lift() {  # lift <fn>: eval the function from the worker
  local body
  body="$(awk -v f="$1" '$0 ~ "^"f"\\(\\) *\\{" {on=1; first=NR} on {print} on && (/^}/ || (NR == first && /\}[[:space:]]*$/)) {exit}' "$WORKER")"
  [ -n "$body" ] || return 1
  eval "$body"
}
TS() { date -u +%Y-%m-%dT%H:%M:%SZ; }
for f in attempts_for approved_head_why approved_conflict_why wip_move_why unreviewed_reason \
         ladder_owner_why conflict_rounds_for drift_rounds_for closed_head_why pr_armed \
         next_actor dispute_flag dispute_why run_outcome_for_records write_run_records \
         frame_log log_framed_output; do
  lift "$f" || { bad "$f() exists in linear-worker.sh"; echo "PASS: $PASS  FAIL: $FAIL"; exit 1; }
done
# shellcheck disable=SC1091
. "$SCRIPTS/repo-slug-lib.sh"
# shellcheck disable=SC1091
. "$SCRIPTS/pr-verdict-lib.sh"
# The real sentinel list, so the test fails if .sana-dispute.json is not excluded.
eval "$(awk '/^RUNNER_DISPATCH_CLEARED=/{on=1} on {print} on && /^unset _s$/ {exit}' "$WORKER")"
case " ${RUNNER_SENTINEL_EXCLUDES[*]} " in
  *":(exclude).sana-dispute.json*"*) ok "the dispute file is in the sentinel excludes" ;;
  *) bad "the dispute file is in the sentinel excludes" "${RUNNER_SENTINEL_EXCLUDES[*]}" ;;
esac

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export HOME="$WORK/home"; mkdir -p "$HOME"
SCRIPT_DIR="$SCRIPTS"; LEDGER="$SCRIPTS/attempts-ledger.py"
STATE="$WORK/state"; STATE_DIR="$STATE"; REVIEWS_DIR="$STATE/pr-reviews"
ATTEMPTS="$STATE/linear-worker-attempts.json"
TARGET_SLUG="assafkip/kipi-system"; TARGET_REPO="$WORK/repo"
REVIEW_MAX_ROUNDS=3; MAX_ATTEMPTS=3; MAX_CONFLICT_ROUNDS=2; MAX_DRIFT_ROUNDS=2
CODEX_OUTAGE_MAX_AGE=86400; KIPI_GH_REPO_ARGS=""; LOG="$WORK/worker.log"
say() { echo "$*"; }
export KIPI_LANES_DIR="$WORK/lanes" SYNC_CALLS="$WORK/sync.calls"
mkdir -p "$REVIEWS_DIR" "$KIPI_LANES_DIR" "$TARGET_REPO"

SYNC="$WORK/linear-sync.py"
cat > "$SYNC" <<'PY'
import json, os, sys
def lane_marker(issue):
    return ""
if __name__ == "__main__":
    with open(os.environ["SYNC_CALLS"], "a") as fh:
        fh.write(json.dumps(sys.argv[1:]) + "\n")
PY

git init -q "$TARGET_REPO"
git -C "$TARGET_REPO" config user.email t@t; git -C "$TARGET_REPO" config user.name t
git -C "$TARGET_REPO" commit -q --allow-empty -m base
BASE_TREE_HEAD="$(git -C "$TARGET_REPO" rev-parse HEAD)"
git -C "$TARGET_REPO" update-ref refs/remotes/origin/sana/ask-7491 "$BASE_TREE_HEAD"

TREE="$WORK/tree"
git init -q "$TREE"; git -C "$TREE" config user.email t@t; git -C "$TREE" config user.name t
: > "$TREE/seed"; git -C "$TREE" add seed; git -C "$TREE" commit -q -m seed
HEAD1="$(git -C "$TREE" rev-parse HEAD)"

STUBS="$WORK/bin"; mkdir -p "$STUBS"
cat > "$STUBS/gh" <<'GH'
#!/usr/bin/env bash
case "$*" in
  *"pr list"*)                  cat "$GH_WORLD/open_pr" ;;
  *"pr view"*headRefOid*)       cat "$GH_WORLD/head" ;;
  *"pr view"*mergeStateStatus*) echo CLEAN ;;
  *"pr view"*autoMergeRequest*) echo false ;;
esac
exit 0
GH
chmod +x "$STUBS/gh"
export PATH="$STUBS:$PATH" GH_WORLD="$WORK/world"
mkdir -p "$GH_WORLD"

KEY="$(artifact_key "$TARGET_SLUG" 1429)"
world() {  # world <usable rounds 1..3> <head>
  local rounds="$1" head="$2" n name
  rm -rf "$STATE"; mkdir -p "$REVIEWS_DIR"; : > "$SYNC_CALLS"; : > "$GH_WORLD/open_pr"
  printf '1429\n' > "$GH_WORLD/open_pr"
  printf '%s\n' "$head" > "$GH_WORLD/head"
  printf '{"ASK-7491": {"count": 1, "rounds": 3}}\n' > "$ATTEMPTS"
  : > "$REVIEWS_DIR/.work-rounds.jsonl"
  for n in 1 2 3; do
    [ "$n" -le "$rounds" ] || continue
    name="$KEY-20261223-00000$n.md"
    cat > "$REVIEWS_DIR/$name" <<EOF
VERDICT: REQUEST CHANGES
FINDINGS:
severity|file|line|what
major|FILE.txt|$n|synthetic finding $n
END FINDINGS
EOF
    python3 - "$REVIEWS_DIR/.work-rounds.jsonl" "$TARGET_SLUG" "$name" "$head" <<'PY'
import json, sys
row = {"slug": sys.argv[2], "pr": 1429, "issue": "ASK-7491",
       "branch": "sana/ask-7491", "review": sys.argv[3], "head": sys.argv[4],
       "seat": "claude-opus-4-6"}
with open(sys.argv[1], "a") as fh:
    fh.write(json.dumps(row, sort_keys=True) + "\n")
PY
  done
  python3 - "$REVIEWS_DIR/$KEY.verdict.json" "$head" "$REVIEWS_DIR/$KEY-20261223-00000$rounds.md" <<'PY'
import json, sys
json.dump({"pr": 1429, "verdict": "REQUEST CHANGES", "usable": True,
           "round": 3, "usable_round": 3, "head_sha": sys.argv[2],
           "review": sys.argv[3]}, open(sys.argv[1], "w"))
PY
}
sync_calls() { [ -f "$SYNC_CALLS" ] && cat "$SYNC_CALLS" || true; }
rec_flag() {
  python3 "$LEDGER" "$ATTEMPTS" get ASK-7491 \
    "$(dispute_flag "$1" "$REVIEWS_DIR/$KEY.verdict.json")" "" 2>/dev/null
}
EVIDENCE='major 1 (fixture missing): git cat-file -e HEAD:fixture; echo rc=$? -> rc=0'

echo "== a disputed review at the cap has an exit"
world 3 "$HEAD1"
why="$(next_actor ASK-7491)"
case "$why" in worker\|*) ok "1. at the cap with the verdict at the head, the rework runs" ;;
  *) bad "1. the first rework was refused" "$why" ;; esac

cat > "$TREE/.sana-dispute.json" <<'JSON'
{"claims": [{"finding": "major|FILE.txt|1|synthetic finding 1",
             "test": "sh test_dispute.sh",
             "test_files": {"test_dispute.sh": "#!/bin/sh\nexit 0\n"},
             "break": {"file": "seed", "anchor": "", "replacement": "x"}}]}
JSON
line="$(dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE")"; rc=$?
flag="$(rec_flag "$HEAD1")"
calls="$(grep -c . "$SYNC_CALLS" 2>/dev/null)"; calls="${calls:-0}"
[ "$rc" = 0 ] && [ "$flag" = True ] && [ "$calls" = 1 ] && grep -q "cat-file" "$SYNC_CALLS" \
  && case "$line" in *cap-ladder.py*) true ;; *) false ;; esac \
  && ok "2. the dispute is recorded, keyed by the head, and posted once with the evidence" \
  || bad "2. the dispute is recorded" "rc=$rc flag=$flag calls=$calls line=$line"

DISPUTE="$REVIEWS_DIR/${TARGET_SLUG//\//_}__pr-1429.dispute.json"
[ -f "$DISPUTE" ] && python3 - "$DISPUTE" "$HEAD1" "$TARGET_SLUG" "$REVIEWS_DIR/$KEY-20261223-000003.md" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["head"] == sys.argv[2], d
assert d["pr"] == 1429 and d["slug"] == sys.argv[3] and d["issue"] == "ASK-7491", d
assert d["review"] == sys.argv[4], d
assert d["claims"][0]["finding"] == "major|FILE.txt|1|synthetic finding 1", d
PY
[ "$?" = 0 ] && ok "2b. .sana-dispute.json is copied beside the reviews with head, pr, slug, issue and review" \
  || bad "2b. the copied dispute file" "$(cat "$DISPUTE" 2>/dev/null)"

SETTLE_TEXT="cap-ladder.py runs the test in .sana-dispute.json when there is one, else Opus with tools judges the evidence once; no rung is spent"
case "$line" in
  *"$SETTLE_TEXT"*) ok "2c. the dispute line says how cap-ladder.py settles it and that no rung is spent" ;;
  *) bad "2c. the dispute line still names the old next-rung review" "$line" ;;
esac
grep -q "$SETTLE_TEXT" "$SYNC_CALLS" \
  && ! grep -q "next rung reviews this head with a different reviewer" "$SYNC_CALLS" \
  && ok "2d. the issue comment says the same, with no next-rung promise" \
  || bad "2d. the issue comment text" "$(sync_calls)"

why="$(next_actor ASK-7491)"
case "$why" in cap-ladder\|*disputed*cap-ladder.py*) ok "3. a disputed head is not a pick, cap-ladder.py named" ;;
  *) bad "3. a disputed head is not a pick" "got: '$why'" ;; esac

# A new verdict on the same head is a different review, so the hold ends.
cp "$REVIEWS_DIR/$KEY.verdict.json" "$WORK/rec.keep"
python3 - "$REVIEWS_DIR/$KEY.verdict.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
d.update(engine="codex", reviewed_by="codex-second-reviewer", ts="2026-12-23T11:00:00Z", round=4)
json.dump(d, open(p, "w"))
PY
why="$(next_actor ASK-7491)"
case "$why" in worker\|*) ok "3b. a new review of the same head is reworked, not held" ;;
  *) bad "3b. the dispute held a review it never saw" "$why" ;; esac
cp "$WORK/rec.keep" "$REVIEWS_DIR/$KEY.verdict.json"

# A new push ends the hold: the flag is keyed by the old head.
printf 'fix\n' > "$TREE/fix"; git -C "$TREE" add fix; git -C "$TREE" commit -q -m fix
HEAD2="$(git -C "$TREE" rev-parse HEAD)"
printf '%s\n' "$HEAD2" > "$GH_WORLD/head"
python3 - "$REVIEWS_DIR/$KEY.verdict.json" "$HEAD2" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p)); d["head_sha"] = sys.argv[2]
json.dump(d, open(p, "w"))
PY
why="$(next_actor ASK-7491)"
case "$why" in worker\|*) ok "4. a new head with a fresh verdict ends the dispute hold" ;;
  *) bad "4. the dispute outlived its head" "$why" ;; esac

world 2 "$HEAD2"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
[ "$rc" != 0 ] && [ ! -s "$SYNC_CALLS" ] && [ -z "$(rec_flag "$HEAD2")" ] \
  && ok "5. below the cap no dispute is recorded" \
  || bad "5. below the cap a dispute was recorded" "rc=$rc"

world 3 "$HEAD1"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
[ "$rc" != 0 ] && [ ! -s "$SYNC_CALLS" ] \
  && ok "6. a run that left a new commit is not a dispute" \
  || bad "6. a diff was recorded as a dispute" "rc=$rc"

world 3 "$HEAD2"
: > "$TREE/uncommitted-edit"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
rm -f "$TREE/uncommitted-edit"
[ "$rc" != 0 ] && [ ! -s "$SYNC_CALLS" ] \
  && ok "6b. a run that left uncommitted edits is not a dispute" \
  || bad "6b. a dirty tree was recorded as a dispute" "rc=$rc"

# Linear refused the evidence: no flag.
world 3 "$HEAD2"
printf 'import sys\nsys.exit(1)\n' > "$WORK/failing-sync.py"
SYNC_KEEP="$SYNC"; SYNC="$WORK/failing-sync.py"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
SYNC="$SYNC_KEEP"
[ "$rc" != 0 ] && [ -z "$(rec_flag "$HEAD2")" ] \
  && ok "6c. evidence that did not post records no dispute" \
  || bad "6c. a failed post still recorded a dispute" "rc=$rc"

# The ledger write did not land: no dispute.
world 3 "$HEAD2"
cat > "$WORK/ledger-shim.py" <<PY
import subprocess, sys
if len(sys.argv) > 2 and sys.argv[2] == "claim-flag":
    sys.exit(2)
sys.exit(subprocess.call([sys.executable, "$LEDGER"] + sys.argv[1:]))
PY
LEDGER_KEEP="$LEDGER"; LEDGER="$WORK/ledger-shim.py"
dispute_why ASK-7491 1429 "$TREE" "$EVIDENCE" >/dev/null; rc=$?
LEDGER="$LEDGER_KEEP"
[ "$rc" != 0 ] && ok "6d. a flag that did not land records no dispute" \
  || bad "6d. a failed flag write still returned a dispute" "rc=$rc"

# The sentinel never rides along in the worker's commit.
world 3 "$HEAD1"
rm -f "$TREE/.sana-dispute.json"
cat > "$TREE/.sana-dispute.json" <<'JSON'
{"claims": [{"finding": "major|FILE.txt|1|synthetic finding 1", "test": "true",
             "break": {"file": "seed", "anchor": "", "replacement": ""}}]}
JSON
printf 'built\n' > "$TREE/built.txt"
lift stage_runner_edits; lift commit_runner_edits
LOG="$WORK/commit.log"; say() { echo "$*"; }
commit_runner_edits "$TREE" ASK-7491 "dispute sentinel test" >/dev/null 2>&1; crc=$?
committed="$(git -C "$TREE" show --pretty=format: --name-only HEAD)"
[ "$crc" = 0 ] && grep -qx "built.txt" <<<"$committed" \
  && ! grep -qx ".sana-dispute.json" <<<"$committed" \
  && ok "6e. .sana-dispute.json is never committed" \
  || bad "6e. the dispute file reached the commit" "rc=$crc files=$committed"

CALL="$(grep -m1 -n 'DISPUTED="$(dispute_why "$ISSUE" "$EXISTING_PR" "$TREE" "$ALREADY_DONE_WHY")"' "$WORKER" | cut -d: -f1)"
READ="$(grep -m1 -n 'ALREADY_DONE_WHY="$(head -c 6000 "$TREE/.sana-already-done"' "$WORKER" | cut -d: -f1)"
REV="$(awk '/^    if \[ -n "\$DISPUTED" \]; then$/ {on=1} on {print} on && /^    fi$/ {exit}' "$WORKER")"
[ -n "$CALL" ] && [ -n "$READ" ] && [ "$CALL" -gt "$READ" ] \
  && grep -q 'REVIEW_RC=0' <<<"$REV" && grep -q 'else' <<<"$REV" \
  && grep -q '\$REVIEWER_CMD "\$PR_NUM"' <<<"$REV" \
  && grep -q '\.sana-dispute\.json' "$WORKER" \
  && grep -q "$SETTLE_TEXT" "$WORKER" \
  && ! grep -q "cap-ladder.py has the head reviewed by a different reviewer" "$WORKER" \
  && ok "7. the dispute is asked after the file is read, a disputed run starts no review, and the prompt names the claim file and the real settlement" \
  || bad "7. the call sites" "call=${CALL:-none} read=${READ:-none}"

echo "== worker run records: a finish writes ran only when the run ended cleanly"
[ "$(run_outcome_for_records 0 0 '')" = ran ] && ok "7. a clean rc 0 is ran" \
  || bad "7. a clean rc 0 is ran" "$(run_outcome_for_records 0 0 '')"
[ "$(run_outcome_for_records 1 0 '')" = failed ] && ok "7b. a non-zero rc is failed" \
  || bad "7b. a non-zero rc is failed"
[ "$(run_outcome_for_records 0 1 '')" = failed ] && ok "7c. a timeout is failed" \
  || bad "7c. a timeout is failed"
[ "$(run_outcome_for_records 0 0 'usage limit')" = failed ] && ok "7d. a usage limit is failed" \
  || bad "7d. a usage limit is failed"

FAKE_SCRIPTS="$WORK/fake-scripts"; mkdir -p "$FAKE_SCRIPTS"
cat > "$FAKE_SCRIPTS/cap-ladder.py" <<'PY'
import json, os, sys
with open(os.environ["RECORD_CALLS"], "a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\n")
PY
export RECORD_CALLS="$WORK/record-calls.jsonl"
record_case() {  # record_case <rc> <timeout> <env-fail> <started>
  : > "$RECORD_CALLS"
  SCRIPT_DIR="$FAKE_SCRIPTS" LOG="$WORK/worker.log" \
  ISSUE=ASK-7491 TARGET_SLUG=o/r BRANCH=sana/ask-7491-waits \
  FINISH_BRANCH=sana/ask-7491-waits FINISH_PR=1489 RUN_PR=1489 RUN_KIND=finish \
  RUN_SID=sid-1 RUN_RECORD_ID=sid-1 RUN_HEAD_BEFORE=head-before RUN_HEAD_AFTER=head-after \
  PRIMARY_RC="$1" RUN_TIMED_OUT="$2" ENV_FAIL="$3" RUN_STARTED="$4" \
  bash -c "$(declare -f run_outcome_for_records write_run_records)
write_run_records"
}
record_case 0 0 "" 1
python3 - "$RECORD_CALLS" <<'PY'
import json, sys
rows = [json.loads(x) for x in open(sys.argv[1])]
assert len(rows) == 2, rows
fr, rr = rows
assert fr[0] == "finish-record" and fr[fr.index("--outcome") + 1] == "ran", fr
assert fr[fr.index("--run-id") + 1] == "sid-1" and fr[fr.index("--head") + 1] == "head-after", fr
assert rr[0] == "run-record" and rr[rr.index("--kind") + 1] == "finish", rr
assert rr[rr.index("--outcome") + 1] == "ran", rr
assert rr[rr.index("--head-before") + 1] == "head-before", rr
assert rr[rr.index("--head-after") + 1] == "head-after", rr
PY
[ "$?" = 0 ] && ok "8. a finish run writes one finish record and one run record, both ran" \
  || bad "8. the finish run records" "$(cat "$RECORD_CALLS")"

record_case 0 1 "" 1
python3 - "$RECORD_CALLS" <<'PY'
import json, sys
rows = [json.loads(x) for x in open(sys.argv[1])]
assert len(rows) == 2, rows
assert all(r[r.index("--outcome") + 1] == "failed" for r in rows), rows
PY
[ "$?" = 0 ] && ok "9. a timeout writes failed on both records" \
  || bad "9. the timeout records" "$(cat "$RECORD_CALLS")"

record_case 0 0 "usage limit" 1
python3 - "$RECORD_CALLS" <<'PY'
import json, sys
rows = [json.loads(x) for x in open(sys.argv[1])]
assert len(rows) == 2, rows
assert all(r[r.index("--outcome") + 1] == "failed" for r in rows), rows
PY
[ "$?" = 0 ] && ok "10. a usage limit writes failed on both records" \
  || bad "10. the usage-limit records" "$(cat "$RECORD_CALLS")"

record_case 0 0 "" 0
[ -s "$RECORD_CALLS" ] && bad "11. a run that never started writes nothing" "$(cat "$RECORD_CALLS")" \
  || ok "11. a run that never started writes nothing"

echo "PASS: $PASS  FAIL: $FAIL"
[ "$FAIL" = 0 ]