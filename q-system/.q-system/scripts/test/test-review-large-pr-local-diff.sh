#!/usr/bin/env bash
# A PR over 300 files is reviewed from a locally built diff (ASK-6292).
#
# THE DEFECT. `gh pr diff` answers HTTP 406 "exceeded the maximum number of files
# (300)" for a big PR. pr-review-agent.sh treated that as a failed fetch, exited 9
# and never produced a verdict. kipi/reviewer-approved is required in
# a consulting instance, so its PR #109 (2872 files) could not merge.
#
# WHAT RED LOOKS LIKE. A stub `gh` returns that 406. On the old script: exit 9, the
# engine is never called. After the fix: exit 0, the engine reads a local diff that
# holds the PR's change, NOT a base-branch-only commit (merge base, not tip), and
# NOT the case-data file, whose path is in the log instead. A 500 from gh and a
# 406 without the "maximum number of files" text both still exit 9.
#
# Isolation: HOME, the repo, `gh` and `claude` are fixtures in a mktemp dir. No
# live PR is read, no network (KIPI_REVIEW_LOCAL_DIFF_NO_FETCH=1), no case data.
# KIPI_TEST_SRC_DIR lets the mutant runner point the test at a mutated copy.
set -uo pipefail
export KIPI_FLEET_API_KEYS=0   # stubs `claude` on PATH; not a billing test (ASK-4311)

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC_DIR="${KIPI_TEST_SRC_DIR:-$ROOT/q-system/.q-system/scripts}"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }
[ -f "$SRC_DIR/pr-review-agent.sh" ] || fail "pr-review-agent.sh missing at $SRC_DIR"

WORK="$(mktemp -d)"
trap 'find "$WORK" -mindepth 1 -delete 2>/dev/null; rmdir "$WORK" 2>/dev/null' EXIT
unset KIPI_TARGET_REPO KIPI_REVIEW_ENGINE KIPI_REVIEW_PRIMARY_ENGINE KIPI_REVIEW_MAX_ROUNDS KIPI_REVIEW_CASE_PATHS 2>/dev/null || true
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
AGENT="$WORK/skel/q-system/.q-system/scripts/pr-review-agent.sh"

# The PR forks here, changes FILE.txt and lands a case-data file.
git -C "$WORK/skel" checkout -q -b pr-branch
echo "PR_CHANGE_LINE" >> "$WORK/skel/FILE.txt"
mkdir -p "$WORK/skel/q-investigate/investigations/case-x"
echo "CASE_SECRET_MARKER" > "$WORK/skel/q-investigate/investigations/case-x/notes.txt"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "pr work"
SHA="$(git -C "$WORK/skel" rev-parse HEAD)"
echo "$SHA" > "$WORK/head"
# main moves AFTER the fork: a tip-based diff would show this as a deletion.
git -C "$WORK/skel" checkout -q main
echo "BASE_ONLY_LINE" > "$WORK/skel/BASEONLY.txt"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "main moves"
git -C "$WORK/skel" checkout -q pr-branch

GH_MODE_FILE="$WORK/gh-mode"
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
case "\$*" in
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "\$(cat "$WORK/head")" "a PR title" ;;
  *"pr view"*"baseRefName"*) echo main ;;
  *"pr diff"*)
    case "\$(cat "$GH_MODE_FILE")" in
      406)      echo "could not find pull request diff: HTTP 406: Sorry, the diff exceeded the maximum number of files (300). Consider using 'List pull requests files' API" >&2 ;;
      other406) echo "HTTP 406: Not Acceptable" >&2 ;;
      500)      echo "HTTP 500: server error" >&2 ;;
    esac
    exit 1 ;;
  *"pr comment"*)           echo "https://github.com/example-owner/example-repo/pull/1#issuecomment-1" ;;
  *"commits/"*"/statuses"*) echo "" ;;
  *"api"*)                  echo '{}' ;;
esac
exit 0
EOF
chmod +x "$STUB/gh"

SEEN="$WORK/seen"; mkdir -p "$SEEN"
CLAUDE_LOG="$WORK/claude-calls.txt"; : > "$CLAUDE_LOG"
cat > "$STUB/claude" <<EOF
#!/usr/bin/env bash
echo call >> "$CLAUDE_LOG"
for a in "\$@"; do
  p="\$(printf '%s' "\$a" | grep -o '/[^ ]*/pr\.diff' | head -1)"
  if [ -n "\$p" ]; then
    cp "\$p" "$SEEN/diff"
    cp "\$(dirname "\$p")/pr.files" "$SEEN/files" 2>/dev/null || :
    printf '%s' "\$a" > "$SEEN/prompt"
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

run_reviewer() {  # run_reviewer <mode> <out> [pr-number]
  echo "$1" > "$GH_MODE_FILE"; : > "$CLAUDE_LOG"
  find "$SEEN" -mindepth 1 -delete
  ( cd "$WORK/skel" \
    && HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_NOTIFY="$STUB/notify" \
       KIPI_REVIEW_LOCAL_DIFF_NO_FETCH=1 KIPI_REVIEW_MAX_ROUNDS=20 \
       bash "$AGENT" "${3:-1}" --engine claude --post ) >"$2" 2>&1
  echo $? > "$2.rc"
}

