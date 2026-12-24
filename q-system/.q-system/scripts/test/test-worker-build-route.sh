#!/usr/bin/env bash
# The worker builds a ticket on Ergo through fleet-run.sh, never `claude -p`
# (RULE-2026-12-19-ROUTE, ASK-7393).
#
# WHAT IT PROVES, through the REAL linear-worker.sh, fleet-run.sh and model_route.py
# reading the real model-routing.json, with git real and gh, opencode, claude stubbed:
#   R1. the build runs `opencode run -m amazon-bedrock/us.amazon.ergo-1.0 --auto --dir <tree>`
#   R2. `claude` is never called
#   R3. the prompt carries the runner note (edit only; the worker commits)
#   R4. the worker commits the runner's edit on the issue branch
#   U1. Bedrock unreachable under a usage pause: opencode and `claude` are never called
#   U3. ...with no pause: the chain's last link builds, one `claude` run (ASK-7844)
#   U2. ...and the issue is charged no attempt (a hold, not a failure)
# Same harness shape as test-worker-env-halt.sh. No network, no real model:
# the Bedrock probe is the KIPI_BEDROCK_PROBE seam, HOME and state are temp dirs.
set -uo pipefail
unset KIPI_ROUTE_SEAT
export KIPI_FLEET_API_KEYS=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
# The free disk of this Mac decides nothing here (ASK-7562): the worker reads a floor of 0.
printf '{"refuse_worktree_below_gb": 0}' > "$WORK/reaper.json"
export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"
trap 'kill "${SRV_PID:-}" 2>/dev/null; [ -n "${KEEP:-}" ] && echo "kept: $WORK" || rm -rf "$WORK"' EXIT

cat > "$WORK/fixture-server.py" <<'PY'
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

def issue(ident):
    return {"id": ident, "identifier": ident, "title": "fixture " + ident,
            "description": "## Definition of Ready\nOutcome: x",
            "state": {"name": "backlog", "type": "backlog"},
            "project": {"name": "kipi-system"},
            "labels": {"nodes": [{"name": "owner:sana"}]}}

BOARD = [issue("ASK-811")]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if "commentCreate" in body:
            with open(sys.argv[1], "a") as f: f.write(body.replace("\n", " ") + "\n")
        data = ({"commentCreate": {"success": True, "comment": {"id": "c"}}} if "commentCreate" in body else
                {"teams": {"nodes": [{"id": "t"}]}} if "teams(" in body else
                {"issue": dict(BOARD[0], comments={"nodes": []})} if "issue(" in body else
                {"issues": {"nodes": BOARD,
                            "pageInfo": {"hasNextPage": False, "endCursor": None}}})
        out = json.dumps({"data": data}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers()
        self.wfile.write(out)

srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY
python3 "$WORK/fixture-server.py" "$WORK/comments.log" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start"; exit 1; }

STUB="$WORK/stub"; mkdir -p "$STUB"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/gh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-reviewer.sh"
printf '#!/usr/bin/env bash\n[ ! -f "%s" ] || echo "built by codex" > codex-output.txt\nexit 0\n' "$WORK/second-runner" > "$WORK/fake-codex.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/notify.sh"
cat > "$STUB/claude" <<SH
#!/usr/bin/env bash
echo "claude \$*" >> "$WORK/claude.calls"
if [ "\$1" = "-p" ] && [ -f "$WORK/claude-commits" ]; then
  echo "built by sana" > sana-output.txt; git add sana-output.txt; git commit -q -m "sana's own half (ASK-811)"
  printf 'the fixture runner lacks the fixture capability' > .sana-blocked-capability
elif [ "\$1" = "-p" ] && [ -f "$WORK/claude-down" ]; then
  echo "You've hit your weekly limit"; exit 1
fi
exit 0
SH
# opencode: records its argv, and edits the tree the way a build would.
cat > "$STUB/opencode" <<SH
#!/usr/bin/env bash
printf '%s\n' "\$@" > "$WORK/opencode.argv"
echo call >> "$WORK/opencode.calls"
if [ -f "$WORK/ergo-refuses" ]; then case "\$*" in *ergo-1.0*) echo "Error: The provided request is not valid"; exit 1 ;; esac; fi
dir=""; prev=""
for a in "\$@"; do [ "\$prev" = "--dir" ] && dir="\$a"; prev="\$a"; done
# F-cases: the first build leaves an edit the commit hook refuses; a build whose
# prompt carries the refusal note repairs it (ASK-7806).
if [ -n "\$dir" ] && [ -f "$WORK/refuse-mode" ]; then
  case "\$*" in
    *"REFUSAL NOTE"*) [ "\$(cat "$WORK/refuse-mode")" = "down" ] && { echo "Error: The provided request is not valid"; exit 1; }
                      [ "\$(cat "$WORK/refuse-mode")" = "fixable" ] && echo "built by ergo" > "\$dir/ergo-output.txt" ;;
    *) echo "bad build" > "\$dir/ergo-output.txt" ;;
  esac
