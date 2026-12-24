#!/usr/bin/env bash
# The risk hold's second seat must outlive the job that starts it (ASK-7787).
#
# Scar, measured 2026-12-21: cap-ladder.py's delta review runs inside the launchd
# job com.kipi.cap-ladder and starts the second seat with `nohup ... &`. launchd
# kills the job's whole process group when the job exits, and nohup only ignores
# SIGHUP, so the seat died within 2 to 12 seconds on #1405 and #1416, wrote no
# record, and its stamp refused every later start.
#
# WHAT IS PINNED, through the real review-risk-lib.sh and repo-slug-lib.sh, with a
# stub pr-review-agent.sh as the seat:
#   A. a job starts the seat, exits, and its process group is killed the way
#      launchd does it -> the seat still finishes and writes its record
#   B. a stamp whose pid is dead and no record at the head -> started once more
#   C. the empty stamp written before this change counts as one dead start
#   D. two dead starts -> no third start; the held approval is demoted, reason dead
#   E. a live seat -> no second start; two evaluations at once start one seat
#   F. a record at the head -> nothing started
#   G. the stamp's pid now belongs to another process -> a dead seat, restarted
# No network, no real model: the stamp, records and logs are under a temp dir.
set -uo pipefail
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }
# The launchd jobs run macOS /bin/bash 3.2 (ASK-7787): the lib must parse there, not only
# under the bash on PATH. An apostrophe in a heredoc inside a command substitution broke it on main.
if [ -x /bin/bash ]; then
  /bin/bash -n "$SRC_DIR/review-risk-lib.sh" 2>/dev/null \
    || fail "review-risk-lib.sh does not parse under /bin/bash $(/bin/bash -c 'echo $BASH_VERSION')"
  ok "review-risk-lib.sh parses under /bin/bash"
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/scripts" "$WORK/state" "$WORK/out/codex"
SHA=aaaaaaaabbbbbbbbccccccccddddddddeeeeeeee

# The stub seat: sleeps, then writes the advisory record the real agent would.
cat > "$WORK/scripts/pr-review-agent.sh" <<'EOF'
#!/usr/bin/env bash
echo "stub seat $$ args: $* review_seat=${KIPI_REVIEW_SEAT:-}"
sleep "${STUB_SLEEP:-2}"
python3 -c 'import json,sys; json.dump({"head_sha": sys.argv[2], "verdict": "APPROVE", "usable": True, "reviewed_by": "kimi"}, open(sys.argv[1], "w"))' \
  "$STUB_RECORD" "$STUB_SHA"
echo "stub seat $$ wrote record"
EOF

# The caller: what post_reviewer_status does on a held approval, then exits.
cat > "$WORK/caller.sh" <<EOF
#!/usr/bin/env bash
. "$SRC_DIR/repo-slug-lib.sh"
. "$SRC_DIR/review-risk-lib.sh"
risk_demote() { echo "demote \$*" >> "$WORK/demote.calls"; }
SCRIPT_DIR="$WORK/scripts"; OUT_DIR="$WORK/out"; REVIEW_SLUG=assafkip/fixture; PR=7; REPLAY=0
risk_kick_second_seat "$SHA"
EOF

export KIPI_STATE_DIR="$WORK/state" KIPI_RISK_SEAT_STUB_OK=1 STUB_SHA="$SHA"
unset KIPI_RISK_SECOND_SEAT_KICK 2>/dev/null || true
REC="$(bash -c ". '$SRC_DIR/repo-slug-lib.sh'; verdict_record_path '$WORK/out/codex' assafkip/fixture 7")"
export STUB_RECORD="$REC"
STAMP="$WORK/state/risk-second-seat/assafkip/fixture__pr-7.$SHA"

# Run the caller as a launchd job: its own process group, killed whole once it exits.
as_launchd_job() {
  python3 - "$WORK/caller.sh" <<'PY'
import os, signal, subprocess, sys
p = subprocess.Popen(["bash", sys.argv[1]], start_new_session=True)
p.wait()
try:
    os.killpg(p.pid, signal.SIGKILL)
except ProcessLookupError:
    pass
PY
}
stamp_field() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]))' "$STAMP" "$1" 2>/dev/null; }
# Its last line, not the record: the record is there before the seat has written it whole, and
# before the line that case A reads (ASK-7854).
wait_record() { local i; for i in $(seq 1 240); do grep -qs "wrote record" "$STAMP.log" && [ -s "$REC" ] && return 0; sleep 0.25; done; return 1; }
reset() { rm -f "$REC" "$STAMP" "$STAMP.log" "$WORK/demote.calls"; }
dead_pid() { bash -c 'exit 0' & local p=$!; wait "$p"; echo "$p"; }

