#!/usr/bin/env bash
# Pairs with recut_diverged_tree() and position_tree_on_pr_head() in
# linear-worker.sh, and with worktree-reaper.py --salvage-only (ASK-7759 wave 4).
#
# THE SCAR, measured 2026-12-22: a Chief ticket's worker tree was skipped on
# every dispatcher tick with "the tree holds 2 commit(s) that exist nowhere
# else". The tree had been re-cut from a newer main and held 2 runner commits;
# the PR head held 4 other commits on an older main. Neither contained the
# other, so position_tree_on_pr_head refused, and nothing took that state.
#
# THE SHAPE IS THE REAL ONE: a bare origin, a clone whose worker tree is a
# `git worktree` on sana/ask-NNN, the PR branch pushed from an older main, main
# moved on, the tree re-cut from the new main with 2 commits of its own, and a
# tracked runner sentinel the dispatch clear deleted (" D .sana-blocked-capability").
#
# THE FUNCTIONS ARE LIFTED FROM THE WORKER, never retyped here, and a self-test
# proves the lift is not empty.
#
# NO INSTANCE IS NAMED HERE: this file ships to every instance.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKER="${WORKER_UNDER_TEST:-$HERE/../linear-worker.sh}"
REAPER="$HERE/../worktree-reaper.py"
[ -f "$WORKER" ] || { echo "FATAL: no linear-worker.sh at $WORKER" >&2; exit 1; }

PASS=0; FAIL=0
ok()  { echo "  PASS: $*"; PASS=$((PASS+1)); }
bad() { echo "  FAIL: $*"; FAIL=$((FAIL+1)); }

