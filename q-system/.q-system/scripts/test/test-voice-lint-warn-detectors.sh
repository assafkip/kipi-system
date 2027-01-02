#!/usr/bin/env bash
# The two note rules print and exit 0; his blocking rules exit 2; a deleted rule prints nothing.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
VL="$ROOT/q-system/.q-system/scripts/voice-lint.py"
fail() { echo "FAIL: $1" >&2; exit 1; }
T="$(mktemp -d)"

run() { printf '%s\n' "$1" > "$T/d.md"; OUT="$(python3 "$VL" "$T/d.md" 2>&1)" && RC=0 || RC=$?; }

run 'It ran on Monday. It ran on Tuesday. It ran on Friday.'
grep -q "rule-of-three" <<<"$OUT" || fail "three same openers not noted: $OUT"
[ "$RC" -eq 0 ] || fail "rule-of-three exited $RC, a note must exit 0: $OUT"

run 'McKinsey says 70% of them fail.'
grep -q "stats-citation" <<<"$OUT" || fail "a cited statistic not noted: $OUT"
[ "$RC" -eq 0 ] || fail "stats-citation exited $RC, a note must exit 0: $OUT"

run 'Just checking in on the build.'
[ "$RC" -eq 2 ] || fail "his phrase exited $RC, it must block: $OUT"

for t in 'Importantly, the gate holds.' 'The result? A cleaner pipeline.' 'We leverage it.'; do
  run "$t"
  [ "$RC" -eq 0 ] && grep -q "clean" <<<"$OUT" || fail "a deleted rule still speaks on '$t': $OUT"
done

echo "PASS: two notes exit 0, his phrase blocks, three deleted rules are silent"
