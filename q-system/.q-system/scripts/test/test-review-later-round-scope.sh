#!/usr/bin/env bash
# ASK-6756: a later review round's findings are held to the delta and to closure IN CODE.
# Pairs with later_round_drop_rows / later_round_drop_apply / verdict_after_drops in
# pr-verdict-lib.sh and the SCOPE block in pr-review-agent.sh.
#
# WHY. The ASK-6627 replay (rca-ask6627-prs-never-converge-2026-12-09.md, addendum
# 2026-12-10) showed the prompt cannot hold "delta only" and "never reopen a closed
# finding" steady: 22% of later-round findings sat outside the delta. Those two rules have
# a fixed answer, so the parser applies them before the verdict is derived.
#
# Red first: point at the lib before the change.
#   KIPI_TEST_LIB_REF=origin/main bash test-review-later-round-scope.sh
# Mutant: KIPI_TEST_MUTANT=nodrop makes later_round_drop_apply keep every row; it must go red.
#
# Isolation: every file is a fixture in a mktemp dir. No PR, no model, no live review dir.
set -uo pipefail
# This file holds the filter of ASK-6756 alone. The end line on top of it (ASK-3829 S3) has its
# cases in test-findings-block-reader.sh, so its off switch is proven here on every case.
export KIPI_REVIEW_END_LINE=0
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"
REF="${KIPI_TEST_LIB_REF:-}"
fail() { echo "FAIL: $1" >&2; exit 1; }
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
# The lib finds the shared filter at ../../../plugins/prd-os/scripts/review_discipline.py
# (ASK-6627: one implementation for the three reviewers), so the copy keeps that layout.
LIBDIR="$W/q-system/.q-system/scripts"
mkdir -p "$LIBDIR" "$W/plugins/prd-os/scripts"
cp "$SCRIPT_DIR/../../../../plugins/prd-os/scripts/review_discipline.py" "$W/plugins/prd-os/scripts/review_discipline.py"
if [ -n "$REF" ]; then
  git -C "$ROOT" show "$REF:q-system/.q-system/scripts/pr-verdict-lib.sh" > "$LIBDIR/lib.sh" || fail "no lib at $REF"
else
  cp "$SCRIPT_DIR/../pr-verdict-lib.sh" "$LIBDIR/lib.sh"
fi
cp "$SCRIPT_DIR/../repo-slug-lib.sh" "$LIBDIR/repo-slug-lib.sh"
if [ "${KIPI_TEST_MUTANT:-}" = "nodrop" ]; then
  # Remove the drop: the rows function answers nothing, so every row is kept.
  python3 - "$LIBDIR/lib.sh" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
s = s.replace('  drops="$(later_round_drop_rows "$@")"', '  drops=""', 1)
open(p, "w").write(s)
PY
fi
# shellcheck disable=SC1090
. "$LIBDIR/lib.sh"
type later_round_drop_apply >/dev/null 2>&1 || fail "later_round_drop_apply is not defined in the lib under test"
type verdict_after_drops >/dev/null 2>&1 || fail "verdict_after_drops is not defined in the lib under test"

