#!/usr/bin/env bash
# A BUILDER BEHIND fleet-run.sh CANNOT MOVE THE BRANCH IT BUILDS ON (ASK-3817).
# The real fleet-run.sh, a stub builder that tries each branch-moving git command,
# real git. After the builder, the worker's commit is replayed; the start commit must
# still be on the build branch and the builder's edit must be committed on it.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
FLEET="$ROOT/q-system/.q-system/scripts/fleet-run.sh"
WORK="$(mktemp -d)"
trap '/bin/rm -rf "$WORK"' EXIT
mkdir -p "$WORK/home" "$WORK/state" "$WORK/stub"
cat > "$WORK/stub/opencode" <<'SH'
#!/usr/bin/env bash
dir=""; prev=""
for a in "$@"; do [ "$prev" = "--dir" ] && dir="$a"; prev="$a"; done
shell="$(python3 -c 'import json,os; print(json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT", "{}")).get("shell", ""))')"
if [ -n "$shell" ]; then
  "$shell" -c "cd '$dir' && ${TEST_GIT_CMD:-true}
echo 'builder edit' > builder-edit.txt"
else
  cd "$dir" || exit 1
  eval "${TEST_GIT_CMD:-true}"
  echo "builder edit" > builder-edit.txt
fi
exit 0
SH
chmod +x "$WORK/stub/opencode"

mkcase() {  # mkcase <name> -> a repo whose work branch has a commit origin/main lacks
  local d="$WORK/$1"
  mkdir -p "$d"
  git init --quiet --bare "$d/origin.git"
  git -C "$d/origin.git" symbolic-ref HEAD refs/heads/main
  git init --quiet "$d/tree"
  git -C "$d/tree" config user.email t@t
  git -C "$d/tree" config user.name t
  echo base > "$d/tree/f.txt"
  git -C "$d/tree" add f.txt; git -C "$d/tree" commit --quiet -m base
  git -C "$d/tree" branch -M main
  git -C "$d/tree" remote add origin "$d/origin.git"
  git -C "$d/tree" push --quiet -u origin main 2>/dev/null
  git -C "$d/tree" checkout --quiet -b work
  echo local >> "$d/tree/f.txt"; git -C "$d/tree" commit --quiet -am local
  git -C "$d/tree" checkout --quiet -b other
  echo other > "$d/tree/other.txt"; git -C "$d/tree" add other.txt
  git -C "$d/tree" commit --quiet -m other
  git -C "$d/tree" checkout --quiet main
  echo main > "$d/tree/main.txt"; git -C "$d/tree" add main.txt
  git -C "$d/tree" commit --quiet -m main
  git -C "$d/tree" push --quiet origin main 2>/dev/null
  git -C "$d/tree" checkout --quiet work
  printf '%s' "$d/tree"
}

run_case() {  # run_case <name> <git command the builder tries>
  local name="$1" cmd="$2" tree start kept edit
  tree="$(mkcase "$name")"
  start="$(git -C "$tree" rev-parse HEAD)"
  HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state-$name" KIPI_OPENCODE_BIN="$WORK/stub/opencode" \
    KIPI_BEDROCK_PROBE=true TEST_GIT_CMD="$cmd" GIT_EDITOR=true \
    bash "$FLEET" build --model bedrock:us.amazon.ergo-1.0 --dir "$tree" -- "build" > "$WORK/$name.out" 2>&1
  # The worker commits what the builder left, on whichever branch the tree is on.
  git -C "$tree" add -A -- . >/dev/null 2>&1
  git -C "$tree" -c user.email=t@t -c user.name=t commit --quiet -m "builder edits (ASK-3817)" >/dev/null 2>&1 || true
  kept=0; edit=0
  git -C "$tree" merge-base --is-ancestor "$start" work 2>/dev/null && kept=1
  git -C "$tree" cat-file -e work:builder-edit.txt 2>/dev/null && edit=1
  printf '%s start_kept=%s edit_on_branch=%s\n' "$name" "$kept" "$edit"
}

run_case reset 'git reset --mixed origin/main'
run_case checkout 'git checkout other'
run_case rebase 'git rebase origin/main'
run_case amend 'git commit --amend -m "builder amend" --allow-empty'

plain="$WORK/plain"
mkdir -p "$plain"
HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state-non-git" KIPI_OPENCODE_BIN="$WORK/stub/opencode" \
  KIPI_BEDROCK_PROBE=true TEST_GIT_CMD=true GIT_EDITOR=true \
  bash "$FLEET" build --model bedrock:us.amazon.ergo-1.0 --dir "$plain" -- "build" > "$WORK/non-git.out" 2>&1
non_git_rc=$?
non_git_edit=0; [ -f "$plain/builder-edit.txt" ] && non_git_edit=1
printf 'non-git-build rc=%s edit=%s\n' "$non_git_rc" "$non_git_edit"

# The guard's reference-transaction hook belongs to the build tree only. A
# builder's own temp repo must keep its repo-local pre-commit hook; before the
# fix, the exported GIT_CONFIG_* core.hooksPath replaced it in every repo.
tree="$(mkcase hook-scope)"
HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state-hook-scope" KIPI_OPENCODE_BIN="$WORK/stub/opencode" \
  KIPI_BEDROCK_PROBE=true TEST_HOOK_MARKER="$WORK/hook-scope.marker" \
  TEST_ABS_GIT_MARKER="$WORK/hook-scope-abs.rc" GIT_EDITOR=true \
  TEST_GIT_CMD='tmp="$(mktemp -d)"
git init --quiet "$tmp/r"
git -C "$tmp/r" config user.email t@t
git -C "$tmp/r" config user.name t
git -C "$tmp/r" config core.hooksPath "$tmp/r/.git/hooks"
printf "#!/bin/sh\ntouch \"$TEST_HOOK_MARKER\"\n" > "$tmp/r/.git/hooks/pre-commit"
chmod +x "$tmp/r/.git/hooks/pre-commit"
echo x > "$tmp/r/f"
git -C "$tmp/r" add f
git -C "$tmp/r" commit --quiet -m "fixture [no-issue: test]"
/usr/bin/git update-ref refs/heads/build-door-probe HEAD >/dev/null 2>&1
echo $? > "$TEST_ABS_GIT_MARKER"
' \
  bash "$FLEET" build --model bedrock:us.amazon.ergo-1.0 --dir "$tree" -- "build" > "$WORK/hook-scope.out" 2>&1
abs_rc="$(cat "$WORK/hook-scope-abs.rc" 2>/dev/null || echo missing)"
repo_hook="$([ -f "$WORK/hook-scope.marker" ] && echo 1 || echo 0)"
[ "$abs_rc" != 0 ] && [ "$abs_rc" != missing ] || repo_hook=0
printf 'hook-scope repo_hook=%s\n' "$repo_hook"
printf 'hook-scope-absolute-git rc=%s\n' "$abs_rc"
