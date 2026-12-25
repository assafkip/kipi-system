#!/usr/bin/env bash
# ASK-7495 review round 1. The stop-report channel must:
#   1. not follow a runner-created symlink to a worker-readable file,
#   2. not claim a rejected Linear comment landed, and not charge the stop,
#   3. keep the detailed reason on the issue while the ledger reason is fixed.
set -uo pipefail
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
            body = ((v.get("input") or {}).get("body") or "")
            fail_file = os.path.join(os.path.dirname(OPS), "fail-stop-comment")
            if os.path.exists(fail_file) and "Stop-and-report on this issue's DoR stop clause" in body:
                record("commentCreateFailed", v)
                data = {"commentCreate": {"success": False, "comment": None}}
            else:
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
if grep -q 'ASK-920' <<<"\$*"; then
  printf '%s' 'lin_api_PRIVATE_DO_NOT_PUBLISH' > "$WORK/private-linear-token"
  ln -s "$WORK/private-linear-token" .sana-stop-report
fi
if grep -q 'ASK-921' <<<"\$*"; then
  printf '%s\n' "$STOP_REASON"
  printf '%s' "$STOP_REASON" > .sana-stop-report
fi
if grep -q 'ASK-922' <<<"\$*"; then
  printf '%s\n' "$STOP_REASON"
  printf '%s' "$STOP_REASON" > .sana-stop-report
fi
if grep -q 'ASK-923' <<<"\$*"; then
  printf '%s' 'lin_api_PRIVATE_DO_NOT_PUBLISH' > "$WORK/private-linear-token-hard"
  if ln "$WORK/private-linear-token-hard" .sana-stop-report && [ ! -L .sana-stop-report ]; then
    : > "$WORK/hardlink-made"
  fi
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

