#!/usr/bin/env bash
# The second seat on a capped PR gets its one read, and keeps its scratch (ASK-7787).
#
# Scar, PR 1427 at head 1b494733, 2026-12-22 08:03Z, seat log
# risk-second-seat/.../kipi-system__pr-1427.1b494733....log:
#   (b) "REFUSING: PR #1427 already has 3 codex review round(s). review cap reached (3)"
#       The primary approved; the seat, whose round count is its own engine dir, was
#       refused, the approval was demoted to no verdict, and a ladder rung was spent.
#   (d) "mktemp: mkstemp failed on .../review-scratch/run.NFmStY/risk-paths.cf3gXg"
#       The seat inherited its caller's TMPDIR, a run.X folder the caller deleted on
#       exit, so the seat's own risk check read "ERROR unclassifiable input".
#
# WHAT IS PINNED, through the real review-risk-lib.sh and repo-slug-lib.sh, with a
# stub pr-review-agent.sh as the seat that asks the real risk_seat_cap_pass:
#   B1. a seat the lib started for this head may pass the cap
#   B2. the same stub run by hand with KIPI_RISK_SEAT_SHA set is refused (not the pid)
#   B3. a seat whose record already answered this head is refused
#   B4. a stamp with starts outside 1..2 is refused
#   B5. KIPI_RISK_SEAT_SHA for another head is refused
#   D1. the caller's TMPDIR is gone by the time the seat runs mktemp: the seat still can
# No network, no real model: stamp, records and logs live under a temp dir.
set -uo pipefail
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/scripts" "$WORK/state" "$WORK/out/codex"
SHA=1b49473326588c61e2b9cd7b79e62fe637284266
OTHER=2d09a254801ab04b7e85bc7181e91c90e6f19208

# The stub seat: asks the real lib whether it may pass the cap, then makes a temp
# file the way risk_hold does, then writes the advisory record.
cat > "$WORK/scripts/pr-review-agent.sh" <<EOF
#!/usr/bin/env bash
. "$SRC_DIR/repo-slug-lib.sh"
. "$SRC_DIR/review-risk-lib.sh"
OUT_DIR="$WORK/out"; REVIEW_SLUG=assafkip/fixture; PR=7
if command -v risk_seat_cap_pass >/dev/null && risk_seat_cap_pass "\$STUB_SHA" > "$WORK/why.\$\$" 2>&1; then
  echo "pass \$\$" >> "$WORK/pass.calls"
else
  echo "refuse \$\$ \$(cat "$WORK/why.\$\$" 2>/dev/null)" >> "$WORK/pass.calls"
fi
echo "\${KIPI_CAP_LADDER_RUN:-none}" > "$WORK/seat.mark"
if t="\$(mktemp "\${TMPDIR:-/tmp}/risk-paths.XXXXXX" 2>/dev/null)"; then
  echo "tmp ok" >> "$WORK/tmp.calls"; rm -f "\$t"
else
  echo "tmp fail \${TMPDIR:-}" >> "$WORK/tmp.calls"
fi
python3 -c 'import json,sys; json.dump({"head_sha": sys.argv[2], "verdict": "APPROVE", "usable": True, "reviewed_by": "claude-opus-5"}, open(sys.argv[1], "w"))' \
  "\$STUB_RECORD" "\$STUB_SHA"
EOF

# The caller: a reviewer run inside its own scratch, which it deletes on exit,
# the way pr-review-agent.sh's review_scratch_cleanup does.
cat > "$WORK/caller.sh" <<EOF
#!/usr/bin/env bash
. "$SRC_DIR/repo-slug-lib.sh"
. "$SRC_DIR/review-risk-lib.sh"
risk_demote() { echo "demote \$*" >> "$WORK/demote.calls"; }
SCRIPT_DIR="$WORK/scripts"; OUT_DIR="$WORK/out"; REVIEW_SLUG=assafkip/fixture; PR=7; REPLAY=0
export TMPDIR="$WORK/run.scratch"; mkdir -p "\$TMPDIR"
KIPI_CAP_LADDER_RUN=1; export -n KIPI_CAP_LADDER_RUN   # as the reviewer script holds it by then
risk_kick_second_seat "$SHA"
rm -rf "$WORK/run.scratch"
EOF

