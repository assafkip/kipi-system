#!/usr/bin/env bash
# Delta review rounds for pr-review-agent.sh (ASK-3884, sp-ff374488).
#
# THE RULE. Founder, 2026-11-06, rule 11 in ~/.claude/rules/iteration-speed.md:
# "option 1. not all changes need a full cycle review". Round 1 reads the whole
# PR; every later round reads only the commits since the last reviewed sha.
#
# THE DEFECT. The reviewer had no way to do that: its flags were --issue,
# --engine, --repo and --post, so every round re-read `gh pr diff`. On [client]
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
trap 'rm -rf "$WORK"' EXIT
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEW_PRIMARY_ENGINE KIPI_REVIEW_MAX_ROUNDS 2>/dev/null || true

G() { git -c user.email=t@t.t -c user.name=t "$@"; }
STUB="$WORK/bin"; mkdir -p "$STUB"

mkdir -p "$WORK/skel/q-system/.q-system/scripts" "$WORK/skel/plugins/kipi-dsse/scripts"
git init -q "$WORK/skel"
echo "base" > "$WORK/skel/FILE.txt"
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/author-places.py" "$SRC_DIR/fleet-run.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$WORK/skel/q-system/.q-system/scripts/"
cp "$ROOT/plugins/kipi-dsse/scripts/"*.py "$WORK/skel/plugins/kipi-dsse/scripts/"
# The round limit is 3 and nothing in the environment moves it (ASK-6627). This suite needs more
# rounds on one head, so its OWN fixture skeleton carries a helper that always allows. The real
# helper and the cap have their own suites (test-review-round-cap.sh, test_review_cap_bypass.py).
printf '%s\n' '#!/usr/bin/env python3' 'import sys' \
  'print({"allow": 99, "count": 0}.get(sys.argv[1], ""))' \
  > "$WORK/skel/q-system/.q-system/scripts/review-rounds.py"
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
  *"pr view"*"headRefName,body"*) printf 'sana/ask-1\n\n' ;;  # ASK-6916 --issue guard
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "\$(cat "$WORK/head")" "a PR title (ASK-1)" ;;
  *"pr view"*"baseRefName"*) echo main ;;
  *"pr diff"*)              echo "WHOLE_PR_DIFF_MARKER"; echo "+ROUND1_LINE"; echo "+ROUND2_LINE" ;;
  *"pr comment"*)           echo "https://github.com/example-owner/example-repo/pull/1#issuecomment-1" ;;
  *"commits/"*"/statuses"*) echo "[]" ;;   # what gh prints for an empty list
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
    c="\$(dirname "\$p")/comments.txt"
    [ ! -f "\$c" ] || cp "\$c" "$SEEN/call-\$n.comments.txt"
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
       bash "$AGENT" 1 --engine claude "$@" ) >"$out" 2>&1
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
grep -q 'This is a delta round' "$SEEN/call-1.prompt" && fail "round 1 was told it is a delta round"
grep -qF 'One fault is one finding' "$SEEN/call-1.prompt" || fail "round 1 prompt does not group one fault"
grep -qF 'Same fault at:' "$SEEN/call-1.prompt" || fail "round 1 prompt does not ask for the other places"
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
# The author's ledger, untracked, in the tree the author worked in. ASK-11 is another ticket.
LEDGER="$WORK/author/.prd-os/issues/findings"
git -C "$WORK/skel" worktree add -q --detach "$WORK/author" "$SHA2" && mkdir -p "$LEDGER"
printf '%s\n' 'not json' '{"severity":"minor","body":"NO_PLACES_ROW_MARKER"}' \
  '{"severity":"major","body":"AUTHOR_BODY","places":{"search":"PLACE_PATTERN","answers":[{"path":"a.py:3","text":"x = 1","answer":"not the same: other unit"},{"path":"b.py:7","text":"","answer":"fixed"}]}}' \
  > "$LEDGER/ASK-1-part-findings.jsonl"