# A. The launchd shape.
reset
as_launchd_job > "$WORK/a.out" 2>&1
grep -q "second seat started" "$WORK/a.out" || fail "A: the seat was not started: $(cat "$WORK/a.out")"
wait_record || fail "A: the seat died with its job's process group and wrote no record. Caller said: $(cat "$WORK/a.out")"
[ "$(stamp_field starts)" = 1 ] || fail "A: stamp starts is $(stamp_field starts), want 1"
[ -n "$(stamp_field pid)" ] && [ "$(stamp_field pid)" != None ] || fail "A: stamp has no pid"
grep -q "wrote record" "$STAMP.log" || fail "A: the seat's output is not in the log beside the stamp"
grep -q "review_seat=claude" "$STAMP.log" || fail "A: the seat was not asked for the Claude arm: $(cat "$STAMP.log")"
ok "A: job exits and its process group is killed -> seat finishes, record written, stamp {pid, starts 1}, log beside it"

# B. Dead pid, no record: started once more.
reset
printf '{"pid": %s, "starts": 1}' "$(dead_pid)" > "$STAMP"
as_launchd_job > "$WORK/b.out" 2>&1
grep -q "start 2 of 2" "$WORK/b.out" || fail "B: a dead seat was not restarted: $(cat "$WORK/b.out")"
wait_record || fail "B: the restarted seat wrote no record"
[ "$(stamp_field starts)" = 2 ] || fail "B: stamp starts is $(stamp_field starts), want 2"
ok "B: dead pid and no record -> restarted, starts 2"

# C. The pre-change empty stamp (#1416 at efbb1ed7 carries one).
reset
: > "$STAMP"
as_launchd_job > "$WORK/c.out" 2>&1
grep -q "start 2 of 2" "$WORK/c.out" || fail "C: an empty stamp did not read as one dead start: $(cat "$WORK/c.out")"
wait_record || fail "C: the seat wrote no record"
ok "C: empty legacy stamp -> one dead start, restarted as start 2"

# D. Two dead starts: no third, demoted with reason dead.
reset
printf '{"pid": %s, "starts": 2}' "$(dead_pid)" > "$STAMP"
as_launchd_job > "$WORK/d.out" 2>&1
grep -q "second seat started" "$WORK/d.out" && fail "D: a third seat was started"
grep -q "^demote $SHA dead$" "$WORK/demote.calls" 2>/dev/null || fail "D: no demote with reason dead: $(cat "$WORK/demote.calls" 2>/dev/null)"
[ "$(stamp_field starts)" = 2 ] || fail "D: stamp changed"
ok "D: two dead starts -> no third start, risk_demote <sha> dead"

# E. A live seat is not started twice, and two evaluations at once start one seat.
reset
export STUB_SLEEP=4 KIPI_RISK_SEAT_DECIDE_DELAY=1
as_launchd_job > "$WORK/e1.out" 2>&1 &
as_launchd_job > "$WORK/e2.out" 2>&1 &
wait
n="$(cat "$WORK/e1.out" "$WORK/e2.out" | grep -c "second seat started")"
[ "$n" = 1 ] || fail "E: two evaluations at once started $n seats: $(cat "$WORK/e1.out" "$WORK/e2.out")"
as_launchd_job > "$WORK/e3.out" 2>&1
grep -q "still running" "$WORK/e3.out" || fail "E: a live seat was not seen as running: $(cat "$WORK/e3.out")"
[ "$(stamp_field starts)" = 1 ] || fail "E: starts is $(stamp_field starts), want 1"
wait_record || fail "E: the one seat wrote no record"
ok "E: concurrent evaluations start one seat; a live seat is not started again"
unset STUB_SLEEP KIPI_RISK_SEAT_DECIDE_DELAY

# F. Answered at this head: nothing started, even with a dead stamp.
rm -f "$STAMP" "$STAMP.log"
printf '{"pid": %s, "starts": 1}' "$(dead_pid)" > "$STAMP"
as_launchd_job > "$WORK/f.out" 2>&1
grep -q "already answered" "$WORK/f.out" || fail "F: a seat was started over a record at the head: $(cat "$WORK/f.out")"
ok "F: record at the head -> no start"

# G. A reused pid (alive, but not the agent) is a dead seat.
reset
sleep 30 & SLEEPER=$!
printf '{"pid": %s, "starts": 1}' "$SLEEPER" > "$STAMP"
as_launchd_job > "$WORK/g.out" 2>&1
kill "$SLEEPER" 2>/dev/null
grep -q "start 2 of 2" "$WORK/g.out" || fail "G: a live pid that is not the agent blocked the restart: $(cat "$WORK/g.out")"
wait_record || fail "G: the seat wrote no record"
ok "G: stamp pid reused by another process -> restarted"

echo "PASS: $PASS checks"
