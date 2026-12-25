#!/usr/bin/env bash
# A read that runs into its time limit is asked once for its verdict (ASK-7973).
#
# WHY: 10 of 696 Claude reads from 2026-12-20 to 12-24 ran 40 minutes and left nothing. The
# functions are cut from the shipping script and the check is the real one in bedrock_review.py;
# only `claude` is a stand-in, which plays a read that is cut or that fails.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
PASS=0; FAILS=0
ok()  { PASS=$((PASS + 1)); echo "  ok: $1"; }
bad() { FAILS=$((FAILS + 1)); echo "  FAIL: $1"; }

cat "$SCRIPTS/env-failure-lib.sh" > "$W/fn.sh"
for f in run_bounded late_verdict run_engine; do
  awk -v f="$f" 'index($0, f "() {") == 1 {on=1} on{print} on && /^\}/{exit}' "$SCRIPTS/pr-review-agent.sh" > "$W/one"
  [ -s "$W/one" ] || { echo "FAIL: $f is not in pr-review-agent.sh"; exit 1; }
  cat "$W/one" >> "$W/fn.sh"
done

# The first call is the read: it hangs, or it fails at once. The second is the question.
cat > "$W/claude" <<'EOF'
#!/bin/bash
printf '%s\n' "$*" | tr '\n' ' ' >> "$PLAY/calls"; echo >> "$PLAY/calls"
case " $* " in
  *" --resume "*) [ -f "$PLAY/hang" ] && sleep 30; cat "$PLAY/late" ;;
  *) [ -f "$PLAY/tests" ] && { set -m; bash -c 'sleep "${1:-60}"; : > "$PLAY/ran-out"' _ "$(cat "$PLAY/tests")" & wait $!; set +m; cat "$PLAY/late"; exit 0; }
     [ -f "$PLAY/fails" ] && { echo "API Error"; exit 1; }; sleep 30 ;;
esac
EOF
chmod +x "$W/claude"

run() {   # run <name>: one read with the limit at 2 s; its files are in $PLAY
  export PLAY="$W/$1"; mkdir -p "$PLAY/scratch"; : > "$PLAY/calls"; cat > "$PLAY/late"
  bash -c '
    . "$1/fn.sh"; . "$2/pr-verdict-lib.sh"
    TS() { echo now; }
    SCRIPT_DIR="$2" REVIEW_ROOT="$PLAY" REVIEW_SCRATCH="$PLAY/scratch" FLEET_CLAUDE="$1/claude"
    CLAUDE_MODEL=m PROMPT="read it" REVIEW_LEAN_ENV="" REVIEW_LEAN_FLAGS="" TIMEOUT_SECONDS="${LIMIT:-2}" LATE_SECONDS="${LATE:-20}"
    run_engine claude "$PLAY/review"; echo "rc=$?"' _ "$W" "$SCRIPTS" > "$PLAY/out" 2>&1
}
rc() { sed -n 's/^rc=//p' "$PLAY/out"; }
review() { printf 'Looked at it.\n**VERDICT: %s**\n%sFINDINGS:\n%sEND FINDINGS\n' "$1" "$2" "$3"; }

run read < <(review APPROVE $'NOT READ: none\n' "")
if [ "$(rc)" = 0 ] && grep -q 'VERDICT: APPROVE' "$PLAY/review"; then ok "a cut read gives its verdict"
else bad "a cut read gives its verdict: $(cat "$PLAY/out")"; fi
first="$(sed -n '1s/.*--session-id \([^ ]*\).*/\1/p' "$PLAY/calls")"
second="$(sed -n '2s/.*--resume \([^ ]*\).*/\1/p' "$PLAY/calls")"
[ -n "$first" ] && [ "$first" = "$second" ] && ok "the same session is asked" || bad "asked '$second', the read was '$first'"
sed -n 2p "$PLAY/calls" | grep -q 'NOT READ' && ok "it is told to name what it did not read" || bad "the question does not ask for the NOT READ line"

run part < <(review APPROVE $'NOT READ: app.py\n' "")
[ "$(rc)" != 0 ] && grep -q 'app.py' "$PLAY/out" && [ -s "$PLAY/review.late" ] \
  && ok "an approval that names an unread file is not taken" || bad "taken: $(cat "$PLAY/out")"

run silent < <(review APPROVE "" "")
[ "$(rc)" != 0 ] && ok "an approval without the line is not taken" || bad "an approval without the line was taken"

run found < <(review "REQUEST CHANGES" $'NOT READ: app.py\n' $'major|it breaks|app.py:1\n')
[ "$(rc)" = 0 ] && grep -q '^major|' "$PLAY/review" && ok "a finding is taken either way" || bad "a finding was lost: $(cat "$PLAY/out")"

run nothing < <(echo "Prompt is too long")
[ "$(rc)" != 0 ] && [ "$(grep -c . "$PLAY/calls")" = 2 ] && ok "an answer that is no review is not taken, and nobody asks again" || bad "$(cat "$PLAY/out" "$PLAY/calls")"

mkdir -p "$W/early"; : > "$W/early/fails"; run early < <(review APPROVE $'NOT READ: none\n' "")
[ "$(rc)" != 0 ] && [ "$(grep -c . "$PLAY/calls")" = 1 ] && ok "a read that fails before the limit is not asked" || bad "asked after a failure: $(cat "$PLAY/calls")"

mkdir -p "$W/stuck"; : > "$W/stuck/hang"; t0=$SECONDS; LATE=2 run stuck < <(review APPROVE $'NOT READ: none\n' "")
[ "$(rc)" != 0 ] && [ $((SECONDS - t0)) -lt 25 ] && ok "a question without an answer ends at its own limit" || bad "it took $((SECONDS - t0)) s: $(cat "$PLAY/out")"

# The read starts a test of 60 s. Only that command is ended; the read goes on to its own verdict.
mkdir -p "$W/long"; : > "$W/long/tests"; t0=$SECONDS
KIPI_REVIEW_COMMAND_SECONDS=1 LIMIT=40 run long < <(review APPROVE $'NOT READ: none\n' "")
[ "$(rc)" = 0 ] && [ $((SECONDS - t0)) -lt 35 ] && grep -q 'VERDICT: APPROVE' "$PLAY/review" && grep -q 'ended a command of the reviewer' "$PLAY/out" \
  && ok "a command over its limit is ended, and the read still gives its verdict" || bad "it took $((SECONDS - t0)) s: $(cat "$PLAY/out")"

# With plugins loaded a server looks like a command, so nothing is ended there.
mkdir -p "$W/plugins"; echo 8 > "$W/plugins/tests"
KIPI_REVIEW_LEAN=0 KIPI_REVIEW_COMMAND_SECONDS=1 LIMIT=40 run plugins < <(review APPROVE $'NOT READ: none\n' "")
[ "$(rc)" = 0 ] && [ -f "$PLAY/ran-out" ] && ! grep -q 'ended a command of the reviewer' "$PLAY/out" \
  && ok "with KIPI_REVIEW_LEAN=0 no process of the read is ended" || bad "$(cat "$PLAY/out")"

echo "PASS=$PASS FAIL=$FAILS"
[ "$FAILS" = 0 ]
