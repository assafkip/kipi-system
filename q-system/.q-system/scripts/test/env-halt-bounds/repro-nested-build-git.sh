#!/usr/bin/env bash
# A NESTED FLEET BUILD REACHES REAL GIT (ASK-3817 review, major). The outer real
# fleet-run.sh starts an inner real fleet-run.sh. Each installs its own git guard;
# the inner builder's plain `git status` must not exec between the two wrappers
# until the external timeout kills it. The marker is written only after git
# returns, so a wrapper loop leaves it absent.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
FLEET="$ROOT/q-system/.q-system/scripts/fleet-run.sh"
WORK="$(mktemp -d)"
trap '/bin/rm -rf "$WORK"' EXIT
mkdir -p "$WORK/home" "$WORK/state" "$WORK/stub"
cat > "$WORK/stub/opencode" <<'SH'
#!/usr/bin/env bash
dir=""; prev=""
for a in "$@"; do [ "$prev" = "--dir" ] && dir="$a"; prev="$a"; done
if [ "${TEST_NESTED:-}" = outer ]; then
  TEST_NESTED=inner
  TEST_OUTER_GUARD="${KIPI_FLEET_GIT_GUARD_DIR:-}"
  TEST_GIT_CMD='export PATH="$TEST_OUTER_GUARD:$PATH"; git status --short && echo ok > "$TEST_STATUS_MARKER"'
  export TEST_NESTED TEST_OUTER_GUARD TEST_GIT_CMD
  bash "$TEST_FLEET" build --model bedrock:us.amazon.ergo-1.0 --dir "$dir" -- "inner build"
  exit $?
fi
shell="$(python3 -c 'import json,os; print(json.loads(os.environ.get("OPENCODE_CONFIG_CONTENT", "{}")).get("shell", ""))')"
if [ -n "$shell" ]; then
  "$shell" -c "cd '$dir' && ${TEST_GIT_CMD:-true}
echo 'builder edit' > builder-edit.txt"
else
  cd "$dir" || exit 1
  eval "${TEST_GIT_CMD:-true}"
  echo "builder edit" > builder-edit.txt
fi
exit 0
SH
chmod +x "$WORK/stub/opencode"

tree="$WORK/tree"
mkdir -p "$tree"
git init --quiet "$tree"
git -C "$tree" config user.email t@t
git -C "$tree" config user.name t
echo base > "$tree/f.txt"
git -C "$tree" add f.txt
git -C "$tree" commit --quiet -m base
marker="$WORK/git-status.ok"
export HOME="$WORK/home" KIPI_STATE_DIR="$WORK/state" KIPI_OPENCODE_BIN="$WORK/stub/opencode"
export KIPI_BEDROCK_PROBE=true TEST_NESTED=outer TEST_FLEET="$FLEET" TEST_STATUS_MARKER="$marker"
export KIPI_FLEET_SHELL_TIMEOUT=3
python3 - "$FLEET" "$tree" "$WORK/nested.out" <<'PY'
import subprocess, sys
with open(sys.argv[3], "w") as out:
    try:
        subprocess.run(["bash", sys.argv[1], "build", "--model", "bedrock:us.amazon.ergo-1.0",
                        "--dir", sys.argv[2], "--", "outer build"],
                       stdout=out, stderr=subprocess.STDOUT, timeout=15)
    except subprocess.TimeoutExpired:
        pass
PY
printf 'nested git_status=%s\n' "$([ -f "$marker" ] && echo 1 || echo 0)"