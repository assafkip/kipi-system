#!/usr/bin/env bash
# The second seat's answer stands at its head, and a bad stamp gets no extra start (ASK-7787).
#
# Scar (c), PR 1428 at head 2616012f, 2026-12-22: the seat (claude-opus-5) said REQUEST
# CHANGES at 07:13Z and the gating record was demoted. The ladder raised the cap, and the
# primary's round 4 (kimi-k3.1) wrote APPROVE over the record at the SAME head at 07:46Z,
# with no primary_verdict and no verdict_from. The lib then read the seat as "already
# answered" and did nothing, so the record said APPROVE, the status said pending, and
# cap-ladder.py read "approved, waits on GitHub". The fixtures are those two real records
# and that PR's real path list.
# Scar (f): a stamp with starts -50 and a dead pid got 4 starts in 4 evaluations.
#
# WHAT IS PINNED, through the real review-risk-lib.sh, repo-slug-lib.sh and review-tier.py:
#   C1. seat REQUEST CHANGES at the head + a later primary APPROVE at the same head ->
#       the gating record takes the seat's verdict again, the primary's APPROVE is kept in
#       primary_verdict, the seat's own record is untouched, the status goes to failure
#   C2. an evaluation after C1 changes nothing (idempotent) and starts no seat
#   C3. a seat APPROVE at the head is still "answered": no demote, no start
#   F1. stamps whose starts is negative, a string, a list, a bool or over 2, with a dead
#       pid -> no seat is started; the hold demotes with reason dead
#   T1. code approved by a seat without tools -> the gating reviewer is started again with
#       --engine claude --full, although the second seat approved; the status is pending (ASK-7844)
#   T2. that read is not started twice while it runs, and once more when it died
#   T3. two dead starts -> the approval is withdrawn, and the stamp is spent for the sweep
#   T4. the first read itself ran nothing -> withdrawn at once, no further start
#   T6. the real records of PRs 1535 and 1580: an approval by Opus with tools, then REQUEST CHANGES by Kimi
#       without tools at the same head -> the approval stays, the status is pending, and a
#       seat with tools is started; the seat's own risk_demote takes nothing away either
#   T5. the seat approved with the gating reader's own model -> withdrawn, not held for ever
# No network, no real model: records, stamp and logs live under a temp dir.
set -uo pipefail
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FX="$SRC_DIR/test/fixtures/ask7787-seat-answer"
PASS=0
fail() { echo "FAIL: $1" >&2; exit 1; }
ok()   { PASS=$((PASS + 1)); echo "  ok: $1"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/scripts" "$WORK/state" "$WORK/out/codex" "$WORK/bin"
python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["head_sha"])' "$FX/pr-1428.primary.json" > "$WORK/sha"
SHA="$(cat "$WORK/sha")"
cp "$SRC_DIR/review-tier.py" "$SRC_DIR/review-outcome-watch.py" "$WORK/scripts/" 2>/dev/null || cp "$SRC_DIR/review-tier.py" "$WORK/scripts/"

# gh: the PR's real paths for the risk check; every status write is logged, never sent.
cat > "$WORK/bin/gh" <<EOF
#!/usr/bin/env bash
case "\$*" in
  *"pr diff"*"--name-only"*) cat "$FX/pr-1428.paths" ;;
  *) printf '%s\n' "\$*" >> "$WORK/gh.calls" ;;
esac
EOF
chmod +x "$WORK/bin/gh"
# A seat start would be a real paid review: the stub agent only records that it ran.
printf '#!/usr/bin/env bash\necho started >> "%s/seat.calls"\n' "$WORK" > "$WORK/scripts/pr-review-agent.sh"

cat > "$WORK/caller.sh" <<EOF
#!/usr/bin/env bash
export PATH="$WORK/bin:\$PATH"
. "$SRC_DIR/repo-slug-lib.sh"
. "$SRC_DIR/review-risk-lib.sh"
reviewer_status_run() { "\$@"; }
SCRIPT_DIR="$WORK/scripts"; OUT_DIR="$WORK/out"; REVIEW_SLUG=assafkip/kipi-system; PR=1428; REPLAY=0
STATUS_REPO_PATH=assafkip/kipi-system; ISSUE=""
KIPI_LIVE_RECEIPTS="$WORK/no-receipts.jsonl"
risk_kick_second_seat "$SHA"
EOF