WORK="$(mktemp -d)" || { echo "FATAL: mktemp failed" >&2; exit 1; }
case "$WORK" in
  /tmp/*|/private/tmp/*|/var/folders/*|/private/var/folders/*) : ;;
  *) echo "FATAL: mktemp returned an unexpected path: '$WORK'" >&2; exit 1 ;;
esac
WORK="$(cd "$WORK" && pwd -P)" || exit 1
cleanup() {
  case "${WORK:-}" in
    /tmp/*|/private/tmp/*|/var/folders/*|/private/var/folders/*) [ -d "$WORK" ] && /bin/rm -rf -- "$WORK" ;;
    *) echo "cleanup refused: WORK is not a temp dir ('${WORK:-unset}')" >&2 ;;
  esac
}
trap cleanup EXIT

g() { git -c user.email=t@t -c user.name=t -c commit.gpgsign=false "$@"; }

extract_fn() {  # extract_fn <name> <file>
  awk -v fn="$1" 'index($0, fn "() {") == 1 { p = 1 } p { print } p && $0 == "}" { exit }' "$2"
}
SRC="$(sed -n '/^RUNNER_DISPATCH_CLEARED=(/,/^unset _s$/p' "$WORKER")
$(extract_fn tree_holds_pr_head "$WORKER")
$(extract_fn position_tree_on_pr_head "$WORKER")
$(extract_fn recut_diverged_tree "$WORKER")
$(extract_fn salvage_brief "$WORKER")"
for fn in tree_holds_pr_head position_tree_on_pr_head recut_diverged_tree salvage_brief; do
  if printf '%s\n' "$SRC" | grep -q "^$fn() {"; then
    ok "self-test: $fn was lifted from the worker"
  else
    bad "self-test: $fn was lifted from the worker" "not found in $WORKER; the cases below would be vacuous"
  fi
done
if printf '%s\n' "$SRC" | grep -q "RUNNER_SENTINEL_EXCLUDES+="; then
  ok "self-test: the sentinel list was lifted from the worker"
else
  bad "self-test: the sentinel list was lifted from the worker" "RUNNER_SENTINEL_EXCLUDES block not found"
fi
# The call site is inside the worker's main loop, which cannot be lifted: pin it.
if grep -A3 -F 'if position_tree_on_pr_head "$TREE" "$BRANCH"; then' "$WORKER" \
     | grep -A1 -F 'elif recut_diverged_tree "$TREE" "$BRANCH"; then' | grep -qF 'say "$ISSUE: $RECUT_NOTE"'; then
  ok "wiring: the worker's position step falls through to recut_diverged_tree"
else
  bad "wiring: the worker's position step falls through to recut_diverged_tree" "call site not found in $WORKER"
fi
# The brief the builder reads, and the dry run, carry salvage_brief (wave 5): pin both.
grep -qF 'SALVAGED="$(salvage_brief "$TREE" "$BRANCH")"' "$WORKER" \
  && grep -qF 'working Linear issue $ISSUE.$REWORK${SALVAGED:+' "$WORKER" \
  && ok "wiring: the builder's PROMPT carries salvage_brief's paragraph" \
  || bad "wiring: the builder's PROMPT carries salvage_brief's paragraph" "not found in $WORKER"
grep -qF '[ -z "$_dry_salv" ] || say "[dry] brief $ISSUE: ' "$WORKER" && ok "wiring: a dry run says the brief's saved-work line" \
  || bad "wiring: a dry run says the brief's saved-work line" "not found in $WORKER"
LOG="$WORK/worker.log"; : > "$LOG"
DEFAULT_BRANCH=main
SCRIPT_DIR="$(cd "$(dirname "$REAPER")" && pwd)"
POSITION_REFUSAL=""; RECUT_NOTE=""
eval "$SRC"

# The reaper's bundles go to a fallback dir in this temp tree, never to Storage.
mkdir -p "$WORK/salvage"
printf '{"salvage_dir": "%s", "salvage_fallback_dir": "%s"}\n' "$WORK/no-such-volume" "$WORK/salvage" > "$WORK/reaper.json"
export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"

# build <name>: origin, clone, PR branch from an old main, main moved, worker tree.
build() {
  local d="$WORK/$1"
  mkdir -p "$d"
  g init -q --bare -b main "$d/origin.git"
  g clone -q "$d/origin.git" "$d/repo" 2>/dev/null
  printf 'base\n' > "$d/repo/app.py"
  printf 'refused\n' > "$d/repo/.sana-blocked-capability"   # tracked, as the repo once did
  g -C "$d/repo" add -A && g -C "$d/repo" commit -qm base && g -C "$d/repo" push -q origin main
  g -C "$d/repo" checkout -qb sana/ask-9001
  for i in 1 2 3 4; do printf 'pr %s\n' "$i" >> "$d/repo/app.py"; g -C "$d/repo" commit -qam "pr $i"; done
  g -C "$d/repo" push -q origin sana/ask-9001
  g -C "$d/repo" checkout -q main
  printf 'main moved\n' > "$d/repo/other.py"
  g -C "$d/repo" add -A && g -C "$d/repo" commit -qm "main moves" && g -C "$d/repo" push -q origin main
  g -C "$d/repo" branch -qD sana/ask-9001
  g -C "$d/repo" fetch -q origin
  echo "$d"
}

# --- 1. the diverged tree: saved to a verified bundle, then re-cut -----------
D="$(build one)"
TREE="$D/tree"
g -C "$D/repo" worktree add -q -b sana/ask-9001 "$TREE" origin/main 2>/dev/null
for i in 1 2; do printf 'runner %s\n' "$i" > "$TREE/runner$i.py"; g -C "$TREE" add -A; g -C "$TREE" commit -qm "runner $i"; done
rm "$TREE/.sana-blocked-capability"   # the dispatch clear deletes the tracked sentinel
OWN="$(g -C "$TREE" rev-parse HEAD)"
PR_HEAD="$(g -C "$TREE" rev-parse origin/sana/ask-9001)"
if position_tree_on_pr_head "$TREE" sana/ask-9001; then
  bad "control: the diverged tree is refused by position_tree_on_pr_head" "it moved; the fixture is not the scar"
else
  case "$POSITION_REFUSAL" in
    *"2 commit(s) that exist nowhere else"*) ok "control: refused with the live line: $POSITION_REFUSAL" ;;
    *) bad "control: refused with the live line" "got: $POSITION_REFUSAL" ;;
  esac
fi
if recut_diverged_tree "$TREE" sana/ask-9001; then
  ok "recut_diverged_tree returns 0 on a diverged tree"
else
  bad "recut_diverged_tree returns 0 on a diverged tree" "refusal: $POSITION_REFUSAL; log: $(tail -3 "$LOG")"
fi
[ "$(g -C "$TREE" rev-parse HEAD)" = "$PR_HEAD" ] && ok "the tree now stands on the PR head" \
  || bad "the tree now stands on the PR head" "HEAD $(g -C "$TREE" rev-parse HEAD), PR $PR_HEAD"
BUNDLE="$(ls "$WORK/salvage"/*.bundle 2>/dev/null | head -1)"
case "$RECUT_NOTE" in
  *"$BUNDLE"*"re-cut from origin/sana/ask-9001"*) [ -n "$BUNDLE" ] && ok "the line names the bundle: $RECUT_NOTE" \
      || bad "the line names the bundle" "no bundle file" ;;
  *) bad "the line names the bundle and the re-cut" "got: $RECUT_NOTE" ;;
esac
# No work is lost: the bundle verifies and restores both runner commits.
if [ -n "$BUNDLE" ] && g -C "$D/repo" bundle verify "$BUNDLE" >/dev/null 2>&1; then
  # A bundle cut --not --remotes needs origin's history, so restore into a fresh clone.
  g clone -q "$D/origin.git" "$WORK/restore" 2>/dev/null \
    && g -C "$WORK/restore" fetch -q "$BUNDLE" 'refs/kipi-salvage/*:refs/kipi-salvage/*' 2>/dev/null
  got="$(g -C "$WORK/restore" log --format=%s refs/kipi-salvage/ 2>/dev/null; g -C "$WORK/restore" for-each-ref --format='%(objectname)' refs/kipi-salvage/)"
  restored="$(g -C "$WORK/restore" for-each-ref --format='%(objectname)' refs/kipi-salvage/ | head -1)"
  if [ -n "$restored" ] && g -C "$WORK/restore" merge-base --is-ancestor "$OWN" "$restored" 2>/dev/null; then
    ok "the bundle verifies and a fresh clone restores the tree's own commits from it"
  else
    bad "the bundle restores the tree's own commits" "restored ref '$restored' does not contain $OWN ($got)"
  fi
else
  bad "the bundle verifies" "no bundle, or git bundle verify failed: $BUNDLE"
fi
grep -q '"by": "linear-worker.sh re-cut"' "$WORK/salvage/salvage.jsonl" 2>/dev/null \
  && ok "the salvage is in the reaper's own salvage log" || bad "the salvage is in the reaper's own salvage log" "$(cat "$WORK/salvage/salvage.jsonl" 2>/dev/null)"
# Mutant wr03: the row said removed true. The re-cut keeps the tree, and a reader of
# the log (the nightly reaper, an operator) must not think the tree is gone.
grep '"by": "linear-worker.sh re-cut"' "$WORK/salvage/salvage.jsonl" 2>/dev/null | grep -qF '"removed": false' \
  && ok "the re-cut's salvage row says the tree was not removed" \
  || bad "the re-cut's salvage row says the tree was not removed" "$(cat "$WORK/salvage/salvage.jsonl" 2>/dev/null)"

# --- 1b. the next round's brief names the saved work (wave 5) ----------------
# ASK-7576's next round rebuilt from the PR head with no word of the saved commits.
# Another tree's salvage row, written first, with a real bundle file: the brief must
# take the bundle of ITS ref, not the first row that has one.
printf 'x\n' > "$WORK/salvage/other.bundle"
{ printf '{"ref": "refs/kipi-salvage/other-00000000-20261201T000000", "bundle": "%s"}\n' "$WORK/salvage/other.bundle"
  cat "$WORK/salvage/salvage.jsonl"; } > "$WORK/salvage/s.tmp" && mv "$WORK/salvage/s.tmp" "$WORK/salvage/salvage.jsonl"
SB="$(salvage_brief "$TREE" sana/ask-9001)"
case "$SB" in *other.bundle*) bad "the brief names another tree's bundle" "got: $SB" ;;
  *) ok "the brief takes the bundle of its own ref, not another row's" ;; esac
SREF="$(g -C "$TREE" for-each-ref --format='%(refname)' 'refs/kipi-salvage/' | head -1)"
case "$SB" in
  *"SAVED WORK FROM AN EARLIER ROUND"*"$SREF"*"bundle $BUNDLE"*"do not rebuild it blind"*)
    [ -n "$SREF" ] && [ -n "$BUNDLE" ] && ok "the brief names the saved ref and its bundle" \
      || bad "the brief names the saved ref and its bundle" "no ref or bundle in the fixture" ;;
  *) bad "the brief names the saved ref and its bundle" "got: $SB" ;;
esac
SHA="$(g -C "$TREE" rev-parse "$SREF")"
case "$SB" in *"commit ${SHA:0:8}"*"log --oneline origin/sana/ask-9001..$SREF"*) ok "the brief gives the command that shows the saved commits" ;;
  *) bad "the brief gives the command that shows the saved commits" "got: $SB" ;; esac
[ -z "$(salvage_brief "$D/repo" sana/ask-9001)" ] && ok "a tree with no saved ref gets no paragraph" \
  || bad "a tree with no saved ref gets no paragraph" "got: $(salvage_brief "$D/repo" sana/ask-9001)"
g -C "$TREE" push -q origin "$SREF:refs/heads/landed" 2>/dev/null && g -C "$TREE" fetch -q origin
[ -z "$(salvage_brief "$TREE" landed)" ] && ok "once the branch holds the saved commit, the paragraph is gone" \
  || bad "once the branch holds the saved commit, the paragraph is gone" "got: $(salvage_brief "$TREE" landed)"

# --- 2. no verified bundle, no re-cut ----------------------------------------
D2="$(build two)"
TREE2="$D2/tree"
g -C "$D2/repo" worktree add -q -b sana/ask-9001 "$TREE2" origin/main 2>/dev/null
printf 'runner\n' > "$TREE2/r.py"; g -C "$TREE2" add -A; g -C "$TREE2" commit -qm runner
OWN2="$(g -C "$TREE2" rev-parse HEAD)"
printf '{"salvage_dir": "%s"}\n' "$WORK/no-such-volume" > "$WORK/reaper-none.json"
position_tree_on_pr_head "$TREE2" sana/ask-9001
KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper-none.json" recut_diverged_tree "$TREE2" sana/ask-9001
rc=$?
if [ "$rc" != 0 ] && [ "$(g -C "$TREE2" rev-parse HEAD)" = "$OWN2" ]; then
  case "$POSITION_REFUSAL" in
    *"no verified bundle"*"kept as it is"*) ok "no place for a bundle: refused, the tree kept exactly as it was" ;;
    *) bad "no place for a bundle: the refusal says so" "got: $POSITION_REFUSAL" ;;
  esac
else
  bad "no place for a bundle: refused, the tree kept" "rc=$rc HEAD $(g -C "$TREE2" rev-parse HEAD), want $OWN2"
fi

# --- 3. an uncommitted change is never re-cut --------------------------------
printf 'half typed\n' >> "$TREE2/r.py"
position_tree_on_pr_head "$TREE2" sana/ask-9001
if recut_diverged_tree "$TREE2" sana/ask-9001; then
  bad "a dirty tree is never re-cut" "recut ran on: $POSITION_REFUSAL"
else
  [ "$POSITION_REFUSAL" = "the tree has uncommitted changes" ] && ok "a dirty tree is never re-cut (its refusal stands)" \
    || bad "a dirty tree is never re-cut" "refusal: $POSITION_REFUSAL"
fi

# --- 4. a deleted tracked sentinel is not uncommitted work (ASK-7806 line) ----
# The one line #1404 changed in position_tree_on_pr_head: its dirty read goes
# through RUNNER_SENTINEL_EXCLUDES. A tree behind its PR head whose only change
# is the tracked sentinel the dispatch clear deleted must move onto the head.
D3="$(build three)"
TREE3="$D3/tree"
g -C "$D3/repo" worktree add -q --detach "$TREE3" origin/main 2>/dev/null
g -C "$TREE3" checkout -q -B sana/ask-9001 "$(g -C "$TREE3" rev-parse 'origin/sana/ask-9001~2')"
rm "$TREE3/.sana-blocked-capability"
if position_tree_on_pr_head "$TREE3" sana/ask-9001 && tree_holds_pr_head "$TREE3" sana/ask-9001; then
  ok "a tree whose only change is the deleted tracked sentinel moves onto the PR head"
else
  bad "a tree whose only change is the deleted tracked sentinel moves onto the PR head" "refusal: $POSITION_REFUSAL"
fi

# --- 5. commits already on another remote branch: no bundle needed, re-cut ---
D4="$(build four)"
TREE4="$D4/tree"
g -C "$D4/repo" worktree add -q -b sana/ask-9001 "$TREE4" origin/main 2>/dev/null
printf 'runner\n' > "$TREE4/r.py"; g -C "$TREE4" add -A; g -C "$TREE4" commit -qm runner
g -C "$TREE4" push -q origin HEAD:refs/heads/elsewhere 2>/dev/null
g -C "$TREE4" fetch -q origin
position_tree_on_pr_head "$TREE4" sana/ask-9001
if recut_diverged_tree "$TREE4" sana/ask-9001 && tree_holds_pr_head "$TREE4" sana/ask-9001; then
  case "$RECUT_NOTE" in
    *"on another remote branch already (ref refs/kipi-salvage/"*) ok "commits on another remote branch: re-cut, the line says where they are" ;;
    *) bad "commits on another remote branch: the line says where they are" "got: $RECUT_NOTE" ;;
  esac
else
  bad "commits on another remote branch: re-cut with no bundle" "refusal: $POSITION_REFUSAL"
fi

# --- 6. a reaper that exits 0 but names no ref: the tree is kept --------------
D5="$(build five)"
TREE5="$D5/tree"
g -C "$D5/repo" worktree add -q -b sana/ask-9001 "$TREE5" origin/main 2>/dev/null
printf 'runner\n' > "$TREE5/r.py"; g -C "$TREE5" add -A; g -C "$TREE5" commit -qm runner
OWN5="$(g -C "$TREE5" rev-parse HEAD)"
mkdir -p "$WORK/stub"; printf 'print("saved, trust me")\n' > "$WORK/stub/worktree-reaper.py"
position_tree_on_pr_head "$TREE5" sana/ask-9001
SAVED_DIR="$SCRIPT_DIR"; SCRIPT_DIR="$WORK/stub"
recut_diverged_tree "$TREE5" sana/ask-9001; rc=$?
SCRIPT_DIR="$SAVED_DIR"
if [ "$rc" != 0 ] && [ "$(g -C "$TREE5" rev-parse HEAD)" = "$OWN5" ]; then
  ok "a salvage that names no ref is not trusted: the tree is kept"
else
  bad "a salvage that names no ref is not trusted" "rc=$rc, refusal: $POSITION_REFUSAL"
fi

echo
echo "  $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