export KIPI_STATE_DIR="$WORK/state" KIPI_RISK_SEAT_STUB_OK=1 STUB_SHA="$SHA" KIPI_RISK_SEAT_PASS_WAIT=3
export STUB_SLEEP=0
unset KIPI_RISK_SECOND_SEAT_KICK KIPI_RISK_SEAT_SHA 2>/dev/null || true
REC="$(bash -c ". '$SRC_DIR/repo-slug-lib.sh'; verdict_record_path '$WORK/out/codex' assafkip/fixture 7")"
export STUB_RECORD="$REC"
STAMP="$WORK/state/risk-second-seat/assafkip/fixture__pr-7.$SHA"
wait_record() { local i; for i in $(seq 1 60); do [ -f "$REC" ] && return 0; sleep 0.25; done; return 1; }
reset() { rm -f "$REC" "$STAMP" "$STAMP.log" "$WORK/demote.calls" "$WORK/pass.calls" "$WORK/tmp.calls"; }

# B1 + D1. The launcher starts the seat; the caller deletes its scratch and exits.
reset
bash "$WORK/caller.sh" > "$WORK/b1.out" 2>&1
grep -q "second seat started" "$WORK/b1.out" || fail "B1: the seat was not started: $(cat "$WORK/b1.out")"
wait_record || fail "B1: the seat wrote no record: $(cat "$STAMP.log" 2>/dev/null)"
grep -q "^pass " "$WORK/pass.calls" 2>/dev/null \
  || fail "B1: the seat the lib started for this head may not pass the cap: $(cat "$WORK/pass.calls" 2>/dev/null)"
ok "B1: a seat the lib started for this head may review once past the cap"
grep -q "^tmp ok" "$WORK/tmp.calls" 2>/dev/null \
  || fail "D1: the seat's mktemp failed in its caller's deleted scratch: $(cat "$WORK/tmp.calls" 2>/dev/null)"
ok "D1: the seat does not inherit its caller's scratch TMPDIR"

[ "$(cat "$WORK/seat.mark")" = 1 ] || fail "D2: the seat of a ladder's review lost the ladder's mark, so its cap starts the ladder"
ok "D2: the seat of a review that the ladder started carries the ladder's mark"

# B2. A hand run with the variable set is not the started seat.
rm -f "$REC" "$WORK/pass.calls"
KIPI_RISK_SEAT_SHA="$SHA" bash "$WORK/scripts/pr-review-agent.sh" >/dev/null 2>&1
grep -q "^refuse .*not the started seat" "$WORK/pass.calls" \
  || fail "B2: a hand run with KIPI_RISK_SEAT_SHA passed the cap: $(cat "$WORK/pass.calls")"
ok "B2: a hand run with KIPI_RISK_SEAT_SHA set is refused (the stamp names another pid)"

# B3. The seat already answered this head: a restarted process gets no second answer.
rm -f "$WORK/pass.calls"
python3 -c 'import json,sys; json.dump({"head_sha": sys.argv[2], "verdict": "REQUEST CHANGES", "usable": True}, open(sys.argv[1], "w"))' "$REC" "$SHA"
( printf '{"pid": %s, "starts": 1}' "$BASHPID" > "$STAMP"
  KIPI_RISK_SEAT_SHA="$SHA" exec bash "$WORK/scripts/pr-review-agent.sh" ) >/dev/null 2>&1
grep -q "^refuse .*already answered" "$WORK/pass.calls" \
  || fail "B3: a seat that already answered this head passed again: $(cat "$WORK/pass.calls")"
ok "B3: a seat with a verdict at this head gets no second pass"

# B4. Starts outside the two-start rule.
for bad in 0 3 -50 '"1"' true; do
  rm -f "$REC" "$WORK/pass.calls"
  ( printf '{"pid": %s, "starts": %s}' "$BASHPID" "$bad" > "$STAMP"
    KIPI_RISK_SEAT_SHA="$SHA" exec bash "$WORK/scripts/pr-review-agent.sh" ) >/dev/null 2>&1
  grep -q "^refuse .*outside 1..2" "$WORK/pass.calls" \
    || fail "B4: stamp starts $bad passed the cap: $(cat "$WORK/pass.calls")"
done
ok "B4: stamp starts 0, 3, -50, a string or a bool are refused"

# B5. The variable names another head.
rm -f "$REC" "$WORK/pass.calls"
( printf '{"pid": %s, "starts": 1}' "$BASHPID" > "$STAMP"
  KIPI_RISK_SEAT_SHA="$OTHER" exec bash "$WORK/scripts/pr-review-agent.sh" ) >/dev/null 2>&1
grep -q "^refuse " "$WORK/pass.calls" || fail "B5: a seat for another head passed: $(cat "$WORK/pass.calls")"
ok "B5: KIPI_RISK_SEAT_SHA for another head is refused"

echo "PASS: $PASS checks"