# Round 1 raised three findings. Round 2 re-raised only the symlink one, so the
# timeout one and the docstring one were closed by round 2's reviewer.
cat > "$W/r1.md" <<'EOF'
FINDINGS:
major|the guard skips a symlink and reports success|q-system/a.sh:40
major|archived passes no timeout so a hook that never answers hangs the sweep|q-system/b.sh:108
minor|the docstring claims two mutants but the test ships only one|q-system/t.sh:294
END FINDINGS
EOF
cat > "$W/r2.md" <<'EOF'
FINDINGS:
major|the guard still skips a symlink and reports success|q-system/a.sh:41
END FINDINGS
EOF
# The delta since round 2: one hunk in a.sh (lines 10..14) and one in c.sh (lines 1..3).
cat > "$W/delta.diff" <<'EOF'
diff --git a/q-system/a.sh b/q-system/a.sh
--- a/q-system/a.sh
+++ b/q-system/a.sh
@@ -10,4 +10,5 @@ fn() {
 ctx
+added
 ctx
 ctx
 ctx
diff --git a/q-system/c.sh b/q-system/c.sh
new file mode 100644
--- /dev/null
+++ b/q-system/c.sh
@@ -0,0 +1,3 @@
+one
+two
+three
EOF
# Round 3, the review under test.
cat > "$W/r3.md" <<'EOF'
## VERDICT: REQUEST CHANGES

FINDINGS:
major|a new defect on a delta line drops the exit code|q-system/a.sh:12
major|the guard skips a symlink and still reports success|q-system/a.sh:44
major|archived passes no timeout, so a hook that never answers hangs the whole sweep|q-system/b.sh:110
major|an old function far from the delta has an off-by-one|q-system/z.sh:900
minor|the new file names the wrong ticket|`./q-system/c.sh:2`|nonblocking
nit|the docstring claims two mutants while the test ships only one|q-system/t.sh:306
END FINDINGS
EOF

# Negative self-test first: the clean rows must be KEPT, or a drop-everything lib passes.
cp "$W/r3.md" "$W/w.md"
n="$(later_round_drop_apply "$W/w.md" "$W/delta.diff" "$W/r1.md" "$W/r2.md" 2>/dev/null)"
grep -q '^major|a new defect on a delta line drops the exit code|q-system/a.sh:12$' "$W/w.md" || fail "a finding on a delta line was dropped"
grep -q '^minor|the new file names the wrong ticket|`./q-system/c.sh:2`|nonblocking$' "$W/w.md" || fail "a finding on a new file's line was dropped (backtick, ./, nonblocking shapes)"
grep -q '^major|the guard skips a symlink and still reports success|q-system/a.sh:44$' "$W/w.md" \
  || fail "a STILL LIVE re-raise of the last round's open finding was dropped (outside the delta by definition)"
echo "  ok: delta-line rows and the STILL LIVE re-raise are kept"

# Rule 1, closure: the timeout major and the docstring nit were closed by round 2.
! grep -q '^major|archived passes no timeout' "$W/w.md" || fail "a finding round 2 closed was reopened in round 3 and kept"
! grep -q '^nit|the docstring claims two mutants' "$W/w.md" || fail "a reworded closed nit was kept"
grep -q 'dropped (reopens a finding an earlier round closed): major|archived passes no timeout' "$W/w.md" \
  || fail "the closure drop is not printed in the review"
echo "  ok: reworded reopenings of closed findings are dropped and printed"

# Rule 2, delta scope: the z.sh row cites no delta line and matches nothing open.
! grep -q '^major|an old function far from the delta' "$W/w.md" || fail "a finding outside the delta hunks was kept"
grep -q 'dropped (cites no line of the delta): major|an old function far from the delta' "$W/w.md" \
  || fail "the scope drop is not printed in the review"
[ "$n" = "3" ] || fail "expected 3 drops, got '$n'"
echo "  ok: an out-of-delta row is dropped and printed; 3 drops counted"

# The verdict: the block now holds one blocking major, so REQUEST CHANGES stays.
[ "$(verdict_from_findings "$W/w.md")" = "REQUEST CHANGES" ] || fail "the derived verdict after the drop is wrong"
# A review whose only majors were dropped derives APPROVE WITH NITS, and the stated
# REQUEST CHANGES must not veto that (the drop would change nothing otherwise).
cat > "$W/r4.md" <<'EOF'
## VERDICT: REQUEST CHANGES

FINDINGS:
major|an old function far from the delta has an off-by-one|q-system/z.sh:900
minor|a new defect on a delta line logs the wrong name|q-system/a.sh:11
END FINDINGS
EOF
b4="$(verdict_from_findings "$W/r4.md")"
n4="$(later_round_drop_apply "$W/r4.md" "$W/delta.diff" "$W/r1.md" "$W/r2.md" 2>/dev/null)"
d4="$(verdict_from_findings "$W/r4.md")"
[ "$d4" = "APPROVE WITH NITS" ] || fail "after dropping the only major the derived verdict is '$d4'"
[ "$(verdict_after_drops "REQUEST CHANGES" "$d4" "$n4" "$b4")" = "APPROVE WITH NITS" ] || fail "the stated verdict vetoed the drop"
[ "$(verdict_after_drops "REQUEST CHANGES" "APPROVE" "0" "APPROVE")" = "REQUEST CHANGES" ] || fail "with no drop the harsher verdict must still win (ASK-312)"
# PR #1079 review, major 2: a stated verdict HARSHER than its own pre-drop rows had a reason
# outside them, so dropping an unrelated nit must not turn it into an approval.
[ "$(verdict_after_drops "REQUEST CHANGES" "APPROVE" "1" "APPROVE WITH NITS")" = "REQUEST CHANGES" ] \
  || fail "dropping a nit turned a stated REQUEST CHANGES the rows did not explain into an approval"
echo "  ok: the verdict follows the block only when the rows explained the stated verdict"

# PR #1079 review, major 1 and 3, minor 4: the drop fails toward keeping.
cat > "$W/r5.md" <<'EOF'
FINDINGS:
blocker|an old path far from the delta deletes user data|q-system/z.sh:5
major|completely different words about the same open file|q-system/a.sh:300
minor|the new file has no header|q-system/c.sh
END FINDINGS
EOF
chmod 644 "$W/r5.md"; cp "$W/r5.md" "$W/r5.orig"
echo "major|an old function far from the delta has an off-by-one|q-system/z.sh:900" > "$W/extra"
awk 'NR==FNR{x=$0;next} /^END FINDINGS/{print x} {print}' "$W/extra" "$W/r5.orig" > "$W/r5.md"
[ "$(later_round_drop_apply "$W/r5.md" "$W/delta.diff" "$W/r1.md" "$W/r2.md" 2>/dev/null)" = "1" ] || fail "expected exactly the z.sh major dropped from r5"
grep -q '^blocker|an old path far from the delta' "$W/r5.md" || fail "a blocker was dropped"
grep -q '^major|completely different words about the same open file' "$W/r5.md" || fail "a row on a file with an open finding was dropped"
grep -q '^minor|the new file has no header|q-system/c.sh$' "$W/r5.md" || fail "a bare-file row on a delta file was dropped"
[ "$(ls -l "$W/r5.md" | cut -c1-10)" = "-rw-r--r--" ] || fail "the rewrite changed the review file's mode"
echo "  ok: blockers, rows on a still-open file and bare delta files are kept; the mode is kept"

# PR #1079 round 2, minor 3: a bare-file row on a file the delta only deletes from, or
# deletes, cites the delta too.
cat > "$W/del.diff" <<'EOF'
diff --git a/q-system/d.sh b/q-system/d.sh
--- a/q-system/d.sh
+++ b/q-system/d.sh
@@ -5,2 +4,0 @@ fn() {
-gone
-gone2
diff --git a/q-system/e.sh b/q-system/e.sh
deleted file mode 100644
--- a/q-system/e.sh
+++ /dev/null
@@ -1,1 +0,0 @@
-x
EOF
printf 'FINDINGS:\nminor|removing the guard leaves the caller unchecked|q-system/d.sh\nminor|deleting the helper strands its one caller|q-system/e.sh\nEND FINDINGS\n' > "$W/r6.md"
[ "$(later_round_drop_apply "$W/r6.md" "$W/del.diff" "$W/r1.md" "$W/r2.md" 2>/dev/null)" = "0" ] || fail "a bare-file row on a delete-only or deleted file was dropped"
echo "  ok: bare-file rows on delete-only and deleted files are kept"

# Round 1 and a full later round: no earlier file drops nothing; no diff skips rule 2.
cp "$W/r3.md" "$W/w1.md"
[ "$(later_round_drop_apply "$W/w1.md" "" 2>/dev/null)" = "0" ] || fail "round 1 dropped a row"
cmp -s "$W/w1.md" "$W/r3.md" || fail "round 1 rewrote the review"
cp "$W/r3.md" "$W/wf.md"
[ "$(later_round_drop_apply "$W/wf.md" "" "$W/r1.md" "$W/r2.md" 2>/dev/null)" = "2" ] || fail "a full later round should drop only the 2 reopenings"
grep -q '^major|an old function far from the delta' "$W/wf.md" || fail "a full round applied the delta rule"
# An unreadable diff never empties the block.
cp "$W/r3.md" "$W/wu.md"
[ "$(later_round_drop_apply "$W/wu.md" "$W/missing.diff" "$W/r1.md" "$W/r2.md" 2>/dev/null)" = "2" ] || fail "an unreadable delta diff dropped rows for scope"
echo "  ok: round 1 untouched; a full round and an unreadable diff skip the delta rule"

# Wiring: the agent applies the drop BEFORE it derives the verdict, and the verdict uses it.
A="$SCRIPT_DIR/../pr-review-agent.sh"
if [ -z "$REF" ]; then
  la="$(grep -n 'later_round_drop_apply "\$REVIEW"' "$A" | head -1 | cut -d: -f1)"
  lv="$(grep -n '^DERIVED_VERDICT="\$(verdict_from_findings' "$A" | head -1 | cut -d: -f1)"
  [ -n "$la" ] && [ -n "$lv" ] && [ "$la" -lt "$lv" ] || fail "pr-review-agent.sh does not apply the drop before deriving the verdict"
  # The WHOLE guarded line (PR #1079 round 3 minor): a grep for the call alone stayed green
  # with the guard inverted to `&&`, which makes the drop never move the verdict.
  grep -qxF '  [ "$SCOPE_DROPS" = "0" ] || VERDICT="$(verdict_after_drops "$STATED_VERDICT" "$DERIVED_VERDICT" "$SCOPE_DROPS" "$DERIVED_BEFORE_DROPS")"' "$A" \
    || fail "pr-review-agent.sh does not run verdict_after_drops, guarded by a nonzero drop count, with the pre-drop verdict"
  # PR #1079 round 2, minor 2: the pre-drop verdict must be read BEFORE the drop rewrites the block.
  lb="$(grep -n '^DERIVED_BEFORE_DROPS="\$(verdict_from_findings' "$A" | head -1 | cut -d: -f1)"
  [ -n "$lb" ] && [ "$lb" -lt "$la" ] || fail "pr-review-agent.sh reads the pre-drop verdict after the drop"
  echo "  ok: the agent reads the pre-drop verdict, drops, then derives, and passes both"
fi
echo "PASS: test-review-later-round-scope"
