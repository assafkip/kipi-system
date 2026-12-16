#!/usr/bin/env bash
# verify-throttle.sh: one verify.sh per machine, niced. 2026-12-16, load 470.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$HERE/../verify-throttle.sh"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
export KIPI_VERIFY_LOCK_DIR="$tmp/state" KIPI_VERIFY_LOCK_WAIT=30
unset CI KIPI_VERIFY_THROTTLED
fail=0
ok(){ echo "ok - $1"; }
no(){ echo "not ok - $1"; fail=1; }

# A fake verify that records its start and end, and its nice value.
cat > "$tmp/fake.sh" <<'EOF'
echo "start $(date +%s%N)" >> "$1"; ps -o nice= -p $$ | tr -d ' ' > "$1.nice"
[ "${KIPI_VERIFY_THROTTLED:-}" = 1 ] && echo flag >> "$1"
sleep 2; echo "end $(date +%s%N)" >> "$1"
EOF

# 1. Two runs at once take turns: the second starts after the first ends.
bash "$T" "$tmp/fake.sh" "$tmp/a" & p1=$!
sleep 0.5
bash "$T" "$tmp/fake.sh" "$tmp/b" & p2=$!
wait $p1 $p2
a_end=$(awk '/^end/{print $2}' "$tmp/a"); b_start=$(awk '/^start/{print $2}' "$tmp/b")
[ -n "$a_end" ] && [ -n "$b_start" ] && [ "$b_start" -ge "$a_end" ] && ok "second run waits for the first" || no "runs overlapped (a_end=$a_end b_start=$b_start)"

# 2. The run is niced.
[ "$(cat "$tmp/a.nice")" -ge 10 ] && ok "run is niced ($(cat "$tmp/a.nice"))" || no "run not niced ($(cat "$tmp/a.nice"))"

# 3. The child sees the nested flag, so verify calling verify never takes the lock again.
grep -q flag "$tmp/a" && ok "nested flag exported" || no "nested flag missing"

# 4. The lock is released after the run.
[ ! -d "$tmp/state/verify.lock" ] && ok "lock released" || no "lock left behind"

# 5. A stale lock (dead holder pid) is taken over.
mkdir -p "$tmp/state/verify.lock"; echo 999999 > "$tmp/state/verify.lock/pid"
bash "$T" "$tmp/fake.sh" "$tmp/c" & pc=$!
for _ in $(seq 1 30); do kill -0 $pc 2>/dev/null || break; sleep 0.5; done
kill $pc 2>/dev/null; wait $pc 2>/dev/null; [ -f "$tmp/c" ] && ok "stale lock taken over" || no "stale lock blocked the run"

# 6. A live holder past the wait budget is refused with 75, not piled onto.
mkdir -p "$tmp/state/verify.lock"; echo $$ > "$tmp/state/verify.lock/pid"
KIPI_VERIFY_LOCK_WAIT=1 bash "$T" "$tmp/fake.sh" "$tmp/d" 2>/dev/null; rc=$?
[ "$rc" = 75 ] && [ ! -f "$tmp/d" ] && ok "live holder past budget refuses (75)" || no "expected 75 and no run, got $rc"
rm -rf "$tmp/state/verify.lock"

# 7. verify.sh itself routes through the throttle.
grep -q 'scripts/verify-throttle.sh' "$HERE/../../verify.sh" && ok "verify.sh calls the throttle" || no "verify.sh does not call the throttle"

exit $fail
