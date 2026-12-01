#!/bin/bash
# ASK-5866: MODELED_FINAL_STATE_SHA256 must not change between two dry runs of
# the same code on the same inputs.
#
# THE SCAR. 2026-11-28: two runs on one frozen snapshot of 5 instances gave 5 of
# 5 different state digests while every MODELED_FINAL_TREE matched. A per-path
# dump of two brag runs found three differing paths, all run exhaust:
# .claude-integrity-armed (timestamp), claude-integrity-baseline.json
# (re-baselined each run) and a __pycache__ .pyc. This test runs the script's own
# worktree_digest on a fixture tree: rewriting those exhaust bytes must not move
# the digest, a real content change must, and one mutant per decision point
# (the exhaust-content skip, the bytecode skip) proves each check can go red.
#
# Run: bash test-kipi-update-digest-stable.sh
set -uo pipefail

REAL="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"
trap 'rm -r -- "$T" 2>/dev/null || true' EXIT
FAILURES=0
pass() { echo "  OK: $1"; }
fail() { echo "  FAIL: $1"; FAILURES=$((FAILURES + 1)); }

# Prints the digest of tree $2 using the function and list in script $1.
digest_with() {
  local defs="$T/defs.$$.sh"
  sed -n '/^SYSTEM_NEVER_COMMIT=(/,/^)/p' "$1" > "$defs"
  sed -n '/^worktree_digest() {/,/^}/p' "$1" >> "$defs"
  /bin/bash -c '. "$1" && worktree_digest "$2"' _ "$defs" "$2"
}

make_tree() {
  local d="$1"
  mkdir -p "$d/q-system/.q-system/scripts/__pycache__"
  echo "real content" > "$d/q-system/notes.md"
  echo "armed 2026-11-28T10:00:00Z" > "$d/q-system/.q-system/.claude-integrity-armed"
  echo '{"at": "2026-11-28T10:00:00Z"}' > "$d/q-system/.q-system/claude-integrity-baseline.json"
  echo "bytecode run 1" > "$d/q-system/.q-system/scripts/__pycache__/tripwire.cpython-314.pyc"
}

# What a second run leaves behind: new timestamps, new bytecode, one more .pyc.
rerun_exhaust() {
  local d="$1"
  echo "armed 2026-11-28T11:11:11Z" > "$d/q-system/.q-system/.claude-integrity-armed"
  echo '{"at": "2026-11-28T11:11:11Z"}' > "$d/q-system/.q-system/claude-integrity-baseline.json"
  echo "bytecode run 2" > "$d/q-system/.q-system/scripts/__pycache__/tripwire.cpython-314.pyc"
  echo "stray" > "$d/q-system/.q-system/scripts/stray.pyc"
}

# Returns "stable" or "moved" for script $1 across a second run's exhaust.
stability() {
  local script="$1" d="$T/$2"
  make_tree "$d"
  local a b
  a="$(digest_with "$script" "$d")"
  rerun_exhaust "$d"
  b="$(digest_with "$script" "$d")"
  [ -n "$a" ] && [ "$a" = "$b" ] && echo stable || echo moved
}

echo "=== run exhaust does not move the digest ==="
[ "$(stability "$REAL/kipi-update.sh" base)" = "stable" ] &&
  pass "new timestamps and bytecode leave the digest unchanged" ||
  fail "run exhaust moved the digest"

echo "=== controls: real changes still move it ==="
make_tree "$T/c1"; A="$(digest_with "$REAL/kipi-update.sh" "$T/c1")"
echo "edited" > "$T/c1/q-system/notes.md"
[ "$A" != "$(digest_with "$REAL/kipi-update.sh" "$T/c1")" ] &&
  pass "a content change in a real file moves the digest" ||
  fail "a real content change did not move the digest"
make_tree "$T/c2"; A="$(digest_with "$REAL/kipi-update.sh" "$T/c2")"
mv "$T/c2/q-system/.q-system/.claude-integrity-armed" "$T/c2/q-system/.q-system/armed.moved"
[ "$A" != "$(digest_with "$REAL/kipi-update.sh" "$T/c2")" ] &&
  pass "an exhaust file appearing or vanishing still moves the digest (path is hashed)" ||
  fail "an exhaust file's presence is no longer hashed"

echo "=== negative self-tests: one mutant per decision point ==="
mutate() {   # $1 out, $2 old, $3 new
  python3 - "$REAL/kipi-update.sh" "$1" "$2" "$3" <<'PY'
import sys
src, out, old, new = sys.argv[1:5]
s = open(src).read()
if s.count(old) != 1:
    raise SystemExit(1)
open(out, "w").write(s.replace(old, new))
PY
}
if mutate "$T/m1.sh" '        elif relative in volatile:
            pass
' ''; then
  [ "$(stability "$T/m1.sh" m1)" = "moved" ] &&
    pass "[mutant 1] hashing exhaust content is caught" ||
    fail "[mutant 1] hashing exhaust content was not caught"
else fail "[mutant 1] mutation did not apply; this test is stale"; fi
if mutate "$T/m2.sh" 'directories + [f for f in files if not f.endswith(".pyc")]' 'directories + files'; then
  [ "$(stability "$T/m2.sh" m2)" = "moved" ] &&
    pass "[mutant 2] hashing bytecode is caught" ||
    fail "[mutant 2] hashing bytecode was not caught"
else fail "[mutant 2] mutation did not apply; this test is stale"; fi

echo ""
if [ "$FAILURES" = "0" ]; then echo "PASS"; exit 0; else echo "FAIL ($FAILURES)"; exit 1; fi
