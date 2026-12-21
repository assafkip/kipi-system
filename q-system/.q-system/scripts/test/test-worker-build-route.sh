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
#   U1. Bedrock unreachable: opencode is never called, `claude` is never called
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
trap 'kill "${SRV_PID:-}" 2>/dev/null; [ -n "${KEEP:-}" ] && echo "kept: $WORK" || rm -rf "$WORK"' EXIT

cat > "$WORK/fixture-server.py" <<'PY'
import json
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
        data = ({"teams": {"nodes": [{"id": "t"}]}} if "teams(" in body else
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
python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start"; exit 1; }

STUB="$WORK/stub"; mkdir -p "$STUB"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/gh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-reviewer.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-codex.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/notify.sh"
cat > "$STUB/claude" <<SH
#!/usr/bin/env bash
echo "claude \$*" >> "$WORK/claude.calls"
# CLAUDE_REFUSE=1: the seat is out, in the shape the CLI really prints.
[ -n "\${CLAUDE_REFUSE:-}" ] && { echo "You've hit your weekly limit"; exit 1; }
exit 0
SH
# opencode: records its argv, and edits the tree the way a build would.
# OC_REFUSE="ergo kimi": those models refuse the way Bedrock did on 2026-12-21.
cat > "$STUB/opencode" <<SH
#!/usr/bin/env bash
model=""; prev=""
for a in "\$@"; do [ "\$prev" = "-m" ] && model="\$a"; prev="\$a"; done
echo "\$model" >> "$WORK/opencode.models"
for r in \${OC_REFUSE:-}; do
  case "\$model" in *"\$r"*) printf 'Error: undefined: The model returned the following errors: The provided request is not valid\n'; exit 1 ;; esac
done
printf '%s\n' "\$@" > "$WORK/opencode.argv"
dir=""; prev=""
for a in "\$@"; do [ "\$prev" = "--dir" ] && dir="\$a"; prev="\$a"; done
[ -n "\$dir" ] && echo "built by ergo" > "\$dir/ergo-output.txt"
echo "done"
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
  rm -f "$WORK/opencode.argv" "$WORK/claude.calls" "$WORK/opencode.models"
  # PACER_PAUSE=1: the usage pacer's pause file is set, as when dispatch let this run in.
  [ -n "${PACER_PAUSE:-}" ] && echo "usage-pacer pause (fixture)" > "$skel/.kipi-no-dispatch"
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
  *"Build edits on us.amazon.ergo-1.0"*) ok "R4: the worker committed the runner's edit" ;;
  *) bad "R4: the worker committed the runner's edit" "$(git -C "$SKEL_R" log --all --oneline 2>/dev/null | head -5)" ;;
esac

# THE FALLBACK CHAIN (founder 2026-12-21, ASK-7844): Ergo, then Kimi, then Opus.
charged() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get('ASK-811',{}).get('count',0)>0 else 1)" "$WORK/state-$1/linear-worker-attempts.json" 2>/dev/null; }

SKEL_K="$(OC_REFUSE="ergo" run_worker k true)"
MODELS_K="$(tr '\n' ' ' < "$WORK/opencode.models" 2>/dev/null)"
if [ "$MODELS_K" = "amazon-bedrock/us.amazon.ergo-1.0 amazon-bedrock/us.moonshotai.kimi-k3.1 " ] && [ ! -s "$WORK/claude.calls" ] \
   && git -C "$SKEL_K" log --all --format=%s 2>/dev/null | grep -q "Build edits on us.moonshotai.kimi-k3.1"; then
  ok "C1: Ergo refused -> Kimi built it in the same run, claude never called"
else
  bad "C1: Ergo refused -> Kimi" "models: '$MODELS_K' claude: $(cat "$WORK/claude.calls" 2>/dev/null); log: $(grep -a 'ASK-811' "$WORK/state-k/linear-worker.log" 2>/dev/null | tail -4)"
fi

OC_REFUSE="ergo kimi" run_worker o true > /dev/null
if grep -q -- "--model claude-opus-5" "$WORK/claude.calls" 2>/dev/null \
   && [ "$(grep -c . "$WORK/opencode.models" 2>/dev/null)" = "2" ]; then
  ok "C2: Ergo and Kimi refused -> the Opus seat built it"
else
  bad "C2: Ergo, Kimi refused -> Opus" "models: $(tr '\n' ' ' < "$WORK/opencode.models" 2>/dev/null) claude: $(cat "$WORK/claude.calls" 2>/dev/null)"
fi

OC_REFUSE="ergo kimi" CLAUDE_REFUSE=1 run_worker h true > /dev/null
if [ -s "$WORK/claude.calls" ] && ! charged h; then
  ok "C3: all three refused -> a hold, no attempt charged"
else
  bad "C3: all refused -> hold" "claude: $(cat "$WORK/claude.calls" 2>/dev/null) attempts: $(cat "$WORK/state-h/linear-worker-attempts.json" 2>/dev/null); log: $(tail -4 "$WORK/state-h/linear-worker.log" 2>/dev/null)"
fi

OC_REFUSE="ergo kimi" PACER_PAUSE=1 run_worker p true > /dev/null
if [ "$(grep -c . "$WORK/opencode.models" 2>/dev/null)" = "2" ] && [ ! -s "$WORK/claude.calls" ] && ! charged p; then
  ok "C4: Ergo and Kimi refused under a usage pause -> no Claude build, a hold"
else
  bad "C4: pause blocks the Claude link" "models: $(tr '\n' ' ' < "$WORK/opencode.models" 2>/dev/null) claude: $(cat "$WORK/claude.calls" 2>/dev/null) attempts: $(cat "$WORK/state-p/linear-worker-attempts.json" 2>/dev/null)"
fi

run_worker u false > /dev/null
if [ ! -f "$WORK/opencode.models" ] && grep -q -- "--model claude-opus-5" "$WORK/claude.calls" 2>/dev/null; then
  ok "U1: Bedrock unreachable -> no opencode build, the Opus seat builds"
else
  bad "U1: unreachable -> Opus" "opencode: $(cat "$WORK/opencode.models" 2>/dev/null) claude: $(cat "$WORK/claude.calls" 2>/dev/null)"
fi
CLAUDE_REFUSE=1 run_worker v false > /dev/null
if grep -aq "bedrock is unreachable" "$WORK/state-v/linear-worker.log" 2>/dev/null && ! charged v; then
  ok "U2: Bedrock unreachable and the seat out -> logged, charged no attempt (a hold)"
else
  bad "U2: hold, no attempt" "attempts: $(cat "$WORK/state-v/linear-worker-attempts.json" 2>/dev/null); log tail: $(tail -5 "$WORK/state-v/linear-worker.log" 2>/dev/null)"
fi

echo "PASS $PASS  FAIL $FAIL"
[ "$FAIL" -eq 0 ]
