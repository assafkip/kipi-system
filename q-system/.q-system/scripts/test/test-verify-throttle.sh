#!/usr/bin/env bash
# verify-throttle.sh: one verify.sh per machine, niced. 2026-12-16, load 470.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$HERE/../verify-throttle.sh"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
export KIPI_VERIFY_LOCK_DIR="$tmp/state" KIPI_VERIFY_LOCK_WAIT=30 KIPI_VERIFY_LOCK_POLL=0.1
unset CI KIPI_VERIFY_THROTTLED
fail=0
ok(){ echo "ok - $1"; }
no(){ echo "not ok - $1"; fail=1; }

# A fake verify: records start/end (ms) and its nice value, sleeps $2 seconds.
cat > "$tmp/fake.sh" <<'EOF'
python3 -c 'import time;print("start",int(time.time()*1000))' >> "$1"
ps -o nice= -p $$ | tr -d ' ' > "$1.nice"
[ "${KIPI_VERIFY_THROTTLED:-}" = 1 ] && echo flag >> "$1"
sleep "${2:-1}"
python3 -c 'import time;print("end",int(time.time()*1000))' >> "$1"
EOF

# 1. Six runs started together never overlap (the r1 race: 3 of 8 tries overlapped).
for i in 1 2 3 4 5 6; do bash "$T" "$tmp/fake.sh" "$tmp/r$i" 0.3 2>/dev/null & done; wait
python3 - "$tmp" <<'EOF' && ok "six concurrent runs never overlap" || no "runs overlapped"
import sys, glob
spans = []
for f in glob.glob(sys.argv[1] + "/r[0-9]"):
    d = dict(l.split() for l in open(f) if l.startswith(("start", "end")))
    spans.append((int(d["start"]), int(d["end"])))
spans.sort()
assert len(spans) == 6, spans
assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), spans
EOF

# 2. The run is niced.
[ "$(cat "$tmp/r1.nice")" -ge 10 ] && ok "run is niced ($(cat "$tmp/r1.nice"))" || no "run not niced"

# 3. The child sees the nested flag, so verify calling verify never takes the lock again.
grep -q flag "$tmp/r1" && ok "nested flag exported" || no "nested flag missing"

# 4. A crashed holder (SIGKILL) frees the lock: the kernel drops a flock with its process.
bash "$T" "$tmp/fake.sh" "$tmp/k" 30 & pk=$!
sleep 1; pkill -KILL -P $pk; kill -KILL $pk 2>/dev/null; wait $pk 2>/dev/null
bash "$T" "$tmp/fake.sh" "$tmp/c" 0.1; [ -f "$tmp/c" ] && grep -q end "$tmp/c" && ok "lock freed after a killed holder" || no "killed holder kept the lock"

# 5. A live holder past the wait budget is refused with 75 and the COLLISION marker
#    auto-commit.py classifies as transient.
bash "$T" "$tmp/fake.sh" "$tmp/h" 3 & ph=$!
sleep 0.5
out=$(KIPI_VERIFY_LOCK_WAIT=0.5 bash "$T" "$tmp/fake.sh" "$tmp/d" 0.1 2>&1); rc=$?
wait $ph
[ "$rc" = 75 ] && [ ! -f "$tmp/d" ] && ok "live holder past budget refuses (75)" || no "expected 75 and no run, got $rc"
case "$out" in *"verify.sh: COLLISION"*) ok "refusal carries verify.sh: COLLISION" ;; *) no "refusal lacks the COLLISION marker: $out" ;; esac

# 6. A failing verify still fails through the throttle.
printf 'exit 7\n' > "$tmp/bad.sh"; bash "$T" "$tmp/bad.sh"; rc=$?
[ "$rc" = 7 ] && ok "exit status passes through" || no "exit status lost ($rc)"

# 8. SIGTERM to the holder takes its verify down before the lock frees (r2 major).
bash "$T" "$tmp/fake.sh" "$tmp/t" 30 & pt=$!
sleep 1
kill -TERM $pt; wait $pt 2>/dev/null
sleep 0.5
if pgrep -f "fake.sh $tmp/t" >/dev/null; then no "verify child outlived the SIGTERMed holder"; else ok "SIGTERM takes the child down"; fi
bash "$T" "$tmp/fake.sh" "$tmp/t2" 0.1; grep -q end "$tmp/t2" && ok "lock free after SIGTERM" || no "lock held after SIGTERM"

# 9. A leftover verify.lock DIRECTORY from r1 does not break the run (r2 minor).
mkdir -p "$tmp/state/verify.lock"
bash "$T" "$tmp/fake.sh" "$tmp/l" 0.1; grep -q end "$tmp/l" && ok "old lock directory is ignored" || no "old lock directory broke the run"

# 7. verify.sh routes through the throttle, and runs unthrottled when copied alone.
V="$HERE/../../verify.sh"
grep -q 'scripts/verify-throttle.sh' "$V" && ok "verify.sh calls the throttle" || no "verify.sh does not call the throttle"
grep -q '\[ -f "$_throttle" \]' "$V" && ok "verify.sh skips a missing throttle" || no "verify.sh requires the sibling file"

exit $fail
