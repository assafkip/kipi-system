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
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud;
# without it the build and review route (RULE-2026-12-19-ROUTE, ASK-7393) would send
# the run to fleet-run.sh and Bedrock. model_route.py reads this.
export KIPI_ROUTE_SEAT=claude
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
cp "$SRC_DIR/pr-review-agent.sh" "$SRC_DIR/fleet-run.sh" "$SRC_DIR/pr-verdict-lib.sh" "$SRC_DIR/repo-slug-lib.sh" \
   "$SRC_DIR/env-failure-lib.sh" "$SRC_DIR/reviewer-token-lib.sh" "$SRC_DIR/review-lean-lib.sh" \
   "$WORK/skel/q-system/.q-system/scripts/"
# The round limit is 3 and nothing in the environment moves it (ASK-6627). This suite needs more
# rounds on one head, so its OWN fixture skeleton carries a helper that always allows. The real
# helper and the cap have their own suites (test-review-round-cap.sh, test_review_cap_bypass.py).
printf '%s\n' '#!/usr/bin/env python3' 'import sys' \
  'print({"allow": 99, "count": 0}.get(sys.argv[1], ""))' \
  > "$WORK/skel/q-system/.q-system/scripts/review-rounds.py"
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
SEEN="$WORK/seen"; mkdir -p "$SEEN"
cat > "$STUB/gh" <<EOF
#!/usr/bin/env bash
case "\$*" in
  *"pr view"*"headRefOid"*) printf '%s\t%s\n' "\$(cat "$WORK/head")" "a PR title" ;;
  *"pr view"*"baseRefName"*) echo main ;;
  *"pr diff"*)
    # ok: gh SERVES the diff (a PR under 300 files), the three-dot diff GitHub gives.
    # empty: rc 0 and 0 bytes. crafted: a fixed diff with rename and quoted headers.
    m="\$(cat "$GH_MODE_FILE")"; h="\$(cat "$WORK/head")"
    if [ "\$m" = ok ]; then
      mb="\$(git -C "$WORK/skel" merge-base main "\$h")"
      case "\$*" in *--name-only*) git -C "$WORK/skel" diff --name-only "\$mb" "\$h" ;; *) git -C "$WORK/skel" diff "\$mb" "\$h" ;; esac
      exit 0
    fi
    [ "\$m" = empty ] && exit 0
    if [ "\$m" = crafted ]; then cat "$WORK/crafted.diff"; exit 0; fi
    case "\$m" in
      406)      echo "could not find pull request diff: HTTP 406: Sorry, the diff exceeded the maximum number of files (300). Consider using 'List pull requests files' API" >&2 ;;
      406lines) echo "could not find pull request diff: HTTP 406: Sorry, the diff exceeded the maximum number of lines (20000)." >&2 ;;
      other406) echo "HTTP 406: Not Acceptable" >&2 ;;
      escape)   echo "the diff contains terminal escape sequences; pass --allow-escape-sequences to output it anyway" >&2 ;;
      500)      echo "HTTP 500: server error" >&2 ;;
    esac
    exit 1 ;;
  *"pr comment"*)
    prev=""; for a in "\$@"; do [ "\$prev" = --body-file ] && cp "\$a" "$SEEN/comment"; prev="\$a"; done
    echo "https://github.com/example-owner/example-repo/pull/1#issuecomment-1" ;;
  *"commits/"*"/statuses"*) echo "" ;;
  *"api"*)                  echo '{}' ;;
esac
exit 0
EOF
chmod +x "$STUB/gh"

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
       KIPI_REVIEW_LOCAL_DIFF_NO_FETCH="${NO_FETCH:-1}" \
       bash "$AGENT" "${3:-1}" --engine claude --post ${RUN_EXTRA:-} ) >"$2" 2>&1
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

# ============ ROUTE TABLE (rca-ask-6292-pr1020-three-rounds-2026-12-05.md) ============
# One case per row. R3 (406), R4 (500, other 406), R5 (delta) and R6 on the 406
# backend are covered above. The rows below are the gh-SERVES-the-diff backend, which
# round 4 found untested, and the rows that had no case yet.
case_count() { local h mb; h="$(cat "$WORK/head")"; mb="$(git -C "$WORK/skel" merge-base main "$h")"
  git -C "$WORK/skel" diff --name-only "$mb" "$h" -- q-investigate/investigations/ | wc -l | tr -d ' '; }
