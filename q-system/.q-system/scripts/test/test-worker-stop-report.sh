#!/usr/bin/env bash
# A DoR stop-clause exit is a stop-and-report, not a silent no-output attempt
# (ASK-7495).
#
# The agent is a stub that writes .sana-stop-report. Whether Sana DECIDES to stop
# is model judgment this suite does not assert; it asserts what the worker does
# once she has.
set -uo pipefail
# This suite stubs claude, so it asks for the Claude seat; without it the build
# routes through fleet-run.sh and reaches a real model.
export KIPI_ROUTE_SEAT=claude
export KIPI_FLEET_API_KEYS=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"
LEDGER="$REPO_SCRIPTS/attempts-ledger.py"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
trap 'kill "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT

OPS="$WORK/ops.jsonl"
: > "$OPS"
BOARD_FILE="$WORK/board.json"

cat > "$WORK/fixture-server.py" <<'PY'
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer

OPS = os.environ["OPS_FILE"]
BOARD_FILE = os.environ["BOARD_FILE"]
TEAM_LABELS = {"owner:sana": "lid-owner-sana"}

def board():
    return json.load(open(BOARD_FILE))

def record(op, variables):
    with open(OPS, "a") as fh:
        fh.write(json.dumps({"op": op, "variables": variables}) + "\n")

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
        q = payload.get("query", "")
        v = payload.get("variables", {}) or {}

        if "teams(" in q:
            record("teams", v)
            data = {"teams": {"nodes": [{"id": "t"}]}}
        elif "issueUpdate" in q:
            record("issueUpdate", v)
            data = {"issueUpdate": {"success": True,
                                    "issue": {"id": v.get("id"), "identifier": v.get("id")}}}
        elif "commentCreate" in q:
            record("commentCreate", v)
            data = {"commentCreate": {"success": True, "comment": {"id": "c1"}}}
        elif "labels(first:" in q and "team(" in q:
            record("teamLabels", v)
            data = {"team": {"labels": {"nodes": [{"id": i, "name": n}
                                                  for n, i in TEAM_LABELS.items()]}}}
        elif q.strip().startswith("query($id:String!)") and "issue(id:" in q:
            record("issueLabels", v)
            found = [i for i in board() if i["identifier"] == v.get("id")]
            issue = None
            if found:
                issue = {"id": found[0]["id"], "identifier": found[0]["identifier"],
                         "team": {"id": "t"},
                         "labels": {"nodes": [{"id": TEAM_LABELS.get(l["name"], "lid-" + l["name"]),
                                                "name": l["name"]}
                                               for l in found[0]["labels"]["nodes"]]}}
            data = {"issue": issue}
        elif "issue(id:" in q:
            record("issueRead", v)
            found = [i for i in board() if i["identifier"] == v.get("id")]
            data = {"issue": (dict(found[0], team={"id": "t"}) if found else None)}
        else:
            record("issues", v)
            data = {"issues": {"nodes": board(),
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}

        out = json.dumps({"data": data}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY

write_board() { printf '%s' "$1" > "$BOARD_FILE"; }

issue_json() {  # issue_json <ident>
  printf '{"id":"%s","identifier":"%s","title":"fixture %s",' "$1" "$1" "$1"
  printf '"description":"## Definition of Ready\\nOutcome: x",'
  printf '"state":{"name":"backlog","type":"backlog"},'
  printf '"project":{"name":"kipi-system"},'
  printf '"labels":{"nodes":[{"name":"owner:sana"}]}}'
}

OPS_FILE="$OPS" BOARD_FILE="$BOARD_FILE" \
  python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err")"; exit 1; }

STUB="$WORK/stub"; mkdir -p "$STUB"
STOP_REASON="$(cat "$SCRIPT_DIR/fixtures/no-pr-reason/stop-and-report.txt")"
cat > "$STUB/claude" <<SH
#!/usr/bin/env bash
if grep -q 'ASK-820' <<<"\$*"; then
  printf '%s' "\$*" > "$WORK/prompt-820.txt"
  printf '%s\n' "$STOP_REASON"
  printf '%s' "$STOP_REASON" > .sana-stop-report
fi
if grep -q 'ASK-821' <<<"\$*"; then
  printf '   ' > .sana-stop-report
fi
if grep -q 'ASK-822' <<<"\$*"; then
  printf '%s' 'the builder failed after writing a stop file; this exit is a failure, not a stop' > .sana-stop-report
  exit 7
fi
exit 0
SH
cat > "$STUB/gh" <<'SH'
#!/usr/bin/env bash
exit 0
SH
chmod +x "$STUB/claude" "$STUB/gh"

new_skel() {  # new_skel <parent-dir> -> echoes the skeleton path
  local parent="$1" skel="$1/kipi-system"
  mkdir -p "$parent"
  git init --quiet --bare "$parent/origin.git"
  git -C "$parent/origin.git" symbolic-ref HEAD refs/heads/main
  git init --quiet "$skel"
  git -C "$skel" config user.email t@t; git -C "$skel" config user.name t
  : > "$skel/seed"
  mkdir -p "$skel/.claude"
  printf '{}\n' > "$skel/.claude/settings.json"
  git -C "$skel" add seed .claude/settings.json
  git -C "$skel" commit --quiet -m seed
  git -C "$skel" remote add origin "$parent/origin.git"
  git -C "$skel" push --quiet -u origin HEAD:main 2>/dev/null
  printf '%s' "$skel"
}

run_worker() {  # run_worker <skel> <state-dir> <out-file>
  PATH="$STUB:$PATH" \
    KIPI_SKEL="$1" KIPI_STATE_DIR="$2" \
    KIPI_TARGET_REPO="$1" KIPI_LINEAR_PROJECT="kipi-system" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="/usr/bin/true" \
    KIPI_NOTIFY="/usr/bin/true" \
    bash "$WORKER" --apply --limit 1 > "$3" 2>&1
}

att_count() { python3 -c "import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: d={}
print(int(d.get(sys.argv[2],{}).get('count',0)))" "$1/linear-worker-attempts.json" "$2" 2>/dev/null; }

att_why() { python3 -c "import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: d={}
print(d.get(sys.argv[2],{}).get('why',''))" "$1/linear-worker-attempts.json" "$2" 2>/dev/null; }

echo "== a DoR stop-clause exit is visible, not silent (worker: $WORKER)"

# RUN 1 -- a stop report is posted to the ticket and recorded in the ledger.
write_board "[$(issue_json ASK-820)]"
SKEL1="$(new_skel "$WORK/run1")"; STATE1="$WORK/state1"
run_worker "$SKEL1" "$STATE1" "$WORK/run1.out"
OUT1="$(cat "$WORK/run1.out")
$(cat "$STATE1/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-820" <<<"$OUT1"; then
  ok "self-test: the run dispatched ASK-820"
else
  bad "self-test: the run dispatched ASK-820" "Output: $(tr '\n' '|' <<<"$OUT1" | cut -c1-700)"
fi

COMMENTS="$(grep '"op": "commentCreate"' "$OPS" 2>/dev/null)"
if grep -q 'DoR check: code_writer.py has 0 codex exec' <<<"$COMMENTS"; then
  ok "the stop reason is posted to the ticket"
else
  bad "the stop reason is posted to the ticket" \
      "THE DEFECT: no commentCreate carries the stop reason. Ops: '$(tr '\n' '|' < "$OPS" | cut -c1-700)'"
fi
if grep -qi 'stop-and-report' <<<"$COMMENTS"; then
  ok "the ticket comment names the exit as a stop-and-report"
else
  bad "the ticket comment names the exit as a stop-and-report" "Ops: '$(tr '\n' '|' < "$OPS" | cut -c1-700)'"
fi
if grep -q 'for a human at the cap' <<<"$COMMENTS" \
   && ! grep -q 'with this reason attached' <<<"$COMMENTS"; then
  ok "the stop comment does not promise the cap-ladder RCA a Linear comment it cannot read"
else
  bad "the stop comment does not promise the cap-ladder RCA a Linear comment it cannot read" \
      "Ops: '$(tr '\n' '|' < "$OPS" | cut -c1-700)'"
fi

N1="$(att_count "$STATE1" ASK-820)"
WHY1="$(att_why "$STATE1" ASK-820)"
if [ "$N1" = "1" ]; then
  ok "the stop is recorded as this run's attempt (count=1)"
else
  bad "the stop is recorded as this run's attempt" "count=$N1"
fi
if grep -q 'stop-and-report' <<<"$WHY1" && grep -q 'the reason is on the ticket for a human at the cap' <<<"$WHY1" \
   && ! grep -q 'DoR check' <<<"$WHY1"; then
  ok "the attempts ledger carries the fixed stop vocabulary, not the raw check output"
else
  bad "the attempts ledger carries the fixed stop vocabulary" "why='$WHY1'"
fi
if grep -q '(no output)' <<<"$WHY1"; then
  bad "the stop is NOT recorded as a silent no-output attempt" "why='$WHY1'"
else
  ok "the stop is NOT recorded as a silent no-output attempt"
fi
if find "$STATE1" -name '.sana-stop-report' 2>/dev/null | grep -q .; then
  bad "the stop sentinel is consumed" "a .sana-stop-report survived under $STATE1"
else
  ok "the stop sentinel is consumed, the reused tree is not left dirty"
fi
if grep -q '.sana-stop-report' "$WORK/prompt-820.txt" 2>/dev/null \
   && grep -q "DOR'S OWN STOP CLAUSE FIRED" "$WORK/prompt-820.txt" 2>/dev/null; then
  ok "the runner prompt names the stop-report exit and when to use it"
else
  bad "the runner prompt names the stop-report exit" "prompt: $(grep -o '.\{0,60\}sana-stop-report.\{0,100\}' "$WORK/prompt-820.txt" 2>/dev/null | head -1)"
fi

# RUN 2 -- an EMPTY stop file falls through to the ordinary no-output path.
: > "$OPS"
write_board "[$(issue_json ASK-821)]"
SKEL2="$(new_skel "$WORK/run2")"; STATE2="$WORK/state2"
run_worker "$SKEL2" "$STATE2" "$WORK/run2.out"
OUT2="$(cat "$WORK/run2.out")
$(cat "$STATE2/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-821" <<<"$OUT2"; then
  ok "self-test: the empty-file control run dispatched ASK-821"
else
  bad "self-test: the empty-file control run dispatched ASK-821" "Output: $(tr '\n' '|' <<<"$OUT2" | cut -c1-700)"
fi

COMMENTS2="$(grep '"op": "commentCreate"' "$OPS" 2>/dev/null)"
if grep -qi 'stop-and-report' <<<"$COMMENTS2"; then
  bad "an empty stop file is not treated as a stop" "a stop comment was posted. Ops: '$(tr '\n' '|' < "$OPS" | cut -c1-700)'"
else
  ok "an empty stop file is not treated as a stop"
fi
N2="$(att_count "$STATE2" ASK-821)"
WHY2="$(att_why "$STATE2" ASK-821)"
if [ "$N2" = "1" ] && grep -q '(no output)' <<<"$WHY2"; then
  ok "the empty-file control takes the ordinary no-output path (count=1, why='(no output)')"
else
  bad "the empty-file control takes the ordinary no-output path" "count=$N2 why='$WHY2'"
fi
if find "$STATE2" -name '.sana-stop-report' 2>/dev/null | grep -q .; then
  bad "the empty stop sentinel is consumed too" "a .sana-stop-report survived under $STATE2"
else
  ok "the empty stop sentinel is consumed too"
fi

# RUN 3 -- a FAILED run does not turn a leftover stop file into a stop.
: > "$OPS"
write_board "[$(issue_json ASK-822)]"
SKEL3="$(new_skel "$WORK/run3")"; STATE3="$WORK/state3"
run_worker "$SKEL3" "$STATE3" "$WORK/run3.out"
OUT3="$(cat "$WORK/run3.out")
$(cat "$STATE3/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-822" <<<"$OUT3" && grep -q "fail ASK-822 rc=7" <<<"$OUT3"; then
  ok "self-test: the failed run dispatched and failed as designed"
else
  bad "self-test: the failed run dispatched and failed as designed" "Output: $(tr '\n' '|' <<<"$OUT3" | cut -c1-700)"
fi

COMMENTS3="$(grep '"op": "commentCreate"' "$OPS" 2>/dev/null)"
if grep -qi 'stop-and-report' <<<"$COMMENTS3"; then
  bad "a failed run's stop file is not reported as a stop" "a stop comment was posted. Ops: '$(tr '\n' '|' < "$OPS" | cut -c1-700)'"
else
  ok "a failed run's stop file is not reported as a stop"
fi
WHY3="$(att_why "$STATE3" ASK-822)"
if grep -qi 'stop-and-report' <<<"$WHY3"; then
  bad "a failed run keeps its failure classification, not a stop" "why='$WHY3'"
else
  ok "a failed run keeps its failure classification, not a stop"
fi
if find "$STATE3" -name '.sana-stop-report' 2>/dev/null | grep -q .; then
  bad "the failed run's stop sentinel is consumed" "a .sana-stop-report survived under $STATE3"
else
  ok "the failed run's stop sentinel is consumed"
fi

# RUN 4 -- a stale sentinel from an earlier run is cleared before dispatch.
: > "$OPS"
write_board "[$(issue_json ASK-823)]"
SKEL4="$(new_skel "$WORK/run4")"; STATE4="$WORK/state4"
printf '%s' 'stale reason from another issue' > "$SKEL4/.sana-stop-report"
git -C "$SKEL4" add -f .sana-stop-report
git -C "$SKEL4" commit --quiet -m 'stale stop sentinel'
git -C "$SKEL4" push --quiet origin HEAD:main 2>/dev/null
run_worker "$SKEL4" "$STATE4" "$WORK/run4.out"
OUT4="$(cat "$WORK/run4.out")
$(cat "$STATE4/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-823" <<<"$OUT4"; then
  ok "self-test: the stale-sentinel run dispatched ASK-823"
else
  bad "self-test: the stale-sentinel run dispatched ASK-823" "Output: $(tr '\n' '|' <<<"$OUT4" | cut -c1-700)"
fi
COMMENTS4="$(grep '"op": "commentCreate"' "$OPS" 2>/dev/null)"
if grep -qi 'stop-and-report' <<<"$COMMENTS4"; then
  bad "a stale sentinel does not become this run's stop" "a stale stop comment was posted. Ops: '$(tr '\n' '|' < "$OPS" | cut -c1-700)'"
else
  ok "a stale sentinel does not become this run's stop"
fi
N4="$(att_count "$STATE4" ASK-823)"
WHY4="$(att_why "$STATE4" ASK-823)"
if [ "$N4" = "1" ] && grep -q '(no output)' <<<"$WHY4"; then
  ok "the cleared stale sentinel leaves the ordinary no-output path"
else
  bad "the cleared stale sentinel leaves the ordinary no-output path" "count=$N4 why='$WHY4'"
fi

# The no-PR reason vocabulary must route the stop to its consumer, not report a
# worker defect.
. "${KIPI_NO_PR_REASON_LIB_UNDER_TEST:-$REPO_SCRIPTS/no-pr-reason-lib.sh}"
ROUTE="$(no_pr_route "stop-and-report: $STOP_REASON")"
if [ "${ROUTE%%$'\t'*}" = "stop-and-report" ] && grep -q 'cap-ladder.py' <<<"${ROUTE#*$'\t'}"; then
  ok "converge routes a stop-and-report reason to the cap ladder"
else
  bad "converge routes a stop-and-report reason to the cap ladder" "route='$ROUTE'"
fi

echo
if [ "${STOP_TEST_DEBUG:-0}" = "1" ]; then
  for f in "$WORK"/run*.out; do printf '\n===== %s =====\n' "$f"; cat "$f"; done
fi
echo "  $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]