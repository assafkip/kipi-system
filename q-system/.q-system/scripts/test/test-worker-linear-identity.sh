#!/usr/bin/env bash
# ASK-7533: the worker must carry the Sana Linear identity when launchd gives it a bare env.
# Drives the REAL consulting check (automation/check_linear_identity.py) against a fake HOME,
# so the proof is the check's own verdict, not a grep of the helper. Never touches the real token.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(cd "$HERE/.." && pwd)"
CHECK="${KIPI_CHECK_LINEAR_IDENTITY:-$HOME/projects/consulting/automation/check_linear_identity.py}"
pass=0; fail=0
ok(){ echo "  ok   $1"; pass=$((pass+1)); }
no(){ echo "  FAIL $1"; fail=$((fail+1)); }
FH="$(mktemp -d)"
trap 'python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$FH"' EXIT
mkdir -p "$FH/.config/kipi"
# A box without the consulting checkout (CI) must still run every assertion, never skip: fall back to a
# stand-in that mirrors the real check's resolve(): env == Sana token file -> pass, else founder -> exit 2.
if [ ! -f "$CHECK" ]; then
  CHECK="$FH/stub_check.py"
  cat >"$CHECK" <<'PY'
import os, sys
from pathlib import Path
h = Path.home() / ".config/kipi"
env = os.environ.get("KIPI_LINEAR_API_KEY", "").strip()
sana = (h / "linear-sana-token").read_text().strip() if (h / "linear-sana-token").exists() else ""
sys.exit(0 if env and env == sana else 2)
PY
  echo "  note consulting checker absent: using the stand-in"
fi
printf 'fake-sana-token\n' >"$FH/.config/kipi/linear-sana-token"
printf 'fake-founder-key\n' >"$FH/.config/kipi/linear-api-key"
# The check also wants the managed ~/.zshenv block present (it is, on the real machine); fake it.
printf '# kipi Linear identity: Sana (managed)\n' >"$FH/.zshenv"

verdict(){ # $1 = with | without the helper, in a launchd-like bare env
  if [ "$1" = with ]; then
    env -i HOME="$FH" PATH="$PATH" bash -c ". '$SCRIPTS/linear-identity-env.sh'; python3 '$CHECK' --quiet >/dev/null 2>&1; echo \$?"
  else
    env -i HOME="$FH" PATH="$PATH" bash -c "python3 '$CHECK' --quiet >/dev/null 2>&1; echo \$?"
  fi
}
# Negative control: without the helper the bare env must fail (what origin/main does).
[ "$(verdict without)" = 2 ] && ok "bare launchd env falls back to the founder (check exits 2)" || no "negative control did not fail"
[ "$(verdict with)" = 0 ] && ok "helper makes the check pass as Sana" || no "helper did not give the Sana identity"
r="$(env -i HOME="$FH" PATH="$PATH" KIPI_LINEAR_IDENTITY=founder bash -c ". '$SCRIPTS/linear-identity-env.sh'; echo \"[\${KIPI_LINEAR_API_KEY:-}]\"")"
[ "$r" = "[]" ] && ok "KIPI_LINEAR_IDENTITY=founder leaves the key unset" || no "founder opt-out overridden"
r="$(env -i HOME="$FH" PATH="$PATH" KIPI_LINEAR_API_KEY=preset bash -c ". '$SCRIPTS/linear-identity-env.sh'; echo \$KIPI_LINEAR_API_KEY")"
[ "$r" = preset ] && ok "a preset key is kept" || no "preset key overwritten"
r="$(env -i HOME="$FH" PATH="$PATH" bash -c ". '$SCRIPTS/linear-identity-env.sh'" 2>&1)"
[ -z "$r" ] && ok "sourcing prints nothing" || no "sourcing printed output"
mv "$FH/.config/kipi/linear-sana-token" "$FH/tok.bak"
r="$(env -i HOME="$FH" PATH="$PATH" bash -c "set -u; . '$SCRIPTS/linear-identity-env.sh'; echo \"[\${KIPI_LINEAR_API_KEY:-}]\"")"
[ "$r" = "[]" ] && ok "missing token file is a quiet no-op under set -u" || no "missing token file broke the helper"
grep -q '^\. "\$SCRIPT_DIR/linear-identity-env.sh"' "$SCRIPTS/linear-worker.sh" && ok "linear-worker.sh sources the helper" || no "linear-worker.sh does not source the helper"
echo "$pass passed, $fail failed"; [ "$fail" = 0 ]
