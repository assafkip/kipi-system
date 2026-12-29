#!/usr/bin/env bash
# Holds memory note token-waste-loops-get-a-code-cap (ASK-7149): a model loop past its round cap is refused in code.
# The review round cap: past 3 usable reviews of one piece of work
# PR, pr-review-agent.sh must refuse to call the model at all.
#
# THE DEFECT. Every call ran a full model review and nothing bounded the count
# per PR. Rounds of 4 to 7 were routine and one PR took 16, each a full paid
# run. A round counter already existed (review_round) but only fed a prompt
# hint, so the loop that kept re-invoking the reviewer had no brake.
#
# WHAT RED LOOKS LIKE. A stub `claude` appends one line per invocation to a
# log. Rounds 1-3 must each call it once (positive control: the stub really is
# the engine the script dispatches, so a 0 below is not a broken stub). The
# 4th run must add ZERO lines, exit 14, post one short comment and a pending
# status. Delete the cap block and the 4th run calls the stub again: red.
#
# Isolation: HOME, KIPI_STATE_DIR, the repo, `gh` and `claude` are fixtures in
# a mktemp dir. No live PR is read and no model is spent.
# Holds memory note `i-raised-the-review-cap-and-it-churned-all-day` (ASK-7149): the cap
# is never raised by an env var; at the cap, merge or file the findings and stop.
set -uo pipefail
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud;
# without it the build and review route (RULE-2026-12-19-ROUTE, ASK-7393) would send
# the run to fleet-run.sh and Bedrock. model_route.py reads this.
export KIPI_ROUTE_SEAT=claude
# NOT A BILLING TEST (ASK-4311). This suite stubs `claude` on PATH and tests its
# own subject, so its runs take the plan path: KIPI_FLEET_API_KEYS=0 makes the
# worker, the reviewer and the dispatcher call `env -u ANTHROPIC_API_KEY claude`
# exactly as before the fleet door. The door has its own suites
# (test_fleet_api_credit.py, test-dispatch-api-key-gate.sh, test-worker-usage-brake.sh).
export KIPI_FLEET_API_KEYS=0

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC_DIR="$ROOT/q-system/.q-system/scripts"

PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

[ -f "$SRC_DIR/pr-review-agent.sh" ] || fail "pr-review-agent.sh missing at $SRC_DIR"
REAL_GIT="$(command -v git)" || fail "git not on PATH"

WORK="$(mktemp -d)"
# THE LANE RULE READS NOTHING LIVE HERE (ASK-4095): an empty ticket table and
# lanes dir, so no run reaches Linear or the real ~/.config/kipi/lanes.
printf '{}' > "$WORK/lane-tickets.json"; mkdir -p "$WORK/lanes"
export KIPI_LANE_TICKETS="$WORK/lane-tickets.json" KIPI_LANES_DIR="$WORK/lanes"
trap 'rm -rf "$WORK"' EXIT
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEW_PRIMARY_ENGINE KIPI_REVIEW_MAX_ROUNDS 2>/dev/null || true

G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB"

mkdir -p "$WORK/skel/q-system/.q-system/scripts"
git init -q "$WORK/skel"
echo "code" > "$WORK/skel/FILE.txt"
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/fleet-run.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$SRC_DIR/review-rounds.py" \
   "$WORK/skel/q-system/.q-system/scripts/"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "control code"
git -C "$WORK/skel" branch -M main
git -C "$WORK/skel" remote add origin "https://github.com/example-owner/example-repo.git"
AGENT="$WORK/skel/q-system/.q-system/scripts/pr-review-agent.sh"
SHA="$(git -C "$WORK/skel" rev-parse HEAD)"