# --- 406 "maximum number of files": a review runs on a local diff ------------
run_reviewer 406 "$WORK/a.out"
[ "$(cat "$WORK/a.out.rc")" = 0 ] || fail "406 case must exit 0, got $(cat "$WORK/a.out.rc"): $(tail -5 "$WORK/a.out")"
[ "$(wc -l < "$CLAUDE_LOG" | tr -d ' ')" = 1 ] || fail "engine must run once on the local diff"
ok "406: exit 0 and the engine ran"
grep -q "PR_CHANGE_LINE" "$SEEN/diff" || fail "local diff lacks the PR's change"
ok "local diff holds the PR's change"
grep -q "BASE_ONLY_LINE\|BASEONLY.txt" "$SEEN/diff" && fail "diff reached the base TIP, not the merge base"
ok "diff is merge-base..head: a later base commit is absent"
grep -q "CASE_SECRET_MARKER\|q-investigate/investigations" "$SEEN/diff" && fail "case data reached pr.diff"
grep -q "q-investigate/investigations" "$SEEN/files" && fail "case path reached pr.files"
ok "case-data path is out of pr.diff and pr.files"
grep -q "excluded: q-investigate/investigations/case-x/notes.txt" "$WORK/a.out" || fail "log lacks the excluded path list"
grep -q "CASE_SECRET_MARKER" "$WORK/a.out" && fail "log carries case CONTENT"
ok "excluded paths are logged (paths only)"
grep -q "Do NOT open, read" "$SEEN/prompt" || fail "prompt does not tell the engine to stay out of case data"
ok "prompt names the exclusion"
grep -q "posted to PR #1" "$WORK/a.out" || fail "no verdict comment posted: $(tail -5 "$WORK/a.out")"
ok "verdict posted"

# --- every other failure stays exit 9 ---------------------------------------
run_reviewer 500 "$WORK/b.out"
[ "$(cat "$WORK/b.out.rc")" = 9 ] || fail "HTTP 500 must exit 9, got $(cat "$WORK/b.out.rc")"
[ -s "$CLAUDE_LOG" ] && fail "engine ran after a 500"
ok "HTTP 500: exit 9, no engine"
run_reviewer other406 "$WORK/c.out"
[ "$(cat "$WORK/c.out.rc")" = 9 ] || fail "a 406 without the file-count text must exit 9, got $(cat "$WORK/c.out.rc")"
ok "other 406: exit 9"

# --- a whitespace-only override falls back to the default, not an unbound array --
KIPI_REVIEW_CASE_PATHS="   " run_reviewer 406 "$WORK/w.out" 3
[ "$(cat "$WORK/w.out.rc")" = 0 ] || fail "whitespace-only KIPI_REVIEW_CASE_PATHS must still review, got $(cat "$WORK/w.out.rc"): $(tail -3 "$WORK/w.out")"
grep -q "CASE_SECRET_MARKER" "$SEEN/diff" && fail "default exclusion lost on a blank override"
ok "blank KIPI_REVIEW_CASE_PATHS keeps the default exclusion"

# --- a delta round leaves case data out, says so, and the engine is told --------
echo "ROUND2_LINE" >> "$WORK/skel/FILE.txt"
echo "CASE_SECRET_MARKER_2" > "$WORK/skel/q-investigate/investigations/case-x/more.txt"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "round 2"
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
run_reviewer 406 "$WORK/d.out"
[ "$(cat "$WORK/d.out.rc")" = 0 ] || fail "delta round must exit 0, got $(cat "$WORK/d.out.rc"): $(tail -3 "$WORK/d.out")"
grep -q "ROUND2_LINE" "$SEEN/diff" || fail "delta diff lacks the new commit's change"
grep -q "CASE_SECRET_MARKER" "$SEEN/diff" && fail "case data reached a delta pr.diff"
grep -q "excluded: q-investigate/investigations/case-x/more.txt" "$WORK/d.out" || fail "delta round did not log the excluded path"
grep -q "Do NOT open, read" "$SEEN/prompt" || fail "delta prompt lacks the exclusion note"
ok "delta round: case data out of the diff, path logged, prompt told"

# --- a delta that only touches case data reads the whole PR, it does not wedge ----
echo "CASE_SECRET_MARKER_3" > "$WORK/skel/q-investigate/investigations/case-x/day3.txt"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "round 3: case data only"
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
run_reviewer 406 "$WORK/f.out"
[ "$(cat "$WORK/f.out.rc")" = 0 ] || fail "a case-data-only delta must fall back to a whole read (exit 0), got $(cat "$WORK/f.out.rc"): $(tail -3 "$WORK/f.out")"
grep -q "change only excluded case-data paths; reading the whole PR" "$WORK/f.out" || fail "fallback not named in the log"
grep -q "PR_CHANGE_LINE" "$SEEN/diff" || fail "fallback did not read the whole PR"
grep -q "CASE_SECRET_MARKER" "$SEEN/diff" && fail "case data reached the fallback diff"
ok "case-data-only delta: whole PR read, case data still out"

# --- a diff emptied by the exclusion must not move the gate -----------------------
KIPI_REVIEW_CASE_PATHS="FILE.txt q-investigate/investigations/" run_reviewer 406 "$WORK/e.out" 2
[ "$(cat "$WORK/e.out.rc")" = 1 ] || fail "an all-excluded diff must refuse (exit 1), got $(cat "$WORK/e.out.rc"): $(tail -3 "$WORK/e.out")"
[ -s "$CLAUDE_LOG" ] && fail "engine ran on an empty diff"
grep -q "commit status posted" "$WORK/e.out" && fail "a status was posted on an empty diff"
grep -q "REFUSING: nothing to review" "$WORK/e.out" || fail "no named refusal"
grep -q "after leaving out [1-9][0-9]* case-data paths the diff for PR #2 is empty" "$WORK/e.out" || fail "refusal does not name the exclusion count"
ok "empty post-exclusion diff: refused, no engine, no status"

echo "PASS: $PASS checks"
