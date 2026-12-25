#!/usr/bin/env bash
# ASK-1846: automerge_arm keeps a PR's merge parent. A PR whose head holds a merge commit
# with a parent outside the base branch (PR #372, the ASK-537 ours-merge) was squash-armed,
# the second parent was dropped, and the branch's 27 commits read unmerged again.
#
# Driven against the REAL pr-verdict-lib.sh, copied beside a stub spec-merge-gate.py (exit 0)
# so only the arm path runs, with a logging fake gh. Nothing calls GitHub.
# CONTROL FIRST: an ordinary PR still arms --squash, so a --merge cannot come from an arm
# that always says --merge.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
LIB="$ROOT/q-system/.q-system/scripts/pr-verdict-lib.sh"

PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

[ -f "$LIB" ] || fail "pr-verdict-lib.sh does not exist at $LIB"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/bin" "$WORK/lib" "$WORK/repo"
cp "$LIB" "$WORK/lib/pr-verdict-lib.sh"
cp "$(dirname "$LIB")/repo-slug-lib.sh" "$WORK/lib/"
printf 'import sys\nsys.exit(0)\n' > "$WORK/lib/spec-merge-gate.py"

# FAKE_MERGES: what the commits call prints after gh's --jq, one "<merge> <parent>" per line.
# FAKE_STATUS_DIR/<sha>: the compare status of base...<sha>. FAKE_COMMITS_RC: the commits call's rc.
cat > "$WORK/bin/gh" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_GHLOG"
case "$*" in
  "pr view "*"mergeMethod"*) [ "${FAKE_MM_RC:-0}" = "0" ] || exit "$FAKE_MM_RC"; tr a-z A-Z < "$FAKE_ARMED" ;;
  "pr view "*"autoMergeRequest"*) [ -s "$FAKE_ARMED" ] && echo true || echo false ;;
  "pr view "*"baseRefName"*) echo main ;;
  "api repos/{owner}/{repo}/pulls/"*"/commits"*)
    [ "${FAKE_COMMITS_RC:-0}" = "0" ] || exit "$FAKE_COMMITS_RC"
    cat "$FAKE_MERGES" ;;
  "api repos/{owner}/{repo}/compare/main..."*)
    sha="${2##*...}"; cat "$FAKE_STATUS_DIR/$sha" 2>/dev/null || exit 1 ;;
  "pr merge --disable-auto"*) : > "$FAKE_ARMED" ;;
  "pr merge --auto --"*) m="${4#--}"; printf '%s' "$m" > "$FAKE_ARMED" ;;
esac
exit 0
EOF
chmod +x "$WORK/bin/gh"
export FAKE_GHLOG="$WORK/gh.log" FAKE_MERGES="$WORK/merges" FAKE_STATUS_DIR="$WORK/status"
export FAKE_ARMED="$WORK/armed"   # empty = not armed; else the armed method (squash|merge)
: > "$FAKE_ARMED"
mkdir -p "$FAKE_STATUS_DIR"

arm() {  # arm -> "STATE|METHOD"; the pr merge call lands in FAKE_GHLOG
  ( PATH="$WORK/bin:$PATH"; . "$WORK/lib/pr-verdict-lib.sh"
    automerge_arm 9 "$WORK/repo" /dev/null
    printf '%s|%s' "$AUTOMERGE_ARM_STATE" "${AUTOMERGE_ARM_METHOD:-}" )
}
merge_call() { grep '^pr merge' "$FAKE_GHLOG" | tail -1; }

# 1. CONTROL: no merge commit on the PR -> --squash, exactly as before.
: > "$FAKE_GHLOG"; : > "$FAKE_MERGES"; : > "$FAKE_ARMED"
GOT="$(arm)"
[ "${GOT%%|*}" = "armed" ] || fail "an ordinary PR was not armed: $GOT"
[ "$(merge_call)" = "pr merge --auto --squash 9" ] || fail "an ordinary PR armed '$(merge_call)', want --squash"
ok "an ordinary PR arms --auto --squash"