GH_LOG="$WORK/gh-calls.txt"; : > "$GH_LOG"
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$GH_LOG"
case "\$*" in
  *"pr view 3 "*"headRefName,title"*) printf '%s\t%s\n' "sana/ask-33-seat" "ASK-33 seat work" ;;
  *"pr view 4 "*"headRefName,title"*) printf '%s\t%s\n' "sana/ask-44-seat" "ASK-44 seat work" ;;
  *"pr view 3 "*"headRefName,state,title"*) printf '%s\tOPEN\t%s\n' "sana/ask-33-seat" "ASK-33 seat work" ;;
  *"pr view 4 "*"headRefName,state,title"*) printf '%s\tOPEN\t%s\n' "sana/ask-44-seat" "ASK-44 seat work" ;;
  *"pr view"*"headRefName,title"*) printf '%s\t%s\n' "sana/ask-9-work" "ASK-9 the work" ;;
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "$SHA" "a PR title" ;;
  *"pr diff"*)              echo "diff --git a/FILE.txt b/FILE.txt" ;;
  *"pr comment"*)           [ -s "$WORK/comment-fails" ] && exit 1; echo "https://github.com/example-owner/example-repo/pull/1#issuecomment-1" ;;
  *"commits/"*"/statuses"*) [ -s "$WORK/read-fails" ] && exit 1; cat "$WORK/cur-state" 2>/dev/null ;;
  *"api"*)                  echo '{}' ;;
esac
exit 0
EOF
chmod +x "$STUB/gh"

# The engine under count. A REQUEST CHANGES review, so every round is the kind
# that would send the loop back for another one.
CLAUDE_LOG="$WORK/claude-calls.txt"; : > "$CLAUDE_LOG"
cat > "$STUB/claude" <<EOF
#!/usr/bin/env bash
echo call >> "$CLAUDE_LOG"
echo "mark=\${KIPI_CAP_LADDER_RUN:-none}" > "$WORK/reader-mark"
# An environmental failure: output with no findings block, as a provider blip leaves.
[ -s "$WORK/blip" ] && { echo "API Error: 529 overloaded"; exit 0; }
cat <<'REVIEW'
VERDICT: REQUEST CHANGES
FINDINGS:
severity|file|line|what
major|FILE.txt|1|still wrong
END FINDINGS
REVIEW
exit 0
EOF
chmod +x "$STUB/claude"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/codex"; chmod +x "$STUB/codex"
export PATH="$STUB:$PATH"
[ "$(command -v git)" = "$REAL_GIT" ] || fail "git was shadowed by a stub"

NOTIFY_LOG="$WORK/notify.txt"; : > "$NOTIFY_LOG"
cat > "$STUB/notify" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$NOTIFY_LOG"
[ -s "$WORK/notify-fails" ] && exit 1
exit 0
EOF
chmod +x "$STUB/notify"
calls() { wc -l <"$CLAUDE_LOG" | tr -d ' '; }
# The cap-ladder kick (ASK-5788), a stub: a test never starts the live job.
KICK_LOG="$WORK/kick.txt"; : > "$KICK_LOG"
printf '#!/usr/bin/env bash\necho kick >> "%s"\n' "$KICK_LOG" > "$STUB/kick"; chmod +x "$STUB/kick"
export KIPI_CAP_LADDER_KICK="$STUB/kick"
kicks() { wc -l <"$KICK_LOG" | tr -d ' '; }
run_reviewer() {  # run_reviewer <out-file> [extra args...]
  local out="$1"; shift
  # --full: every run here re-reviews one fixture head, which the default
  # now answers from the record with no model call (ASK-6052).
  ( cd "$WORK/skel" \
    && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
       bash "$AGENT" 1 --engine claude --full "$@" ) >"$out" 2>&1
  echo $? > "$out.rc"
}

# Two provider blips first. They reach the model but produce no usable review,
# so they must NOT count toward the cap (PR review round 1, major 1).
echo 1 > "$WORK/blip"
for n in a b; do run_reviewer "$WORK/blip$n.out" --post; sleep 1; done
: > "$WORK/blip"
[ "$(calls)" = "2" ] || fail "blip runs did not reach the stub ($(calls) calls)"
: > "$CLAUDE_LOG"
ok "two unusable (blip) rounds ran"

# Rounds 1-3: each one must reach the model exactly once.
for n in 1 2 3; do
  before="$(calls)"
  run_reviewer "$WORK/r$n.out" --post; sleep 1  # review files are named to the second
  after="$(calls)"
  [ "$after" = "$((before + 1))" ] \
    || fail "round $n made $((after - before)) model calls, expected 1 (the stub is not the dispatched engine, so every count below is vacuous):
