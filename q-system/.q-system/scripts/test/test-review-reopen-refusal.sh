#!/usr/bin/env bash
# A reopen refusal is a record, not a dead reviewer (ASK-3829, road-08b).
#
# Five real capped-then-reopened PR pairs are replayed in temp repos. Each is
# refused with exit 14, writes <key>.refused.json and spends no round. An
# unspent ladder raise for this PR lifts the reopen, also after the commit it
# paid for; a raise for another PR does not. No live PR, no model, no real state.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC_DIR="$ROOT/q-system/.q-system/scripts"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

[ -f "$SRC_DIR/pr-review-agent.sh" ] || fail "pr-review-agent.sh missing"
[ -f "$SRC_DIR/review-rounds.py" ] || fail "review-rounds.py missing"
REAL_GIT="$(command -v git)" || fail "git not on PATH"
G() { git -c user.email=t@t.t -c user.name=t "$@"; }
SLUG="example-owner/example-repo"
KEY="example-owner_example-repo"
HEAD_SHA=""

setup_case() {  # setup_case <new-pr> <capped-pr> -> CASE, HOME, REVIEWS, HEAD_SHA
  CASE="$(mktemp -d)"
  local new_pr="$1" old_pr="$2" stub="$CASE/bin" origin="$CASE/origin.git"
  mkdir -p "$stub" "$CASE/skel/q-system/.q-system/scripts" "$CASE/home"
  cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/fleet-run.sh" "$SRC_DIR/pr-verdict-lib.sh" \
     "$SRC_DIR/repo-slug-lib.sh" "$SRC_DIR/env-failure-lib.sh" \
     "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
     "$SRC_DIR/review-rounds.py" "$CASE/skel/q-system/.q-system/scripts/"
  git init -q "$CASE/skel"
  echo code > "$CASE/skel/FILE.txt"
  G -C "$CASE/skel" add -A; G -C "$CASE/skel" commit -q -m "capped work"
  git -C "$CASE/skel" branch -M main
  git -C "$CASE/skel" remote add origin "https://github.com/example-owner/example-repo.git"
  git init -q --bare "$origin"
  git -C "$origin" fetch -q "$CASE/skel" main:main
  # The capped commit is off main: work merged to main is not a reopen.
  G -C "$CASE/skel" checkout -q -b capped-work
  echo "the capped work" >> "$CASE/skel/FILE.txt"
  G -C "$CASE/skel" commit -q -am "capped PR work"
  HEAD_SHA="$(git -C "$CASE/skel" rev-parse HEAD)"
  REVIEWS="$CASE/home/.config/kipi/pr-reviews"
  mkdir -p "$REVIEWS"
  printf '' > "$REVIEWS/.round-cap-$KEY-pr-$old_pr"
  cat > "$stub/gh" <<GH
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$CASE/gh-calls.txt"
case "\$*" in
  *"pr view $new_pr "*"headRefOid,title"*) printf '%s\t%bFix thing (ASK-5001)\n' "$HEAD_SHA" "\$(cat "$CASE/pr-state" 2>/dev/null)" ;;
  *"pr view $old_pr "*"headRefOid,title"*) printf '%s\tFix thing (ASK-5001)\n' "$HEAD_SHA" ;;
  *"pr view $new_pr "*"--json headRefOid"*) printf '%s\n' "$HEAD_SHA" ;;
  *"pr view $old_pr "*"--json headRefOid"*) printf '%s\n' "$HEAD_SHA" ;;
  *"pr view $new_pr "*"headRefName,body"*) printf 'sana/ask-5001\nFix thing (ASK-5001)\n' ;;
  *"pr view $new_pr "*"--json headRefName,state,title"*) printf 'sana/ask-5001\tOPEN\tFix thing (ASK-5001)\n' ;;
  *"pr view $old_pr "*"--json headRefName,state,title"*) printf 'sana/ask-5001\tCLOSED\tFix thing (ASK-5001)\n' ;;
  *"pr view $new_pr "*"--json headRefName,title"*) printf 'sana/ask-5001\tFix thing (ASK-5001)\n' ;;
  *"pr view"*"baseRefName"*) echo main ;;
  *"pr view $new_pr "*"--json body"*) printf '' ;;
  *"pr diff"*) echo "diff --git a/FILE.txt b/FILE.txt" ;;
  *"pr comment"*) echo "https://github.com/$SLUG/pull/$new_pr#issuecomment-1" ;;
  *"statuses"*) echo '{}' ;;
  # The one query for every capped PR (ASK-7444): the old PR, closed, on the same branch.
  *"api graphql"*) printf '{"data":{"repository":{"p%s":{"number":%s,"headRefName":"sana/ask-5001","state":"CLOSED","title":"Fix thing (ASK-5001)"}}}}\n' "$old_pr" "$old_pr" ;;
  *"api"*) echo '{}' ;;
esac
exit 0
GH
  chmod +x "$stub/gh"
  cat > "$stub/claude" <<CLAUDE
