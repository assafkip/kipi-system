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
# A marker INSIDE emit_deny: with the idempotency guard deleted the installer
# rewrites emit_deny from its template and the marker is lost. Comparing the hook
# only to itself stayed green with the guard gone.
sed -i.orig 's/^  local reason="\${1:0:4000}"$/  local reason="${1:0:4000}"  # NOOP-MARKER/' "$HOOK"
grep -q 'NOOP-MARKER' "$HOOK" || bad "control: marker not planted"
SRC_DIR="$SCRIPTS" bash "$SCRIPTS/install-capability-token.sh" >/dev/null 2>&1
grep -q 'NOOP-MARKER' "$HOOK" && ok "second install is a no-op" || bad "second install rewrote the hook"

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

# Comment-only signature must not make the installer skip a real patch.
sed -e 's/check "\$_scope"/check "$COMMAND"/' -e 's/hash "\$_scope"/hash "$COMMAND"/' "$SRC_HOOK" > "$HOOK"
printf '# "$_ct" check "$_scope" "$CWD"\n' >> "$HOOK"
# Trailing-comment form on a code line must not count as the integration either.
printf 'true  # if [ -x "$_ct" ] && "$_ct" check "$_scope" "$CWD"; then\n' >> "$HOOK"
SRC_DIR="$SCRIPTS" bash "$SCRIPTS/install-capability-token.sh" >/dev/null 2>&1
c="$(grant_hash delete_branch)"; d="$(grant_hash delete_project)"
if [ -n "$c" ] && [ "$c" != "$d" ]; then ok "comment-only signature does not skip the patch"; else bad "comment spoof skipped the patch"; fi
printf '{"tool_name":"mcp__supabase__delete_branch","tool_input":{"id":"x"},"cwd":"/tmp/x"}' | bash "$HOOK" 2>/dev/null | grep -q 'Write/Edit' \
  && ok "upgraded deny message keeps the Write/Edit guidance" || bad "upgrade dropped the Write/Edit guidance"

# A long tool name is refused like a short one after an upgrade too, and the text stays
# under the size limit of one argument (ASK-7854).
long="$(head -c 80000 /dev/zero | tr '\0' 'x')"
said="$(printf '{"tool_name":"mcp__example__delete_item%s","tool_input":{},"cwd":"/tmp/x"}' "$long" | bash "$HOOK" 2>/dev/null)"
[[ "$said" == *'"permissionDecision":"deny"'* ]] && [ "${#said}" -lt 8000 ] \
  && ok "upgraded hook refuses a long tool name with a short text" || bad "upgraded hook answered a long tool name with ${#said} characters"

# Consumability: a grant minted for one MCP op allows that op once and not another.
OSSL=/usr/bin/openssl
if [ ! -x "$OSSL" ]; then bad "$OSSL missing, consumability block cannot run (counted as a failure, not a skip)"; exit 1; fi
"$OSSL" ecparam -name prime256v1 -genkey -noout -out "$TMP/priv.pem" 2>/dev/null
"$OSSL" ec -in "$TMP/priv.pem" -pubout -out "$HOME/.claude/capability-token.pub" 2>/dev/null
printf '#!/usr/bin/env bash\n%s dgst -sha256 -sign "%s" | %s base64 -A\n' "$OSSL" "$TMP/priv.pem" "$OSSL" > "$HOME/.claude/bin/capability-signer"
chmod +x "$HOME/.claude/bin/capability-signer"
decide() {
  printf '{"tool_name":"mcp__supabase__%s","tool_input":{"id":"x"},"cwd":"/tmp/x"}' "$1" \
    | bash "$HOOK" 2>/dev/null | grep -o '"permissionDecision":"[a-z]*"' | head -1
}
H="$(grant_hash delete_branch)"
# Through the test seam: the approve command refuses under a claude process (ASK-7150).
env CAPABILITY_TOKEN_TEST=1 CAPABILITY_TOKEN_DIR="$HOME/.claude/approvals" CAPABILITY_TOKEN_ANCESTRY="zsh login" \
  bash "$HOME/.claude/bin/kipi-approve" "$H" >/dev/null 2>&1
[ "$(decide delete_project)" = '"permissionDecision":"deny"' ] && ok "grant for one MCP op does not allow another" || bad "grant leaked to a different MCP op"
[ -z "$(decide delete_branch)" ] && ok "grant allows its own MCP op" || bad "grant not consumable for its own MCP op"
[ "$(decide delete_branch)" = '"permissionDecision":"deny"' ] && ok "grant is single use" || bad "grant reusable"

# Refusal: a hook that never assigns INPUT is not patched, and not changed.
grep -v '^INPUT=' "$SRC_HOOK" | sed -e 's/check "\$_scope"/check "$COMMAND"/' -e 's/hash "\$_scope"/hash "$COMMAND"/' > "$HOOK"
printf 'older backup\n' > "$HOOK.pre-capability.bak"
before="$(_sum "$HOOK")"
if SRC_DIR="$SCRIPTS" bash "$SCRIPTS/install-capability-token.sh" >/dev/null 2>&1; then bad "hook without INPUT was patched"; else ok "hook without INPUT is refused"; fi
[ "$before" = "$(_sum "$HOOK")" ] && ok "refused hook left unchanged" || bad "refusal still changed the hook"
[ "$(cat "$HOOK.pre-capability.bak")" = "older backup" ] && ok "refusal did not overwrite the backup" || bad "refusal clobbered the backup"

# Backup: an upgrade keeps the previous bytes.
sed -e 's/check "\$_scope"/check "$COMMAND"/' -e 's/hash "\$_scope"/hash "$COMMAND"/' "$SRC_HOOK" > "$HOOK"
before="$(_sum "$HOOK")"
SRC_DIR="$SCRIPTS" bash "$SCRIPTS/install-capability-token.sh" >/dev/null 2>&1
[ -f "$HOOK.pre-capability.bak" ] && [ "$before" = "$(_sum "$HOOK.pre-capability.bak")" ] && ok "upgrade kept a byte-exact backup" || bad "no backup of the pre-upgrade hook"

exit "$fail"
