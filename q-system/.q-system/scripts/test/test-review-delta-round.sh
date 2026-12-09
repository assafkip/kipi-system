#!/usr/bin/env bash
# Delta review rounds for pr-review-agent.sh (ASK-3884, sp-ff374488).
#
# THE RULE. Founder, 2026-11-06, rule 11 in ~/.claude/rules/iteration-speed.md:
# "option 1. not all changes need a full cycle review". Round 1 reads the whole
# PR; every later round reads only the commits since the last reviewed sha.
#
# THE DEFECT. The reviewer had no way to do that: its flags were --issue,
# --engine, --repo and --post, so every round re-read `gh pr diff`. On 4 Points
# PR #23 the delta round went to a separate agent, and on kipi-system a delta
# review could not post the required kipi/reviewer-approved status at all.
#
# WHAT RED LOOKS LIKE. A stub `claude` copies the diff file its prompt points at.
# Round 1 (no receipt) must hand it the `gh pr diff` output (the whole PR). Round
# 2 with --delta must hand it `git diff <round-1 head> <new head>`: the new
# commit's change and NOT the round-1 change, and still post
# kipi/reviewer-approved on the NEW head. Without the delta code the round-2 copy
# is the whole-PR marker again: red.
#
# DELTA BY DEFAULT (ASK-5093). The first cut made the delta opt-in (--delta) and
# no caller ever passed it: linear-worker.sh called the reviewer bare, and
# consulting PR #578 got three whole-PR reviews on 2026-11-14. So the rounds
# below call it with NO flag. On the opt-in code round 2 reads the whole PR
# again: red. --full is the one way to force a whole read; --delta stays a
# no-op alias so an old caller does not break.
#
# Isolation: HOME, the repo, `gh` and `claude` are fixtures in a mktemp dir. No
# live PR is read and no model is spent.
set -uo pipefail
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
trap 'rm -rf "$WORK"' EXIT
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEW_PRIMARY_ENGINE KIPI_REVIEW_MAX_ROUNDS 2>/dev/null || true

G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB"

mkdir -p "$WORK/skel/q-system/.q-system/scripts"
git init -q "$WORK/skel"
echo "base" > "$WORK/skel/FILE.txt"
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$WORK/skel/q-system/.q-system/scripts/"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "control code"
git -C "$WORK/skel" branch -M main
git -C "$WORK/skel" remote add origin "https://github.com/example-owner/example-repo.git"
# The PR lives on its own branch off main, so main is a real base branch whose
# merge base with the PR can move (the base-merge cases at the end).
git -C "$WORK/skel" checkout -q -b pr-branch
AGENT="$WORK/skel/q-system/.q-system/scripts/pr-review-agent.sh"

# The PR's first pushed head: one change, ROUND1_LINE.
echo "ROUND1_LINE" >> "$WORK/skel/FILE.txt"
G -C "$WORK/skel" commit -q -am "round 1 work"
SHA1="$(git -C "$WORK/skel" rev-parse HEAD)"
echo "$SHA1" > "$WORK/head"

GH_LOG="$WORK/gh-calls.txt"; : > "$GH_LOG"
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$GH_LOG"
# A one-shot hook for the race cases (ASK-6052): runs once, mid-review, on the
# --name-only read, which sits between the delta block and the reuse check.
case "\$*" in *"--name-only"*) [ -f "$WORK/on-name-only" ] && { bash "$WORK/on-name-only"; mv "$WORK/on-name-only" "$WORK/on-name-only.done"; } ;; esac
case "\$*" in
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "\$(cat "$WORK/head")" "a PR title" ;;
  *"pr view"*"baseRefName"*) [ -f "$WORK/no-base" ] || echo main ;;
  *"pr diff"*)              echo "WHOLE_PR_DIFF_MARKER"; echo "+ROUND1_LINE"; echo "+ROUND2_LINE" ;;
  *"pr comment"*)           echo "https://github.com/example-owner/example-repo/pull/1#issuecomment-1" ;;
  *"commits/"*"/statuses"*) echo "" ;;
  *"api"*)                  echo '{}' ;;
esac
exit 0
EOF
chmod +x "$STUB/gh"

# The engine. It copies the diff file and the prompt it was handed, then
# approves, so a delta round has a verdict to post.
SEEN="$WORK/seen"; mkdir -p "$SEEN"
CLAUDE_LOG="$WORK/claude-calls.txt"; : > "$CLAUDE_LOG"
cat > "$STUB/claude" <<EOF
#!/usr/bin/env bash
echo call >> "$CLAUDE_LOG"
n="\$(wc -l < "$CLAUDE_LOG" | tr -d ' ')"
printf '%s\n' "\$*" | grep -o -- '--effort [a-z]*' > "$SEEN/call-\$n.effort" || : > "$SEEN/call-\$n.effort"
for a in "\$@"; do
  p="\$(printf '%s' "\$a" | grep -o '/[^ ]*/pr\.diff' | head -1)"
  if [ -n "\$p" ]; then
    cp "\$p" "$SEEN/call-\$n.diff"
    printf '%s' "\$a" > "$SEEN/call-\$n.prompt"
    break
  fi