#!/usr/bin/env bash
echo call >> "$CASE/claude-calls.txt"
cat <<'REVIEW'
VERDICT: REQUEST CHANGES
FINDINGS:
severity|file|line|what
major|FILE.txt|1|still wrong
END FINDINGS
REVIEW
exit 0
CLAUDE
  chmod +x "$stub/claude"
  printf '#!/usr/bin/env bash\nexit 0\n' > "$stub/codex"; chmod +x "$stub/codex"
  printf '#!/usr/bin/env bash\nexit 0\n' > "$stub/notify"; chmod +x "$stub/notify"
  : > "$CASE/claude-calls.txt"
  export PATH="$stub:$PATH"
  export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0="url.$origin.insteadOf" \
    GIT_CONFIG_VALUE_0="https://github.com/example-owner/example-repo.git"
  export KIPI_ROUTE_SEAT=claude KIPI_FLEET_API_KEYS=0
  export KIPI_LANE_TICKETS="$CASE/lane-tickets.json" KIPI_LANES_DIR="$CASE/lanes"
  printf '{}' > "$KIPI_LANE_TICKETS"; mkdir -p "$KIPI_LANES_DIR"
  export CAP_LADDER_STATE="$CASE/ladder-state.json"
  printf '{}\n' > "$CAP_LADDER_STATE"
  LADDER_LOG="$CASE/home/.local/state/kipi/cap-ladder/raises.jsonl"
  mkdir -p "$(dirname "$LADDER_LOG")"
}

run_reviewer() {  # run_reviewer <out> [args...]
  local out="$1"; shift
  ( cd "$CASE/skel" && HOME="$CASE/home" KIPI_STATE_DIR="$CASE/state" \
      KIPI_NOTIFY="$CASE/bin/notify" KIPI_REVIEW_LOCAL_DIFF_NO_FETCH=1 \
      bash "$CASE/skel/q-system/.q-system/scripts/pr-review-agent.sh" \
      "$NEW_PR" --issue ASK-5001 --engine claude --full --post "$@" ) >"$out" 2>&1
  echo $? > "$out.rc"
}

calls() { wc -l < "$CASE/claude-calls.txt" | tr -d ' '; }
new_case() { setup_case "$1" "$2"; NEW_PR="$1" OLD_PR="$2"; }
finish_case() { rm -rf "$CASE"; }

for pair in "1068 1051" "1095 1048" "1096 1079" "1432 1418" "1452 1428"; do
  set -- $pair
  new_case "$1" "$2"
  before="$(calls)"
  run_reviewer "$CASE/refused.out"
  rc="$(cat "$CASE/refused.out.rc")"
  [ "$rc" = 14 ] || fail "#$1 reopening #$2 exited $rc, expected 14: $(tail -20 "$CASE/refused.out")"
  [ "$(calls)" = "$before" ] || fail "#$1 reopening #$2 reached the model"
  refused="$REVIEWS/${KEY}__pr-$1.refused.json"
  [ -s "$refused" ] || fail "#$1 left no refusal record"
  python3 - "$refused" "$2" "$HEAD_SHA" <<'PY' || fail "#$1 refusal record is wrong: $(cat "$refused" 2>/dev/null)"
