#!/usr/bin/env bash
# Case CODE under a case path reaches the reviewer; case DATA still does not (ASK-6917).
#
# THE DEFECT. pr-review-agent.sh left the whole q-investigate/investigations/ tree out
# of pr.diff. A PR holding only case code (a case's method/*.py and tests/) was
# "nothing to review", got no kipi/reviewer-approved, and could not merge.
#
# WHAT RED LOOKS LIKE. On the old script both routes (the local git diff and the
# gh-diff awk filter) drop method/score.py and tests/test_score.py. After the fix
# both reach the diff, while evidence/*.json, notes/*.md, a CSV, a .json inside
# tests/ and a .py inside evidence/ stay out and are named in the excluded list.
#
# Drives only the classifier span of the real script: from the CASE_DATA_PATHS line
# through the end of filter_case_blocks(), evaluated in this shell. Fixtures live in
# a mktemp dir; nothing reads a live repo, PR or case.
# KIPI_TEST_SRC_DIR lets the mutant runner point the test at a mutated copy.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC_DIR="${KIPI_TEST_SRC_DIR:-$ROOT/q-system/.q-system/scripts}"
AGENT="$SRC_DIR/pr-review-agent.sh"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }
[ -f "$AGENT" ] || fail "pr-review-agent.sh missing at $AGENT"

WORK="$(mktemp -d)"
trap 'find "$WORK" -mindepth 1 -delete 2>/dev/null; rmdir "$WORK" 2>/dev/null' EXIT
unset KIPI_REVIEW_CASE_PATHS 2>/dev/null || true
G() { git -c user.email=t@t.t -c user.name=t "$@"; }

awk '/^CASE_DATA_PATHS=/ { on = 1 } on { print } on && /^filter_case_blocks\(\)/ { f = 1 }
     f && /^}/ { exit }' "$AGENT" > "$WORK/span.sh"
grep -q '^filter_case_blocks()' "$WORK/span.sh" || fail "classifier span not found in $AGENT"
# The span calls log_excluded_case_paths; its real body writes the run log, not tested here.
log_excluded_case_paths() { EXCLUDED_COUNT="$(wc -l < "$REVIEW_EXCLUDED_LIST" | tr -d ' ')"; }
# shellcheck disable=SC1090
. "$WORK/span.sh"

CASE=q-investigate/investigations/case-x
CODE=("$CASE/method/score.py" "$CASE/tests/test_score.py" "$CASE/method/lib/run.sh")
DATA=("$CASE/evidence/a.json" "$CASE/notes/day1.md" "$CASE/output/rows.csv"
      "$CASE/tests/fixture.json" "$CASE/evidence/dump.py" "$CASE/method.py")

REVIEW_ROOT="$WORK/repo"
git init -q "$REVIEW_ROOT"
echo base > "$REVIEW_ROOT/FILE.txt"
G -C "$REVIEW_ROOT" add -A; G -C "$REVIEW_ROOT" commit -q -m base
BASE="$(git -C "$REVIEW_ROOT" rev-parse HEAD)"
for f in "${CODE[@]}"; do mkdir -p "$REVIEW_ROOT/$(dirname "$f")"; echo "CODE_MARK $f" > "$REVIEW_ROOT/$f"; done
for f in "${DATA[@]}"; do mkdir -p "$REVIEW_ROOT/$(dirname "$f")"; echo "DATA_MARK $f" > "$REVIEW_ROOT/$f"; done
G -C "$REVIEW_ROOT" add -A; G -C "$REVIEW_ROOT" commit -q -m "case code and data"
HEAD="$(git -C "$REVIEW_ROOT" rev-parse HEAD)"

check_diff() {  # check_diff <route> <diff file> <names file>
  local route="$1" diff="$2" names="$3" f
  for f in "${CODE[@]}"; do
    grep -q "CODE_MARK $f" "$diff" || fail "$route: case code $f did not reach the diff"
  done
  grep -q "DATA_MARK" "$diff" && fail "$route: case data reached the diff: $(grep DATA_MARK "$diff" | head -3)"
  for f in "${DATA[@]}"; do
    grep -qxF "$f" "$names" || fail "$route: $f is not in the excluded list"
  done
  for f in "${CODE[@]}"; do
    grep -qxF "$f" "$names" && fail "$route: case code $f was listed as excluded data"
  done
  ok "$route: ${#CODE[@]} code files in, ${#DATA[@]} data files out and listed"
}

# --- local route: local_pr_diff + note_excluded_case_paths -----------------------
REVIEW_EXCLUDED_LIST="$WORK/local.names"; : > "$REVIEW_EXCLUDED_LIST"
note_excluded_case_paths "$BASE" "$HEAD"
local_pr_diff "$BASE" "$HEAD" > "$WORK/local.diff" || fail "local_pr_diff failed"
check_diff "local diff" "$WORK/local.diff" "$REVIEW_EXCLUDED_LIST"
local_pr_diff "$BASE" "$HEAD" --name-only > "$WORK/local.files" || fail "local_pr_diff --name-only failed"
for f in "${CODE[@]}"; do grep -qxF "$f" "$WORK/local.files" || fail "local files: $f missing"; done
grep -q "evidence\|notes/\|output/\|fixture.json\|/method.py" "$WORK/local.files" && fail "local files: data path listed"
ok "local --name-only lists the code and no data"
stat_line="$(local_pr_diff "$BASE" "$HEAD" --shortstat)"
[ "$(printf '%s\n' "$stat_line" | wc -l | tr -d ' ')" = 1 ] || fail "shortstat is not one line: $stat_line"
case "$stat_line" in *" ${#CODE[@]} files changed"*) ;; *) fail "shortstat counts data or misses code: $stat_line" ;; esac
ok "local --shortstat is one summary over the code only: $stat_line"

# --- gh route: filter_case_blocks over a full diff --------------------------------
REVIEW_EXCLUDED_LIST="$WORK/gh.names"; : > "$REVIEW_EXCLUDED_LIST"
git -C "$REVIEW_ROOT" diff "$BASE" "$HEAD" | filter_case_blocks > "$WORK/gh.diff"
check_diff "gh filter" "$WORK/gh.diff" "$REVIEW_EXCLUDED_LIST"

# A rename between data and code drops the block either way (fails toward leaving out).
REVIEW_EXCLUDED_LIST="$WORK/rn.names"; : > "$REVIEW_EXCLUDED_LIST"
cat > "$WORK/rename.diff" <<EOF
diff --git a/$CASE/evidence/x.json b/$CASE/method/x.py
+DATA_MARK_RENAME_IN
diff --git a/$CASE/method/y.py b/$CASE/evidence/y.json
+DATA_MARK_RENAME_OUT
EOF
filter_case_blocks < "$WORK/rename.diff" > "$WORK/rn.out"
grep -q DATA_MARK "$WORK/rn.out" && fail "gh filter: a rename touching case data kept its block"
ok "gh filter: a rename with a data side on either end is dropped"

echo "PASS: $PASS checks"