elif [ -n "\$dir" ] && [ -f "$WORK/second-runner" ]; then
  printf 'the fixture runner lacks the fixture capability' > "\$dir/.sana-blocked-capability"
elif [ -n "\$dir" ]; then
  echo "built by ergo" > "\$dir/ergo-output.txt"
fi
echo "done"
[ ! -f "$WORK/build-fails" ] || exit 1
exit 0
SH
chmod +x "$STUB"/* "$WORK"/*.sh

make_skel() {  # make_skel <parent-dir> -> echoes the skeleton path (basename is load-bearing)
  local parent="$1" skel="$1/kipi-system"
  mkdir -p "$parent"
  git init --quiet --bare "$parent/origin.git" && git -C "$parent/origin.git" symbolic-ref HEAD refs/heads/main
  git init --quiet "$skel"
  git -C "$skel" config user.email t@t; git -C "$skel" config user.name t
  : > "$skel/seed"; git -C "$skel" add seed; git -C "$skel" commit --quiet -m seed
  git -C "$skel" remote add origin "$parent/origin.git"
  git -C "$skel" push --quiet -u origin HEAD:main 2>/dev/null
  printf '%s' "$skel"
}

run_worker() {  # run_worker <name> <probe-command>
  local skel; skel="$(make_skel "$WORK/run-$1")"
  rm -f "$WORK/opencode.argv" "$WORK/claude.calls" "$WORK/opencode.calls"
  [ -z "${PAUSED:-}" ] || printf 'usage pause\n' > "$skel/.kipi-no-dispatch"
  [ -z "${3:-}" ] || { cp "$3" "$skel/.git/hooks/pre-commit"; chmod +x "$skel/.git/hooks/pre-commit"; }
  PATH="$STUB:$PATH" HOME="$WORK/home-$1" \
     KIPI_SKEL="$skel" KIPI_STATE_DIR="$WORK/state-$1" \
     KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
     KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
     KIPI_PR_REVIEWER="bash $WORK/fake-reviewer.sh" \
     KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" KIPI_SECOND_RUNNER_FALLBACK="" \
     KIPI_NOTIFY="$WORK/notify.sh" \
     KIPI_OPENCODE_BIN="$STUB/opencode" KIPI_BEDROCK_PROBE="$2" \
     bash "$WORKER" --apply --limit 1 > "$WORK/run-$1.out" 2>&1
  echo "$skel"
}

echo "== worker build route (worker under test: $WORKER)"

SKEL_R="$(run_worker r true)"
OUT_R="$(cat "$WORK/run-r.out") $(cat "$WORK/state-r/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-811" <<<"$OUT_R"; then
  ok "positive self-test: ASK-811 was dispatched"
else
  bad "positive self-test: ASK-811 was dispatched" "$(tail -c 800 "$WORK/run-r.out")"
fi
ARGV="$(tr '\n' ' ' < "$WORK/opencode.argv" 2>/dev/null)"
if grep -q "^run -m amazon-bedrock/us.amazon.ergo-1.0 --auto --dir " <<<"$ARGV"; then
  ok "R1: the build ran opencode on Ergo, headless, in the issue tree"
else
  bad "R1: opencode on Ergo" "argv: '${ARGV:-<opencode never ran>}'; log: $(grep -a 'ASK-811' "$WORK/state-r/linear-worker.log" 2>/dev/null | tail -5)"
fi
if [ ! -s "$WORK/claude.calls" ]; then ok "R2: claude was never called"; else bad "R2: claude was never called" "$(cat "$WORK/claude.calls")"; fi
if grep -q "RUNNER NOTE" "$WORK/opencode.argv" 2>/dev/null; then ok "R3: the prompt carries the edit-only runner note"; else bad "R3: runner note in the prompt"; fi
if grep -q "^TEST BUDGET" "$WORK/opencode.argv" 2>/dev/null; then ok "R3b: the prompt carries the fixed test budget"; else bad "R3b: test budget in the prompt"; fi
SUBJECTS_R="$(git -C "$SKEL_R" log --all --format=%s 2>/dev/null)"
case "$SUBJECTS_R" in
  *"Ergo build edits"*) ok "R4: the worker committed the runner's edit" ;;
  *) bad "R4: the worker committed the runner's edit" "$(git -C "$SKEL_R" log --all --oneline 2>/dev/null | head -5)" ;;
esac

PAUSED=1 run_worker u false > /dev/null
if [ ! -f "$WORK/opencode.argv" ] && [ ! -s "$WORK/claude.calls" ]; then
  ok "U1: Bedrock unreachable under a usage pause -> no opencode build and no claude build"
else
  bad "U1: unreachable under a pause runs nothing" "opencode argv: $(cat "$WORK/opencode.argv" 2>/dev/null) claude: $(cat "$WORK/claude.calls" 2>/dev/null)"
fi
grep -aq "every Bedrock link refused and a usage pause is set; held" "$WORK/state-u/linear-worker.log" 2>/dev/null \
  && ok "U1b: the hold names the pause" || bad "U1b: the hold names the pause" "$(tail -5 "$WORK/state-u/linear-worker.log" 2>/dev/null)"
if grep -aq "bedrock is unreachable" "$WORK/state-u/linear-worker.log" 2>/dev/null \
   && ! python3 -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get('ASK-811',{}).get('count',0)>0 else 1)" "$WORK/state-u/linear-worker-attempts.json" 2>/dev/null; then
  ok "U2: the unreachable line is logged and the issue is charged no attempt (a hold)"
else
  bad "U2: hold, no attempt" "attempts: $(cat "$WORK/state-u/linear-worker-attempts.json" 2>/dev/null); log tail: $(tail -5 "$WORK/state-u/linear-worker.log" 2>/dev/null)"
fi

# U3. The chain's last link (founder 2026-12-21, ASK-7844): no pause, so Claude builds.
run_worker u3 false > /dev/null
if [ ! -f "$WORK/opencode.argv" ] && [ "$(grep -c '^claude -p ' "$WORK/claude.calls" 2>/dev/null)" = "1" ] \
   && grep -q -- '--model claude-' "$WORK/claude.calls"; then
  ok "U3: every Bedrock link refused, no pause -> one build on the Claude seat, model named"
else
  bad "U3: the Claude seat is the last link" "claude: $(cut -c1-120 "$WORK/claude.calls" 2>/dev/null | head -3); log: $(grep -a 'ASK-811' "$WORK/state-u3/linear-worker.log" 2>/dev/null | tail -4)"
fi
grep -aq "every Bedrock link refused (fleet-run.log has each reason); building on the Claude seat (claude-" "$WORK/state-u3/linear-worker.log" 2>/dev/null \
  && ok "U3b: the fall is said in the log, never silent" || bad "U3b: the fall is said in the log"

# K1. A build Ergo refused and Kimi made is committed under Kimi's name.
echo 1 > "$WORK/ergo-refuses"
# Kimi builds in the closed shell of bedrock_review.py: its aws, its box and the Mac library are
# the stand-ins of test_ticket_route.py, so there is one copy of them.
mkdir -p "$WORK/kimi"
python3 -c 'import sys, types, pathlib
sys.path.insert(0, sys.argv[1])
import test_ticket_route as t
d = pathlib.Path(sys.argv[2])
case = next(c for c in vars(t).values() if hasattr(c, "kimi_stub"))
case.kimi_stub(types.SimpleNamespace(tmp=d, calls=d / "calls"), "build")' "$REPO_SCRIPTS/../tests" "$WORK/kimi"
SKEL_K="$(KIPI_AWS_BIN="$WORK/kimi/aws" KIPI_SANDBOX_BIN="$WORK/kimi/sandbox" PYTHONPATH="$WORK/kimi/py" run_worker k true)"
rm "$WORK/ergo-refuses"
case "$(git -C "$SKEL_K" log --all --format=%s 2>/dev/null)" in
  *"Kimi build edits"*) ok "K1: a build that fell to Kimi is committed as Kimi's" ;;
  *) bad "K1: a build that fell to Kimi is committed as Kimi's" "$(git -C "$SKEL_K" log --all --oneline 2>/dev/null | head -3); $(grep -a 'fleet-run' "$WORK/state-k/linear-worker.log" 2>/dev/null | tail -3)" ;;
esac

# F. A REFUSED COMMIT REACHES THE BUILDER ONCE (ASK-7806). The hook's lines are the
# shape of the real refusal on ASK-7200, 2026-12-21T21:16:11Z in the worker log.
cat > "$WORK/refusing-hook" <<'SH'
#!/usr/bin/env bash
if git diff --cached | grep -q 'bad build'; then
  echo "FAILED pipeline/tests/test_critic.py::TestTheConstraintsAreJudgedConcurrently::test_the_rows_are_judged_in_parallel"
  echo "verify.sh FAILED (1/5): pytest:q-consult (258 selected)"
  echo "🥊 verify: verify.sh failed on the STAGED snapshot. Same script runs at pre-push and CI, so this will not pass later. (694.13 seconds)"
  exit 1
fi
exit 0
SH
echo fixable > "$WORK/refuse-mode"
SKEL_F="$(run_worker f true "$WORK/refusing-hook")"
CALLS_F="$(cat "$WORK/opencode.calls" 2>/dev/null | wc -l | tr -d " ")"
if [ "$CALLS_F" = "2" ] && grep -q "test_the_rows_are_judged_in_parallel" "$WORK/opencode.argv"; then
  ok "F1: a refused commit gets one more build, whose prompt carries the refusing test"
else
  bad "F1: one rework pass with the refusal" "calls=$CALLS_F; log: $(grep -a 'ASK-811' "$WORK/state-f/linear-worker.log" 2>/dev/null | tail -6)"
fi
case "$(git -C "$SKEL_F" log --all --format=%s 2>/dev/null)" in
  *"after one rework pass"*) ok "F2: the repaired edit is committed" ;;
  *) bad "F2: the repaired edit is committed" "$(git -C "$SKEL_F" log --all --oneline 2>/dev/null | head -5)" ;;
esac
echo unfixable > "$WORK/refuse-mode"
run_worker g true "$WORK/refusing-hook" > /dev/null
CALLS_G="$(cat "$WORK/opencode.calls" 2>/dev/null | wc -l | tr -d " ")"
WHY_G="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('ASK-811',{}).get('why',''))" "$WORK/state-g/linear-worker-attempts.json" 2>/dev/null)"
if [ "$CALLS_G" = "2" ] && grep -q "commit refused by verify, then after one rework pass commit refused by verify" <<<"$WHY_G"; then
  ok "F3: refused again -> no third build, charged with both refusals"
else
  bad "F3: one pass only, both refusals charged" "calls=$CALLS_G why='$WHY_G' attempts: $(cat "$WORK/state-g/linear-worker-attempts.json" 2>/dev/null)"
fi

# F4. The rework pass finds every Bedrock link down: Claude is NOT started on a tree
# holding edits the commit hook refused (ASK-7844).
MODE_WAS="$(cat "$WORK/refuse-mode")"; echo down > "$WORK/refuse-mode"
run_worker f4 true "$WORK/refusing-hook" > /dev/null
if [ ! -s "$WORK/claude.calls" ] && grep -aq "one rework pass with the refusal output" "$WORK/state-f4/linear-worker.log"; then
  ok "F4: links down on the rework pass -> held, no Claude build over refused edits"
else
  bad "F4: no Claude build over refused edits" "claude: $(cut -c1-80 "$WORK/claude.calls" 2>/dev/null); log: $(grep -a 'ASK-811' "$WORK/state-f4/linear-worker.log" | tail -4)"
fi
echo "$MODE_WAS" > "$WORK/refuse-mode"

# C. A COMMIT CHECK WITH NO VERDICT (ASK-7444): the lock was held too long, or the check was ended.
# The worker commits again in the same tree. No rework build, no attempt charged, the edits stay.
cat > "$WORK/collide-hook" <<SH
#!/usr/bin/env bash
echo x >> "$WORK/collide.calls"
[ "\$(wc -l < "$WORK/collide.calls")" -gt "\$(cat "$WORK/collide-max")" ] && exit 0
if [ -f "$WORK/collide-quoted" ]; then echo "E   assert (75 == 75 and 'verify.sh: COLLISION' in '')" >&2
else echo "verify.sh: COLLISION, not a failed check: ended verify.sh --staged" >&2; fi
[ ! -f "$WORK/collide-failed" ] || echo "verify.sh FAILED (1/5): pytest:q-consult" >&2
echo "🥊 verify: verify.sh failed on the STAGED snapshot. (2700.00 seconds)" >&2
[ ! -f "$WORK/collide-red" ] || echo "🥊 gitleaks: a secret in the diff (0.40 seconds)" >&2
exit 1
SH
rm -f "$WORK/refuse-mode" "$WORK/collide.calls"; echo 1 > "$WORK/collide-max"
SKEL_C1="$(run_worker c1 true "$WORK/collide-hook")"
CALLS_C1="$(wc -l < "$WORK/opencode.calls" 2>/dev/null | tr -d ' ')"
case "$CALLS_C1 $(git -C "$SKEL_C1" log --all --format=%s | grep -m1 'build edits')" in
  "1 "*"Ergo build edits, committed by the worker"*) ok "C1: no verdict once -> the worker commits again, no rework build" ;;
  *) bad "C1: commit again after a check with no verdict" "builds=$CALLS_C1; log: $(grep -a 'ASK-811' "$WORK/state-c1/linear-worker.log" 2>/dev/null | tail -5)" ;;
esac
rm -f "$WORK/collide.calls"; echo 9 > "$WORK/collide-max"
SKEL_C2="$(run_worker c2 true "$WORK/collide-hook")"
LOG_C2="$WORK/state-c2/linear-worker.log"
CALLS_C2="$(wc -l < "$WORK/opencode.calls" 2>/dev/null | tr -d ' ')"
TRIES_C2="$(wc -l < "$WORK/collide.calls" 2>/dev/null | tr -d ' ')"
COUNT_C2="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('ASK-811',{}).get('count',0))" "$WORK/state-c2/linear-worker-attempts.json" 2>/dev/null || echo 0)"
if [ "$CALLS_C2" = "1" ] && [ "$TRIES_C2" = "2" ]; then
  ok "C2: no verdict twice -> two tries, one build"
else
  bad "C2: two tries, one build" "builds=$CALLS_C2 tries=$TRIES_C2; log: $(grep -a 'ASK-811' "$LOG_C2" 2>/dev/null | tail -5)"
fi
if [ "$COUNT_C2" = "0" ] && grep -aq "no attempt charged for the commit: its check got no verdict twice" "$LOG_C2"; then
  ok "C3: no verdict twice -> no attempt charged"
else
  bad "C3: no attempt charged" "count=$COUNT_C2; log: $(grep -a 'ASK-811' "$LOG_C2" 2>/dev/null | tail -5)"
fi
if grep -aq "start ASK-811" "$LOG_C2" && [ -z "$(git -C "$SKEL_C2" for-each-ref refs/kipi/refused)" ]; then
  ok "C4: no verdict twice -> the edits stay in the tree for the next dispatch"
else
  bad "C4: the edits stay in the tree" "refs: $(git -C "$SKEL_C2" for-each-ref refs/kipi/refused); log: $(grep -a 'ASK-811' "$LOG_C2" 2>/dev/null | tail -5)"
fi
rm -f "$WORK/collide.calls"; : > "$WORK/collide-red"
run_worker c5 true "$WORK/collide-hook" > /dev/null; rm -f "$WORK/collide-red"
if [ "$(wc -l < "$WORK/opencode.calls" 2>/dev/null | tr -d ' ')" = "2" ] \
   && grep -aq "commit refused by gitleaks,verify; one rework pass" "$WORK/state-c5/linear-worker.log"; then
  ok "C5: another check is red beside it -> a refusal, with its rework pass"
else
  bad "C5: a red check is never read as no verdict" "log: $(grep -a 'ASK-811' "$WORK/state-c5/linear-worker.log" 2>/dev/null | tail -5)"
fi
# C6 and C7: verify itself is red and its output holds the marker's words (PR #1677 review).
for c in "c6 collide-quoted" "c7 collide-failed"; do
  n="${c%% *}"; f="$WORK/${c#* }"
  rm -f "$WORK/collide.calls"; : > "$f"
  run_worker "$n" true "$WORK/collide-hook" > /dev/null; rm -f "$f"
  if [ "$(wc -l < "$WORK/opencode.calls" 2>/dev/null | tr -d ' ')" = "2" ]; then
    ok "$n: verify is red and prints the words (${c#* }) -> a refusal, with its rework pass"
  else
    bad "$n: a red verify is never read as no verdict" "log: $(grep -a 'ASK-811' "$WORK/state-$n/linear-worker.log" 2>/dev/null | tail -5)"
  fi
done
# C8: the second runner's commit gets no verdict twice. Its edits wait, the ticket is not parked.
rm -f "$WORK/collide.calls"; : > "$WORK/second-runner"
SKEL_C8="$(run_worker c8 true "$WORK/collide-hook")"
LOG_C8="$WORK/state-c8/linear-worker.log"
FLAGS_C8="$(python3 -c "import json,sys; r=json.load(open(sys.argv[1])).get('ASK-811',{}); print(r.get('count',0), bool(r.get('env_halt')))" "$WORK/state-c8/linear-worker-attempts.json" 2>/dev/null)"
if [ "$FLAGS_C8" = "0 True" ] && [ "$(wc -l < "$WORK/collide.calls" | tr -d ' ')" = "2" ] \
   && ! grep -aqE -e "-- parking$|parked with|labelled blocked" "$LOG_C8" && [ -f "$WORK/state-c8/worktrees/ask-811/codex-output.txt" ]; then
  ok "C8: the second runner's commit with no verdict -> not parked, not charged, the edits stay"
else
  bad "C8: a second runner with no verdict is not a park" "flags=$FLAGS_C8; log: $(grep -a 'ASK-811' "$LOG_C8" 2>/dev/null | tail -8)"
fi
# C9: the same ticket twice more, first with the lock still held, then free. The kept edits land and
# count as the second runner's work, so the ticket is never parked for "no commit".
again() { ( REPO="$2"; make_skel() { printf '%s' "$REPO"; }; run_worker "$1" "$3" "" > /dev/null ); }  # <name> <skel> <probe>
again c8 "$SKEL_C8" true; PARKED_C9="$(grep -acE -e "-- parking$|parked with|labelled blocked" "$LOG_C8")"
echo 0 > "$WORK/collide-max"; again c8 "$SKEL_C8" true
if [ "$PARKED_C9" = "0" ] && ! grep -aqE -e "-- parking$|parked with|labelled blocked" "$LOG_C8" \
   && grep -aq "CONTINUED the work Sana was not equipped for" "$LOG_C8" \
   && [ -n "$(git -C "$SKEL_C8" log --all --format=%h -- codex-output.txt)" ]; then
  ok "C9: the next dispatches keep the edits, then land them as the second runner's work"
else
  bad "C9: kept edits of the second runner land without a park" "parked while held=$PARKED_C9; log: $(grep -a 'ASK-811' "$LOG_C8" 2>/dev/null | tail -8)"
fi
# C10: the next dispatch meets an outage of the first runner, and the one after it builds on the Claude
# seat, which commits only its own file (PR #1677 review).
rm -f "$WORK/collide.calls"; echo 9 > "$WORK/collide-max"
SKEL_C10="$(run_worker c10 true "$WORK/collide-hook")"; LOG_C10="$WORK/state-c10/linear-worker.log"
echo 0 > "$WORK/collide-max"; : > "$WORK/claude-down"; again c10 "$SKEL_C10" false; rm -f "$WORK/claude-down"
DOWN_C10="$(grep -ac "weekly limit" "$LOG_C10")"
: > "$WORK/claude-commits"; again c10 "$SKEL_C10" false; rm -f "$WORK/second-runner" "$WORK/claude-commits"
SAYS_C10="$(git -C "$SKEL_C10" log --all --format=%s -- codex-output.txt)"
if [ -n "$(git -C "$SKEL_C10" log --all --format=%h -- sana-output.txt)" ] \
   && [ "$SAYS_C10" = "Codex (second runner) edits, committed by the worker (ASK-811)" ] \
   && [ "$DOWN_C10" -gt 0 ] && grep -aq "CONTINUED the work Sana was not equipped for" "$LOG_C10"; then
  ok "C10: the first runner commits only its own file -> the kept edits still get their own commit"
else
  bad "C10: kept edits are never counted before a commit holds them" "outage lines=$DOWN_C10; commit of the kept file='$SAYS_C10'; log: $(grep -a 'ASK-811' "$LOG_C10" 2>/dev/null | tail -8)"
fi
# C11: what the ticket hears while the lock stays jammed. Two dispatches, one pickup note, and no
# "completed" for a commit nobody checked (PR #1677 review). Then the lock is free: one "completed".
notes() { cat "$WORK/comments.log" 2>/dev/null | grep -c -e "$1"; }  # how many comments hold these words
rm -f "$WORK/collide.calls" "$WORK/comments.log"; echo 9 > "$WORK/collide-max"
SKEL_C11="$(run_worker c11 true "$WORK/collide-hook")"; again c11 "$SKEL_C11" true
HELD_C11="$(grep -ac "no attempt charged for the commit" "$WORK/state-c11/linear-worker.log")"
SAID_C11="$(notes 'Attempt 1 of 3') pickup, $(notes 'Worker run completed') completed"
echo 0 > "$WORK/collide-max"; again c11 "$SKEL_C11" true
SAID_C11="$SAID_C11; then $(notes 'Attempt 1 of 3') and $(notes 'Worker run completed')"
if [ "$HELD_C11" = "2" ] && [ "$SAID_C11" = "1 pickup, 0 completed; then 1 and 1" ]; then
  ok "C11: two dispatches under a jammed lock -> one pickup note, no completed note until a commit lands"
else
  bad "C11: a held ticket hears each note once" "held=$HELD_C11; $SAID_C11"
fi
# C12: the builder itself failed, so the run is charged, and its commit got no verdict too. The next
# pickup note names attempt 2 and must go out.
rm -f "$WORK/collide.calls" "$WORK/comments.log"; echo 9 > "$WORK/collide-max"; : > "$WORK/build-fails"
SKEL_C12="$(run_worker c12 true "$WORK/collide-hook")"; rm -f "$WORK/build-fails"
COUNT_C12="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('ASK-811',{}).get('count',0))" "$WORK/state-c12/linear-worker-attempts.json" 2>/dev/null)"
again c12 "$SKEL_C12" true
if [ "$COUNT_C12" = "1" ] && [ "$(notes 'Attempt 1 of 3') $(notes 'Attempt 2 of 3')" = "1 1" ]; then
  ok "C12: a charged run with no verdict on its commit -> one charge, and the next pickup note goes out"
else
  bad "C12: a charge ends the old pickup note" "count=$COUNT_C12; attempt 1: $(notes 'Attempt 1 of 3'), attempt 2: $(notes 'Attempt 2 of 3')"
fi
# C13: a hold before the pickup note was ever posted (the disk floor) must not silence the first one.
rm -f "$WORK/comments.log"; echo 0 > "$WORK/collide-max"
printf '{"refuse_worktree_below_gb": 99999999}' > "$WORK/reaper.json"
SKEL_C13="$(run_worker c13 true)"; SAID_C13="$(notes 'Picked up by')"
printf '{"refuse_worktree_below_gb": 0}' > "$WORK/reaper.json"; again c13 "$SKEL_C13" true
if grep -aq "no worktree for ASK-811" "$WORK/state-c13/linear-worker.log" && [ "$SAID_C13 $(notes 'Picked up by')" = "0 1" ]; then
  ok "C13: held before any pickup note -> the first one still goes out"
else
  bad "C13: a hold before the pickup keeps the first note" "notes: $SAID_C13 then $(notes 'Picked up by'); log: $(grep -a 'ASK-811' "$WORK/state-c13/linear-worker.log" 2>/dev/null | tail -4)"
fi
echo "$MODE_WAS" > "$WORK/refuse-mode"

# H. THE SAME REFUSAL ON A THIRD TICKET IS THE MACHINE'S (ASK-7806). Two other
# tickets were refused by verify inside the hour (seeded in the worker's own shape
# log), so ASK-811's refusal, after its one rework pass, is held: no charge.
mkdir -p "$WORK/state-h"; NOW_H="$(date +%s)"
printf '%s\t%s\t%s\n' "$((NOW_H-600))" ASK-901 commit-refused:verify "$((NOW_H-300))" ASK-902 commit-refused:verify \
  > "$WORK/state-h/no-pr-fault-shape.tsv"
run_worker h true "$WORK/refusing-hook" > /dev/null
COUNT_H="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('ASK-811',{}).get('count',0))" "$WORK/state-h/linear-worker-attempts.json" 2>/dev/null || echo 0)"
if [ "$COUNT_H" = "0" ] && grep -aq "commit-refused:verify on 3 different tickets inside 3600s is the machine's fault" "$WORK/state-h/linear-worker.log" \
   && grep -aq "worker: HALTED on ASK-811 -- a shared check or route failed the same way" "$WORK/state-h/linear-worker.log"; then
  ok "H1: the third ticket refused by the same check inside the hour is held, not charged, and the run halts"
else
  bad "H1: shape hold at the no-PR charge" "count=$COUNT_H; log: $(grep -a 'ASK-811\|HALTED' "$WORK/state-h/linear-worker.log" 2>/dev/null | tail -4)"
fi
rm -f "$WORK/refuse-mode"

echo "PASS $PASS  FAIL $FAIL"
[ "$FAIL" -eq 0 ]