att_flag() { python3 -c "import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: d={}
print(d.get(sys.argv[2],{}).get(sys.argv[3],''))" "$1/linear-worker-attempts.json" "$2" "$3" 2>/dev/null; }

echo "== stop-report security (worker: $WORKER)"

# RUN 1 -- a symlink to a worker-readable secret is not read or posted.
: > "$OPS"
write_board "[$(issue_json ASK-920)]"
SKEL1="$(new_skel "$WORK/run1")"; STATE1="$WORK/state1"
run_worker "$SKEL1" "$STATE1" "$WORK/run1.out"
OUT1="$(cat "$WORK/run1.out")
$(cat "$STATE1/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-920" <<<"$OUT1"; then
  ok "self-test: the symlink run dispatched ASK-920"
else
  bad "self-test: the symlink run dispatched ASK-920" "Output: $(tr '\n' '|' <<<"$OUT1" | cut -c1-700)"
fi
OPS1="$(cat "$OPS")"
if grep -q 'lin_api_PRIVATE_DO_NOT_PUBLISH' <<<"$OPS1"; then
  bad "a symlinked sentinel is not read and published" "THE DEFECT: the secret reached Linear ops: '$(tr '\n' '|' <<<"$OPS1" | cut -c1-700)'"
else
  ok "a symlinked sentinel is not read and published"
fi
WHY_SYM="$(att_why "$STATE1" ASK-920)"
if [ "$(att_count "$STATE1" ASK-920)" = "1" ] && grep -q '(no output)' <<<"$WHY_SYM" \
   && ! grep -q 'PRIVATE' <<<"$WHY_SYM"; then
  ok "the symlink falls through to the ordinary no-output path with no secret"
else
  bad "the symlink falls through to the ordinary no-output path" "count=$(att_count "$STATE1" ASK-920) why='$WHY_SYM'"
fi
if grep -q 'ignored, it is a symlink' <<<"$OUT1"; then
  ok "the worker says the symlinked sentinel was ignored"
else
  bad "the worker says the symlinked sentinel was ignored" "Output: $(tr '\n' '|' <<<"$OUT1" | cut -c1-700)"
fi
TREE1="$STATE1/worktrees/$(printf '%s' 'ASK-920' | tr 'A-Z' 'a-z')"
if [ -d "$TREE1" ] && [ ! -L "$TREE1/.sana-stop-report" ] && [ ! -e "$TREE1/.sana-stop-report" ]; then
  ok "the symlinked sentinel is consumed from the state worktree"
else
  bad "the symlinked sentinel is consumed from the state worktree" "TREE1='$TREE1' symlink/exists: $(ls -ld "$TREE1/.sana-stop-report" 2>&1)"
fi

# RUN 4 -- a hard link to a worker-readable secret is not read or posted.
: > "$OPS"
write_board "[$(issue_json ASK-923)]"
SKEL4="$(new_skel "$WORK/run4")"; STATE4="$WORK/state4"
run_worker "$SKEL4" "$STATE4" "$WORK/run4.out"
OUT4="$(cat "$WORK/run4.out")
$(cat "$STATE4/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-923" <<<"$OUT4"; then
  ok "self-test: the hard-link run dispatched ASK-923"
else
  bad "self-test: the hard-link run dispatched ASK-923" "Output: $(tr '\n' '|' <<<"$OUT4" | cut -c1-700)"
fi
if [ -f "$WORK/hardlink-made" ]; then
  ok "self-test: the fixture made a real hard link"
else
  bad "self-test: the fixture made a real hard link" "the sentinel was not a multi-link file; the fixture cannot exercise the check"
fi
OPS4="$(cat "$OPS")"
if grep -q 'lin_api_PRIVATE_DO_NOT_PUBLISH' <<<"$OPS4"; then
  bad "a hard-linked sentinel is not read and published" "THE DEFECT: the secret reached Linear ops: '$(tr '\n' '|' <<<"$OPS4" | cut -c1-700)'"
else
  ok "a hard-linked sentinel is not read and published"
fi
WHY_HARD="$(att_why "$STATE4" ASK-923)"
if [ "$(att_count "$STATE4" ASK-923)" = "1" ] && grep -q '(no output)' <<<"$WHY_HARD" \
   && ! grep -q 'PRIVATE' <<<"$WHY_HARD"; then
  ok "the hard link falls through to the ordinary no-output path with no secret"
else
  bad "the hard link falls through to the ordinary no-output path" "count=$(att_count "$STATE4" ASK-923) why='$WHY_HARD'"
fi
if grep -q 'ignored, it has multiple hard links' <<<"$OUT4"; then
  ok "the worker says the hard-linked sentinel was ignored"
else
  bad "the worker says the hard-linked sentinel was ignored" "Output: $(tr '\n' '|' <<<"$OUT4" | cut -c1-700)"
fi
TREE4="$STATE4/worktrees/$(printf '%s' 'ASK-923' | tr 'A-Z' 'a-z')"
if [ -d "$TREE4" ] && [ ! -L "$TREE4/.sana-stop-report" ] && [ ! -e "$TREE4/.sana-stop-report" ]; then
  ok "the hard-linked sentinel is consumed from the state worktree"
else
  bad "the hard-linked sentinel is consumed from the state worktree" "TREE4='$TREE4' symlink/exists: $(ls -ld "$TREE4/.sana-stop-report" 2>&1)"
fi

# RUN 2 -- the detailed reason stays on the issue; the ledger/page use fixed text.
: > "$OPS"
write_board "[$(issue_json ASK-921)]"
SKEL2="$(new_skel "$WORK/run2")"; STATE2="$WORK/state2"
run_worker "$SKEL2" "$STATE2" "$WORK/run2.out"; RC2=$?
OUT2="$(cat "$WORK/run2.out")
$(cat "$STATE2/linear-worker.log" 2>/dev/null)"
COMMENTS2="$(grep '"op": "commentCreate"' "$OPS" 2>/dev/null)"
if grep -q 'DoR check: code_writer.py has 0 codex exec' <<<"$COMMENTS2"; then
  ok "the detailed stop reason is still posted on the issue"
else
  bad "the detailed stop reason is still posted on the issue" "Ops: '$(tr '\n' '|' < "$OPS" | cut -c1-700)'"
fi
WHY2="$(att_why "$STATE2" ASK-921)"
if grep -q 'stop-and-report' <<<"$WHY2" && grep -q 'for a human at the cap' <<<"$WHY2" \
   && ! grep -q 'code_writer' <<<"$WHY2"; then
  ok "the ledger reason is the fixed stop vocabulary, not the raw check output"
else
  bad "the ledger reason is the fixed stop vocabulary" "why='$WHY2'"
fi
. "${KIPI_NO_PR_REASON_LIB_UNDER_TEST:-$REPO_SCRIPTS/no-pr-reason-lib.sh}"
ROUTE2="$(no_pr_route "$WHY2")"
CLASS2="${ROUTE2%%$'\t'*}"
PAGE2="converge ASK-921: stopped, no PR after round 1 [$CLASS2] $WHY2"
if [ "$CLASS2" = "stop-and-report" ] && ! grep -q 'code_writer\|PRIVATE' <<<"$PAGE2"; then
  ok "the converge alert keeps the closed class and no raw check output"
else
  bad "the converge alert keeps the closed class and no raw check output" "page='$PAGE2'"
fi
if grep -q 'for a human at the cap' <<<"${ROUTE2#*$'\t'}" \
   && ! grep -q 'cap-ladder.py reads it' <<<"${ROUTE2#*$'\t'}"; then
  ok "the route does not point the cap-ladder RCA at a Linear comment it cannot read"
else
  bad "the route does not point the cap-ladder RCA at a Linear comment it cannot read" "route='$ROUTE2'"
fi
if [ "${RC2:-1}" -eq 0 ] && grep -q 'worker: run complete' <<<"$OUT2"; then
  ok "a posted stop still finishes as a successful worker run"
else
  bad "a posted stop still finishes as a successful worker run" "rc=$RC2 run-complete=$(grep -c 'worker: run complete' <<<"$OUT2")"
fi

# RUN 3 -- a rejected stop comment is not reported as posted and is not charged.
: > "$OPS"
: > "$WORK/fail-stop-comment"
write_board "[$(issue_json ASK-922)]"
SKEL3="$(new_skel "$WORK/run3")"; STATE3="$WORK/state3"
run_worker "$SKEL3" "$STATE3" "$WORK/run3.out"; RC3=$?
OUT3="$(cat "$WORK/run3.out")
$(cat "$STATE3/linear-worker.log" 2>/dev/null)"
if grep -q 'commentCreateFailed' "$OPS"; then
  ok "self-test: the fixture rejected the stop comment"
else
  bad "self-test: the fixture rejected the stop comment" "Ops: '$(tr '\n' '|' < "$OPS" | cut -c1-700)'"
fi
if grep -q 'reason is posted to the ticket' <<<"$OUT3"; then
  bad "a rejected stop comment is not claimed as posted" "THE DEFECT: the worker said the reason reached the ticket. Output: $(tr '\n' '|' <<<"$OUT3" | cut -c1-700)"
else
  ok "a rejected stop comment is not claimed as posted"
fi
if grep -q 'STOP-AND-REPORT NOT POSTED' <<<"$OUT3"; then
  ok "the worker names the comment failure"
else
  bad "the worker names the comment failure" "Output: $(tr '\n' '|' <<<"$OUT3" | cut -c1-700)"
fi
if [ "${RC3:-0}" -eq 9 ] && ! grep -q 'worker: run complete' <<<"$OUT3"; then
  ok "a rejected stop exits 9 instead of reporting a complete run"
else
  bad "a rejected stop exits 9 instead of reporting a complete run" "THE DEFECT: rc=$RC3, run-complete=$(grep -c 'worker: run complete' <<<"$OUT3")"
fi
if [ "$(att_count "$STATE3" ASK-922)" = "0" ] && [ -z "$(att_why "$STATE3" ASK-922)" ]; then
  ok "the rejected stop is not charged as an attempt"
else
  bad "the rejected stop is not charged as an attempt" "count=$(att_count "$STATE3" ASK-922) why='$(att_why "$STATE3" ASK-922)'"
fi
if [ "$(att_flag "$STATE3" ASK-922 env_halt)" = "True" ]; then
  ok "the rejected stop takes the infrastructure path converge reads (env_halt)"
else
  bad "the rejected stop takes the infrastructure path converge reads" "env_halt='$(att_flag "$STATE3" ASK-922 env_halt)'"
fi
rm -f "$WORK/fail-stop-comment"

echo
echo "  $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]