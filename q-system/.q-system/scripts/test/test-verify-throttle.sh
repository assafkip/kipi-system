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
# 3s, not 30: the verify's own children keep the lock until they end (test 11), so a
# 30s sleep left a 1s margin under KIPI_VERIFY_LOCK_WAIT=30.
bash "$T" "$tmp/fake.sh" "$tmp/t" 3 & pt=$!
sleep 1
kill -TERM $pt; wait $pt 2>/dev/null
sleep 0.5
if pgrep -f "fake.sh $tmp/t" >/dev/null; then no "verify child outlived the SIGTERMed holder"; else ok "SIGTERM takes the child down"; fi
bash "$T" "$tmp/fake.sh" "$tmp/t2" 0.1; grep -q end "$tmp/t2" && ok "lock free after SIGTERM" || no "lock held after SIGTERM"

# 10. The fleet's real kill path (review of #1261 r3): linear-worker.sh run_bounded
#     runs the job as its own group, then TERM -group, 5s, KILL -group. The verify's
#     cleanup is slow (verify.sh's EXIT trap), so TERM alone does not finish it.
#     After the KILL nothing of the verify may survive, and the lock must be free.
#     r3 put the child in a new session, so the KILL missed it and the lock freed.
cat > "$tmp/slow.sh" <<'EOF'
trap 'sleep 20; echo late-cleanup >> "$1"' TERM
echo start >> "$1"
sleep 60
EOF
set -m; bash "$T" "$tmp/slow.sh" "$tmp/g" & pj=$!; set +m
sleep 1
kill -TERM -- -"$pj" 2>/dev/null; sleep 5; kill -KILL -- -"$pj" 2>/dev/null
wait "$pj" 2>/dev/null; sleep 0.5
if pgrep -f "slow.sh $tmp/g" >/dev/null; then
  no "verify survived the group TERM+KILL"; pkill -KILL -f "slow.sh $tmp/g"
else ok "group TERM+KILL leaves no live verify"; fi
KIPI_VERIFY_LOCK_WAIT=0.5 bash "$T" "$tmp/fake.sh" "$tmp/g2" 0.1 2>/dev/null; rc=$?
[ "$rc" = 0 ] && grep -q end "$tmp/g2" && ok "lock free after group TERM+KILL" || no "lock not free after group kill (rc=$rc)"

# 11. TERM to the holder pid alone (review of #1261 r2): whatever of the verify
#     outlives the TERM keeps the lock, so the next run starts only after it ends.
cat > "$tmp/tail.sh" <<'EOF'
echo start >> "$1"
python3 -c 'import sys,time; time.sleep(2); open(sys.argv[1],"a").write("end %d\n" % int(time.time()*1000))' "$1"
EOF
bash "$T" "$tmp/tail.sh" "$tmp/o" & po=$!
sleep 0.7; kill -TERM "$po"; wait "$po" 2>/dev/null
bash "$T" "$tmp/fake.sh" "$tmp/o2" 0.1 2>/dev/null
# Let the orphan finish before judging: without this the check ran before any
# "end" line existed and passed against the pre-r2 throttle (a test that could not fail).
for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25; do grep -q end "$tmp/o" && break; sleep 0.2; done
python3 - "$tmp/o" "$tmp/o2" <<'EOF' && ok "TERMed holder: next run waits for its leftovers" || no "next run started while the TERMed verify ran on"
import sys
ends = [int(l.split()[1]) for l in open(sys.argv[1]) if l.startswith("end")]
nxt = [int(l.split()[1]) for l in open(sys.argv[2]) if l.startswith("start")]
assert nxt, "next run never started"
assert all(e <= nxt[0] for e in ends), (ends, nxt)
EOF

# 9. A leftover verify.lock DIRECTORY from r1 does not break the run (r2 minor).
mkdir -p "$tmp/state/verify.lock"
bash "$T" "$tmp/fake.sh" "$tmp/l" 0.1; grep -q end "$tmp/l" && ok "old lock directory is ignored" || no "old lock directory broke the run"

# 7. verify.sh routes through the throttle, and runs unthrottled when copied alone.
V="$HERE/../../verify.sh"
grep -q 'scripts/verify-throttle.sh' "$V" && ok "verify.sh calls the throttle" || no "verify.sh does not call the throttle"
grep -q '\[ -f "$_throttle" \]' "$V" && ok "verify.sh skips a missing throttle" || no "verify.sh requires the sibling file"

exit $fail