$(tail -20 "$WORK/r$n.out")"
  if [ "$n" -lt 3 ] && [ "$(kicks)" != "0" ]; then fail "round $n kicked cap-ladder before the last round"; fi
  # usable_round counts real reviews only; `round` counted the two blips (PR #913 round 1, finding 1).
  _rec="$(find "$WORK" -name '*pr-1.verdict.json' -not -path '*/codex/*' | head -1)"
  _ur="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("usable_round"))' "$_rec" 2>/dev/null)"
  [ "$_ur" = "$n" ] || fail "round $n wrote usable_round=$_ur in ${_rec:-no record}, expected $n"
done
[ "$(kicks)" = "1" ] || fail "round 3 ended REQUEST CHANGES and kicked cap-ladder $(kicks) time(s), expected 1:
$(tail -20 "$WORK/r3.out")"
ok "round 3 without an approval kicks cap-ladder once; rounds 1-2 do not"
: > "$KICK_LOG"
ok "positive control: rounds 1-3 each called the model once ($(calls) calls)"

# Round 4: the cap.
: > "$GH_LOG"
before="$(calls)"
run_reviewer "$WORK/r4.out" --post
after="$(calls)"
echo "  [ctx] round 4 rc=$(cat "$WORK/r4.out.rc") model calls=$((after - before))"
[ "$after" = "$before" ] \
  || fail "round 4 called the model $((after - before)) time(s); past the cap it must make 0:
$(tail -20 "$WORK/r4.out")"
ok "round 4 made 0 model calls"

[ "$(cat "$WORK/r4.out.rc")" = "14" ] || fail "round 4 exited $(cat "$WORK/r4.out.rc"); the cap refusal must exit 14"
ok "round 4 exited 14 (refused, not failed)"

# A REVIEW THE LADDER STARTED STARTS NO LADDER (ASK-3829). 2026-12-28: the ladder ran 6 times in
# 92 minutes, because the reviews of one run reached their caps and asked for the next run.
for by in 1 ""; do
  mark="$(find "$WORK" -name '.round-cap-*pr-1' | head -1)"
  [ -n "$mark" ] || fail "the cap left no mark, so the next refusal proves nothing"
  mv "$mark" "$mark.seen"; : > "$KICK_LOG"
  KIPI_CAP_LADDER_RUN="$by" run_reviewer "$WORK/r4by$by.out" --post
  [ "$(cat "$WORK/r4by$by.out.rc")" = 14 ] || fail "started by '${by:-another}': not refused at the cap: $(tail -5 "$WORK/r4by$by.out")"
  want=1; [ -z "$by" ] || want=0
  [ "$(kicks)" = "$want" ] || fail "a cap refusal started by '${by:-another}' asked for the ladder $(kicks) time(s), expected $want"
done
ok "a cap refusal asks for the ladder, but not when the ladder started that review"

grep -q 'pr comment' "$GH_LOG" || fail "round 4 posted no PR comment:
$(cat "$GH_LOG")"
grep -q 'review cap reached (3); cap-ladder.py takes this PR (woken when the cap is first hit, else its 2h run)' "$WORK/r4.out" \
  || fail "round 4 output does not carry the cap message:
$(tail -20 "$WORK/r4.out")"
ok "round 4 posted the cap comment"

grep "statuses/$SHA" "$GH_LOG" | grep -q 'state=pending' \
  || fail "round 4 did not set a pending status on the head sha:
$(cat "$GH_LOG")"
grep "statuses/$SHA" "$GH_LOG" | grep -q 'context=kipi/reviewer-approved' \
  || fail "the pending status is not on kipi/reviewer-approved"
ok "round 4 set kipi/reviewer-approved=pending on the head sha"

# THE MARKER IS THE HAND-OFF, AND NOTHING PAGES (ASK-3824). The cap used to file
# a ticket into a 1054-deep alert lane asking a person to "decide merge, rework
# or close"; cap-ladder.py now reads this marker on the open PR and moves it on.
MARKS="$(find "$WORK/home" -name '.round-cap-*')"
[ -n "$MARKS" ] || fail "round 4 left no cap marker, so cap-ladder.py cannot see this cap"
[ -s "$NOTIFY_LOG" ] && fail "the cap still filed a ticket; cap-ladder.py owns it now:
$(cat "$NOTIFY_LOG")"
ok "round 4 left the marker cap-ladder.py reads, and filed no ticket"

