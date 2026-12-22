#!/usr/bin/env bash
# A pre-commit refusal names its check in run-result and in the attempts ledger
# (ASK-7560). The fake build runner edits; the worker's own commit is refused by
# a fake pre-commit hook; nothing reaches a PR, so the no-PR branch charges the
# attempt. Before the fix the run-result line had no cause and the ledger read
# "(no output)".
set -uo pipefail
unset KIPI_ROUTE_SEAT
# The dispatcher exports these. A fixture run must not reach the founder's
# checkout, registry, or ledger.
unset KIPI_TARGET_REPO KIPI_DISPATCH_TARGETS KIPI_SIZE_CLASSIFIER KIPI_REPO \
  KIPI_REPO_MAIN KIPI_GH_REPO_ARGS KIPI_WORKER_INVOKER KIPI_LINEAR_PROJECT \
  KIPI_DISPATCH_PASS KIPI_DISPATCH_PASS_FILE KIPI_DISPATCH_RESERVED_PIDS \
  KIPI_DISPATCH_RESERVED_RUNS KIPI_DISPATCH_RESET_HOUR KIPI_DISPATCH_STALE_RETRY \
  KIPI_DURABLE_WRITES KIPI_FLEET_REAL_SHELL KIPI_FLEET_SHELL_TIMEOUT KIPI_AGENT \
  KIPI_DISPATCHED_ISSUE
export CI=1
export KIPI_FLEET_API_KEYS=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
trap 'kill "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT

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

STUB="$WORK/stub"; mkdir -p "$STUB" "$WORK/home"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/gh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-reviewer.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-codex.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/notify.sh"
cat > "$STUB/opencode" <<'SH'
#!/usr/bin/env bash
dir=""; prev=""
for a in "$@"; do [ "$prev" = "--dir" ] && dir="$a"; prev="$a"; done
[ -n "$dir" ] && echo "edited by the runner" > "$dir/runner-output.txt"
echo done
exit 0
SH
chmod +x "$STUB"/* "$WORK/fake-reviewer.sh" "$WORK/fake-codex.sh" "$WORK/notify.sh"

git init --quiet --bare "$WORK/origin.git"
git -C "$WORK/origin.git" symbolic-ref HEAD refs/heads/main
SKEL="$WORK/kipi-system"
git init --quiet "$SKEL"
git -C "$SKEL" config user.email t@t
git -C "$SKEL" config user.name t
: > "$SKEL/seed"
git -C "$SKEL" add seed
git -C "$SKEL" commit --quiet -m seed
git -C "$SKEL" remote add origin "$WORK/origin.git"
git -C "$SKEL" push --quiet -u origin HEAD:main 2>/dev/null

# The hook under test. Its 🥊 line is the check name the worker must record.
mkdir -p "$SKEL/.git/hooks"
cat > "$SKEL/.git/hooks/pre-commit" <<'SH'
#!/bin/sh
echo "🥊 linear-identity: refusing the commit"
exit 1
SH
chmod +x "$SKEL/.git/hooks/pre-commit"
git -C "$SKEL" config core.hooksPath "$SKEL/.git/hooks"

PATH="$STUB:$PATH" HOME="$WORK/home" \
  KIPI_SKEL="$SKEL" KIPI_STATE_DIR="$WORK/state" \
  KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
  KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
  KIPI_PR_REVIEWER="bash $WORK/fake-reviewer.sh" \
  KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" KIPI_SECOND_RUNNER_FALLBACK="" \
  KIPI_NOTIFY="$WORK/notify.sh" KIPI_USAGE_BREAKER_CMD=true \
  KIPI_OPENCODE_BIN="$STUB/opencode" KIPI_BEDROCK_PROBE=true \
  bash "$WORKER" --apply --limit 1 > "$WORK/run.out" 2>&1

LOG="$WORK/state/linear-worker.log"
LEDGER="$WORK/state/linear-worker-attempts.json"

grep -q '🥊 linear-identity:' "$LOG" 2>/dev/null \
  && ok "the fake pre-commit hook refused the worker's commit" \
  || bad "the fake pre-commit hook refused the worker's commit" "$(tail -20 "$LOG" 2>/dev/null)"

# stall-check keeps reading this exact ordinary row.
grep -Eq ' run-result ASK-811 session=[^ ]+ pr=none$' "$LOG" 2>/dev/null \
  && ok "the ordinary run-result row stays byte-stable" \
  || bad "the ordinary run-result row stays byte-stable" "$(grep 'run-result ASK-811' "$LOG" 2>/dev/null)"

LAST_RUN_RESULT="$(grep 'run-result ASK-811' "$LOG" 2>/dev/null | tail -n 1)"
case "$LAST_RUN_RESULT" in
  *" pr=none cause=commit-refused:linear-identity") ok "run-result names the refusing check" ;;
  *) bad "run-result names the refusing check" "$LAST_RUN_RESULT" ;;
esac

# attempts-ledger.py calls this field `why`; the DoR calls it the reason. On a
# worker carrying ASK-7806's rework pass the same refusal is followed by ", then
# after one rework pass ..."; the recorded cause still starts with the check.
WHY="$(python3 -c 'import json,sys
try:
    print(json.load(open(sys.argv[1])).get("ASK-811", {}).get("why", ""))
except Exception:
    pass' "$LEDGER" 2>/dev/null)"
case "$WHY" in
  "commit refused by linear-identity"*) ok "the attempts-ledger reason names the refusing check" ;;
  *) bad "the attempts-ledger reason names the refusing check" "why='$WHY' ledger=$(cat "$LEDGER" 2>/dev/null)" ;;
esac

echo "PASS: $PASS  FAIL: $FAIL"
[ "$FAIL" -eq 0 ]