done
cat <<'REVIEW'
VERDICT: APPROVE
FINDINGS:
END FINDINGS
REVIEW
exit 0
EOF
chmod +x "$STUB/claude"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/codex"; chmod +x "$STUB/codex"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/notify"; chmod +x "$STUB/notify"
export PATH="$STUB:$PATH"
[ "$(command -v git)" = "$REAL_GIT" ] || fail "git was shadowed by a stub"

calls() { wc -l <"$CLAUDE_LOG" | tr -d ' '; }
run_reviewer() {  # run_reviewer <out-file> [extra args...]
  local out="$1"; shift
  # The round cap (3) has its own suite, test-review-round-cap.sh. Raised here so
  # the later cases reach the code under test instead of the cap's early exit 0,
  # which is what the first run of this file measured.
  ( cd "$WORK/skel" \
    && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
       KIPI_REVIEW_MAX_ROUNDS=20 bash "$AGENT" 1 --engine claude "$@" ) >"$out" 2>&1
  echo $? > "$out.rc"
}
REC="$WORK/home/.config/kipi/pr-reviews/example-owner_example-repo__pr-1.verdict.json"
rec_field() { python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get(sys.argv[2],""))' "$REC" "$1"; }

# --- round 1: no flag, no prior receipt: reads the WHOLE PR ----------------------
# The negative half of the default: with nothing on record, the default must
# not shrink round 1 to anything less than the whole PR.
run_reviewer "$WORK/r1.out" --post
[ "$(calls)" = "1" ] || fail "round 1 did not reach the stub ($(calls) calls), so every check below is vacuous:
$(tail -20 "$WORK/r1.out")"
[ -f "$SEEN/call-1.diff" ] || fail "the stub found no pr.diff path in the prompt; the capture is broken:
$(tail -20 "$WORK/r1.out")"
grep -q WHOLE_PR_DIFF_MARKER "$SEEN/call-1.diff" \
  || fail "round 1 (no receipt) was not handed the whole PR diff:
$(cat "$SEEN/call-1.diff")"
grep -q 'THIS IS A DELTA ROUND' "$SEEN/call-1.prompt" && fail "round 1 was told it is a delta round"
[ "$(rec_field head_sha)" = "$SHA1" ] || fail "round 1 receipt head_sha is '$(rec_field head_sha)', expected $SHA1"
grep -q "no usable earlier review" "$WORK/r1.out" || fail "round 1 did not log why it read the whole PR:
$(tail -10 "$WORK/r1.out")"
ok "round 1 with no flag and no receipt read the whole PR, said why, and recorded head $SHA1"
sleep 1  # review files are named to the second

# The author pushes a fix on top: ROUND2_LINE.
echo "ROUND2_LINE" >> "$WORK/skel/FILE.txt"
G -C "$WORK/skel" commit -q -am "round 2 fix"
SHA2="$(git -C "$WORK/skel" rev-parse HEAD)"
echo "$SHA2" > "$WORK/head"

# --- round 2: NO flag reads only git diff SHA1 SHA2 -------------------------------
: > "$GH_LOG"
run_reviewer "$WORK/r2.out" --post
[ "$(calls)" = "2" ] || fail "round 2 did not reach the stub:
$(tail -20 "$WORK/r2.out")"
D2="$SEEN/call-2.diff"
grep -q '^+ROUND2_LINE' "$D2" || fail "round 2 diff lacks the new commit's change:
$(cat "$D2")"
grep -q WHOLE_PR_DIFF_MARKER "$D2" && fail "THE DEFECT: round 2 was handed the whole PR diff again:
$(cat "$D2")"
grep -q '^+ROUND1_LINE' "$D2" && fail "round 2 diff re-includes the round-1 change; it must be the delta only:
$(cat "$D2")"
grep -q 'THIS IS A DELTA ROUND' "$SEEN/call-2.prompt" || fail "round 2 prompt does not say it is a delta round"
grep -q "${SHA1:0:12}" "$SEEN/call-2.prompt" || fail "round 2 prompt does not name the base it diffs from"
grep -q "delta: reviewing only ${SHA1:0:12}" "$WORK/r2.out" || fail "round 2 did not log the delta line:
$(tail -10 "$WORK/r2.out")"
ok "round 2 read only git diff ${SHA1:0:8}..${SHA2:0:8}"

grep "statuses/$SHA2" "$GH_LOG" | grep 'context=kipi/reviewer-approved' | grep -q 'state=success' \
  || fail "round 2 did not post kipi/reviewer-approved=success on the NEW head $SHA2:
$(cat "$GH_LOG")"
grep "statuses/$SHA2" "$GH_LOG" | grep 'state=success' | grep -q "delta ${SHA1:0:8}" \
  || fail "the delta status does not say what it covered:
$(grep statuses "$GH_LOG")"
ok "round 2 posted kipi/reviewer-approved=success on the new head, labelled as a delta"
[ "$(rec_field head_sha)" = "$SHA2" ] || fail "round 2 receipt head_sha is '$(rec_field head_sha)', expected $SHA2"
[ "$(rec_field review_base)" = "$SHA1" ] || fail "round 2 receipt review_base is '$(rec_field review_base)', expected $SHA1"
ok "round 2 receipt records head $SHA2 and review_base $SHA1"