# The refusal is machine-readable too: one record, at this head, next actor the ladder.
REFUSED="$WORK/home/.config/kipi/pr-reviews/example-owner_example-repo__pr-1.refused.json"
[ -s "$REFUSED" ] || fail "the cap refusal wrote no refusal record"
python3 - "$REFUSED" "$SHA" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d["pr"] == 1 and d["slug"] == "example-owner/example-repo", d
assert d["head_sha"] == sys.argv[2], d
assert d["reason"].startswith("review cap reached"), d
assert d["next_actor"] == "cap-ladder.py", d
assert d["at"], d
PY
[ "$?" = 0 ] || fail "the refusal record shape is wrong: $(cat "$REFUSED" 2>/dev/null)"
REF_LINE="$(python3 "$SRC_DIR/review-rounds.py" refused --dir "$WORK/home/.config/kipi/pr-reviews" --slug "example-owner/example-repo" --pr 1 --head "$SHA")"
[ "$?" = 0 ] && [ "$REF_LINE" = "refused: review cap reached (3); next step: cap-ladder.py" ] \
  || fail "the refused reader did not return the cap line at this head: rc=$? line=$REF_LINE"
ok "the cap refusal writes one record and the reader prints its line"

# A dry cap writes the record too, with no status and no comment.
: > "$GH_LOG"
run_reviewer "$WORK/r4dry.out"
[ "$(cat "$WORK/r4dry.out.rc")" = 14 ] || fail "a dry cap exited $(cat "$WORK/r4dry.out.rc"), expected 14"
[ -s "$REFUSED" ] || fail "a dry cap wrote no refusal record"
grep -q 'pr comment' "$GH_LOG" && fail "a dry cap posted a comment: $(cat "$GH_LOG")"
grep -q 'statuses/' "$GH_LOG" && fail "a dry cap posted a status: $(cat "$GH_LOG")"
ok "a dry cap writes the record, posts no comment and no status"
[ "$(kicks)" = "1" ] || fail "the round-4 refusal that wrote the marker kicked cap-ladder $(kicks) time(s), expected 1"
ok "the refusal that writes the marker kicks cap-ladder"

# Round 5: still capped, still 0 calls, and the comment is not repeated.
: > "$GH_LOG"
before="$(calls)"
run_reviewer "$WORK/r5.out" --post
[ "$(calls)" = "$before" ] || fail "round 5 called the model past the cap"
grep -q 'pr comment' "$GH_LOG" && fail "round 5 posted the cap comment again; it must be posted once per PR"
[ -s "$NOTIFY_LOG" ] && fail "round 5 paged"
ok "round 5: 0 model calls, no repeat comment, no page"

# A failed cap comment must not re-fire on every later call: the marker goes
# down before the comment, so the second call finds it and stays quiet.
for _m in $MARKS; do rm -f "$_m"; done
echo 1 > "$WORK/comment-fails"; : > "$GH_LOG"
run_reviewer "$WORK/r5d.out" --post
run_reviewer "$WORK/r5e.out" --post
: > "$WORK/comment-fails"
[ "$(grep -c 'pr comment' "$GH_LOG")" = "1" ] \
  || fail "a failed cap comment was retried on a later call (or never tried):
$(cat "$GH_LOG")"
[ -n "$(find "$WORK/home" -name '.round-cap-*')" ] || fail "a failed comment left no marker for cap-ladder.py"
ok "a failed cap comment is tried once and the marker still lands"

# An approved sha is never downgraded by the cap (PR review round 1, major 2).
echo success > "$WORK/cur-state"; : > "$GH_LOG"
run_reviewer "$WORK/r5b.out" --post
grep -q 'state=pending' "$GH_LOG" && fail "the cap posted pending over an existing success status:
$(cat "$GH_LOG")"
grep -q 'commits/.*/statuses' "$GH_LOG" || fail "the cap never read the current status, so the no-downgrade check is vacuous"
: > "$WORK/cur-state"
ok "an existing success status is left alone"