export KIPI_STATE_DIR="$WORK/state" KIPI_RISK_SEAT_STUB_OK=1
unset KIPI_RISK_SECOND_SEAT_KICK KIPI_RISK_SEAT_SHA 2>/dev/null || true
PRIM="$(bash -c ". '$SRC_DIR/repo-slug-lib.sh'; verdict_record_path '$WORK/out' assafkip/kipi-system 1428")"
SEC="$(bash -c ". '$SRC_DIR/repo-slug-lib.sh'; verdict_record_path '$WORK/out/codex' assafkip/kipi-system 1428")"
STAMP="$WORK/state/risk-second-seat/assafkip/kipi-system__pr-1428.$SHA"
mkdir -p "$(dirname "$STAMP")"
field() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get(sys.argv[2]))' "$1" "$2" 2>/dev/null; }
reset() {
  rm -f "$WORK/gh.calls" "$WORK/seat.calls" "$STAMP" "$STAMP.log"
  cp "$FX/pr-1428.primary.json" "$PRIM"; cp "$FX/pr-1428.second.json" "$SEC"
}
dead_pid() { bash -c 'exit 0' & local p=$!; wait "$p"; echo "$p"; }

# C1. The real 1428 state: seat REQUEST CHANGES, later primary APPROVE, same head.
reset
printf '{"pid": %s, "starts": 1}' "$(dead_pid)" > "$STAMP"
sec_before="$(shasum "$SEC")"
bash "$WORK/caller.sh" > "$WORK/c1.out" 2>&1
[ "$(field "$PRIM" verdict)" = "REQUEST CHANGES" ] \
  || fail "C1: the seat's REQUEST CHANGES did not reach the gating record (verdict $(field "$PRIM" verdict)): $(cat "$WORK/c1.out")"
[ "$(field "$PRIM" primary_verdict)" = "APPROVE" ] || fail "C1: the primary's APPROVE was not kept: $(field "$PRIM" primary_verdict)"
[ "$(field "$PRIM" verdict_from)" = "second-seat" ] || fail "C1: verdict_from is $(field "$PRIM" verdict_from)"
[ "$(shasum "$SEC")" = "$sec_before" ] || fail "C1: the seat's own record was rewritten"
grep -q "state=failure" "$WORK/gh.calls" 2>/dev/null || fail "C1: no failure status posted: $(cat "$WORK/gh.calls" 2>/dev/null)"
[ ! -f "$WORK/seat.calls" ] || fail "C1: a seat was started although it had answered"
ok "C1: seat REQUEST CHANGES survives a later primary APPROVE at the same head; both verdicts kept, status failure"

# C2. Idempotent: the next evaluation rewrites nothing and starts nothing.
rm -f "$WORK/gh.calls"
prim_before="$(shasum "$PRIM")"
bash "$WORK/caller.sh" > "$WORK/c2.out" 2>&1
[ "$(shasum "$PRIM")" = "$prim_before" ] || fail "C2: a second evaluation rewrote the gating record"
[ ! -f "$WORK/seat.calls" ] || fail "C2: a seat was started"
ok "C2: a later evaluation leaves both records as they are"

# C3. A seat approval at the head is answered: nothing to demote, nothing to start.
reset
python3 - "$SEC" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["verdict"] = "APPROVE"; json.dump(d, open(sys.argv[1], "w"))
PY
prim_before="$(shasum "$PRIM")"
bash "$WORK/caller.sh" > "$WORK/c3.out" 2>&1
[ "$(shasum "$PRIM")" = "$prim_before" ] || fail "C3: a seat approval changed the gating record"
[ ! -f "$WORK/seat.calls" ] || fail "C3: a seat was started"
grep -q "already answered" "$WORK/c3.out" || fail "C3: not read as answered: $(cat "$WORK/c3.out")"
ok "C3: a seat APPROVE at the head stays answered: no demote, no start"

