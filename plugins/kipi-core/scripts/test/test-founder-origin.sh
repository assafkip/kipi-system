#!/usr/bin/env bash
# test-founder-origin.sh - ASK-7150: the approve command marks a grant made in the
# founder's own terminal (<hash>.founder, written before the token) and refuses to run
# under a `claude` process. The rule gate keeps a marked token and sweeps the rest.
#
# The approve script is copied next to a STUB capability-token.sh, so this tests the
# script's own logic only and never reaches the live store or the signing backend.
# Exit 0 = all pass.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/../kipi-approve"
T="$(mktemp -d "${TMPDIR:-/tmp}/founder-origin.XXXXXX")"
trap '/bin/rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/store"
cp "$SRC" "$T/bin/approve"
cat > "$T/bin/capability-token.sh" <<'EOF'
#!/usr/bin/env bash
# stub mint: writes the token where the real one would, or fails on request
[ "${STUB_FAIL:-0}" = "1" ] && exit 1
[ -e "$CAPABILITY_TOKEN_DIR/$2.founder" ] || { echo "stub: no mark before mint" >&2; exit 9; }
printf '999' > "$CAPABILITY_TOKEN_DIR/$2.token"
EOF
chmod +x "$T/bin/approve" "$T/bin/capability-token.sh"

H="$(printf 'a%.0s' $(seq 64))"
FAIL=0
ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; FAIL=1; }
run() { env CAPABILITY_TOKEN_TEST=1 CAPABILITY_TOKEN_DIR="$T/store" "$@"; }
reset() { /bin/rm -f "$T/store/"*; }

# 1. founder's terminal: marked, token minted after the mark
reset
run CAPABILITY_TOKEN_ANCESTRY="zsh login iTerm2" bash "$T/bin/approve" "$H" >/dev/null 2>&1; rc=$?
if [ "$rc" -eq 0 ] && [ -f "$T/store/$H.token" ] && grep -q '^founder-shell ' "$T/store/$H.founder"; then
  ok "founder terminal: token and mark written"
else bad "founder terminal: rc=$rc"; fi

# 2. inside a Claude session: refused, nothing written
reset
run CAPABILITY_TOKEN_ANCESTRY="zsh claude zsh login" bash "$T/bin/approve" "$H" >/dev/null 2>&1; rc=$?
if [ "$rc" -eq 3 ] && [ ! -e "$T/store/$H.token" ] && [ ! -e "$T/store/$H.founder" ]; then
  ok "claude ancestor: refused, store untouched"
else bad "claude ancestor: rc=$rc"; fi

# 3. no override: the real process walk. This test runs inside an agent session or CI;
#    in an agent session it must refuse, in CI (no claude ancestor) it must mint.
reset
run bash "$T/bin/approve" "$H" >/dev/null 2>&1; rc=$?
real=""; p=$$
while [ -n "$p" ] && [ "$p" -gt 1 ]; do
  real="$real $(ps -o comm= -p "$p" | awk '{n=split($0,a,"/"); print a[n]}')"; p="$(ps -o ppid= -p "$p" | tr -d ' ')"
done
case " $real " in
  *" claude "*) [ "$rc" -eq 3 ] && ok "real walk under claude: refused" || bad "real walk under claude: rc=$rc" ;;
  *) [ "$rc" -eq 0 ] && ok "real walk outside claude: minted" || bad "real walk outside claude: rc=$rc" ;;
esac

# 4. mint fails: the mark does not outlive it
reset
run STUB_FAIL=1 CAPABILITY_TOKEN_ANCESTRY="zsh login" bash "$T/bin/approve" "$H" >/dev/null 2>&1; rc=$?
if [ "$rc" -ne 0 ] && [ ! -e "$T/store/$H.founder" ]; then ok "failed mint: mark removed"
else bad "failed mint: rc=$rc"; fi

# 5. a hash that is not 64 hex chars never names a file
reset
run CAPABILITY_TOKEN_ANCESTRY="zsh login" bash "$T/bin/approve" "../x" >/dev/null 2>&1; rc=$?
if [ "$rc" -eq 2 ] && [ -z "$(ls -A "$T/store")" ]; then ok "bad hash: refused"
else bad "bad hash: rc=$rc"; fi

# 6. the seam is read against the ACCOUNT's store, not $HOME's: with HOME moved and the
#    dir pointed at the account's real store, the ancestry override must be ignored.
#    Only run where the real walk refuses (a claude ancestor), because then the script
#    exits before it writes anything; elsewhere this case would reach the live store.
case " $real " in
  *" claude "*)
    acct="$(eval "cd ~$(id -un)" && pwd -P)"
    env HOME="$T" CAPABILITY_TOKEN_TEST=1 CAPABILITY_TOKEN_DIR="$acct/.claude/approvals" \
      CAPABILITY_TOKEN_ANCESTRY="zsh login" bash "$T/bin/approve" "$H" >/dev/null 2>&1; rc=$?
    [ "$rc" -eq 3 ] && ok "seam pointed at the account store: ignored, refused" \
      || bad "seam pointed at the account store was honored: rc=$rc" ;;
  *) echo "skip seam-vs-account-store (no claude ancestor; the case would reach the live store)" ;;
esac

exit "$FAIL"