# --- round 2's prompt SCOPES the work to the delta (ASK-6021) -----------------
# Measured 2026-11-30 over 7 days: delta rounds handed the reviewer a median 17%
# of the PR's lines and still cost 78% of round 1, because the prompt said what
# the diff was but not what the job was. A 3-line delta (PR #921) ran 59
# requests re-auditing the whole system. So the delta prompt must (a) state the
# delta's size, computed, so the reviewer can see it is small; (b) name the two
# jobs and what is out of scope; (c) make the earlier findings the checklist,
# read first, instead of the full round's "read them AFTER your own read".
P2="$SEEN/call-2.prompt"
_stat="$(git -C "$WORK/skel" diff --shortstat "$SHA1" "$SHA2" | sed 's/^ *//')"
grep -qF "$_stat" "$P2" || fail "round 2 prompt does not state the delta's size ('$_stat')"
grep -q 'This round has exactly two jobs' "$P2" || fail "round 2 prompt does not name the delta round's two jobs"
grep -q 'Out of scope in a delta round' "$P2" || fail "round 2 prompt does not say what is out of scope"
grep -q 'AFTER you have formed your own read' "$P2" \
  && fail "round 2 prompt still says to read earlier findings AFTER an own read; in a delta round they are the checklist"
grep -q 'Read comments.txt FIRST' "$P2" || fail "round 2 prompt does not make the earlier findings the first read"
ok "round 2 prompt states the delta size, its two jobs, its out-of-scope list, and reads earlier findings first"
# DELTA ROUNDS RUN AT MEDIUM EFFORT (ASK-6021); round 1 keeps the model default.
# Replays 2026-11-30: the scoped prompt alone moved #906 -17% and #908 +33%;
# with --effort medium both fell below the old delta prompt and the planted
# in-delta regression was still caught.
[ "$(cat "$SEEN/call-1.effort")" = "" ] || fail "round 1 ran with '$(cat "$SEEN/call-1.effort")'; it must keep the model default"
[ "$(cat "$SEEN/call-2.effort")" = "--effort medium" ] || fail "the delta round ran with '$(cat "$SEEN/call-2.effort")', not --effort medium"
ok "the delta round runs at --effort medium; round 1 names no effort"
sleep 1

# --- no flag on the head already reviewed: reuse the verdict, no model call ------
# ASK-6052. This used to be a whole read: 18 of 48 round-2+ full reads in the 7
# days to 2026-11-30 were this exact case (about $10/day on opus-5), mostly
# linear-worker.sh reviewing again after a build attempt that pushed nothing.
# Never a refusal either: a dry run writes a usable record too, so a --post run
# on the same head must still be able to put the status on it (ASK-5093).
MDS="$WORK/home/.config/kipi/pr-reviews"
n_md() { ls "$MDS"/example-owner_example-repo__pr-1-*.md 2>/dev/null | wc -l | tr -d ' '; }
before="$(calls)"; md_before="$(n_md)"; rec_before="$(cksum < "$REC")"; : > "$GH_LOG"
run_reviewer "$WORK/r3a.out"
[ "$(calls)" = "$before" ] || fail "THE DEFECT (ASK-6052): a dry run on the reviewed head called the model again:
$(tail -10 "$WORK/r3a.out")"
[ "$(cat "$WORK/r3a.out.rc")" = "0" ] || fail "a dry run on the reviewed head exited $(cat "$WORK/r3a.out.rc"):
$(tail -10 "$WORK/r3a.out")"
grep -q 'reusing the recorded APPROVE' "$WORK/r3a.out" || fail "the same-head reuse does not name the verdict it reused:
$(tail -10 "$WORK/r3a.out")"
grep -q 'No model call made' "$WORK/r3a.out" || fail "the same-head reuse does not say no model ran"
grep -q 'statuses/' "$GH_LOG" && fail "a dry run on the reviewed head posted a status:
$(cat "$GH_LOG")"
[ "$(n_md)" = "$md_before" ] || fail "the reuse wrote a review file, so it spent a round"
[ "$(cksum < "$REC")" = "$rec_before" ] || fail "the reuse rewrote the verdict record (linear-worker.sh counts that as a round)"
ok "no flag on the already-reviewed head: recorded verdict reused, no model call, no status, no round spent"

before="$(calls)"; : > "$GH_LOG"
run_reviewer "$WORK/r3p.out" --post
[ "$(calls)" = "$before" ] || fail "THE DEFECT (ASK-6052): --post on the reviewed head called the model again:
$(tail -10 "$WORK/r3p.out")"
[ "$(cat "$WORK/r3p.out.rc")" = "0" ] || fail "--post on the reviewed head exited $(cat "$WORK/r3p.out.rc")"
grep "statuses/$SHA2" "$GH_LOG" | grep 'context=kipi/reviewer-approved' | grep -q 'state=success' \
  || fail "--post on the reviewed head did not re-post the recorded APPROVE on $SHA2 (a dry run then --post must still gate):
$(cat "$GH_LOG")"
[ "$(cksum < "$REC")" = "$rec_before" ] || fail "the --post reuse rewrote the verdict record"
ok "--post on the already-reviewed head: the recorded APPROVE re-posted on $SHA2, no model call"