no_status() {
  grep -q "commit status posted" "$1" && fail "$2: a status was posted"
  [ -s "$CLAUDE_LOG" ] && fail "$2: engine ran"
  return 0
}

# R1: gh ok, nothing under a case path. Count 0: no NOTE, no comment note, no log line.
KIPI_REVIEW_CASE_PATHS="no-such-dir/" run_reviewer ok "$WORK/r1.out" 13
[ "$(cat "$WORK/r1.out.rc")" = 0 ] || fail "R1 gh ok must exit 0, got $(cat "$WORK/r1.out.rc"): $(tail -3 "$WORK/r1.out")"
grep -q "PR_CHANGE_LINE" "$SEEN/diff" || fail "R1: engine diff lacks the PR change"
grep -q "EXCLUDED from pr.diff" "$SEEN/prompt" && fail "R1: prompt claims an exclusion at count 0"
[ -f "$SEEN/comment" ] || fail "R1: no comment body captured"
grep -q "case-data paths were left out" "$SEEN/comment" && fail "R1: comment claims an exclusion at count 0"
grep -q "excluded from the engine's read" "$WORK/r1.out" && fail "R1: log names an exclusion at count 0"
ok "R1 gh ok, no case path: reviewed, no exclusion claimed anywhere"

# R1 empty: gh ok at rc 0 with 0 bytes. Refuse; never a 0-byte green.
run_reviewer empty "$WORK/r1e.out" 14
[ "$(cat "$WORK/r1e.out.rc")" = 1 ] || fail "R1 empty gh diff must refuse (exit 1), got $(cat "$WORK/r1e.out.rc"): $(tail -3 "$WORK/r1e.out")"
no_status "$WORK/r1e.out" "R1 empty"
grep -q "no case-data path was left out" "$WORK/r1e.out" || fail "R1 empty: refusal does not name its cause"
ok "R1 empty gh diff: refused, no engine, no status"

# R2: gh ok with case data. Blocks removed; the count is exactly what was removed.
N="$(case_count)"
run_reviewer ok "$WORK/r2.out" 15
[ "$(cat "$WORK/r2.out.rc")" = 0 ] || fail "R2 must exit 0, got $(cat "$WORK/r2.out.rc"): $(tail -3 "$WORK/r2.out")"
grep -q "PR_CHANGE_LINE" "$SEEN/diff" || fail "R2: engine diff lacks the PR change"
grep -q "CASE_SECRET_MARKER\|q-investigate/investigations" "$SEEN/diff" && fail "R2: case data reached a gh-served pr.diff"
grep -q "NOTE: $N case-data paths" "$SEEN/prompt" || fail "R2: prompt does not say $N paths were excluded"
grep -q "Note: $N case-data paths were left out" "$SEEN/comment" || fail "R2: comment does not say $N paths"
grep -q "excluded: q-investigate/investigations/case-x/notes.txt" "$WORK/r2.out" || fail "R2: log lacks the clean excluded path"
ok "R2 gh ok with case data: $N blocks out, count $N in prompt, comment and log"

# R2 crafted: rename INTO case data (b side only), rename OUT (a side only), quoted path.
cat > "$WORK/crafted.diff" <<'DIFF'
diff --git a/KEEP.txt b/KEEP.txt
+KEEP_LINE
diff --git a/OUT.txt b/q-investigate/investigations/case-y/moved.txt
+CASE_SECRET_MARKER_B
diff --git a/q-investigate/investigations/case-z/x.txt b/OUT2.txt
+CASE_SECRET_MARKER_A
diff --git "a/q-investigate/investigations/case w/s p.txt" "b/q-investigate/investigations/case w/s p.txt"
+CASE_SECRET_MARKER_Q
DIFF
run_reviewer crafted "$WORK/r2c.out" 16
[ "$(cat "$WORK/r2c.out.rc")" = 0 ] || fail "R2 crafted must exit 0, got $(cat "$WORK/r2c.out.rc"): $(tail -3 "$WORK/r2c.out")"
grep -q "KEEP_LINE" "$SEEN/diff" || fail "R2 crafted: a non-case block was dropped"
grep -q "CASE_SECRET_MARKER_B" "$SEEN/diff" && fail "R2 crafted: rename INTO case data kept (b side)"
grep -q "CASE_SECRET_MARKER_A" "$SEEN/diff" && fail "R2 crafted: rename OUT of case data kept (a side)"
grep -q "CASE_SECRET_MARKER_Q" "$SEEN/diff" && fail "R2 crafted: quoted case path kept"
grep -q "NOTE: 3 case-data paths" "$SEEN/prompt" || fail "R2 crafted: count is not 3"
grep -q "excluded: q-investigate/investigations/case-z/x.txt" "$WORK/r2c.out" || fail "R2 crafted: rename OUT not named by its case path"
grep -q "excluded: OUT2.txt" "$WORK/r2c.out" && fail "R2 crafted: rename OUT named by its non-case destination"
grep -q "excluded: q-investigate/investigations/case-y/moved.txt" "$WORK/r2c.out" || fail "R2 crafted: rename INTO not named by its case path"
ok "R2 crafted headers: b-side, a-side and quoted case blocks out, count 3"

