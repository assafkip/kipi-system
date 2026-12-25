#!/usr/bin/env bash
# install-capability-token.sh - idempotent install of the capability-token
# system:
#   - copies capability-token.sh and kipi-approve to ~/.claude/bin (0755)
#   - creates ~/.claude/approvals locked to the owner (0700)
#   - replaces the destructive-op-deny hook's emit_deny chokepoint with a version
#     that consults a single-use capability token before denying
#
# emit_deny is the ONE function every denial (bash patterns + MCP) flows through,
# so patching it there covers all paths with a single edit. Fail closed: a
# missing or failing token script means deny. Safe to re-run.
#
# Sources are always taken from this script's own directory (never an env
# override), so the installer cannot be pointed at a forged checker.
set -uo pipefail

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
BIN_DIR="$HOME/.claude/bin"
HOOK="$HOME/.claude/hooks/destructive-op-deny.sh"
APPROVALS="$HOME/.claude/approvals"
# Idempotency is keyed on the whole scope-aware `if ...; then` code line (see
# has_integ below), not a comment marker: a stale or spoofed comment must not make
# us skip a real patch, and the old `check "$COMMAND"` form hashed an empty string
# for every MCP call (ASK-4346), so a hook still carrying it is upgraded.

die() { echo "install: $1" >&2; exit 1; }

# --with-signer provisions the Secure-Enclave signer (compile + init). Off by
# default so the automated wiring test stays free of keychain side effects; the
# real phase-2 activation passes it (and it requires the founder's Touch ID).
WITH_SIGNER=0
for arg in "$@"; do [ "$arg" = "--with-signer" ] && WITH_SIGNER=1; done

mkdir -p "$BIN_DIR" || die "cannot create $BIN_DIR"
install -m 0755 "$SRC_DIR/capability-token.sh" "$BIN_DIR/capability-token.sh" || die "failed to install capability-token.sh"
install -m 0755 "$SRC_DIR/kipi-approve"        "$BIN_DIR/kipi-approve"        || die "failed to install kipi-approve"
[ -x "$BIN_DIR/capability-token.sh" ] || die "capability-token.sh not executable after install"
[ -x "$BIN_DIR/kipi-approve" ]        || die "kipi-approve not executable after install"

if [ "$WITH_SIGNER" = "1" ]; then
  command -v swiftc >/dev/null 2>&1 || die "swiftc not found; cannot build capability-signer"
  swiftc "$SRC_DIR/capability-signer.swift" -o "$BIN_DIR/capability-signer" || die "capability-signer build failed"
  chmod 0755 "$BIN_DIR/capability-signer" || die "cannot set capability-signer permissions"
  "$BIN_DIR/capability-signer" init || die "capability-signer init failed (Secure Enclave / Touch ID required)"
  echo "install: Secure-Enclave signer provisioned"
fi

mkdir -p "$APPROVALS" || die "cannot create $APPROVALS"
chmod 0700 "$APPROVALS" || die "cannot secure $APPROVALS (0700)"

if [ ! -f "$HOOK" ]; then
  echo "install: hook not found at $HOOK; scripts installed, hook left unpatched" >&2
  exit 0
fi

# Code lines only: a comment carrying the signature must not skip a real patch.
# Anchored on the whole `if ...; then` line, so neither a comment line nor a
# trailing comment on a different line can stand in for it. One grep on the file,
# no pipe: under pipefail an early-closing `grep -q` SIGPIPEs its left side and
# the check flipped at random (seen as a 1-in-7 flaky upgrade test).
has_integ() { grep -qE '^[[:space:]]*if .*"\$_ct" check "\$_scope" "\$CWD"; then[[:space:]]*$' "$1"; }
if has_integ "$HOOK"; then
  echo "install: hook already integrated (idempotent no-op)"
  exit 0
fi

# The template reads $INPUT and $TOOL_NAME, so the hook must assign both. A hook
# that does not is not a shape the fleet produces; patching it would install a
# template whose variables are unset, so it is refused and left as it is.
for _v in INPUT TOOL_NAME; do
  grep -qE "^[[:space:]]*$_v=" "$HOOK" \
    || die "hook never assigns \$$_v, which the integrated emit_deny reads; refusing to patch (hook left unchanged)"
