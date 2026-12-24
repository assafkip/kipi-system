#!/usr/bin/env bash
# The same step twice needs a new reason (ASK-7444-no-repeat), through the REAL
# linear-worker.sh, attempts-ledger.py and pick_reason.py. git is real; gh, opencode,
# claude and Linear are stubbed; HOME, the state and the repo are temp dirs.
#
#   N1  a run that changed nothing is not built again: the ticket goes to cap-ladder.py
#   N2  ...in a dry run it is still offered, because only --apply may write the hand-over
#   N3  a changed ticket text starts it again, and the start line names that
#   N4  a cleared budget (what cap-ladder.py does) starts it again
#   N5  a run its runner never answered asks again, and the start line names that
#   N6  a ticket another live run holds is refused by the claim, never handed to the ladder
#   N7  a rule that cannot tell lets the ticket through, as before
#
# RED ON THE OLD WORKER: KIPI_WORKER_UNDER_TEST=<origin/main's worker> builds in N1.
set -uo pipefail
unset KIPI_ROUTE_SEAT
export KIPI_FLEET_API_KEYS=0
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(cd "$HERE/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$SCRIPTS/linear-worker.sh}"
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
printf '{"refuse_worktree_below_gb": 0}' > "$WORK/reaper.json"
export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"
trap 'kill "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT

echo "Outcome: x" > "$WORK/text"
cat > "$WORK/server.py" <<'PY'
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        one = {"id": "ASK-811", "identifier": "ASK-811", "title": "fixture ASK-811",
               "description": "## Definition of Ready\n" + open(sys.argv[1]).read(),
               "state": {"name": "backlog", "type": "backlog"}, "project": {"name": "kipi-system"},
               "labels": {"nodes": [{"name": "owner:sana"}]}}
        data = ({"teams": {"nodes": [{"id": "t"}]}} if "teams(" in body else
                {"issue": dict(one, comments={"nodes": []})} if "issue(" in body and "comments" in body else
                {"issues": {"nodes": [one], "pageInfo": {"hasNextPage": False, "endCursor": None}}})
        out = json.dumps({"data": data}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers()
        self.wfile.write(out)

srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY
python3 "$WORK/server.py" "$WORK/text" > "$WORK/port" 2>"$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start"; exit 1; }

STUB="$WORK/stub"; mkdir -p "$STUB"
for f in "$STUB/gh" "$STUB/claude" "$WORK/reviewer.sh" "$WORK/codex.sh" "$WORK/notify.sh"; do
  printf '#!/usr/bin/env bash\nexit 0\n' > "$f"
done
# A build that answers and changes nothing. With $WORK/down it fails as a shared fault does.
cat > "$STUB/opencode" <<SH
#!/usr/bin/env bash
echo call >> "$WORK/calls"
[ ! -f "$WORK/down" ] || { echo "some shared fault"; exit 1; }
echo done
SH
chmod +x "$STUB"/* "$WORK"/*.sh

SKEL="$WORK/r/kipi-system"; STATE="$WORK/state"; ATT="$STATE/linear-worker-attempts.json"
mkdir -p "$WORK/r" "$STATE"
git init --quiet --bare "$WORK/r/origin.git" && git -C "$WORK/r/origin.git" symbolic-ref HEAD refs/heads/main
git init --quiet "$SKEL"
git -C "$SKEL" config user.email t@t; git -C "$SKEL" config user.name t
: > "$SKEL/seed"; git -C "$SKEL" add seed; git -C "$SKEL" commit --quiet -m seed
git -C "$SKEL" remote add origin "$WORK/r/origin.git"; git -C "$SKEL" push --quiet -u origin HEAD:main 2>/dev/null

run() {  # run <args...>: one worker run on the same state; its own lines go to $WORK/out
  : > "$WORK/calls"
  PATH="$STUB:$PATH" HOME="$WORK/home" KIPI_SKEL="$SKEL" KIPI_STATE_DIR="$STATE" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="bash $WORK/reviewer.sh" KIPI_CODEX_RUNNER="bash $WORK/codex.sh" \
    KIPI_SECOND_RUNNER_FALLBACK="" KIPI_NOTIFY="$WORK/notify.sh" CAP_LADDER_STATE="$WORK/ladder.json" \
    KIPI_OPENCODE_BIN="$STUB/opencode" KIPI_BEDROCK_PROBE=true \
    bash "$WORKER" "$@" --limit 1 > "$WORK/out" 2>&1
}
builds() { wc -l < "$WORK/calls" | tr -d ' '; }
row() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("ASK-811",{}).get(sys.argv[2],""))' "$ATT" "$1" 2>/dev/null; }
seen() { grep -a 'ASK-811' "$WORK/out" | tail -6; }
ledger() { KIPI_NOTIFY=/usr/bin/true python3 "$SCRIPTS/attempts-ledger.py" "$ATT" "$@"; }

echo "== no repeat without a reason (worker under test: $WORKER)"
run --apply
[ "$(builds)" = 1 ] && ok "self-test: the first run builds" || bad "self-test: the first run builds" "$(tail -c 900 "$WORK/out")"

run
grep -q '\[dry\] would work ASK-811' "$WORK/out" && ok "N2 a dry run still offers it, so the hand-over gets its run" || bad "N2 dry offer" "$(seen)"
run --apply
if [ "$(builds)" = 0 ] && [ "$(row count)" = 3 ] && grep -q "its last run changed nothing" "$WORK/out"; then
  ok "N1 a run that changed nothing is not built again: handed to cap-ladder.py"
else bad "N1 not built again" "builds=$(builds) count=$(row count) $(seen)"; fi

ledger clear-flag ASK-811 count
run --apply
if [ "$(builds)" = 1 ] && grep -q "start ASK-811 .*again: its attempts were given back" "$WORK/out"; then
  ok "N4 a cleared budget starts it again, and the start line says so"
else bad "N4 cleared budget" "builds=$(builds) $(seen)"; fi

echo "Outcome: y" > "$WORK/text"
run --apply
if [ "$(builds)" = 1 ] && grep -q "start ASK-811 .*again: the ticket's text changed" "$WORK/out"; then
  ok "N3 a changed text starts it again, and the start line says so"
else bad "N3 changed text" "builds=$(builds) $(seen)"; fi

# N5: the shared fault, on its third ticket inside the hour, is the machine's (ASK-7806).
rm -f "$ATT"; : > "$WORK/down"; NOW="$(date +%s)"
shape() { printf '%s\t%s\t%s\n' "$((NOW-60))" ASK-901 run-failed:rc=1 "$((NOW-50))" ASK-902 run-failed:rc=1 > "$STATE/no-pr-fault-shape.tsv"; }
shape; run --apply
[ "$(row env_halt)" = True ] && ok "self-test: that run is a machine halt" || bad "self-test: machine halt" "$(seen)"
ledger clear-flag ASK-811 env_halt    # converge.sh does this before every run
run --apply
if grep -q "start ASK-811 .*again: its last run got no answer from the runner" "$WORK/out"; then
  ok "N5 a halted ticket is the one that asks the runner again, and the start line says so"
else bad "N5 asks again" "count=$(row count) $(seen)"; fi
rm -f "$WORK/down" "$ATT"; run --apply
TREE="$STATE/worktrees/ask-811"; CLAIM_WAS="$(cat "$TREE/.linear-claims.json" 2>/dev/null)"
sleep 120 & OTHER=$!
printf '{"agent": "sana", "session": "other", "issue_id": "ASK-811", "holder_pid": %s, "acquired_at": "%s"}' \
  "$OTHER" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$TREE/.linear-claims.json"
run --apply
if [ "$(builds)" = 0 ] && [ -z "$(row count)" ] && grep -q "claimed by another session" "$WORK/out"; then
  ok "N6 a ticket another run is working on is not judged: the claim refuses it, nothing is charged"
else bad "N6 another run holds it" "builds=$(builds) count=$(row count) $(seen)"; fi
kill "$OTHER" 2>/dev/null; wait "$OTHER" 2>/dev/null; printf '%s' "$CLAIM_WAS" > "$TREE/.linear-claims.json"

rm -f "$ATT"; run --apply
python3 - "$ATT" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["ASK-811"]["last_start"] = {"at": "not a number"}; json.dump(d, open(sys.argv[1], "w"))
PY
run --apply
[ "$(builds)" = 1 ] && ok "N7 a rule that cannot tell lets the ticket through" || bad "N7 fail open" "$(seen)"

echo "PASS $PASS  FAIL $FAIL"
[ "$FAIL" -eq 0 ]
