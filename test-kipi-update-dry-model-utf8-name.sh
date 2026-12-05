#!/bin/bash
# ASK-5863: the dry-run model's file-list awks must survive a 4-byte UTF-8 name.
#
# THE SCAR. Fleet dry run 2026-12-05: three of 13 instances
# printed "ERROR: could not list the tree for the dry-run model" and produced no
# MODELED_FINAL_TREE. Cause: macOS awk in a UTF-8 locale aborts with "multibyte
# conversion failure" on a venv alias named with U+1D70B, so model_plan_copy
# returned 1. The fix runs those awks under LC_ALL=C.
#
# Held here: model_plan_copy and model_copy_tree succeed on a tree holding such a
# name, run under an explicit UTF-8 locale. One mutant drops LC_ALL=C from the plan
# awk and must turn the check red. Only throwaway temp dirs are touched.
#
# Run: bash test-kipi-update-dry-model-utf8-name.sh
set -uo pipefail

REAL="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"
trap 'rm -r -- "$T" 2>/dev/null || true' EXIT
FAILURES=0
pass() { echo "  OK: $1"; }
fail() { echo "  FAIL: $1"; FAILURES=$((FAILURES + 1)); }

extract_helpers() {
  sed -n '/^MODEL_CLONE_MIN_BYTES=/,/^model_space_preflight() {/p' "$1" | sed '$d'
}

# Prints "ok" when plan and copy both succeed and the odd name reaches the copy.
run_model() {
  local script="$1" dir="$2"
  mkdir -p "$dir/src/bin" "$dir/scratch/instance"
  echo tracked > "$dir/src/a.txt"
  # Built from bytes, not typed, so no editor can normalize it away.
  printf 'x' > "$dir/src/bin/$(printf '\360\235\234\213')thon"
  LC_ALL=en_US.UTF-8 /bin/bash -c '
    set -uo pipefail
    eval "$(cat "$1")"
    MODEL_EXCLUDES=(--exclude=.git)
    model_plan_copy "$2/src" "$2/scratch" 2>/dev/null || { echo plan_failed; exit 0; }
    model_copy_tree "$2/src" "$2/scratch/instance" "$2/scratch/large-files" >/dev/null 2>&1 ||
      { echo copy_failed; exit 0; }
    [ -f "$2/scratch/instance/bin/$(printf "\360\235\234\213")thon" ] && echo ok || echo name_missing
  ' _ <(extract_helpers "$script") "$dir"
}

echo "=== real script ==="
R="$(run_model "$REAL/kipi-update.sh" "$T/real")"
[ "$R" = "ok" ] && pass "plan and copy survive a 4-byte UTF-8 name" ||
  fail "plan or copy failed on a 4-byte UTF-8 name ($R)"

echo "=== negative self-test ==="
python3 - "$REAL/kipi-update.sh" "$T/m1.sh" <<'PY'
import sys
s = open(sys.argv[1]).read()
old = 'plan="$(LC_ALL=C awk -v t='
if s.count(old) != 1:
    raise SystemExit(1)
open(sys.argv[2], "w").write(s.replace(old, 'plan="$(awk -v t='))
PY
if [ $? -ne 0 ]; then
  fail "[mutant 1] mutation did not apply; this test is stale"
else
  M="$(run_model "$T/m1.sh" "$T/mut")"
  [ "$M" = "plan_failed" ] && pass "[mutant 1] dropping LC_ALL=C is caught" ||
    fail "[mutant 1] dropping LC_ALL=C was not caught ($M)"
fi

echo ""
[ "$FAILURES" -eq 0 ] && echo "ALL PASS" || { echo "$FAILURES FAILURE(S)"; exit 1; }
