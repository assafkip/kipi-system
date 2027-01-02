#!/usr/bin/env bash
# test-blocked-paths-check.sh -- blocked-paths-check.sh on throwaway repos only (ASK-6259).
# Red first: the script did not exist, so the range case (the CI door) could not run.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECK="${1:-$HERE/../blocked-paths-check.sh}"
# Absolute, because each case runs from inside its throwaway repo.
CHECK="$(cd "$(dirname "$CHECK")" && pwd)/$(basename "$CHECK")"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/bp-test.XXXXXX")"
trap 'rm -r "$WORK"' EXIT
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE

pass=0 fail=0
expect() { # expect <label> <want-rc> <cmd...>
  local label="$1" want="$2" got=0
  shift 2
  "$@" >/dev/null 2>&1 || got=$?
  if [ "$got" = "$want" ]; then pass=$((pass + 1)); echo "  ok   $label"
  else fail=$((fail + 1)); echo "  FAIL $label: rc $got, want $want"; fi
}

new_repo() { # new_repo <name>: a repo with one base commit on main
  local r="$WORK/$1"
  git init -q -b main "$r"
  echo base > "$r/README"
  git -C "$r" add README
  git -C "$r" commit -q -m base
  echo "$r"
}

branch_adds() { # branch_adds <repo> <path>: a feature branch that adds <path>
  git -C "$1" checkout -q -B feature main
  mkdir -p "$(dirname "$1/$2")"
  echo x > "$1/$2"
  git -C "$1" add -f "$2"
  git -C "$1" commit -q -m "add $2"
}

in_repo() { (cd "$1" && shift && "$@"); }

r="$(new_repo range-jsonl)"; branch_adds "$r" "data/run.jsonl"
expect "range: a .jsonl added on the branch is blocked" 1 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-env)"; branch_adds "$r" "app/.env.production"
expect "range: .env.production is blocked" 1 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-key)"; branch_adds "$r" "certs/server.key.old"
expect "range: a rotated key is blocked" 1 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-example)"; branch_adds "$r" ".env.example"
expect "range: .env.example passes" 0 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-receipts)"; branch_adds "$r" ".prd-os/receipts.jsonl"
expect "range: .prd-os/receipts.jsonl passes" 0 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-fragment)"
branch_adds "$r" ".prd-os/receipts.d/20261213T120000123456Z-receipt-0123456789abcdef.jsonl"
expect "range: a receipt fragment passes" 0 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-gate)"
branch_adds "$r" ".prd-os/gates.d/20261213T120000123456Z-gate-0123456789abcdef.jsonl"
expect "range: a gate fragment passes" 0 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-bad-fragment)"; branch_adds "$r" ".prd-os/receipts.d/notes.jsonl"
expect "range: any other receipts.d name is blocked" 1 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-verify)"; branch_adds "$r" ".claude/skills/verify/SKILL.md"
expect "range: the repo's own verify skill passes (ASK-7958)" 0 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-skill)"; branch_adds "$r" ".claude/skills/other/SKILL.md"
expect "range: any other skill is blocked" 1 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-verify-extra)"; branch_adds "$r" ".claude/skills/verify/notes.md"
expect "range: another file beside the verify skill is blocked" 1 in_repo "$r" bash "$CHECK" --range main

# Main moving on after the branch point must not be charged to the branch. Main edits
# an already-tracked .jsonl: a two-dot diff shows it as the branch's modification.
r="$(new_repo range-main-moved)"
echo v1 > "$r/legacy.jsonl"; git -C "$r" add -f legacy.jsonl; git -C "$r" commit -q -m legacy
git -C "$r" checkout -q -b feature
echo ok > "$r/ok.txt"; git -C "$r" add ok.txt; git -C "$r" commit -q -m ok
git -C "$r" checkout -q main
echo v2 > "$r/legacy.jsonl"; git -C "$r" commit -q -am "main edits legacy"
git -C "$r" checkout -q feature
expect "range: main's edit after the merge base is not the branch's" 0 \
  in_repo "$r" bash "$CHECK" --range main

r="$(new_repo range-delete)"
git -C "$r" checkout -q -b feature
echo s > "$r/.env"; git -C "$r" add -f .env; git -C "$r" commit -q -m leak
git -C "$r" checkout -q main; git -C "$r" merge -q feature
git -C "$r" checkout -q -B cleanup main
git -C "$r" rm -q .env; git -C "$r" commit -q -m cleanup
expect "range: deleting a tracked .env passes" 0 in_repo "$r" bash "$CHECK" --range main

r="$(new_repo staged)"
echo x > "$r/t.jsonl"; git -C "$r" add -f t.jsonl
expect "staged: a staged .jsonl is blocked" 1 in_repo "$r" bash "$CHECK" --staged
git -C "$r" rm -q --cached t.jsonl
expect "staged: an empty index passes" 0 in_repo "$r" bash "$CHECK" --staged

expect "usage: no mode is exit 2" 2 in_repo "$r" bash "$CHECK"
expect "usage: a base that is not a commit is exit 2" 2 in_repo "$r" bash "$CHECK" --range nope

echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