# A FAILED status read must leave the status untouched (PR review round 2,
# major): unknown is not "no status", and pending over a live success
# un-approves a cleared PR the cap then refuses to re-review.
echo 1 > "$WORK/read-fails"; : > "$GH_LOG"
before="$(calls)"
run_reviewer "$WORK/r5c.out" --post
[ "$(calls)" = "$before" ] || fail "a failed status read let the model run past the cap"
grep -q 'commits/.*/statuses' "$GH_LOG" || fail "the failing read was never attempted, so this case is vacuous"
grep -q 'state=pending' "$GH_LOG" && fail "the cap posted pending after a FAILED status read:
$(cat "$GH_LOG")"
: > "$WORK/read-fails"
ok "a failed status read: 0 model calls, status left untouched"

# ASK-6627, bypass 1: the env var NO LONGER moves the cap. An agent set it to 4 to finish PR
# #1210. Red on the old line `MAX_ROUNDS="${KIPI_REVIEW_MAX_ROUNDS:-3}"`: it called the model.
before="$(calls)"
KIPI_REVIEW_MAX_ROUNDS=5 run_reviewer "$WORK/r6.out" --post
[ "$(calls)" = "$before" ] \
  || fail "KIPI_REVIEW_MAX_ROUNDS=5 lifted the cap; an agent's shell can raise it:
$(tail -20 "$WORK/r6.out")"
ok "KIPI_REVIEW_MAX_ROUNDS=5 does not lift the cap"

# Bypass 2: a SUCCESSOR PR for the same work inherits the count. PR 2 has no review file of
# its own, and the capped PR's marker is renamed the way the agent renamed it. The ledger
# rows rounds 1-3 wrote (issue ASK-9, branch sana/ask-9-work) are what hold it.
_rows="$(wc -l < "$WORK/home/.config/kipi/pr-reviews/.work-rounds.jsonl" | tr -d ' ')"
[ "$_rows" = "3" ] || fail "rounds 1-3 left $_rows work-round rows, expected 3 (blips must not count)"
for _m in "$WORK"/home/.config/kipi/pr-reviews/.round-cap-*; do mv "$_m" "$(dirname "$_m")/.overridden-$(basename "$_m")"; done
before="$(calls)"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 2 --engine claude --full --post ) >"$WORK/succ.out" 2>&1
[ "$(calls)" = "$before" ] \
  || fail "a successor PR for the same work called the model; the count was per PR:
$(tail -20 "$WORK/succ.out")"
ok "a successor PR for the same issue and branch inherits the count (marker renamed, still 0 calls)"

# The ladder's raise: ONE round, for exactly the next round, with the row in the ladder's own log.
RR="$SRC_DIR/review-rounds.py"
PRD_DIR="$WORK/home/.config/kipi/pr-reviews"
LLOG="$WORK/home/.local/state/kipi/cap-ladder/raises.jsonl"
# A forged file under the real name, with no row in the ladder's log.
echo '{"by":"cap-ladder.py","slug":"example-owner/example-repo","pr":1,"at":"t1"}' > "$PRD_DIR/.round-raise-example-owner_example-repo-pr-1"
before="$(calls)"
run_reviewer "$WORK/r7.out" --post
[ "$(calls)" = "$before" ] || fail "a raise file with no row in the ladder's log lifted the cap"
SLUGKEY="example-owner/example-repo"
python3 "$RR" raise --dir "$PRD_DIR" --slug "$SLUGKEY" --pr 1 --at t1 --ladder-log "$LLOG" >/dev/null
before="$(calls)"
run_reviewer "$WORK/r8.out" --post
[ "$(calls)" = "$((before + 1))" ] || fail "the ladder's raise did not allow round 4:
$(tail -20 "$WORK/r8.out")"
before="$(calls)"; sleep 1
run_reviewer "$WORK/r9.out" --post
[ "$(calls)" = "$before" ] || fail "the raise was good for more than one round"
ok "a ladder raise (file plus ladder-log row) allows exactly one more round; a bare file allows none"

