#!/usr/bin/env bash
# lean-tree.sh <tree>: leave out of one linked worktree the files its repository names in
# .kipi-copy-skip (.gitignore syntax, one pattern a line). No such file: nothing happens.
# why (ASK-7790, 2026-12-23): free disk fell from 9.3 GB to 3.6 GB in 90 minutes. About 3 GB was
# full copies of one repository, and half of each copy was old screenshots no build reads.
# The caller runs a plain `git worktree add` first and this removes files afterwards, so a failure
# here leaves a complete tree, never an empty one. A tree whose own commits change a named file
# stays full. Bring the files back by hand with: git sparse-checkout disable
# Exit 0: done, or nothing to do. Exit 1: the tree stays full, or as it was, and one line says why.
set -uo pipefail
export LC_ALL=C
# git exports these to a hook, and verify.sh runs inside one.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_COMMON_DIR
if [ "$#" -ne 1 ]; then echo "usage: lean-tree.sh <tree>" >&2; exit 1; fi
tree="$1"
if [ ! -e "$tree/.git" ]; then printf 'lean-tree: %s is not a git tree\n' "$tree"; exit 1; fi
if [ -d "$tree/.git" ]; then printf 'lean-tree: %s is not a linked worktree; left as it is\n' "$tree"; exit 1; fi
last_line() { printf '%s\n' "${1:-}" | tail -n 1; }
# A kept tree runs the commit hooks it was cut with. After PR 1541 five worker trees still stood
# in the machine's test line, up to 40 minutes each (ASK-7719, 2026-12-23), so a tree takes main
# before its next build. Only linear-worker.sh is meant: it calls this before each build and
# exports DEFAULT_BRANCH; snapshots and review trees are detached. A tree with an uncommitted
# edit is not touched, and a conflict is undone. Nor is a tree whose ticket main already has a
# merge for: its "already done" exit reads an unmoved HEAD as "this run added nothing" (ASK-7814).
main_ref="refs/remotes/origin/${DEFAULT_BRANCH:-}"
branch="$(git -C "$tree" symbolic-ref -q --short HEAD || true)"
ticket="$(printf '%s' "${branch##*/}" | tr 'a-z' 'A-Z')"
if [ -n "${DEFAULT_BRANCH:-}" ] && [ -n "$branch" ] \
   && git -C "$tree" rev-parse --verify -q "$main_ref^{commit}" >/dev/null \
   && ! git -C "$tree" merge-base --is-ancestor "$main_ref" HEAD \
   && [ -z "$(git -C "$tree" log -1 --format=%h -F --grep="($ticket) (#" "HEAD..$main_ref" 2>&1)" ] \
   && [ -z "$(git -C "$tree" status --porcelain 2>&1)" ]; then
  if merge_out="$(git -C "$tree" merge -q --no-edit "$main_ref" 2>&1)"; then
    printf 'lean-tree: took %s before the build\n' "$DEFAULT_BRANCH"
  else
    git -C "$tree" merge --abort >/dev/null 2>&1 || true
    printf 'lean-tree: did not take %s, the tree is as it was: %s\n' "$DEFAULT_BRANCH" "$(last_line "$merge_out")"
  fi
fi
sparse_on() { [ "$(git -C "$tree" config --bool core.sparseCheckout 2>/dev/null || true)" = true ]; }
ours() { [ "$(git -C "$tree" config --bool kipi.leanTree 2>/dev/null || true)" = true ]; }
make_full() {
  local out
  if sparse_on && ! out="$(git -C "$tree" sparse-checkout disable 2>&1)"; then
    printf 'lean-tree: FILES ARE MISSING in %s: could not bring them back: %s\n' "$tree" "$(last_line "$out")"
    exit 1
  fi
  git -C "$tree" config --worktree --unset kipi.leanTree >/dev/null 2>&1 || true
}
base=""
for ref in refs/remotes/origin/HEAD refs/remotes/origin/main refs/remotes/origin/master; do
  if git -C "$tree" rev-parse --verify -q "$ref^{commit}" >/dev/null 2>&1; then base="$ref"; break; fi
done
rule=""
have_rule=1
if rule="$(git -C "$tree" show HEAD:.kipi-copy-skip 2>/dev/null)"; then
  have_rule=0
elif [ -n "$base" ] && rule="$(git -C "$tree" show "$base:.kipi-copy-skip" 2>/dev/null)"; then
  have_rule=0
fi
tmp=""
if [ "$have_rule" -eq 0 ]; then
  tmp="$(mktemp "${TMPDIR:-/tmp}/lean-tree.XXXXXX")" || {
    printf 'lean-tree: no temp file could be made; %s is left as it is\n' "$tree"; exit 1; }
  trap 'rm -f "$tmp"' EXIT
  # On a full disk this write fails. Read as an empty rule it would bring every file back.
  printf '%s\n' "$rule" | tr -d '\r' | awk 'NF && $0 !~ /^#/ {print}' >"$tmp" || {
    printf 'lean-tree: could not write a temp file; %s is left as it is\n' "$tree"; exit 1; }
fi
if [ "$have_rule" -ne 0 ] || [ ! -s "$tmp" ]; then
  if ours; then
    make_full
    echo "lean-tree: full copy again, .kipi-copy-skip names nothing now"
  fi
  exit 0
fi
wanted=("/*")
while IFS= read -r line || [ -n "$line" ]; do wanted+=("!$line"); done <"$tmp"
# Job runners hide state files with a rule of their own. Replacing it would bring
# those files back, so a sparse rule not written here is left as it is.
if sparse_on && ! ours; then
  have_list="$(git -C "$tree" sparse-checkout list 2>/dev/null || true)"
  want_list="$(printf '%s\n' "${wanted[@]}")"
  if [ "$have_list" != "$want_list" ]; then
    printf 'lean-tree: %s has a sparse rule of its own; left as it is\n' "$tree"
    exit 0
  fi
fi
if grep -q '^!' "$tmp"; then
  make_full
  echo "lean-tree: stays full: a line of .kipi-copy-skip starts with !"
  exit 1
fi
if [ -z "$base" ]; then
  make_full
  echo "lean-tree: full copy, cannot tell what this branch changes"
  exit 1
fi
if ! mb="$(git -C "$tree" merge-base "$base" HEAD 2>/dev/null)" || [ -z "$mb" ]; then
  make_full
  echo "lean-tree: full copy, cannot tell what this branch changes"
  exit 1
fi
list_changed=0
if sparse_on; then
  have_list="$(git -C "$tree" sparse-checkout list 2>/dev/null || true)"
  want_list="$(printf '%s\n' "${wanted[@]}")"
  [ "$have_list" = "$want_list" ] || list_changed=1
else
  list_changed=1
fi
need_mark=0
if [ "$list_changed" -eq 1 ]; then
  if ! set_out="$(git -C "$tree" sparse-checkout set --no-cone "${wanted[@]}" 2>&1)"; then
    make_full
    printf 'lean-tree: stays full: %s\n' "$(last_line "$set_out")"
    exit 1
  fi
  need_mark=1
elif ! ours; then
  need_mark=1
fi
if [ "$need_mark" -eq 1 ] && ! git -C "$tree" config --worktree kipi.leanTree true 2>/dev/null; then
  make_full
  echo "lean-tree: stays full: could not write kipi.leanTree for $tree"
  exit 1
fi
# git is asked what it really hid, so the ignore rules and the sparse rules never
# have to agree. `total` is every index entry, hidden or not.
if ! git -C "$tree" ls-files -z -t >"$tmp" 2>/dev/null; then
  make_full
  echo "lean-tree: full copy, cannot list what git hid"
  exit 1
fi
hidden="$(tr '\0' '\n' <"$tmp" | awk 'index($0, "S ") == 1 {print substr($0, 3)}' | sort)"
total="$(tr -cd '\0' <"$tmp" | wc -c | tr -d '[:space:]')"
hidden_count="$(printf '%s\n' "$hidden" | awk 'NF {n++} END {print n+0}')"
if [ "$hidden_count" -eq "$total" ] || grep -Fxq '.kipi-copy-skip' <<<"$hidden"; then
  make_full
  echo "lean-tree: stays full: .kipi-copy-skip hides every file, or itself"
  exit 1
fi
if ! changed="$(git -C "$tree" diff -z --cached --name-only --no-renames --diff-filter=d "$mb" 2>/dev/null | tr '\0' '\n' | sort)"; then
  make_full
  echo "lean-tree: full copy, cannot tell what this branch changes"
  exit 1
fi
both="$(comm -12 <(printf '%s\n' "$hidden") <(printf '%s\n' "$changed"))"
if [ -n "$both" ]; then
  first="$(printf '%s\n' "$both" | awk 'NF {print; exit}')"
  count="$(printf '%s\n' "$both" | awk 'NF {n++} END {print n+0}')"
  make_full
  printf 'lean-tree: full copy, this branch changes %s (%s in all)\n' "$first" "$count"
  exit 0
fi
if [ "$list_changed" -eq 1 ]; then
  printf 'lean-tree: left out %s files named in .kipi-copy-skip; git sparse-checkout disable brings them back\n' "$hidden_count"
fi
