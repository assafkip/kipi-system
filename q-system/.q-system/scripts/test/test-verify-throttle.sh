#!/usr/bin/env bash
# verify-throttle.sh: one verify.sh per machine, niced. 2026-12-16, load 470.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="${KIPI_TEST_THROTTLE:-$HERE/../verify-throttle.sh}"  # the override runs these cases on an older copy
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
# The full path: the watcher's own arguments also name the run, and it stays while a leftover has the lock.
if pgrep -f "$tmp/fake.sh $tmp/t" >/dev/null; then no "verify child outlived the SIGTERMed holder"; else ok "SIGTERM takes the child down"; fi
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

# 12. ASK-7444: a holder far past its limit is ended, the lock frees and the next waiter runs.
#     A process the verify did not start is left alone, whatever its name.
noted="$tmp/state/verify-holder-limit.log"
cp "$tmp/slow.sh" "$tmp/stuck.sh"
bash "$tmp/stuck.sh" "$tmp/by" & by=$!
KIPI_VERIFY_HOLD_LIMIT=2 bash "$T" "$tmp/stuck.sh" "$tmp/s" 2>"$tmp/s.err" & ps_=$!
sleep 0.7
KIPI_VERIFY_LOCK_WAIT=25 bash "$T" "$tmp/fake.sh" "$tmp/s2" 0.1 2>/dev/null; rc=$?
wait "$ps_" 2>/dev/null; hrc=$?
[ "$rc" = 0 ] && grep -q end "$tmp/s2" && [ "$hrc" -gt 128 ] && ok "holder past its limit loses the lock" || no "stuck holder kept the lock (next rc=$rc, holder rc=$hrc)"
if pgrep -f "stuck.sh $tmp/s\$" >/dev/null; then no "the stuck verify lives on"; else ok "nothing of the stuck verify is left"; fi
kill -0 "$by" 2>/dev/null && ok "a process the wrapper did not start is left alone" || no "the limit ended a bystander"
kill -KILL "$by" 2>/dev/null; wait "$by" 2>/dev/null
[ "$(grep -c "ended stuck.sh .*% of one core" "$noted" 2>/dev/null)" = 1 ] && grep -q "^verify.sh: COLLISION.*ended stuck.sh" "$tmp/s.err" \
  && ok "one log line names the run and its share; the caller reads COLLISION" || no "log line: $(cat "$noted" "$tmp/s.err" 2>/dev/null)"

# 13. A normal run ends by itself: no line, and its watcher is gone with it.
: > "$noted"
KIPI_VERIFY_HOLD_LIMIT=3 bash "$T" "$tmp/fake.sh" "$tmp/n" 0.2; rc=$?
sleep 3.5
[ "$rc" = 0 ] && [ ! -s "$noted" ] && ok "a run inside its limit is untouched" || no "normal run: rc=$rc, log $(cat "$noted")"
if pgrep -f "verify-holder-limit.py.*fake.sh $tmp/n" >/dev/null; then no "watcher outlived its verify"; else ok "watcher ends with its verify"; fi

# 14. The fleet group kill takes the watcher too, so a killed job leaves nothing behind.
set -m; KIPI_VERIFY_HOLD_LIMIT=60 bash "$T" "$tmp/fake.sh" "$tmp/w" 40 & pw=$!; set +m
sleep 1; pgrep -g "$pw" -f verify-holder-limit.py >/dev/null && ok "watcher runs in the job group" || no "watcher is not in the job group"
kill -KILL -- -"$pw" 2>/dev/null; wait "$pw" 2>/dev/null; sleep 0.3
if pgrep -g "$pw" >/dev/null; then no "group kill left a process"; else ok "group kill leaves nothing"; fi

# 15. PR #1526: the check is gone at the hard kill and its number, 50, belongs to another
#     program with a child, 60. Only what the first list named, and its new child 52, is ended.
got="$(python3 - "$(dirname "$T")/verify-holder-limit.py" <<'PY'
import importlib.util, sys
s = importlib.util.spec_from_file_location("h", sys.argv[1]); h = importlib.util.module_from_spec(s); s.loader.exec_module(h)
now = {50: (1, "new", 0), 60: (50, "new", 0), 51: (1, "old", 0), 52: (51, "new", 0)}
print(sorted(p for p, st in h.last([(50, "old"), (51, "old")], now) if now[p][1] == st))
PY
)"
[ "$got" = "[51, 52]" ] && ok "a reused number is not ended, a survivor and its new child are" || no "hard kill list with a reused number: $got"

# The line (ASK-7444, 2026-12-23): nine commits waited, one for 53 minutes, while a commit that
# had joined 13 minutes earlier ran. The cases below wait for an event, not for a guess of time.
line="$tmp/state/verify-line"
cat > "$tmp/gate.sh" <<'EOF'
echo start >> "$1"
while [ ! -f "$1.go" ]; do sleep 0.1; done
EOF
cat > "$tmp/turn.sh" <<'EOF'
echo "$2" >> "$1"
EOF
until_(){ local i; for i in $(seq 1 300); do eval "$1" && return 0; sleep 0.1; done; echo "# gave up on: $1"; return 1; }
queued(){ until_ "grep -q '^verify-throttle: ' '$1' 2>/dev/null"; }
hold(){ bash "$T" "$tmp/gate.sh" "$tmp/$1" 2>/dev/null & held=$!; until_ "[ -s '$tmp/$1' ]"; }