# R2 empty: gh ok, every block excluded. Refuse with the count.
KIPI_REVIEW_CASE_PATHS="FILE.txt q-investigate/investigations/" run_reviewer ok "$WORK/r2e.out" 17
[ "$(cat "$WORK/r2e.out.rc")" = 1 ] || fail "R2 empty must refuse (exit 1), got $(cat "$WORK/r2e.out.rc"): $(tail -3 "$WORK/r2e.out")"
no_status "$WORK/r2e.out" "R2 empty"
grep -q "after leaving out [1-9][0-9]* case-data paths the diff for PR #17 is empty" "$WORK/r2e.out" || fail "R2 empty: refusal lacks the count"
ok "R2 all excluded on gh: refused with the count"

# R6a: delta of case data only, fallback lands on gh ok (round 4 MAJOR). The counters
# must describe the whole read only; carrying the delta's list over adds to it.
run_reviewer ok "$WORK/r6a1.out" 18
[ "$(cat "$WORK/r6a1.out.rc")" = 0 ] || fail "R6a round 1 must exit 0: $(tail -3 "$WORK/r6a1.out")"
echo "CASE_SECRET_MARKER_4" > "$WORK/skel/q-investigate/investigations/case-x/day4.txt"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "case data only, gh backend"
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
N="$(case_count)"
run_reviewer ok "$WORK/r6a.out" 18
[ "$(cat "$WORK/r6a.out.rc")" = 0 ] || fail "R6a must exit 0, got $(cat "$WORK/r6a.out.rc"): $(tail -3 "$WORK/r6a.out")"
grep -q "change only excluded case-data paths; reading the whole PR" "$WORK/r6a.out" || fail "R6a: fallback not taken"
grep -q "PR_CHANGE_LINE" "$SEEN/diff" || fail "R6a: fallback did not read the whole PR"
grep -q "CASE_SECRET_MARKER" "$SEEN/diff" && fail "R6a: case data in the gh fallback diff"
grep -q "NOTE: $N case-data paths" "$SEEN/prompt" || fail "R6a: prompt count is not the whole read's $N: $(grep -o 'NOTE: [0-9]* case' "$SEEN/prompt")"
grep -q "Note: $N case-data paths were left out" "$SEEN/comment" || fail "R6a: comment count is not $N"
ok "R6a case-only delta on gh: whole read, case data out, count $N (not stale)"

# R6b: delta of case data only, fallback gets an empty rc-0 gh diff (round 4 MINOR).
echo "CASE_SECRET_MARKER_5" > "$WORK/skel/q-investigate/investigations/case-x/day5.txt"
G -C "$WORK/skel" add -A; G -C "$WORK/skel" commit -q -m "case data only, gh empty"
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
run_reviewer empty "$WORK/r6b.out" 18
[ "$(cat "$WORK/r6b.out.rc")" = 1 ] || fail "R6b must refuse (exit 1), got $(cat "$WORK/r6b.out.rc"): $(tail -3 "$WORK/r6b.out")"
grep -q "change only excluded case-data paths; reading the whole PR" "$WORK/r6b.out" || fail "R6b: fallback not taken"
no_status "$WORK/r6b.out" "R6b"
ok "R6b case-only delta, empty gh fallback: refused, no status"