# EVERY CALLER GETS IT: the argv each one passes, replayed on the reviewed head.
# linear-worker.sh:4605 and :2618, cap-ladder.py:1376, pr-owner.py:1281 (and
# review-redrive.py's hand-out, both through `kipi review`), converge.sh:732.
for shape in "worker|--issue ASK-1 --post" "cap-ladder|--repo $WORK/skel --issue ASK-1 --post" \
             "pr-owner|--repo $WORK/skel --post" "converge|--issue ASK-1 --post"; do
  who="${shape%%|*}"; read -r -a cargs <<<"${shape#*|}"
  before="$(calls)"; : > "$GH_LOG"
  run_reviewer "$WORK/r3c-$who.out" "${cargs[@]}"
  [ "$(calls)" = "$before" ] || fail "$who's argv on the reviewed head still called the model:
$(tail -10 "$WORK/r3c-$who.out")"
  grep "statuses/$SHA2" "$GH_LOG" | grep -q 'state=success' || fail "$who's argv did not re-post the recorded verdict:
$(tail -10 "$WORK/r3c-$who.out")"
  [ "$(cksum < "$REC")" = "$rec_before" ] || fail "$who's argv rewrote the verdict record"
done
ok "the worker, cap-ladder, pr-owner/redrive and converge argv on the reviewed head: reused, no model call"

