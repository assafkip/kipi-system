#!/usr/bin/env bash
# ASK-3695: run_bounded's watchdog must not outlive the job or hold its pipe.
#
# THE SCAR: 2026-11-02, PR 599 round 3. The review was written at 22:16Z and the
# verdict posted, but the caller (`pr-review-agent.sh ... | tail -12`) was still
# blocked at 22:35Z. lsof showed only `sleep 2400` (ppid 1) on the pipe's write
# end: `kill "$w"` killed the watchdog subshell and left its sleep child, which
# had inherited stdout/stderr, holding the pipe for the full 40 minutes.
#
# The function is EXTRACTED from the shipping script, not retyped, so a test that
# passes is a statement about the code that runs.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
AGENT="$ROOT/q-system/.q-system/scripts/pr-review-agent.sh"
[ -f "$AGENT" ] || { echo "FAIL: no $AGENT"; exit 1; }

PASS=0; FAILS=0
ok()  { PASS=$((PASS + 1)); echo "  ok: $1"; }
bad() { FAILS=$((FAILS + 1)); echo "  FAIL: $1"; }

W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
cat "$ROOT/q-system/.q-system/scripts/env-failure-lib.sh" > "$W/fn.sh"
awk '/^run_bounded\(\) \{/{on=1} on{print} on && /^\}/{exit}' "$AGENT" >> "$W/fn.sh"
grep -q '^run_bounded() {' "$W/fn.sh" && grep -q '^}' "$W/fn.sh" \
  || { echo "FAIL: could not extract run_bounded from $AGENT"; exit 1; }

# A watchdog length no other process on the machine uses, so the orphan check
# below cannot be fooled by somebody else's sleep.
SECS=$(( 3000 + RANDOM % 900 ))
orphans() { pgrep -f "^sleep $SECS\$" 2>/dev/null | wc -l | tr -d ' '; }

# Negative self-test of the orphan probe: it must see a sleep of that length.
sleep "$SECS" & probe=$!
sleep 0.3
[ "$(orphans)" -ge 1 ] && ok "self-test: the orphan probe sees a live 'sleep $SECS'" \
  || bad "self-test: the orphan probe is blind (it cannot fail, so it proves nothing)"
kill "$probe" 2>/dev/null; wait "$probe" 2>/dev/null

# 1. A 1s job, piped through cat: the reader must see EOF in well under 5s.
# The pipeline runs in the background and this test waits at most 5s for it, so
# the red case fails in seconds instead of hanging for the whole watchdog (the
# first cut of this test did exactly that: 56 minutes, because it piped too).
( bash -c ". '$W/fn.sh'; run_bounded $SECS sleep 1; echo rc=\$?" | cat > "$W/out1.txt"; : > "$W/eof1" ) &
pipe=$!
for _ in $(seq 1 50); do [ -f "$W/eof1" ] && break; sleep 0.1; done
if [ -f "$W/eof1" ]; then ok "a piped caller sees EOF within 5s of a 1s job"
else bad "a piped caller had no EOF 5s after a 1s job: the watchdog holds the pipe"; fi

# 2. No orphan sleep left behind (counted BEFORE cleaning up case 1's pipe).
sleep 0.5
n="$(orphans)"
pkill -f "^sleep $SECS\$" 2>/dev/null || true
wait "$pipe" 2>/dev/null
grep -q '^rc=0$' "$W/out1.txt" || bad "the 1s job did not report rc=0: $(cat "$W/out1.txt")"
[ "$n" = "0" ] && ok "no orphan 'sleep $SECS' after run_bounded returns" \
  || bad "$n orphan 'sleep $SECS' process(es) left after run_bounded returned"
pkill -f "^sleep $SECS\$" 2>/dev/null || true

# 3. The timeout still fires: a 2s wall on a 30s job ends it, and the job is gone.
start=$(date +%s)
bash -c ". '$W/fn.sh'; run_bounded 2 sleep 30; echo rc=\$?" | cat > "$W/out3.txt"
took=$(( $(date +%s) - start ))
rc3="$(sed -n 's/^rc=//p' "$W/out3.txt")"
if [ "$took" -lt 15 ] && [ -n "$rc3" ] && [ "$rc3" != "0" ]; then
  ok "the timeout kill still fires (${took}s, rc=$rc3)"
else
  bad "the timeout did not fire as expected (took ${took}s, rc=${rc3:-none})"
fi

