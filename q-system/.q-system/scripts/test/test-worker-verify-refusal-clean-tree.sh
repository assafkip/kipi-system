#!/usr/bin/env bash
# ASK-7777: a commit refused by verify must not leave the runner's edits in the
# tree, and must not log an "edits left in" row for stall-check to count.
#
# Through the real linear-worker.sh, the real Ergo build route and a real git
# pre-commit hook. The build is unfixable, so the worker's one rework pass runs
# and the commit is refused twice. The worker must end with:
#   1. the two builds happened (one rework, no loop),
#   2. no uncommitted runner edits, ignored worker metadata excepted,
#   3. no "edits left in" line in the worker log,
#   4. the attempts ledger still names verify, so the reason is not lost.
set -uo pipefail
unset KIPI_ROUTE_SEAT TARGET_REPO KIPI_TARGET_REPO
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
exit 0
SH
cat > "$STUB/opencode" <<SH
#!/usr/bin/env bash
printf '%s\n' "\$@" > "$WORK/opencode.argv"
echo call >> "$WORK/opencode.calls"
dir=""; prev=""
for a in "\$@"; do [ "\$prev" = "--dir" ] && dir="\$a"; prev="\$a"; done
[ -z "\$dir" ] || echo "bad build" > "\$dir/ergo-output.txt"
echo "done"
exit 0
SH
chmod +x "$STUB"/* "$WORK"/*.sh

cat > "$WORK/refusing-hook" <<'SH'
#!/usr/bin/env bash
if git diff --cached | grep -q 'bad build'; then
  echo "verify.sh FAILED (1/5): pytest:q-consult (258 selected)"
  echo "🥊 verify: verify.sh failed on the STAGED snapshot. Same script runs at pre-push and CI, so this will not pass later. (8.31 seconds)"
  exit 1
fi
exit 0
SH

SKEL="$WORK/kipi-system"
mkdir -p "$WORK" && git init --quiet --bare "$WORK/origin.git" \
  && git -C "$WORK/origin.git" symbolic-ref HEAD refs/heads/main
git init --quiet "$SKEL"
git -C "$SKEL" config user.email t@t; git -C "$SKEL" config user.name t
printf '.linear-claims.json\n.sana-*\n.codex-*\n' > "$SKEL/.gitignore"
: > "$SKEL/seed"; git -C "$SKEL" add .gitignore seed; git -C "$SKEL" commit --quiet -m seed
git -C "$SKEL" remote add origin "$WORK/origin.git"
git -C "$SKEL" push --quiet -u origin HEAD:main 2>/dev/null
cp "$WORK/refusing-hook" "$SKEL/.git/hooks/pre-commit"; chmod +x "$SKEL/.git/hooks/pre-commit"
mkdir -p "$WORK/home"

PATH="$STUB:$PATH" HOME="$WORK/home" \
   KIPI_SKEL="$SKEL" KIPI_STATE_DIR="$WORK/state" \
   KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
   KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
   KIPI_PR_REVIEWER="bash $WORK/fake-reviewer.sh" \
   KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" KIPI_SECOND_RUNNER_FALLBACK="" \
   KIPI_NOTIFY="$WORK/notify.sh" \
   KIPI_OPENCODE_BIN="$STUB/opencode" KIPI_BEDROCK_PROBE=true \
   bash "$WORKER" --apply --limit 1 > "$WORK/run.out" 2>&1
RC=$?
WT="$WORK/state/worktrees/ask-811"
LOG="$WORK/state/linear-worker.log"

if [ "$RC" = "0" ]; then ok "the worker completed its no-PR path"; else bad "worker exit" "rc=$RC tail: $(tail -c 800 "$WORK/run.out")"; fi
CALLS="$(wc -l < "$WORK/opencode.calls" 2>/dev/null | tr -d ' ')"
if [ "$CALLS" = "2" ]; then ok "one rework pass, no loop"; else bad "one rework pass" "calls=$CALLS"; fi

DIRTY="$(git -C "$WT" status --porcelain 2>/dev/null | grep -v -e '^?? \.linear-claims\.json$' -e '^?? \.sana-' -e '^?? \.codex-' || true)"
if [ -z "$DIRTY" ]; then
  ok "the refused run left no uncommitted runner edits"
else
  bad "clean tree after the final verify refusal" "$DIRTY"
fi
if grep -aq "edits left in" "$LOG" 2>/dev/null; then
  bad "no edits-left-in row" "$(grep -a 'edits left in' "$LOG" | tail -3)"
else
  ok "no edits-left-in row"
fi
WHY="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('ASK-811',{}).get('why',''))" "$WORK/state/linear-worker-attempts.json" 2>/dev/null)"
case "$WHY" in
  *"commit refused by verify"*) ok "the attempts ledger names verify" ;;
  *) bad "attempts reason" "why='$WHY'" ;;
esac

echo "PASS $PASS  FAIL $FAIL"
[ "$FAIL" -eq 0 ]