# A recorded REQUEST CHANGES on the same head is re-posted as a failure: the
# reuse carries the verdict, it never turns a finding into a pass.
set_rec_field() { python3 -c 'import json,sys
p,k,v=sys.argv[1:4]; d=json.load(open(p)); d[k]=json.loads(v); json.dump(d,open(p,"w"))' "$REC" "$1" "$2"; }
cp "$REC" "$WORK/rec.saved"
set_rec_field verdict '"REQUEST CHANGES"'
before="$(calls)"; : > "$GH_LOG"
run_reviewer "$WORK/r3rc.out" --post
[ "$(calls)" = "$before" ] || fail "a recorded REQUEST CHANGES on the head still called the model"
grep "statuses/$SHA2" "$GH_LOG" | grep -q 'state=failure' || fail "a recorded REQUEST CHANGES was not re-posted as a failure:
$(cat "$GH_LOG")"
grep 'statuses/' "$GH_LOG" | grep -q 'state=success' && fail "a recorded REQUEST CHANGES posted success"
ok "a recorded REQUEST CHANGES on the head is re-posted as failure, no model call"
cp "$WORK/rec.saved" "$REC"

# Negative controls: each one keeps the model call. Without them the reuse
# could swallow a review that has a reason to run.
same_head_reads() {  # same_head_reads <label> <out> [args...]: must call the model, whole PR
  local label="$1" out="$2"; shift 2
  local b; b="$(calls)"
  run_reviewer "$out" "$@"
  [ "$(calls)" = "$((b + 1))" ] || fail "$label: the review did not run:
$(tail -10 "$out")"
  grep -q WHOLE_PR_DIFF_MARKER "$SEEN/call-$(calls).diff" || fail "$label: did not read the whole PR"
  sleep 1
}
set_rec_field degraded true
same_head_reads "a degraded record" "$WORK/r3d.out"
grep -q 'not reused (it is a degraded' "$WORK/r3d.out" || fail "the degraded decline is silent:
$(tail -10 "$WORK/r3d.out")"
ok "a degraded record on the head is not reused: whole read, says why"
cp "$WORK/rec.saved" "$REC"
set_rec_field reviewed_by '"some-other-model"'
same_head_reads "a record by another model" "$WORK/r3m.out"
grep -q 'not reused (it was written by some-other-model' "$WORK/r3m.out" || fail "the model decline is silent"
ok "a record written by another model is not reused: whole read, says why"
cp "$WORK/rec.saved" "$REC"
# The record is re-read at the reuse, not trusted from the delta block: another
# run can rewrite it in between (here, on the gh read that sits between them).
cat > "$WORK/on-name-only" <<HOOK
python3 -c 'import json,sys;p=sys.argv[1];d=json.load(open(p));d["usable"]=False;json.dump(d,open(p,"w"))' "$REC"
HOOK
same_head_reads "a record turned unusable mid-run" "$WORK/r3u.out"
grep -q 'not reused (it is no longer usable' "$WORK/r3u.out" || fail "the mid-run unusable decline is silent:
$(tail -10 "$WORK/r3u.out")"
cp "$WORK/rec.saved" "$REC"
cat > "$WORK/on-name-only" <<HOOK
python3 -c 'import json,sys;p=sys.argv[1];d=json.load(open(p));d["head_sha"]="0"*40;json.dump(d,open(p,"w"))' "$REC"
HOOK
same_head_reads "a record moved to another head mid-run" "$WORK/r3h.out"
grep -q 'not reused (its head_sha is no longer' "$WORK/r3h.out" || fail "the mid-run head decline is silent"
[ -f "$WORK/on-name-only" ] && fail "the mid-run hook never fired, so the two race checks above are vacuous"
ok "a record rewritten between the delta block and the reuse is re-read: unusable or moved, it is not reused"
cp "$WORK/rec.saved" "$REC"
same_head_reads "--full on the reviewed head" "$WORK/r3f.out" --full
grep -q 'reusing the recorded' "$WORK/r3f.out" && fail "--full on the reviewed head reused the record"
ok "--full on the reviewed head still forces a whole read"

# --- --full: the whole PR even with a usable record ------------------------------
# On a NEW head, so the default would have read a delta: on the reviewed head the
# same-head fallback reads the whole PR anyway and this check could not fail.
echo "FULL_LINE" >> "$WORK/skel/FILE.txt"
G -C "$WORK/skel" commit -q -am "full-read case"
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
before="$(calls)"
run_reviewer "$WORK/r3.out" --full
[ "$(calls)" = "$((before + 1))" ] || fail "the --full run did not reach the stub"
grep -q WHOLE_PR_DIFF_MARKER "$SEEN/call-$(calls).diff" || fail "--full did not read the whole PR"
grep -q 'THIS IS A DELTA ROUND' "$SEEN/call-$(calls).prompt" && fail "the --full run's prompt says delta"
# A full later round keeps the fresh-eyes order (ASK-6021 changes it for deltas only).
grep -q 'AFTER you have formed your own read' "$SEEN/call-$(calls).prompt" \
  || fail "the --full later round lost the read-earlier-findings-AFTER rule"
[ "$(cat "$SEEN/call-$(calls).effort")" = "" ] || fail "the --full round ran with '$(cat "$SEEN/call-$(calls).effort")'; a whole read keeps the model default"
python3 -c 'import json,sys;sys.exit("review_base" in json.load(open(sys.argv[1])))' "$REC" \
  || fail "the --full run wrote a review_base key"
ok "--full: whole PR, no delta text, no review_base key"
G -C "$WORK/skel" checkout -q "$SHA2"
echo "$SHA2" > "$WORK/head"
sleep 1

# --- --full with --base contradicts itself: refuse --------------------------------
before="$(calls)"
run_reviewer "$WORK/r3b.out" --full --base "$SHA1"
[ "$(calls)" = "$before" ] || fail "--full --base still called the model"
[ "$(cat "$WORK/r3b.out.rc")" != "0" ] || fail "--full --base exited 0"
ok "--full with --base: refused, no model call"

# --- an explicit --base, nothing new since it: refuse, no model call -------------
before="$(calls)"; : > "$GH_LOG"
run_reviewer "$WORK/r4.out" --base "$SHA2" --post
[ "$(calls)" = "$before" ] || fail "--base equal to head still called the model"
[ "$(cat "$WORK/r4.out.rc")" != "0" ] || fail "--base equal to head exited 0; nothing was reviewed"
grep -q 'statuses/' "$GH_LOG" && grep 'statuses/' "$GH_LOG" | grep -q 'state=success' \
  && fail "--base equal to head posted a success status"
grep -q 'nothing to review' "$WORK/r4.out" || fail "the refusal does not say why:
$(tail -10 "$WORK/r4.out")"
ok "--base equal to head: refused, no model call, no status"

# --- an EMPTY delta: refuse, no model call, no status (PR #619 review round 2) ----
# A push whose tree equals the last reviewed tree (an empty commit to re-trigger
# CI, a revert and reapply) is not the same sha, so the sha check above passes
# it. The first cut then handed the engine a 0-byte pr.diff and posted green.
G -C "$WORK/skel" commit -q --allow-empty -m "re-trigger CI"
EMPTY="$(git -C "$WORK/skel" rev-parse HEAD)"
echo "$EMPTY" > "$WORK/head"
before="$(calls)"; : > "$GH_LOG"
run_reviewer "$WORK/r4b.out" --base "$SHA2" --post
[ "$(calls)" = "$before" ] || fail "THE DEFECT: an empty delta still called the model:
$(tail -10 "$WORK/r4b.out")"
[ "$(cat "$WORK/r4b.out.rc")" != "0" ] || fail "an empty delta exited 0; nothing was reviewed"
grep 'statuses/' "$GH_LOG" | grep -q 'state=success' && fail "an empty delta posted a success status:
$(grep statuses "$GH_LOG")"
grep -q 'nothing to review' "$WORK/r4b.out" || fail "the empty-delta refusal does not say why:
$(tail -10 "$WORK/r4b.out")"
ok "an empty delta: refused, no model call, no status"

# --- the SAME empty commit on the DEFAULT path: reuse, no model call (ASK-6652) ---
# Replayed over 50 real rounds, kipi-system #1027's "Retrigger CI" commit was the
# one round a cache could save: an identical tree that bought a whole Opus read.
# The record is set explicitly so this case does not lean on the ones above.
cp "$REC" "$WORK/rec.6652.bak"
# The key covers the reviewer and every lib it sources (round-1 review: a
# verdict-floor change in pr-verdict-lib.sh is a changed reviewer too).
D="$(dirname "$AGENT")"
key_for() { { printf 'base=%s\n' "$1"; cat "$AGENT" "$D/pr-verdict-lib.sh" "$D/repo-slug-lib.sh" \
  "$D/env-failure-lib.sh" "$D/reviewer-token-lib.sh" "$D/review-lean-lib.sh" 2>/dev/null; } | shasum -a 256 | cut -d' ' -f1; }
KEY="$(key_for main)"
[ "$(rec_field review_key)" = "$KEY" ] || fail "a real review round did not write the review key on its record (got '$(rec_field review_key)')"
set_rec_field head_sha "\"$SHA2\""; set_rec_field verdict '"APPROVE"'; set_rec_field usable true
set_rec_field degraded false; set_rec_field review_key "\"$KEY\""
before="$(calls)"; md_before="$(n_md)"; rec_before="$(cksum < "$REC")"; : > "$GH_LOG"
run_reviewer "$WORK/r4t.out" --post
[ "$(calls)" = "$before" ] || fail "THE DEFECT (ASK-6652): a same-tree commit still called the model:
$(tail -10 "$WORK/r4t.out")"
[ "$(cat "$WORK/r4t.out.rc")" = "0" ] || fail "the same-tree reuse exited $(cat "$WORK/r4t.out.rc"):
$(tail -10 "$WORK/r4t.out")"
grep "statuses/$EMPTY" "$GH_LOG" | grep -q 'state=success' || fail "the same-tree reuse did not post the recorded APPROVE on $EMPTY:
$(cat "$GH_LOG")"
grep "statuses/$EMPTY" "$GH_LOG" | grep -q "same tree as ${SHA2:0:8}" || fail "the reused status does not say whose review it is:
$(grep statuses "$GH_LOG")"
[ "$(n_md)" = "$md_before" ] || fail "the same-tree reuse wrote a review file, so it spent a round"
# Round-1 review: the record must now name the new head, or rework_gate reads
# "unreviewed code at the head" on every reused head. Verdict and key stay.
[ "$(rec_field head_sha)" = "$EMPTY" ] || fail "the same-tree reuse left the record on the old head ($(rec_field head_sha)); rework_gate returns 40"
[ "$(rec_field same_tree_as)" = "$SHA2" ] || fail "the advanced record does not say which review it carries"
[ "$(rec_field verdict)" = "APPROVE" ] && [ "$(rec_field review_key)" = "$KEY" ] || fail "advancing the record changed its verdict or key"
ok "same tree, new sha, default path: the recorded APPROVE reused and labelled, no model call, no round, record advanced"
# Round 2: linear-worker.sh counts a round off review_round_written. The
# advanced record changed its checksum, and it must still not count.
( . "$D/pr-verdict-lib.sh"; review_round_written "$REC" "$rec_before" ) \
  && fail "linear-worker.sh would count the same-tree reuse as a review round"
# And it names it as a reuse, not as "wrote no verdict" (PR #1047 ladder review).
( . "$D/pr-verdict-lib.sh"; review_was_same_tree_reuse "$REC" "$rec_before" ) \
  || fail "linear-worker.sh would log a same-tree reuse as 'wrote no verdict'"
( . "$D/pr-verdict-lib.sh"; review_was_same_tree_reuse "$REC" "$(cksum < "$REC")" ) \
  && fail "an unchanged record was called a same-tree reuse"
ok "the worker's round counter does not count a same-tree reuse"
# PR #1065 r1: an unreadable changed record is never a reuse (it counts as a
# round), so the two predicates must not both be the negation of one probe.
printf 'not json' > "$WORK/corrupt.json"
( . "$D/pr-verdict-lib.sh"; review_was_same_tree_reuse "$WORK/corrupt.json" "0 0" ) \
  && fail "a corrupt record was called a same-tree reuse"
( . "$D/pr-verdict-lib.sh"; review_round_written "$WORK/corrupt.json" "0 0" ) \
  || fail "a corrupt changed record was not counted as a round"
# PR #1065 r2: the probe itself failing (python3 dies) on a record that DOES
# carry the mark. The old probe's failure exit charged no round and, negated,
# read as a reuse; the corrupt-JSON case above could not see that.
mkdir -p "$WORK/deadpy"; printf '#!/bin/sh\nexit 127\n' > "$WORK/deadpy/python3"; chmod +x "$WORK/deadpy/python3"
printf '{"same_tree_as": "abc"}' > "$WORK/marked.json"
( . "$D/pr-verdict-lib.sh"; PATH="$WORK/deadpy:$PATH"; review_round_written "$WORK/marked.json" "0 0" ) \
  || fail "a failed probe charged no round"
( . "$D/pr-verdict-lib.sh"; PATH="$WORK/deadpy:$PATH"; review_was_same_tree_reuse "$WORK/marked.json" "0 0" ) \
  && fail "a failed probe was called a same-tree reuse"
( . "$D/pr-verdict-lib.sh"; review_was_same_tree_reuse "$WORK/marked.json" "0 0" ) \
  || fail "fixture: the marked record is not read as a reuse with a working python3"
ok "a corrupt record or a failed probe counts as a round and is not a reuse"

# PR #1065 r1: a DECLINED same-tree reuse runs a real review, and its status
# must not carry "same tree as" (that prefix claims no model call ran).
cp "$WORK/rec.6652.bak" "$REC"
set_rec_field head_sha "\"$SHA2\""; set_rec_field verdict '"APPROVE"'; set_rec_field usable true
set_rec_field degraded true; set_rec_field review_key "\"$KEY\""
echo "$EMPTY" > "$WORK/head"; before="$(calls)"; : > "$GH_LOG"
run_reviewer "$WORK/r4d.out" --post
[ "$(calls)" -gt "$before" ] || fail "fixture: the degraded same-tree record was reused:
$(tail -10 "$WORK/r4d.out")"
grep "statuses/$EMPTY" "$GH_LOG" | grep -q 'context=kipi/reviewer-approved' || fail "the declined reuse posted no status:
$(cat "$GH_LOG")"
grep "statuses/$EMPTY" "$GH_LOG" | grep -q "same tree as" && fail "a real review after a declined reuse was labelled 'same tree as':
$(grep statuses "$GH_LOG")"
ok "a declined same-tree reuse runs a real review with no reuse label"

# Round-1 review: a merge commit can keep the tree and move the base (main's
# side dropped), so the PR diff now reverts main. A merge must read.
cp "$WORK/rec.6652.bak" "$REC"
set_rec_field head_sha "\"$SHA2\""; set_rec_field verdict '"APPROVE"'; set_rec_field usable true
set_rec_field degraded false; set_rec_field review_key "\"$KEY\""
G -C "$WORK/skel" checkout -q -b mainmove main
G -C "$WORK/skel" commit -q --allow-empty -m "main moves"
G -C "$WORK/skel" checkout -q "$SHA2"
G -C "$WORK/skel" merge -q -s ours --no-edit mainmove
MERGED="$(git -C "$WORK/skel" rev-parse HEAD)"
[ "$(git -C "$WORK/skel" rev-parse "$MERGED^{tree}")" = "$(git -C "$WORK/skel" rev-parse "$SHA2^{tree}")" ] || fail "fixture: the -s ours merge changed the tree"
echo "$MERGED" > "$WORK/head"; before="$(calls)"; ck_before="$(cksum < "$REC")"
run_reviewer "$WORK/r4m.out"
[ "$(calls)" -gt "$before" ] || fail "a same-tree MERGE commit reused the verdict (its base moved):
$(tail -10 "$WORK/r4m.out")"
# The other half of the round counter: a real review IS a round.
( . "$D/pr-verdict-lib.sh"; review_round_written "$REC" "$ck_before" ) \
  || fail "linear-worker.sh would not count a real review as a round"
( . "$D/pr-verdict-lib.sh"; review_was_same_tree_reuse "$REC" "$ck_before" ) \
  && fail "a real review was called a same-tree reuse"
# And a run that left the record as it was is no round (ASK-5847's half).
( . "$D/pr-verdict-lib.sh"; review_round_written "$REC" "$(cksum < "$REC")" ) \
  && fail "linear-worker.sh would count an unchanged record as a round"
ok "same tree via a merge commit: the whole PR is read"

# A rebase: the same tree on a new parent chain, not a descendant of the
# reviewed sha. Its base moved, so it must read too.
cp "$WORK/rec.6652.bak" "$REC"
set_rec_field head_sha "\"$SHA2\""; set_rec_field verdict '"APPROVE"'; set_rec_field usable true
set_rec_field degraded false; set_rec_field review_key "\"$KEY\""
REBASED="$(G -C "$WORK/skel" commit-tree "$SHA2^{tree}" -p mainmove -m "rebased onto moved main")"
G -C "$WORK/skel" checkout -q "$REBASED"; echo "$REBASED" > "$WORK/head"; before="$(calls)"
run_reviewer "$WORK/r4r.out"
[ "$(calls)" -gt "$before" ] || fail "a same-tree REBASE (not a descendant) reused the verdict:
$(tail -10 "$WORK/r4r.out")"
ok "same tree via a rebase: the whole PR is read"
# Back to the empty descendant: the key cases below must fail ONLY on the key.
# (Left on the rebase, they read for the ancestry reason and a key-compare
# mutant survived; round-2 mutant run.)
G -C "$WORK/skel" checkout -q "$EMPTY"; echo "$EMPTY" > "$WORK/head"

# The negative half: a record made under another reviewer (a stale key) reads.
# The whole record is set here: the rebase case above ran the model and wrote a
# record on a non-descendant head, so changing only the key let this case read
# for the ancestry reason and a key-compare mutant survived (twice).
cp "$WORK/rec.6652.bak" "$REC"
set_rec_field head_sha "\"$SHA2\""; set_rec_field verdict '"APPROVE"'; set_rec_field usable true
set_rec_field degraded false
set_rec_field review_key '"0000-a-different-reviewer"'
before="$(calls)"
run_reviewer "$WORK/r4u.out"
[ "$(calls)" -gt "$before" ] || fail "a same-tree commit reused a verdict made under another review key:
$(tail -10 "$WORK/r4u.out")"
ok "same tree, stale review key: the whole PR is read"

# An unknown base (gh could not say) yields no key, so nothing can match it.
cp "$WORK/rec.6652.bak" "$REC"
NOKEY="$(key_for "")"
set_rec_field head_sha "\"$SHA2\""; set_rec_field verdict '"APPROVE"'; set_rec_field usable true
set_rec_field degraded false; set_rec_field review_key "\"$NOKEY\""
: > "$WORK/no-base"; before="$(calls)"
run_reviewer "$WORK/r4n.out"
mv "$WORK/no-base" "$WORK/no-base.done"
[ "$(calls)" -gt "$before" ] || fail "a same-tree commit was reused with no known base branch:
$(tail -10 "$WORK/r4n.out")"
ok "same tree, base branch unknown: the whole PR is read"

# A record from before this rule has no key; with the base unknown too, ""
# must not equal "" (an old record would be reused with nothing checked).
cp "$WORK/rec.6652.bak" "$REC"
set_rec_field head_sha "\"$SHA2\""; set_rec_field verdict '"APPROVE"'; set_rec_field usable true
set_rec_field degraded false; set_rec_field review_key '""'
mv "$WORK/no-base.done" "$WORK/no-base"; before="$(calls)"
run_reviewer "$WORK/r4o.out"
mv "$WORK/no-base" "$WORK/no-base.done"
[ "$(calls)" -gt "$before" ] || fail "an unkeyed record was reused with no known base branch:
$(tail -10 "$WORK/r4o.out")"
ok "same tree, unkeyed record, base unknown: the whole PR is read"
cp "$WORK/rec.6652.bak" "$REC"
G -C "$WORK/skel" checkout -q "$SHA2"
echo "$SHA2" > "$WORK/head"

# --- --base with no value: refuse, never a silent full review ---------------------
before="$(calls)"
run_reviewer "$WORK/r4c.out" --base
[ "$(calls)" = "$before" ] || fail "--base with no value still called the model"
[ "$(cat "$WORK/r4c.out.rc")" != "0" ] || fail "--base with no value exited 0"
ok "--base with no value: refused, no model call"

# --- an explicit --base that is not a commit: refuse ------------------------------
before="$(calls)"
run_reviewer "$WORK/r5.out" --base deadbeefdeadbeefdeadbeefdeadbeefdeadbeef
[ "$(calls)" = "$before" ] || fail "an unknown --base still called the model"
[ "$(cat "$WORK/r5.out.rc")" != "0" ] || fail "an unknown --base exited 0"
ok "--base that is not a commit: refused, no model call"

# --- a base that is not an ancestor (a rebase): the safe direction is a full read --
G -C "$WORK/skel" checkout -q -b side main
echo "SIDE" > "$WORK/skel/SIDE.txt"; G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m side
SIDE="$(git -C "$WORK/skel" rev-parse HEAD)"
G -C "$WORK/skel" checkout -q "$SHA2"
run_reviewer "$WORK/r6.out" --base "$SIDE"
n="$(calls)"
grep -q WHOLE_PR_DIFF_MARKER "$SEEN/call-$n.diff" \
  || fail "a non-ancestor base did not fall back to the whole PR:
$(cat "$SEEN/call-$n.diff")"
grep -q 'not an ancestor' "$WORK/r6.out" || fail "the fallback is silent; it must say why"
ok "a non-ancestor base falls back to the whole PR and says so"
sleep 1

# --- an unusable last receipt cannot be a base -----------------------------------
python3 - "$REC" <<'PY'
import json, sys
r = json.load(open(sys.argv[1])); r["usable"] = False
json.dump(r, open(sys.argv[1], "w"))
PY
echo "ROUND3_LINE" >> "$WORK/skel/FILE.txt"
G -C "$WORK/skel" commit -q -am "round 3"
echo "$(git -C "$WORK/skel" rev-parse HEAD)" > "$WORK/head"
before="$(calls)"
run_reviewer "$WORK/r7.out" --delta
n="$(calls)"
[ "$n" = "$((before + 1))" ] || fail "--delta did not reach the model; the alias is dead:
$(tail -5 "$WORK/r7.out")"
grep -q WHOLE_PR_DIFF_MARKER "$SEEN/call-$n.diff" \
  || fail "an unusable receipt was used as a delta base; nobody reviewed that sha:
$(cat "$SEEN/call-$n.diff")"
ok "an unusable last receipt falls back to the whole PR (and --delta is still accepted)"

sleep 1

# --- a range that crosses a merge of the base branch: whole PR (PR #821 r1) ------
# pr-owner.py's `gh pr update-branch` writes a merge of main onto the branch. A
# two-dot delta over it carries main's own commits into pr.diff. Shape 1: the
# new head is ONLY that merge. Shape 2: the merge plus a fix commit.
PRHEAD="$(git -C "$WORK/skel" rev-parse HEAD)"
set_record() {  # set_record <head_sha>: a usable record whose head is the given sha
  python3 - "$REC" "$1" <<'PYX'
import json, sys
r = json.load(open(sys.argv[1])); r["head_sha"] = sys.argv[2]; r["usable"] = True
json.dump(r, open(sys.argv[1], "w"))
PYX
}
G -C "$WORK/skel" checkout -q main
echo "MAIN_ONLY" > "$WORK/skel/MAIN_ONLY.txt"; G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "main moves on"
G -C "$WORK/skel" checkout -q "$PRHEAD"
G -C "$WORK/skel" merge -q --no-edit main
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
for shape in merge-only merge-plus-fix; do
  if [ "$shape" = "merge-plus-fix" ]; then
    echo "FIX_AFTER_MERGE" >> "$WORK/skel/FILE.txt"; G -C "$WORK/skel" commit -q -am "fix after merge"
    git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
  fi
  set_record "$PRHEAD"
  before="$(calls)"
  run_reviewer "$WORK/r8-$shape.out"
  n="$(calls)"
  [ "$n" = "$((before + 1))" ] || fail "$shape: the review did not run:
$(tail -5 "$WORK/r8-$shape.out")"
  grep -q MAIN_ONLY "$SEEN/call-$n.diff" && fail "THE DEFECT ($shape): base-branch code is in pr.diff:
$(cat "$SEEN/call-$n.diff")"
  grep -q WHOLE_PR_DIFF_MARKER "$SEEN/call-$n.diff" || fail "$shape: a range across a base merge did not read the whole PR"
  grep -q 'crosses a merge of base branch' "$WORK/r8-$shape.out" || fail "$shape: the fallback is silent"
  ok "$shape: a range across a merge of main reads the whole PR and says why"
  sleep 1
done

echo "PASS ($PASS checks) test-review-delta-round.sh"