# F1. Bad starts with a dead pid: no extra start, demoted with reason dead.
for bad in -50 '"1"' '[1]' true 3; do
  reset
  rm -f "$SEC"
  printf '{"pid": %s, "starts": %s}' "$(dead_pid)" "$bad" > "$STAMP"
  bash "$WORK/caller.sh" > "$WORK/f1.out" 2>&1
  [ ! -f "$WORK/seat.calls" ] || fail "F1: stamp starts $bad started a seat: $(cat "$WORK/f1.out")"
  grep -q "died .* times" "$WORK/f1.out" || fail "F1: stamp starts $bad did not demote dead: $(cat "$WORK/f1.out")"
done
ok "F1: stamp starts -50, a string, a list, a bool or 3 with a dead pid -> no start, demoted dead"

# T. The gate with a first approval that came from no tools (PR 1569). This caller asks the
# gate first, as post_reviewer_status does.
sed 's/^risk_kick_second_seat .*/risk_hold "'"$SHA"'" || { echo "HOLD: $RISK_HOLD"; risk_kick_second_seat "'"$SHA"'"; }/' \
  "$WORK/caller.sh" > "$WORK/gate.sh"
cat > "$WORK/scripts/pr-review-agent.sh" <<EOF
#!/usr/bin/env bash
echo "\$* seat=\${KIPI_ROUTE_SEAT:-none} sha=\${KIPI_RISK_SEAT_SHA:-none}" >> "$WORK/seat.calls"
[ -f "$WORK/stay" ] && sleep 30
exit 0
EOF
wait_calls() { local i; for i in $(seq 50); do [ "$(grep -c . "$WORK/seat.calls" 2>/dev/null)" = "$1" ] && return 0; sleep 0.1; done; return 1; }
reset
python3 - "$SEC" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["verdict"] = "APPROVE"; json.dump(d, open(sys.argv[1], "w"))
PY
: > "$WORK/stay"
bash "$WORK/gate.sh" > "$WORK/t1.out" 2>&1
wait_calls 1 || fail "T1: no read was started: $(cat "$WORK/t1.out")"
grep -q -- "1428 --engine claude --full --post seat=none sha=$SHA" "$WORK/seat.calls" || fail "T1: started $(cat "$WORK/seat.calls")"
grep -q "HOLD: .*has no tools; review-risk-lib.sh starts a read with tools" "$WORK/t1.out" || fail "T1: the reason and the next step are not said: $(cat "$WORK/t1.out")"
[ "$(field "$PRIM" verdict)" = "APPROVE" ] || fail "T1: the record changed before the read answered"
ok "T1: code approved without tools -> the first read starts again, --full, next to an approving second seat"

