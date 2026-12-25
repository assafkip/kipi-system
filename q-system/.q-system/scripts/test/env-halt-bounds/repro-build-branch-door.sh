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
run_case amend 'git commit --amend --no-edit --allow-empty'