printf '%s\n' '{"severity":"major","body":"OTHER_TICKET","places":{"search":"x","answers":[]}}' > "$LEDGER/ASK-11-findings.jsonl"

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
grep -q 'This is a delta round' "$SEEN/call-2.prompt" || fail "round 2 prompt does not say it is a delta round"
grep -q "${SHA1:0:12}" "$SEEN/call-2.prompt" || fail "round 2 prompt does not name the base it diffs from"
grep -qF 'check each of those places' "$SEEN/call-2.prompt" || fail "round 2 prompt does not check the author's named places"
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

C2="$SEEN/call-2.comments.txt"
[ -f "$C2" ] || fail "round 2 did not capture comments.txt"
grep -qF 'PLACE_PATTERN' "$C2" || fail "round 2 comments lost the author's search pattern"
grep -qF 'a.py:3: x = 1 -> not the same: other unit' "$C2" && grep -qF 'b.py:7: the named place -> fixed' "$C2" || fail "round 2 comments lost the author's place answer"
[ "$(grep -c -- '--- The author' "$C2")" = "1" ] || fail "round 2 comments must carry the author header once"
grep -qE 'NO_PLACES_ROW_MARKER|OTHER_TICKET' "$C2" && fail "a row without places, or another ticket's, is in the author's list"
grep -qF "author's list: 1 finding(s) with a search" "$WORK/r2.out" && grep -qF "author list note: 1 finding(s) of ASK-1 carry no search" "$WORK/r2.out" \
  || fail "round 2 run log does not say what the author's list held and what was missing"
ok "round 2 hands the reviewer the author's place list, and only rows that carry places"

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
grep -q 'Two jobs, in this order' "$P2" || fail "round 2 prompt does not name the delta round's two jobs"
grep -q 'is out of scope' "$P2" || fail "round 2 prompt does not say what is out of scope"
grep -q 'AFTER you have formed your own read' "$P2" \
  && fail "round 2 prompt still says to read earlier findings AFTER an own read; in a delta round they are the checklist"
grep -q 'the checklist for job 1' "$P2" || fail "round 2 prompt does not make the earlier findings the first read"
ok "round 2 prompt states the delta size, its two jobs, its out-of-scope list, and reads earlier findings first"
# DELTA ROUNDS RUN AT MEDIUM EFFORT (ASK-6021); a full read says high (ASK-3829 S1).
# Replays 2026-11-30: the scoped prompt alone moved #906 -17% and #908 +33%;
# with --effort medium both fell below the old delta prompt and the planted
# in-delta regression was still caught.
[ "$(cat "$SEEN/call-1.effort")" = "--effort high" ] || fail "round 1 ran with '$(cat "$SEEN/call-1.effort")', not --effort high"
[ "$(cat "$SEEN/call-2.effort")" = "--effort medium" ] || fail "the delta round ran with '$(cat "$SEEN/call-2.effort")', not --effort medium"
ok "the delta round runs at --effort medium, the full read of round 1 at --effort high"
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
# What a killed run left goes on this short road too (PR 1664 review): it stayed for good while
# every later run reused the verdict.
SCRATCH="$WORK/home/.config/kipi/review-scratch"
bash -c 'exit 0' & gone=$!; wait "$gone" 2>/dev/null || true
for d in run.killed ctx.killed; do mkdir -p "$SCRATCH/$d"; echo "$gone" > "$SCRATCH/$d/.review-pid"; done
run_reviewer "$WORK/r3a.out"
[ ! -e "$SCRATCH/run.killed" ] && [ ! -e "$SCRATCH/ctx.killed" ] \
  || fail "the same-head reuse left a killed run's folders: $(ls "$SCRATCH")"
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
grep -q 'This is a delta round' "$SEEN/call-$(calls).prompt" && fail "the --full run's prompt says delta"
# A full later round keeps the fresh-eyes order (ASK-6021 changes it for deltas only).
grep -q 'AFTER you have formed your own read' "$SEEN/call-$(calls).prompt" \
  || fail "the --full later round lost the read-earlier-findings-AFTER rule"
[ "$(cat "$SEEN/call-$(calls).effort")" = "--effort high" ] || fail "the --full round ran with '$(cat "$SEEN/call-$(calls).effort")', not --effort high"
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