bash "$WORK/gate.sh" > "$WORK/t2.out" 2>&1
grep -q "still running" "$WORK/t2.out" && [ "$(grep -c . "$WORK/seat.calls")" = 1 ] || fail "T2: a running read was started again: $(cat "$WORK/t2.out")"
pid="$(field "$STAMP" gate_pid)"; pkill -P "$pid" 2>/dev/null; kill "$pid" 2>/dev/null
for i in $(seq 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
rm -f "$WORK/stay"
bash "$WORK/gate.sh" > "$WORK/t2.out" 2>&1
wait_calls 2 && [ "$(field "$STAMP" gate_starts)" = 2 ] || fail "T2: a dead read was not started once more: $(cat "$WORK/t2.out")"
[ "$(field "$STAMP" starts)" = 0 ] || fail "T2: the second seat's own starts were spent: $(cat "$STAMP")"
ok "T2: one read at a time, and a dead one is started once more"

pid="$(field "$STAMP" gate_pid)"; for i in $(seq 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
bash "$WORK/gate.sh" > "$WORK/t3.out" 2>&1
[ "$(field "$PRIM" verdict)" = "" ] && [ "$(field "$PRIM" primary_verdict)" = "APPROVE" ] || fail "T3: the approval was not withdrawn: $(cat "$WORK/t3.out")"
grep -q "state=pending" "$WORK/gh.calls" && grep -q "no review of this code with tools" "$WORK/gh.calls" || fail "T3: status: $(cat "$WORK/gh.calls")"
[ "$(field "$STAMP" starts)" = 2 ] && [ "$(grep -c . "$WORK/seat.calls")" = 2 ] || fail "T3: stamp $(cat "$STAMP"), starts $(cat "$WORK/seat.calls")"
ok "T3: two dead starts -> approval withdrawn, pending for cap-ladder, stamp spent"

reset
python3 - "$PRIM" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d.update(reviewed_by="claude-opus-5", tools=True, commands=0); json.dump(d, open(sys.argv[1], "w"))
PY
rm -f "$SEC"
# exec keeps the pid, so the gate asks as the very process the stamp names.
bash -c 'printf "{\"gate_pid\": $$, \"gate_starts\": 1, \"starts\": 0}" > "$1"; exec bash "$2"' _ "$STAMP" "$WORK/gate.sh" > "$WORK/t4.out" 2>&1
[ "$(field "$PRIM" verdict)" = "" ] && [ ! -f "$WORK/seat.calls" ] || fail "T4: a review that ran nothing was not withdrawn: $(cat "$WORK/t4.out")"
ok "T4: a review with tools that ran no command -> withdrawn, no further start"

reset
python3 - "$PRIM" "$SEC" <<'PY'
import json, sys
for p in sys.argv[1:]:
    d = json.load(open(p)); d.update(reviewed_by="codex:primary/gpt-5.6-sol", verdict="APPROVE", usable=True)
    json.dump(d, open(p, "w"))
PY
bash "$WORK/gate.sh" > "$WORK/t5.out" 2>&1
[ "$(field "$PRIM" verdict)" = "" ] && grep -q "state=pending" "$WORK/gh.calls" || fail "T5: one model twice is still held with no exit: $(cat "$WORK/t5.out")"
[ ! -f "$WORK/seat.calls" ] || fail "T5: a seat was started: $(cat "$WORK/seat.calls")"
ok "T5: the seat is the gating reader's own model -> withdrawn, cap-ladder.py has the PR"

for t6 in 1535 1580; do
reset
python3 - "$SRC_DIR/test/fixtures/ask7844-pr-$t6" "$PRIM" "$SEC" "$SHA" <<'PY'
import json, sys
fx, prim, sec, sha = sys.argv[1:]
for name, to in (("primary", prim), ("second", sec)):
    d = json.load(open(f"{fx}.{name}.json")); d["head_sha"] = sha   # this suite's PR and path list
    json.dump(d, open(to, "w"))
PY
said="$(field "$PRIM" verdict)"; case "$said" in APPROVE*) ;; *) fail "T6 $t6: the fixture is not an approval: $said" ;; esac
bash "$WORK/gate.sh" > "$WORK/t6.out" 2>&1
wait_calls 1 || fail "T6 $t6: no seat with tools was started: $(cat "$WORK/t6.out")"
grep -q -- "1428 --engine codex --post" "$WORK/seat.calls" || fail "T6 $t6: started $(cat "$WORK/seat.calls")"
[ "$(field "$PRIM" verdict)" = "$said" ] || fail "T6 $t6: a read without tools took the approval away: $(cat "$WORK/t6.out")"
grep -q "HOLD: .*the second seat read code without tools" "$WORK/t6.out" || fail "T6 $t6: it turned into a pass, or the reason is not said: $(cat "$WORK/t6.out")"
sed 's/^risk_hold .*/risk_demote "'"$SHA"'"/' "$WORK/gate.sh" > "$WORK/demote.sh"
bash "$WORK/demote.sh" > "$WORK/t6.out" 2>&1
[ "$(field "$PRIM" verdict)" = "$said" ] && grep -q "the approval stands" "$WORK/t6.out" || fail "T6 $t6: risk_demote: $(cat "$WORK/t6.out")"
ok "T6: PR $t6 -> the refusal without tools takes nothing away, a seat with tools is started"
done

echo "PASS: $PASS checks"