# A round is given back only by a dispute that struck its findings. What lies beside the
# review (a failed Codex login) says nothing: 24 live keys lost real rounds to that guess.
. "$SRC_DIR/repo-slug-lib.sh"
seed_seat_rounds() {  # <pr> <issue> <branch> <with-codex-failed-files>
  local pr="$1" issue="$2" branch="$3" with_failed="$4" n f
  for n in 1 2 3 4; do
    f="$PRD_DIR/$(review_md_name "$SLUGKEY" "$pr" "20200101-00000$n")"
    cat > "$f" <<REVIEW
VERDICT: REQUEST CHANGES
FINDINGS:
severity|file|line|what
major|FILE.txt|1|synthetic PR $pr finding $n
END FINDINGS
REVIEW
    if [ "$with_failed" = 1 ]; then
      : > "$f.codex-primary-failed"
      : > "$f.codex-secondary-failed"
    fi
    printf '{"slug":"%s","pr":%s,"issue":"%s","branch":"%s","review":"%s","head":"%s"}\n' \
      "$SLUGKEY" "$pr" "$issue" "$branch" "$(basename "$f")" "$SHA" \
      >> "$PRD_DIR/.work-rounds.jsonl"
  done
}

seed_seat_rounds 3 ASK-33 sana/ask-33-seat 1
before="$(calls)"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 3 --engine claude --full --post ) >"$WORK/seat3.out" 2>&1; _rc=$?
[ "$_rc" = 14 ] && [ "$(calls)" = "$before" ] \
  || fail "PR 3: four rounds beside failed logins did not reach the cap (rc $_rc): $(tail -20 "$WORK/seat3.out")"
ok "PR 3: four rounds with both failed-login files beside them reach the cap"

python3 - "$SRC_DIR/review-rounds.py" "$PRD_DIR" "$SLUGKEY" "$SHA" <<'PY'
import glob, importlib.util, os, sys
mod, d, slug, sha = sys.argv[1:]
spec = importlib.util.spec_from_file_location("rr", mod)
rr = importlib.util.module_from_spec(spec); spec.loader.exec_module(rr)
for r in [r for r in rr._rows(d) if r.get("pr") == 3][:2]:
    for line in rr._blocking_lines(d, r["review"]):
        rr.strike(d, slug, "3", r["review"], sha, line, "synthetic")
PY
rm -f "$PRD_DIR"/.round-cap-*-pr-3 "$PRD_DIR"/*__pr-3.refused.json
before="$(calls)"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" KIPI_CAP_LADDER_RUN=1 \
    bash "$AGENT" 3 --engine claude --full --post ) >"$WORK/seat3b.out" 2>&1; _rc=$?
[ "$(cat "$WORK/reader-mark")" = "mark=none" ] || fail "the ladder's mark reached the reader: a test it runs would see no ladder start"
[ "$_rc" = 0 ] && [ "$(calls)" = "$((before + 1))" ] \
  || fail "PR 3 with two of four rounds struck did not run once (rc $_rc, calls $(( $(calls) - before ))): $(tail -20 "$WORK/seat3b.out")"
ok "PR 3: two struck rounds are given back in both counts, so the model runs once"

seed_seat_rounds 4 ASK-44 sana/ask-44-seat 0
before="$(calls)"
( cd "$WORK/skel" && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
    bash "$AGENT" 4 --engine claude --full --post ) >"$WORK/seat4.out" 2>&1
echo $? > "$WORK/seat4.out.rc"
[ "$(cat "$WORK/seat4.out.rc")" = 14 ] || fail "PR 4 control did not reach the cap path as a refusal: $(tail -20 "$WORK/seat4.out")"
[ "$(calls)" = "$before" ] || fail "PR 4 with four unnamed-seat rounds called the model past the cap"
grep -q 'review cap reached (3)' "$WORK/seat4.out" \
  || fail "PR 4 made no model call but not because its four counted rounds reached the cap: $(tail -20 "$WORK/seat4.out")"
ok "PR 4 control: four rows with no seat and no failed files count, so the cap makes 0 model calls"

echo "PASS ($PASS checks) test-review-round-cap.sh"
