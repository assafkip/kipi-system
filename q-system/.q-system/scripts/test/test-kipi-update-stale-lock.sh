#!/usr/bin/env bash
# The fleet updater removes a git lock, or aborts a rebase, only when it is
# provably stale: no git process has its cwd in the instance AND it is older
# than KIPI_UPDATE_STALE_LOCK_S. Anything else refuses the instance.
#
# ASK-6951 / ASK-6906. On main the instance loop deleted HEAD.lock, index.lock
# and AUTO_MERGE.lock by existence alone, labelled "stale". In consulting the
# Stop-hook auto-commit holds index.lock for 5 to 19 minutes while pre-commit
# verify runs, so the lock it deleted was usually live: two writers, one index.
#
# Every case runs on a temp skeleton plus a temp instance under mktemp. No real
# instance checkout is touched. The live holder is a real `git commit` blocked
# in a sleeping pre-commit hook, which is the consulting shape exactly.
set -euo pipefail
[ "${KIPI_OWN_TMP:-}" = "$PPID" ] || exec python3 "$(dirname "$0")/../own_tmp.py" "$BASH" "$0" "$@"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
fail() { echo "FAIL: $1" >&2; exit 1; }
G() { git -c user.email=t@t.t -c user.name=test -c commit.gpgsign=false "$@"; }
OLD=202001010000

# Same skeleton-plus-instance fixture as test-kipi-update-lock-wait.sh.
build() {
  local work="$1" sk="$work/skel" inst="$work/inst"
  mkdir -p "$sk/q-system/.q-system/scripts" "$sk/q-system/.q-system/state" \
           "$sk/q-system/hooks" "$sk/plugins/demo" "$sk/.claude/rules"
  for f in kipi-update.sh kipi-update-preserve-scan.py kipi-update-deletion-guard.py \
           validate-separation.py; do
    cp "$ROOT/$f" "$sk/$f"
  done
  for f in propagation-leak-gate.py containment-targets.py fleet-replica-divergence.py; do
    if [ -f "$ROOT/q-system/.q-system/scripts/$f" ]; then
      cp "$ROOT/q-system/.q-system/scripts/$f" "$sk/q-system/.q-system/scripts/$f"
    fi
  done
  cp "$ROOT/q-system/hooks/auto-commit.py" "$sk/q-system/hooks/auto-commit.py"
  cat > "$sk/q-system/.q-system/state/propagation-leak-baseline.json" <<'JSON'
{
  "schema_version": 1,
  "blocking_classes": ["case_proof_gap", "client_identity", "dated_interaction",
                       "pricing", "relationship", "source_identity",
                       "sourced_interaction"],
  "classifier_sha256": null,
  "entries": []
}
JSON
  printf 'generic skeleton content\n' > "$sk/q-system/tracked.md"
  printf 'plugin v2\n' > "$sk/plugins/demo/content.txt"
  printf '# demo rule\n' > "$sk/.claude/rules/demo.md"
  ( cd "$sk" && G init -q -b main && G add -A -f && G commit -qm skel )
  printf '{"instances":[{"name":"testinst","path":"%s","subtree_prefix":"q-system","type":"subtree"}]}\n' \
    "$inst" > "$sk/instance-registry.json"

  mkdir -p "$inst/q-system/.q-system" "$inst/plugins/demo" "$inst/.claude"
  printf 'instance state\n' > "$inst/q-system/tracked.md"
  printf 'plugin v1\n' > "$inst/plugins/demo/content.txt"
  ( cd "$inst" && G init -q -b main && G add -A -f && G commit -qm inst )
}

run_updater() {  # run_updater <work> <lock-wait-s>
  KIPI_UPDATE_LOCK_WAIT_S="$2" bash "$1/skel/kipi-update.sh" >"$1/out" 2>&1 || true
}

# ------------------------------------------------------------------ RED 1
# A live holder: `git commit` blocked in pre-commit holds index.lock. The lock
# is back-dated past the age bound, so only the process check can save it.
assert_a_lock_held_by_a_live_git_commit_is_left_and_the_instance_refused() {
  local work inst; work="$(mktemp -d)"; inst="$work/inst"
  build "$work"
  printf '#!/bin/sh\nsleep 60\n' > "$inst/.git/hooks/pre-commit"
  chmod +x "$inst/.git/hooks/pre-commit"
  # `commit -a` keeps index.lock through pre-commit; a plain commit of an
  # already-staged index releases it first (measured, git 2.x on macOS).
  printf 'edit in flight\n' >> "$inst/q-system/tracked.md"
  G -C "$inst" commit -q -a -m live >/dev/null 2>&1 &
  local committer=$!
  local spins=0
  while [ ! -e "$inst/.git/index.lock" ]; do
    sleep 0.1; spins=$((spins + 1))
    [ "$spins" -gt 100 ] && fail "the live git commit never took index.lock"
  done
  touch -t "$OLD" "$inst/.git/index.lock"
  run_updater "$work" 2
  local survived=no
  [ -e "$inst/.git/index.lock" ] && survived=yes
  kill "$committer" 2>/dev/null || true
  pkill -f "$inst/.git/hooks/pre-commit" 2>/dev/null || true
  wait "$committer" 2>/dev/null || true

  [ "$survived" = yes ] || fail "the updater deleted a lock a live git commit held: $(grep -i lock "$work/out" | head -5)"
  ! grep -q "Removing stale lock: index.lock" "$work/out" || fail "the updater called a live lock stale"
  grep -q "live git lock" "$work/out" || fail "no named refusal: $(tail -n 15 "$work/out")"
  grep -q "Failed:  1" "$work/out" || fail "the instance was not refused"
  echo "PASS: a lock held by a live git commit is left in place and the instance is refused by name"
}