# R7: base cleared before the fetch (--full); the gh route, with the filter.
RUN_EXTRA="--full" run_reviewer ok "$WORK/r7.out" 18
[ "$(cat "$WORK/r7.out.rc")" = 0 ] || fail "R7 --full must exit 0, got $(cat "$WORK/r7.out.rc"): $(tail -3 "$WORK/r7.out")"
grep -q "CASE_SECRET_MARKER" "$SEEN/diff" && fail "R7: case data in a --full gh diff"
grep -q "NOTE: $(case_count) case-data paths" "$SEEN/prompt" || fail "R7: count is not the whole read's"
ok "R7 --full: gh route, filtered, count of the whole read"

# R8: same head, reusable record, nothing readable: refuse BEFORE the reuse posts.
KIPI_REVIEW_CASE_PATHS="FILE.txt q-investigate/investigations/" run_reviewer ok "$WORK/r8.out" 18
[ "$(cat "$WORK/r8.out.rc")" = 1 ] || fail "R8 must refuse (exit 1), got $(cat "$WORK/r8.out.rc"): $(tail -3 "$WORK/r8.out")"
no_status "$WORK/r8.out" "R8"
ok "R8 same head, nothing readable: refused before the reuse"

# R9: --base equal to the head is refused before any fetch (existing guard).
RUN_EXTRA="--base $(cat "$WORK/head")" run_reviewer ok "$WORK/r9.out" 18
[ "$(cat "$WORK/r9.out.rc")" = 1 ] || fail "R9 must refuse (exit 1), got $(cat "$WORK/r9.out.rc")"
grep -q "nothing to review since" "$WORK/r9.out" || fail "R9: refusal not named"
no_status "$WORK/r9.out" "R9"
ok "R9 --base = head: refused before the fetch"

# R3 base refresh (PR #1021 review round 1, major): the 406 route fetches origin/<base>
# for real here. A failed fetch is exit 9, never a diff on a stale base.
_url="$(git -C "$WORK/skel" remote get-url origin)"
git -C "$WORK/skel" remote set-url origin "file://$WORK/no-such-remote"
NO_FETCH=0 run_reviewer 406 "$WORK/r3f.out" 19
[ "$(cat "$WORK/r3f.out.rc")" = 9 ] || fail "R3 failed base fetch must exit 9, got $(cat "$WORK/r3f.out.rc"): $(tail -3 "$WORK/r3f.out")"
grep -q "could not refresh origin/main" "$WORK/r3f.out" || fail "R3 failed fetch: cause not named"
no_status "$WORK/r3f.out" "R3 failed fetch"
ok "R3 failed base refresh: exit 9, no engine, no status"
git -C "$WORK/skel" remote set-url origin "file://$WORK/skel"
NO_FETCH=0 run_reviewer 406 "$WORK/r3g.out" 20
git -C "$WORK/skel" remote set-url origin "$_url"
[ "$(cat "$WORK/r3g.out.rc")" = 0 ] || fail "R3 good base fetch must review, got $(cat "$WORK/r3g.out.rc"): $(tail -3 "$WORK/r3g.out")"
grep -q "PR_CHANGE_LINE" "$SEEN/diff" || fail "R3 good fetch: diff lacks the PR change"
ok "R3 good base refresh: reviewed"

# R3 line-count 406 (PR #1021 review round 1, minor): the same size refusal, other wording.
run_reviewer 406lines "$WORK/r3l.out" 21
[ "$(cat "$WORK/r3l.out.rc")" = 0 ] || fail "R3 lines-406 must build a local diff (exit 0), got $(cat "$WORK/r3l.out.rc"): $(tail -3 "$WORK/r3l.out")"
grep -q "building it locally" "$WORK/r3l.out" || fail "R3 lines-406: local diff not built"
ok "R3 line-count 406: local diff built"

# PR #1340, 2026-12-21: gh refused a diff holding raw ANSI bytes and the review exited 9.
run_reviewer escape "$WORK/esc.out" 22
[ "$(cat "$WORK/esc.out.rc")" = 0 ] || fail "escape-byte refusal must build a local diff (exit 0), got $(cat "$WORK/esc.out.rc"): $(tail -3 "$WORK/esc.out")"
grep -q "building it locally" "$WORK/esc.out" || fail "escape-byte refusal: local diff not built"
ok "escape-byte refusal: local diff built"