# 2. A merge of main into the branch (parent IS in main) -> still --squash. This is the
# common case (a branch catching up), and a squash loses nothing there.
: > "$FAKE_GHLOG"; : > "$FAKE_ARMED"; echo "m1 p-in-main" > "$FAKE_MERGES"; echo behind > "$FAKE_STATUS_DIR/p-in-main"
GOT="$(arm)"
[ "$(merge_call)" = "pr merge --auto --squash 9" ] || fail "a merge-from-main PR armed '$(merge_call)', want --squash"
ok "a merge commit whose parent is already in main still arms --squash"

# 3. THE CASE: a merge commit whose parent is outside main -> --merge, so the parent survives.
: > "$FAKE_GHLOG"; : > "$FAKE_ARMED"; printf 'm1 p-in-main\nm2 p-outside\n' > "$FAKE_MERGES"
echo diverged > "$FAKE_STATUS_DIR/p-outside"
GOT="$(arm)"
[ "$(merge_call)" = "pr merge --auto --merge 9" ] || fail "a PR carrying an outside merge parent armed '$(merge_call)', want --merge"
[ "$GOT" = "armed|merge" ] || fail "state/method after a merge arm: '$GOT', want armed|merge"
ok "a merge commit whose parent is outside main arms --merge"

# 4. Could not tell (the commits call fails) -> today's --squash, not a stalled PR.
: > "$FAKE_GHLOG"; : > "$FAKE_ARMED"; export FAKE_COMMITS_RC=1
GOT="$(arm)"
unset FAKE_COMMITS_RC
[ "$(merge_call)" = "pr merge --auto --squash 9" ] || fail "an unreadable commit list armed '$(merge_call)', want --squash"
ok "an unreadable commit list falls back to --squash"

# 5. PR #1123 round 1: armed as squash BEFORE the outside merge parent was pushed -> the
# squash arm is taken off and set again as --merge.
: > "$FAKE_GHLOG"; printf squash > "$FAKE_ARMED"; printf 'm2 p-outside\n' > "$FAKE_MERGES"
GOT="$(arm)"
grep -q '^pr merge --disable-auto' "$FAKE_GHLOG" || fail "a squash arm over an outside merge parent was not taken off: $(cat "$FAKE_GHLOG")"
[ "$(merge_call)" = "pr merge --auto --merge 9" ] || fail "re-arm after disarm was '$(merge_call)', want --merge"
[ "$(cat "$FAKE_ARMED")" = "merge" ] || fail "the PR ends armed as '$(cat "$FAKE_ARMED")', want merge"
ok "an existing squash arm over an outside merge parent is re-set as --merge"

# 6. Armed as squash with NO outside parent -> left alone, no disarm, no new arm.
: > "$FAKE_GHLOG"; printf squash > "$FAKE_ARMED"; : > "$FAKE_MERGES"
GOT="$(arm)"
[ "${GOT%%|*}" = "armed" ] || fail "an armed ordinary PR read as '$GOT'"
grep -q '^pr merge' "$FAKE_GHLOG" && fail "an armed ordinary PR got a merge write: $(cat "$FAKE_GHLOG")"
ok "an armed ordinary PR is left alone"

# 7. PR #1123 round 2: the merge method cannot be read -> could not tell, the arm stays.
: > "$FAKE_GHLOG"; printf merge > "$FAKE_ARMED"; printf 'm2 p-outside\n' > "$FAKE_MERGES"
export FAKE_MM_RC=1
GOT="$(arm)"
unset FAKE_MM_RC
grep -q '^pr merge' "$FAKE_GHLOG" && fail "an unreadable merge method took the arm off or re-armed: $(cat "$FAKE_GHLOG")"
[ "${GOT%%|*}" = "armed" ] || fail "an unreadable merge method read as '$GOT', want armed (left alone)"
ok "an unreadable merge method leaves the existing arm alone"

echo "test-automerge-merge-parent: $PASS passed"