import json, sys
d = json.load(open(sys.argv[1]))
assert d["pr"] == int(sys.argv[1].rsplit("pr-", 1)[1].split(".")[0]), d
assert d["reason"] == "reopen of #%s" % sys.argv[2], d
assert d["next_actor"] == "cap-ladder.py", d
assert d["head_sha"] == sys.argv[3], d
assert d["at"], d
PY
  [ -e "$REVIEWS/.raise-used.jsonl" ] && fail "#$1 spent a raise on a refusal"
  [ -e "$REVIEWS/.work-rounds.jsonl" ] && fail "#$1 spent a round on a refusal"
  line="$(python3 "$SRC_DIR/review-rounds.py" refused --dir "$REVIEWS" --slug "$SLUG" --pr "$1" --head "$HEAD_SHA")"
  [ "$line" = "refused: reopen of #$2" ] || fail "#$1 read line was '$line'"
  ok "#$1 reopening #$2: exit 14, record, no model call, no spent round"
  finish_case

  # An unspent raise for this PR lifts the reopen.
  new_case "$1" "$2"
  python3 "$SRC_DIR/review-rounds.py" raise --dir "$REVIEWS" --slug "$SLUG" --pr "$1" \
    --at "raise-at-head" --ladder-log "$LADDER_LOG" >/dev/null
  before="$(calls)"
  run_reviewer "$CASE/raised.out"
  [ "$(calls)" = "$((before + 1))" ] || fail "#$1 with a raise at the head was not reviewed: $(tail -20 "$CASE/raised.out")"
  [ -s "$REVIEWS/.raise-used.jsonl" ] || fail "#$1 reviewed on a raise did not mark it used"
  [ -s "$REVIEWS/.work-rounds.jsonl" ] || fail "#$1 reviewed on a raise spent no round"
  ok "#$1 with an unspent raise at the head is reviewed, and the raise is used"
  finish_case

  # The next cases do not depend on the pair: one pair, inside the gate's 60 s.
  [ "$1" = 1068 ] || continue

  # A PR THAT ENDED WHILE ITS REVIEW WAITED gets no model call (ASK-7786). The raise is there,
  # so nothing but the state can stop the review; the open PR is the control.
  for state in MERGED CLOSED OPEN; do
    new_case "$1" "$2"
    printf '%s\\t' "$state" > "$CASE/pr-state"
    python3 "$SRC_DIR/review-rounds.py" raise --dir "$REVIEWS" --slug "$SLUG" --pr "$1" \
      --at "raise-at-head" --ladder-log "$LADDER_LOG" >/dev/null
    before="$(calls)"
    run_reviewer "$CASE/state.out"
    rc="$(cat "$CASE/state.out.rc")"
    if [ "$state" = OPEN ]; then
      [ "$(calls)" = "$((before + 1))" ] || fail "an open PR was not reviewed: $(tail -20 "$CASE/state.out")"
    else
      [ "$rc" = 9 ] || fail "a $state PR exited $rc, expected 9: $(tail -20 "$CASE/state.out")"
      [ "$(calls)" = "$before" ] || fail "a $state PR reached the model"
      [ -e "$REVIEWS/.work-rounds.jsonl" ] && fail "a $state PR spent a round"
      grep -q "PR #$1 is $state: no review ran" "$CASE/state.out" || fail "no line names the state: $(cat "$CASE/state.out")"
    fi
    ok "a PR that is $state right before its review: exit $rc"
    finish_case
  done

  # THE RUNG'S OWN FLOW: the grant, then the commit it paid for, then the review. A grant
  # pinned to the head of its rung refused the very round it was for (PR #1508 round 9).
  new_case "$1" "$2"
  python3 "$SRC_DIR/review-rounds.py" raise --dir "$REVIEWS" --slug "$SLUG" --pr "$1" \
    --at "raise-then-commit" --ladder-log "$LADDER_LOG" >/dev/null
  echo "the rework" >> "$CASE/skel/FILE.txt"
  G -C "$CASE/skel" commit -q -am "rework after the rung"
  _new="$(git -C "$CASE/skel" rev-parse HEAD)"
  python3 - "$CASE/bin/gh" "$HEAD_SHA" "$_new" <<'PY'
import sys
p, old, new = sys.argv[1:4]
s = open(p).read()
assert old in s
open(p, "w").write(s.replace(old, new))
PY
  HEAD_SHA="$_new"
  before="$(calls)"
  run_reviewer "$CASE/rework.out"
  [ "$(calls)" = "$((before + 1))" ] || fail "#$1: the commit its grant was for was not reviewed: $(tail -20 "$CASE/rework.out")"
  ok "#$1 with a raise, then a new commit, is reviewed"
  finish_case

  # A raise for another PR lifts nothing here.
  new_case "$1" "$2"
  python3 "$SRC_DIR/review-rounds.py" raise --dir "$REVIEWS" --slug "$SLUG" --pr 999 \
    --at "raise-other-pr" --ladder-log "$LADDER_LOG" >/dev/null
  before="$(calls)"
  run_reviewer "$CASE/other.out"
  [ "$(cat "$CASE/other.out.rc")" = 14 ] || fail "#$1 with a raise for another PR was not refused: $(tail -20 "$CASE/other.out")"
  [ "$(calls)" = "$before" ] || fail "#$1 with a raise for another PR reached the model"
  [ -s "$REVIEWS/${KEY}__pr-$1.refused.json" ] || fail "#$1 with a raise for another PR left no record"
  [ -e "$REVIEWS/.raise-used.jsonl" ] && fail "#$1 spent the other PR's raise on a refusal"
  ok "#$1 with a raise for another PR is refused"
  finish_case
done

# A newer verdict at the same head retires the refusal.
RETIRE="$(mktemp -d)"
python3 "$SRC_DIR/review-rounds.py" refuse --dir "$RETIRE" --slug "$SLUG" --pr 99 \
  --head "$HEAD_SHA" --reason "reopen of #98" --next-actor cap-ladder.py
line="$(python3 "$SRC_DIR/review-rounds.py" refused --dir "$RETIRE" --slug "$SLUG" --pr 99 --head "$HEAD_SHA")"
[ "$line" = "refused: reopen of #98" ] || fail "the refusal was not readable before a verdict: '$line'"
python3 - "$RETIRE/${KEY}__pr-99.verdict.json" "$HEAD_SHA" <<'PY'
import json, sys
json.dump({"pr": 99, "head_sha": sys.argv[2], "verdict": "REQUEST CHANGES",
           "ts": "2999-01-01T00:00:00Z"}, open(sys.argv[1], "w"))
PY
python3 "$SRC_DIR/review-rounds.py" refused --dir "$RETIRE" --slug "$SLUG" --pr 99 --head "$HEAD_SHA" \
  && fail "a newer verdict at the same head did not retire the refusal"
python3 -c 'import shutil, sys; shutil.rmtree(sys.argv[1])' "$RETIRE"
ok "a newer verdict at the same head retires the refusal"

echo "PASS ($PASS checks) test-review-reopen-refusal.sh"