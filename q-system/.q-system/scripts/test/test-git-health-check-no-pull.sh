#!/usr/bin/env bash
# git-health-check.sh runs at every SessionStart. It must report a checkout that is
# behind origin and never move it: checkout-follow.py owns that move, with its dirty,
# busy-job and tripwire guards. The scar: an hourly desktop task started a session in
# the shared checkout, and this hook's pull moved it at :15 past every hour while
# CLAUDE.md was dirty (ASK-6093, 12 reflog entries measured 2026-12-22).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
H="${GIT_HEALTH_HOOK:-$ROOT/q-system/hooks/git-health-check.sh}"
fail() { echo "FAIL: $1" >&2; exit 1; }
G() { git -c user.email=t@t.t -c user.name=test -c commit.gpgsign=false "$@"; }

# Every folder this test makes sits under one scratch root that the trap removes.
SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/githealth-XXXXXX")"
cleanup() { find "$SCRATCH" -depth \( -type f -o -type l \) -exec rm -f -- {} + 2>/dev/null; find "$SCRATCH" -depth -type d -exec rmdir -- {} + 2>/dev/null || true; }
trap cleanup EXIT

BARE="$SCRATCH/r.git"; git init -q --bare "$BARE"; git -C "$BARE" symbolic-ref HEAD refs/heads/main
SEED="$SCRATCH/seed"; mkdir "$SEED"
( cd "$SEED" && G init -q -b main && printf 'a\n' > a.md && G add -A && G commit -qm base && G push -q "$BARE" HEAD:main )
CO="$SCRATCH/co"; G clone -q -b main "$BARE" "$CO"
( cd "$SEED" && printf 'b\n' > b.md && G add -A && G commit -qm ahead && G push -q "$BARE" HEAD:main )
printf 'wip\n' >> "$CO/a.md"   # a dirty tracked file, as CLAUDE.md was in the shared checkout

BEFORE="$(git -C "$CO" rev-parse HEAD)"
OUT="$(CLAUDE_PROJECT_DIR="$CO" bash "$H" 2>&1)" && rc=0 || rc=$?
AFTER="$(git -C "$CO" rev-parse HEAD)"

[ "$rc" -eq 0 ] || fail "hook exited $rc, it must never block a session start: $OUT"
[ "$BEFORE" = "$AFTER" ] || fail "hook moved the checkout from $BEFORE to $AFTER; checkout-follow owns that move"
[ ! -f "$CO/b.md" ] || fail "hook pulled origin's commit into the checkout"
grep -q "1 commit(s) behind origin" <<<"$OUT" || fail "hook did not report the checkout as behind: $OUT"
grep -q "wip" "$CO/a.md" || fail "hook touched the dirty tracked file"

# Commits on both sides (ASK-7405): the follower merges, and it waits when the next sync would
# write over the project's files. A session told to merge by hand would undo that wait.
( cd "$CO" && printf 'c\n' > c.md && G add c.md && G commit -qm local )
BEFORE="$(git -C "$CO" rev-parse HEAD)"
OUT="$(CLAUDE_PROJECT_DIR="$CO" bash "$H" 2>&1)" || fail "hook exited non-zero on a diverged checkout: $OUT"
[ "$BEFORE" = "$(git -C "$CO" rev-parse HEAD)" ] || fail "hook moved a diverged checkout"
grep -q "have diverged" <<<"$OUT" || fail "hook did not report the diverged checkout: $OUT"
grep -q "state/kipi/checkout-follow" <<<"$OUT" || fail "hook does not say where the reason is: $OUT"
if grep -q "Run 'git merge" <<<"$OUT"; then fail "hook tells the session to merge by hand: $OUT"; fi

# The same commits on a branch of its own, as in every agent worktree: the follower brings no
# origin/main there, so the merge by hand is the step.
git -C "$CO" checkout -q -b side
OUT="$(CLAUDE_PROJECT_DIR="$CO" bash "$H" 2>&1)" || fail "hook exited non-zero on a branch: $OUT"
grep -q "Run 'git merge origin/main'" <<<"$OUT" || fail "hook names no step on a branch: $OUT"
if grep -q "checkout-follow merges" <<<"$OUT"; then fail "hook promises a merge nobody makes: $OUT"; fi

echo "PASS: behind, dirty and diverged checkouts reported, HEAD unchanged, exit 0"
