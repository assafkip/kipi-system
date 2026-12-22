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
echo "$OUT" | grep -q "1 commit(s) behind origin" || fail "hook did not report the checkout as behind: $OUT"
grep -q "wip" "$CO/a.md" || fail "hook touched the dirty tracked file"

echo "PASS: behind and dirty checkout reported, HEAD unchanged, exit 0"
