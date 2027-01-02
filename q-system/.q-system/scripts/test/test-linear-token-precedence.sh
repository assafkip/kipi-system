#!/usr/bin/env bash
# ASK-7561: launchd jobs must write to Linear as Sana, not the founder.
# Drives all three kipi-system Linear resolvers under env -i with a fake HOME,
# so the proof is the resolver's own answer, never a grep of the source.
# The real ~/.config/kipi tokens are never read: each case gets a fresh HOME.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"
pass=0; fail=0
ok(){ echo "  ok   $1"; pass=$((pass+1)); }
no(){ echo "  FAIL $1"; fail=$((fail+1)); }

W="$(mktemp -d)" || { echo "FATAL: mktemp failed" >&2; exit 1; }
case "$W" in /tmp/*|/private/tmp/*|/var/folders/*|/private/var/folders/*) : ;;
  *) echo "FATAL: unexpected temp path '$W'" >&2; exit 1 ;;
esac
trap 'python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$W"' EXIT

PYTHON_BIN="$(command -v python3)"
[ -n "$PYTHON_BIN" ] || { echo "FATAL: python3 not found" >&2; exit 1; }

cat >"$W/probe.py" <<'PY'
import importlib.util
import sys
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
root = Path(sys.argv[1])
target = sys.argv[2]
paths = {
    "linear-sync": root / "q-system/.q-system/scripts/linear-sync.py",
    "prd_runner": root / "plugins/prd-os/scripts/prd_runner.py",
    "exec_ticket_gate": root / "q-system/.q-system/scripts/exec_ticket_gate.py",
}
spec = importlib.util.spec_from_file_location("resolver_under_test", paths[target])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
if target == "linear-sync":
    print(mod.linear_api_key())
elif target == "prd_runner":
    print(mod._linear_api_key())
else:
    seen = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"data": {}}'

    def fake_urlopen(req, timeout=8):
        seen["key"] = req.headers.get("Authorization", "")
        return _Resp()

    urllib.request.urlopen = fake_urlopen
    mod._linear("query { viewer { id } }", {})
    print(seen["key"])
PY

new_home(){ # $1 = case dir name; starts with both token files
  HOME_CASE="$W/$1"
  mkdir -p "$HOME_CASE/.config/kipi"
  printf 'fake-sana-token\n' >"$HOME_CASE/.config/kipi/linear-sana-token"
  printf 'fake-founder-key\n' >"$HOME_CASE/.config/kipi/linear-api-key"
}
resolve(){ # $1 = case dir, $2 = target, $3 = identity mode
  case "$3" in
    founder)
      env -i HOME="$1" PATH=/usr/bin:/bin KIPI_LINEAR_IDENTITY=founder \
        "$PYTHON_BIN" "$W/probe.py" "$ROOT" "$2"
      ;;
    no-sana)
      mv "$1/.config/kipi/linear-sana-token" "$1/linear-sana-token.removed"
      env -i HOME="$1" PATH=/usr/bin:/bin \
        "$PYTHON_BIN" "$W/probe.py" "$ROOT" "$2"
      ;;
    *)
      env -i HOME="$1" PATH=/usr/bin:/bin \
        "$PYTHON_BIN" "$W/probe.py" "$ROOT" "$2"
      ;;
  esac
}
check(){ # $1 = target, $2 = identity mode, $3 = expected
  local case_dir="${1}-${2}"
  new_home "$case_dir"
  local got
  got="$(resolve "$HOME_CASE" "$1" "$2")"
  if [ "$got" = "$3" ]; then
    ok "$1 / $2 -> $3"
  else
    no "$1 / $2 -> '$got', expected '$3'"
  fi
}

for target in linear-sync prd_runner exec_ticket_gate; do
  check "$target" empty fake-sana-token
  check "$target" founder fake-founder-key
  check "$target" no-sana fake-founder-key
done

echo "$pass passed, $fail failed"
[ "$fail" = 0 ]