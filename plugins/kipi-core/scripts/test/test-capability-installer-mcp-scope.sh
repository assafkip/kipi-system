#!/usr/bin/env bash
# test-capability-installer-mcp-scope.sh (ASK-4346)
#
# Scar: the repo hook scopes a capability token to tool name + tool input for
# MCP calls (ASK-1144). install-capability-token.sh then replaced emit_deny with
# a template that hashed $COMMAND only, and its idempotency key matched only
# that old line. Re-running the installer on the fixed hook therefore put the
# hole back: every MCP denial hashed the empty string, so one grant covered all.
#
# Verified against a COPY of the tracked hook in a throwaway HOME, never the
# live file. Asserts two different MCP ops get two different grant hashes
# after install, and that a second install leaves the hook byte-identical.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SCRIPTS="$(cd "$HERE/.." && pwd)"
REPO="$(cd "$SCRIPTS/../../.." && pwd)"
SRC_HOOK="$REPO/q-system/.q-system/hooks/destructive-op-deny.sh"
[ -f "$SRC_HOOK" ] || { echo "FAIL - tracked hook missing: $SRC_HOOK"; exit 1; }

TMP="$(mktemp -d)"
trap 'rm -r "$TMP"' EXIT
export HOME="$TMP/home"
mkdir -p "$HOME/.claude/hooks"
HOOK="$HOME/.claude/hooks/destructive-op-deny.sh"
cp "$SRC_HOOK" "$HOOK"

fail=0
ok()  { printf 'ok   - %s\n' "$1"; }
bad() { printf 'FAIL - %s\n' "$1"; fail=1; }
_sum() { shasum -a 256 < "$1" | awk '{print $1}'; }

SRC_DIR="$SCRIPTS" bash "$SCRIPTS/install-capability-token.sh" >/dev/null 2>&1 || bad "install failed"
h1="$(_sum "$HOOK")"
SRC_DIR="$SCRIPTS" bash "$SCRIPTS/install-capability-token.sh" >/dev/null 2>&1
h2="$(_sum "$HOOK")"
[ "$h1" = "$h2" ] && ok "second install is a no-op" || bad "second install changed the hook"

grant_hash() {
  printf '{"tool_name":"mcp__supabase__%s","tool_input":{"id":"x"},"cwd":"/tmp/x"}' "$1" \
    | bash "$HOOK" 2>/dev/null | grep -o '[0-9a-f]\{64\}' | head -1
}
a="$(grant_hash delete_branch)"; b="$(grant_hash delete_project)"
if [ -n "$a" ] && [ -n "$b" ] && [ "$a" != "$b" ]; then ok "two MCP ops, two grant hashes"; else bad "MCP grant hashes collapse or empty: [$a] [$b]"; fi

# Upgrade path: a hook still carrying the old COMMAND-only integration must be
# rewritten to the scope-aware form, not left collapsing every MCP grant.
sed -e 's/check "\$_scope"/check "$COMMAND"/' -e 's/hash "\$_scope"/hash "$COMMAND"/' "$SRC_HOOK" > "$HOOK"
c="$(grant_hash delete_branch)"; d="$(grant_hash delete_project)"
[ "$c" = "$d" ] && ok "fixture: old-form hook collapses (control)" || bad "control invalid: old-form hook did not collapse"
SRC_DIR="$SCRIPTS" bash "$SCRIPTS/install-capability-token.sh" >/dev/null 2>&1
c="$(grant_hash delete_branch)"; d="$(grant_hash delete_project)"
if [ -n "$c" ] && [ "$c" != "$d" ]; then ok "old-form hook upgraded: two MCP ops, two hashes"; else bad "upgrade left MCP hashes collapsed: [$c] [$d]"; fi

exit "$fail"