# 4. EVERYTHING THE RUN STARTED ENDS WITH IT (ASK-7444). The stub starts one child that ignores
# TERM in the run's group, and one in a group of its own, the way claude starts every command.
cat > "$W/run.sh" <<EOF
( trap '' TERM; while :; do sleep 0.2; done ) & echo \$! > "$W/pid-same"
python3 -c 'import os, signal, time
os.setsid(); signal.signal(signal.SIGTERM, signal.SIG_IGN)
open("$W/pid-own", "w").write(str(os.getpid())); time.sleep(600)' &
wait
EOF
gone() {  # gone <when>: both children existed and neither is left
  local n p
  for n in same own; do
    p="$(cat "$W/pid-$n" 2>/dev/null)"
    [ -n "$p" ] || { bad "$1: the stub never started its '$n' child, so this proves nothing"; continue; }
    # A killed child whose parent has not collected it yet still answers for a moment (GitHub, PR 1650).
    for _ in $(seq 1 20); do kill -0 "$p" 2>/dev/null || break; sleep 0.1; done
    if kill -0 "$p" 2>/dev/null; then bad "$1: the '$n' child is still running"; kill -KILL "$p" 2>/dev/null
    else ok "$1: the '$n' child is gone"; fi
  done
  rm -f -- "$W/pid-same" "$W/pid-own"
}
bash -c ". '$W/fn.sh'; run_bounded 3 bash '$W/run.sh'" >/dev/null 2>&1
gone "at the limit"

# 5. The reviewer itself is stopped: its EXIT trap, taken from the script, ends the run.
TRAP="$(grep '^trap .*review_scratch_cleanup. EXIT' "$AGENT")"
bash -c ". '$W/fn.sh'; release_wt_lock() { :; }; end_strays() { :; }; review_scratch_cleanup() { :; }; $TRAP
run_bounded 60 bash '$W/run.sh'" >/dev/null 2>&1 & rev=$!
for _ in $(seq 1 100); do [ -s "$W/pid-own" ] && break; sleep 0.1; done
kill -TERM "$rev" 2>/dev/null; wait "$rev" 2>/dev/null
gone "reviewer stopped"

# 5b. Its caller sends KILL 5s after TERM: the lock and the folder are released before that.
bash -c ". '$W/fn.sh'; release_wt_lock() { :; }; end_strays() { :; }; review_scratch_cleanup() { : > '$W/cleaned'; }; $TRAP
run_bounded 60 bash '$W/run.sh'" >/dev/null 2>&1 & rev=$!
for _ in $(seq 1 100); do [ -s "$W/pid-own" ] && break; sleep 0.1; done
kill -TERM "$rev" 2>/dev/null; sleep 4; [ -f "$W/cleaned" ] && ok "a stopped reviewer cleans up before its caller's KILL" \
  || bad "4s after TERM the stopped reviewer has not cleaned up"
wait "$rev" 2>/dev/null; gone "reviewer stopped again"

# 5c. The run ended by itself and left children that no parent link leads to. The folder they work
# in is the link: ours are ended, a child with a live parent and one in another folder are not.
awk '/^end_strays\(\) \{/{on=1} on{print} on && /^\}/{exit}' "$AGENT" >> "$W/fn.sh"
P="$(cd "$W" && pwd -P)"; mkdir -p "$P/tree/sub" "$P/scratch" "$P/tree-2"
orphan() {  # orphan <folder> <name>: a process in its own session whose parent is gone
  python3 -c 'import os, sys, time
os.chdir(sys.argv[1])
if os.fork(): os._exit(0)
os.setsid(); open(sys.argv[2], "w").write(str(os.getpid())); time.sleep(120)' "$1" "$P/pid-$2" >/dev/null 2>&1
  for _ in $(seq 1 50); do [ -s "$P/pid-$2" ] && return; sleep 0.1; done
}
orphan "$P/tree/sub" tree; orphan "$P/scratch" scratch; orphan "$P/tree-2" other
( cd "$P/tree" && exec sleep 120 ) & echo $! > "$P/pid-parented"; sleep 0.3
bash -c ". '$W/fn.sh'; ISOLATED='$P/tree' REVIEW_SCRATCH='$P/scratch'; end_strays" 2> "$W/strays.err"
for n in tree:gone scratch:gone other:alive parented:alive; do
  p="$(cat "$P/pid-${n%:*}" 2>/dev/null)"; got=gone; kill -0 "${p:-0}" 2>/dev/null && got=alive
  [ -n "$p" ] && [ "$got" = "${n#*:}" ] && ok "left behind, '${n%:*}': ${n#*:}" || bad "left behind, '${n%:*}': $got, want ${n#*:}"
done
for n in tree scratch other parented; do kill -KILL "$(cat "$P/pid-$n")" 2>/dev/null; done
grep -q 'left behind by this review' "$W/strays.err" && ok "it says which process it ended" || bad "it ended a process and said nothing"

# 6. The run never reads our caller's input: codex exec would wait on a pipe that stays open.
got="$( { echo leaked; sleep 3; } | bash -c ". '$W/fn.sh'; run_bounded 20 bash -c 'read -r x; echo \"got=\$x\"'" 2>/dev/null)"
[ "$got" = "got=" ] && ok "the run gets no input from the caller" || bad "the run read the caller's input: $got"

echo "PASS: $PASS  FAIL: $FAILS"
[ "$FAILS" -eq 0 ]