# ------------------------------------------------------------------ RED 2
# No holder, but younger than the bound: a crash a second ago looks the same
# as a writer between two steps. Refuse; the next run sees an old lock.
assert_a_young_lock_with_no_holder_is_left() {
  local work inst; work="$(mktemp -d)"; inst="$work/inst"
  build "$work"
  : > "$inst/.git/index.lock"
  run_updater "$work" 2
  [ -e "$inst/.git/index.lock" ] || fail "a young lock was deleted"
  grep -q "live git lock" "$work/out" || fail "no named refusal: $(tail -n 15 "$work/out")"
  rm -f -- "$inst/.git/index.lock"
  echo "PASS: a lock younger than the bound is not deleted"
}

# ------------------------------------------------------------------ RED 3
assert_a_young_rebase_is_not_aborted() {
  local work inst; work="$(mktemp -d)"; inst="$work/inst"
  build "$work"
  mkdir "$inst/.git/rebase-merge"
  run_updater "$work" 2
  ! grep -q "Aborting zombie rebase" "$work/out" || fail "a young rebase was aborted"
  grep -q "rebase-merge is in progress and not provably stale" "$work/out" || \
    fail "no named refusal for a young rebase: $(tail -n 15 "$work/out")"
  echo "PASS: a rebase younger than the bound is left alone and the instance refused"
}

# ------------------------------------------------------------------ CONTROL 1
# A truly stale lock (old, no git process) is still removed, the run logs it,
# and the sync lands.
assert_a_stale_lock_is_removed_and_logged() {
  local work inst; work="$(mktemp -d)"; inst="$work/inst"
  build "$work"
  : > "$inst/.git/index.lock"
  touch -t "$OLD" "$inst/.git/index.lock"
  run_updater "$work" 5
  grep -q "Removing stale lock: index.lock" "$work/out" || fail "a stale lock was not removed: $(tail -n 15 "$work/out")"
  grep -q "Updated: 1" "$work/out" || fail "the sync did not land after a stale lock: $(tail -n 15 "$work/out")"
  echo "PASS: an old lock with no git process is removed, logged, and the sync lands"
}

# ------------------------------------------------------------------ CONTROL 2
assert_a_stale_rebase_is_still_aborted() {
  local work inst; work="$(mktemp -d)"; inst="$work/inst"
  build "$work"
  mkdir "$inst/.git/rebase-merge"
  touch -t "$OLD" "$inst/.git/rebase-merge"
  run_updater "$work" 2
  grep -q "Aborting zombie rebase" "$work/out" || fail "a stale rebase was not aborted: $(tail -n 15 "$work/out")"
  echo "PASS: an old rebase with no git process is still aborted"
}

# ------------------------------------------------------------------ RED 4
# PR #1117 review r1, major: a dry run judged the lock in its own cp -a copy,
# where no git process can sit and the copied mtime is young. It waited, then
# refused the preview. The copy's debris is removable; the real lock is kept.
assert_a_dry_run_is_not_refused_by_a_lock_in_its_copy() {
  local work inst; work="$(mktemp -d)"; inst="$work/inst"
  build "$work"
  : > "$inst/.git/index.lock"
  # The disk floor is zeroed in THIS temp copy of the updater only: under 5 GB
  # free the dry run SKIPs before the lock code, and `Failed: 0` held for the
  # wrong reason (PR #1117 review r2, minor). The floor has no env knob, and one
  # that switches off a disk floor is not worth adding for a test.
  perl -pi -e 's/^MODEL_FREE_FLOOR_KB=.*/MODEL_FREE_FLOOR_KB=0/' "$work/skel/kipi-update.sh"
  grep -q '^MODEL_FREE_FLOOR_KB=0$' "$work/skel/kipi-update.sh" || fail "could not zero the model disk floor in the temp copy"
  KIPI_UPDATE_LOCK_WAIT_S=2 bash "$work/skel/kipi-update.sh" --dry-run >"$work/out" 2>&1 || true
  grep -q "live git lock" "$work/out" && fail "the dry run refused over its copy's lock: $(tail -n 15 "$work/out")"
  grep -q "Updated: 1" "$work/out" || fail "the dry run did not build and land the model: $(tail -n 15 "$work/out")"
  [ -e "$inst/.git/index.lock" ] || fail "the dry run touched the real instance's lock"
  rm -f -- "$inst/.git/index.lock"
  echo "PASS: a dry run removes debris only in its copy and is not refused"
}

# One case by name (used to count red per case), else all of them.
if [ $# -gt 0 ]; then "$1"; exit 0; fi
assert_a_lock_held_by_a_live_git_commit_is_left_and_the_instance_refused
assert_a_young_lock_with_no_holder_is_left
assert_a_young_rebase_is_not_aborted
assert_a_stale_lock_is_removed_and_logged
assert_a_stale_rebase_is_still_aborted
assert_a_dry_run_is_not_refused_by_a_lock_in_its_copy
echo "ALL PASS"