done
tmp="$HOOK.capabilitytmp.$$"
python3 - "$HOOK" "$tmp" <<'PY'
import re, sys
src, dst = sys.argv[1], sys.argv[2]
text = open(src).read()
# Count ALL plausible emit_deny definition spellings (with/without `function`,
# with/without spaces). There must be exactly one, or a later redefinition could
# be the one bash actually honors at call time. (codex-adversarial finding)
defs = len(re.findall(r'(?m)^\s*(?:function\s+)?emit_deny\b\s*(?:\(\s*\))?\s*\{', text))
if defs != 1:
    sys.stderr.write("install: expected exactly one emit_deny definition, found %d\n" % defs)
    sys.exit(4)
new_func = r'''emit_deny() {
  # capability-token-integration: a single-use, command-scoped approval minted
  # out-of-band by the founder (kipi-approve <hash>) allows exactly this command
  # once. Fail closed: a missing or failing token script denies.
  # Capped, as in the tracked hook: it goes to jq as one argument, and Linux limits the
  # size of one to 128 KB. Past the limit no answer is printed (ASK-7854).
  local reason="${1:0:4000}"
  local _ct="$HOME/.claude/bin/capability-token.sh"
  # Scope = whole invocation. MCP payloads carry no .tool_input.command, so
  # $COMMAND alone is empty and one grant would cover every MCP denial
  # (ASK-1144, ASK-4346). jq -cS sorts keys so the hash is order-stable.
  local _scope
  if [ "$TOOL_NAME" = "Bash" ]; then
    _scope="$COMMAND"
  else
    _scope="$TOOL_NAME $(printf '%s' "$INPUT" | jq -cS '.tool_input // {}' 2>/dev/null || echo '{}')"
  fi
  if [ -x "$_ct" ] && "$_ct" check "$_scope" "$CWD"; then
    log_decision "allow" "capability token consumed"
    exit 0
  fi
  local _hash=""
  [ -x "$_ct" ] && _hash="$("$_ct" hash "$_scope" "$CWD" 2>/dev/null || true)"
  log_decision "deny" "$reason"
  jq -nc --arg reason "$reason" --arg hash "$_hash" '{
    hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecision: "deny",
      permissionDecisionReason: ("destructive-op-deny: " + $reason + ". Approve THIS command out-of-band: kipi-approve " + $hash + "  (or set ALLOW_DESTRUCTIVE=1 to bypass all).  WRITING DOCS THAT QUOTE THIS COMMAND? Use the Write/Edit tool instead of a heredoc -- this hook cannot tell a quoted string from an invocation, and that is deliberate.")
    }
  }'
  exit 0
}'''
# Replace the canonical definition only (anchored, line start). If the single
# definition is some non-canonical spelling, this matches 0 -> abort.
new, n = re.subn(r'(?ms)^emit_deny\(\) \{.*?\n\}', lambda m: new_func, text, count=1)
if n != 1:
    sys.stderr.write("install: could not locate the canonical emit_deny() to replace (matched %d)\n" % n)
    sys.exit(3)
open(dst, "w").write(new)
PY
rc=$?
if [ "$rc" -ne 0 ]; then echo "install: hook patch failed (rc=$rc)" >&2; rm -f "$tmp"; exit 1; fi
has_integ "$tmp" || { echo "install: integration line missing after patch" >&2; rm -f "$tmp"; exit 1; }
# Never install a syntactically broken hook (that would disable enforcement).
bash -n "$tmp" || { echo "install: patched hook failed syntax check, not installing" >&2; rm -f "$tmp"; exit 1; }
# Explicit, umask-independent permissions on the enforcement hook.
chmod 0755 "$tmp" || { echo "install: cannot set hook permissions" >&2; rm -f "$tmp"; exit 1; }
# Backup only now, at the last step before the swap: a run that refuses or fails
# earlier must not overwrite the one backup with bytes it did not rewrite.
cp -p "$HOOK" "$HOOK.pre-capability.bak" || { echo "install: cannot back up the hook before rewriting it" >&2; rm -f "$tmp"; exit 1; }
mv "$tmp" "$HOOK" || { echo "install: cannot replace hook" >&2; rm -f "$tmp"; exit 1; }
echo "install: hook integrated"