# 16. The first to come is the first to run, also when a later one looks at the lock more often.
hold f; KIPI_VERIFY_LOCK_POLL=2 bash "$T" "$tmp/turn.sh" "$tmp/f.turns" first 2>"$tmp/f1.err" & a=$!
queued "$tmp/f1.err"
KIPI_VERIFY_LOCK_POLL=0.1 bash "$T" "$tmp/turn.sh" "$tmp/f.turns" second 2>"$tmp/f2.err" & b=$!
queued "$tmp/f2.err"; touch "$tmp/f.go"; wait "$held" "$a" "$b"
got="$(paste -sd' ' "$tmp/f.turns")"
[ "$got" = "first second" ] && ok "waiters run in the order they came" || no "order was: $got"
[ -z "$(ls "$line" 2>/dev/null)" ] && ok "a run leaves nothing in the line" || no "left in the line: $(ls "$line")"

# 17. The message tells the place in line and how long the runner has been going.
grep -qE 'place 2 of 2 in line.*running for [0-9]+ min' "$tmp/f2.err" && ok "a waiter is told its place and the run ahead" || no "message: $(cat "$tmp/f2.err")"

# 18. A waiter that was killed does not hold up the ones behind it.
hold d; bash "$T" "$tmp/turn.sh" "$tmp/d.turns" dead 2>"$tmp/d1.err" & a=$!
queued "$tmp/d1.err"; kill -KILL "$a"; wait "$a" 2>/dev/null; touch "$tmp/d.go"; wait "$held"
KIPI_VERIFY_LOCK_WAIT=10 bash "$T" "$tmp/turn.sh" "$tmp/d.turns" behind 2>/dev/null; rc=$?
[ "$rc" = 0 ] && [ "$(cat "$tmp/d.turns")" = behind ] && ok "a dead waiter is skipped" || no "dead waiter: rc=$rc"

# 19. A waiter that is stopped (Ctrl-Z) keeps its place but does not hold up the line.
hold z; bash "$T" "$tmp/turn.sh" "$tmp/z.turns" stopped 2>"$tmp/z1.err" & a=$!
queued "$tmp/z1.err"; kill -STOP "$a"; touch "$tmp/z.go"; wait "$held"
KIPI_VERIFY_LINE_STALE=1 KIPI_VERIFY_LOCK_WAIT=15 bash "$T" "$tmp/turn.sh" "$tmp/z.turns" behind 2>/dev/null; rc=$?
kill -CONT "$a"; wait "$a"
got="$(paste -sd' ' "$tmp/z.turns")"
[ "$rc" = 0 ] && [ "$got" = "behind stopped" ] && ok "a stopped waiter is passed, and runs when it wakes" || no "stopped waiter: rc=$rc, ran: $got"

# 20. A cleanup of the folder does not cost a waiter its place.
hold cl; bash "$T" "$tmp/turn.sh" "$tmp/cl.turns" first 2>"$tmp/cl1.err" & a=$!
queued "$tmp/cl1.err"; was="$(ls "$line" 2>/dev/null)"; [ -z "$was" ] || rm "$line/$was"
until_ "[ -n \"\$(ls '$line' 2>/dev/null)\" ]"
[ -n "$was" ] && [ "$(ls "$line")" = "$was" ] && ok "a removed ticket comes back at its old place" || no "ticket was '$was', now '$(ls "$line" 2>/dev/null)'"
touch "$tmp/cl.go"; wait "$held" "$a"

# 21. Waiting has no time limit of its own.
hold u; KIPI_VERIFY_LOCK_WAIT=0 bash "$T" "$tmp/turn.sh" "$tmp/u.turns" ran 2>"$tmp/u1.err" & a=$!
queued "$tmp/u1.err"; touch "$tmp/u.go"; wait "$held"; wait "$a"; rc=$?
[ "$rc" = 0 ] && grep -q 'KIPI_VERIFY_LOCK_WAIT:-0}' "$T" && ok "a waiter is never refused for waiting" || no "waiter refused (rc=$rc) or a default limit is back"

# 22. The verify is gone but something it started still has the lock, and hangs. With no limit on
#     waiters that would stop every commit for good, so the running side ends it at the same limit.
cat > "$tmp/left.sh" <<'EOF'
python3 -c 'import time; time.sleep(120)' "$1" &
echo start >> "$1"
wait
EOF
KIPI_VERIFY_HOLD_LIMIT=6 bash "$T" "$tmp/left.sh" "$tmp/left" 2>/dev/null & a=$!
until_ "[ -s '$tmp/left' ]"; sleep 2; kill -TERM "$a"; wait "$a" 2>/dev/null
pgrep -f "time.sleep.120. $tmp/left" >/dev/null && ok "the leftover is alive after its verify" || no "no leftover to test"
KIPI_VERIFY_LOCK_WAIT=25 bash "$T" "$tmp/fake.sh" "$tmp/left2" 0.1 2>/dev/null; rc=$?
[ "$rc" = 0 ] && ok "a leftover past the limit loses the lock" || no "leftover kept the lock (rc=$rc)"
pkill -KILL -f "time.sleep.120. $tmp/left" 2>/dev/null

exit $fail