# Data and texts over the limit reach every reader as names with line counts (ASK-3829).
cp "$SRC_DIR/change-size.py" "$SRC_DIR/capability_manifest.py" "$WORK/skel/q-system/.q-system/scripts/"
mkdir -p "$WORK/skel/site/data" "$WORK/skel/plugins/prd-os/scripts"
cp "$ROOT/plugins/prd-os/scripts/review_discipline.py" "$WORK/skel/plugins/prd-os/scripts/"  # without it no finding is ever dropped
printf 'DATA_MARKER\n%.0s' $(seq 301) > "$WORK/skel/site/data/rows.csv"
G -C "$WORK/skel" add site; G -C "$WORK/skel" commit -q -m "data"
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
named_only() {  # named_only <out> <label>
  [ "$(cat "$1.rc")" = 0 ] || fail "$2: must be reviewed: $(tail -3 "$1")"
  grep -q "DATA_MARKER" "$SEEN/diff" && fail "$2: 301 lines of data reached the reader"
  grep -q "site/data/rows.csv: 301 changed lines, NOT READ" "$SEEN/diff" || fail "$2: the data file is not named"
  grep -q "1 data or text files (301 lines) are NOT in pr.diff" "$SEEN/prompt" || fail "$2: the prompt does not say it"
  grep -q "1 data or text files (301 lines) were not read" "$SEEN/comment" || fail "$2: the PR comment does not say it"
}
for route in ok 406; do   # a PR number each: a second run at one head reuses the verdict
  run_reviewer "$route" "$WORK/data-$route.out" "$([ $route = ok ] && echo 23 || echo 24)"; named_only "$WORK/data-$route.out" "gh $route"
  grep -q "PR_CHANGE_LINE" "$SEEN/diff" || fail "the code left the diff with the data"
done
# The codex program gets the prompt in its own call; the stub reads it there.
printf '#!/usr/bin/env bash\nexec "%s/claude" "$@"\n' "$STUB" > "$STUB/codex"
RUN_EXTRA="--engine codex" run_reviewer ok "$WORK/data-second.out" 25; named_only "$WORK/data-second.out" "second reader"
ok "301 lines of data: named with the count for both readers, the code is whole"
# The next round changes data only.
printf 'DATA_MARKER\n%.0s' $(seq 301) > "$WORK/skel/site/data/rows.csv"
printf 'DATA_MARKER2\n%.0s' $(seq 301) > "$WORK/skel/site/data/more.csv"
G -C "$WORK/skel" add site; G -C "$WORK/skel" commit -q -m "only data"
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
run_reviewer ok "$WORK/only.out" 23
[ "$(cat "$WORK/only.out.rc")" = 0 ] || fail "a data-only round must be reviewed: $(tail -3 "$WORK/only.out")"
grep -q "site/data/more.csv: 301 changed lines, NOT READ" "$SEEN/diff" || fail "data-only round: file not named"
grep -q "DATA_MARKER" "$SEEN/diff" && fail "data-only round: data reached the reader"; ok "a change of one data file alone: reviewed, the file is named"
echo "ROUND_CODE" >> "$WORK/skel/FILE.txt"; G -C "$WORK/skel" commit -qam "code"
git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
run_reviewer ok "$WORK/code.out" 23
for f in prompt comment; do grep -q "2 data or text files (602 lines)" "$SEEN/$f" || fail "a later round forgot the unread files ($f)"; done
ok "a later round without data still names the files no round has read"
# A round of code and data: a major on a line of the named data file is inside the round.
echo "ROUND_CODE" >> "$WORK/skel/FILE.txt"; printf 'DATA_MARKER3\n%.0s' $(seq 301) > "$WORK/skel/site/data/more.csv"
G -C "$WORK/skel" commit -qam "both"; git -C "$WORK/skel" rev-parse HEAD > "$WORK/head"
sed -i.bak 's/^VERDICT: .*/$ sed -n 5p site\/data\/more.csv\nVERDICT: REQUEST CHANGES/; s/^FINDINGS:$/&\nmajor|wrong row|site\/data\/more.csv:5/' "$STUB/claude"
run_reviewer ok "$WORK/both.out" 23
grep -q "verdict: REQUEST CHANGES" "$WORK/both.out" || fail "a major on a named data file was dropped: $(tail -3 "$WORK/both.out")"
grep -E "SCOPE: dropped|follow-up filing failed|later-round scope:" "$WORK/both.out" && fail "a major on a named data file counted as outside the round"
ok "a major on a named data file counts"

echo "PASS: $PASS checks"

