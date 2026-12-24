#!/usr/bin/env bash
# ASK-7565 rework: an identity-refused commit in the second-runner path must
# HOLD the issue (no blocked:capability park), and both identity halt reasons
# must page as a commit-identity problem, not as a dead runner.
set -uo pipefail
# The worker must take the Claude primary path: the Claude seat is stubbed.
export KIPI_ROUTE_SEAT=claude
export KIPI_FLEET_API_KEYS=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"
FIXTURE="$SCRIPT_DIR/fixtures/no-pr-reason/lefthook-linear-identity-2026-12-20.out"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
trap 'kill "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT
OPS="$WORK/ops.jsonl"; : > "$OPS"
BOARD_FILE="$WORK/board.json"

cat > "$WORK/fixture-server.py" <<'PY'
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
OPS = os.environ["OPS_FILE"]
BOARD_FILE = os.environ["BOARD_FILE"]
TEAM_LABELS = {"owner:sana": "lid-owner-sana",
               "blocked:capability": "lid-blocked-capability",
               "needs-scope": "lid-needs-scope"}
def board():
    return json.load(open(BOARD_FILE))
def record(op, body, variables):
    with open(OPS, "a") as fh:
        fh.write(json.dumps({"op": op, "variables": variables}) + "\n")
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
        q = payload.get("query", ""); v = payload.get("variables", {}) or {}
        if "teams(" in q:
            record("teams", q, v); data = {"teams": {"nodes": [{"id": "t"}]}}
        elif "issueUpdate" in q:
            record("issueUpdate", q, v)
            data = {"issueUpdate": {"success": True,
                                    "issue": {"id": v.get("id"), "identifier": v.get("id")}}}
        elif "issueLabelCreate" in q:
            record("issueLabelCreate", q, v)
            data = {"issueLabelCreate": {"success": True,
                                         "issueLabel": {"id": "lid-invented", "name": v["input"]["name"]}}}
        elif "commentCreate" in q:
            record("commentCreate", q, v)
            data = {"commentCreate": {"success": True, "comment": {"id": "c1"}}}
        elif "labels(first:" in q and "team(" in q:
            record("teamLabels", q, v)
            data = {"team": {"labels": {"nodes": [{"id": i, "name": n}
                                                  for n, i in TEAM_LABELS.items()]}}}
        elif q.strip().startswith("query($id:String!)") and "issue(id:" in q:
            record("issueLabels", q, v)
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
            record("issueRead", q, v)
            found = [i for i in board() if i["identifier"] == v.get("id")]
            data = {"issue": (dict(found[0], team={"id": "t"}) if found else None)}
        else:
            record("issues", q, v)
            data = {"issues": {"nodes": board(),
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        out = json.dumps({"data": data}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out))); self.end_headers()
        self.wfile.write(out)
srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY

write_board() {  # write_board <ident>
  printf '[{"id":"%s","identifier":"%s","title":"fixture %s",' "$1" "$1" "$1" > "$BOARD_FILE"
  printf '"description":"## Definition of Ready - Outcome: x",' >> "$BOARD_FILE"
  printf '"state":{"name":"backlog","type":"backlog"},' >> "$BOARD_FILE"
  printf '"project":{"name":"kipi-system"},' >> "$BOARD_FILE"
  printf '"labels":{"nodes":[{"name":"owner:sana"}]}}]' >> "$BOARD_FILE"
}

OPS_FILE="$OPS" BOARD_FILE="$BOARD_FILE" \
  python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err")"; exit 1; }

STUB="$WORK/stub"; mkdir -p "$STUB"
cat > "$STUB/claude" <<'SH'
#!/usr/bin/env bash
case "${STUB_MODE:-}" in
  second-runner)
    printf '%s' "Edit(.claude/rules/**) refused by the Claude Code sensitive-path guard" > .sana-blocked-capability
    printf 'sana half\n' > sana-half.txt
    exit 0 ;;
  failed-exit)
    cat "$STUB_FIXTURE"
    exit 1 ;;
esac
exit 0
SH
cat > "$STUB/gh" <<'SH'
#!/usr/bin/env bash
exit 0
SH
chmod +x "$STUB/claude" "$STUB/gh"

cat > "$WORK/fake-codex.sh" <<'SH'
#!/usr/bin/env bash
printf 'codex edit\n' > codex-edit.txt
exit 0
SH

cat > "$WORK/notify.sh" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$NOTIFY_LOG"
SH

new_skel() {  # new_skel <parent-dir> -> skeleton path
  local parent="$1" skel="$1/kipi-system" hooks="$1/hooks"
  mkdir -p "$parent" "$hooks"
  git init --quiet --bare "$parent/origin.git"
  git -C "$parent/origin.git" symbolic-ref HEAD refs/heads/main
  git init --quiet "$skel"
  git -C "$skel" config user.email t@t; git -C "$skel" config user.name t
  : > "$skel/seed"; git -C "$skel" add seed; git -C "$skel" commit --quiet -m seed
  git -C "$skel" remote add origin "$parent/origin.git"
  git -C "$skel" push --quiet -u origin HEAD:main 2>/dev/null
  printf '%s' "$skel"
}

arm_identity_refusal_hook() {  # arm_identity_refusal_hook <skel> <hooks-dir>
  cat > "$2/pre-commit" <<SH
#!/usr/bin/env bash
cat "$FIXTURE"
exit 1
SH
  chmod +x "$2/pre-commit"
  git -C "$1" config core.hooksPath "$2"
}

run_worker() {  # run_worker <skel> <state-dir> <out-file> <mode> <notify-log>
  # The dispatcher's own target overrides must not steer a fixture run into the
  # live checkout (KIPI_TARGET_REPO/TARGET_REPO win over KIPI_SKEL).
  env -u KIPI_TARGET_REPO -u TARGET_REPO -u KIPI_GH_REPO_ARGS \
      -u KIPI_DISPATCHED_ISSUE -u KIPI_REPO -u KIPI_REPO_MAIN \
    PATH="$STUB:$PATH" \
    STUB_MODE="$4" STUB_FIXTURE="$FIXTURE" NOTIFY_LOG="$5" \
    KIPI_SKEL="$1" KIPI_STATE_DIR="$2" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="/usr/bin/true" \
    KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" \
    KIPI_NOTIFY="$WORK/notify.sh" \
    bash "$WORKER" --apply --limit 1 > "$3" 2>&1
}

# --- case 1: second runner's commit is refused; no park, one truthful halt ---
write_board ASK-820
SKEL1="$(new_skel "$WORK/run1")"; STATE1="$WORK/state1"; NOTIFY1="$WORK/notify1.log"; : > "$NOTIFY1"
arm_identity_refusal_hook "$SKEL1" "$WORK/run1/hooks"
run_worker "$SKEL1" "$STATE1" "$WORK/run1.out" second-runner "$NOTIFY1"; RC1=$?
OUT1="$(cat "$WORK/run1.out" 2>/dev/null)"
LOG1="$(cat "$STATE1/linear-worker.log" 2>/dev/null)"
NOTIFY1_TXT="$(cat "$NOTIFY1" 2>/dev/null)"

if grep -q "the second runner's commit was refused by the machine's Linear identity" <<<"$OUT1$LOG1"; then
  ok "self-test: the run reached the second-runner commit-refusal hold"
else
  bad "self-test: the run reached the second-runner commit-refusal hold" \
      "no hold line. Output: $(tr '\n' '|' <<<"$OUT1" | cut -c1-700)"
fi
if grep -q 'ASK-820 labelled blocked:capability\|ASK-820 REFUSED but the blocked:capability' <<<"$OUT1$LOG1"; then
  bad "an identity-refused second-runner commit does not park the issue" \
      "the worker applied blocked:capability: $(grep -o 'ASK-820[^"]*blocked:capability[^"]*' <<<"$OUT1$LOG1" | head -1)"
else
  ok "an identity-refused second-runner commit does not park the issue"
fi
if grep 'ASK-820' "$OPS" | grep -q 'lid-blocked-capability'; then
  bad "no blocked:capability label mutation reaches Linear" \
      "ops: $(grep 'ASK-820' "$OPS" | grep 'lid-blocked-capability' | head -1)"
else
  ok "no blocked:capability label mutation reaches Linear"
fi
if [ "$RC1" = 9 ]; then
  ok "the hold exits 9 (infra), not 0"
else
  bad "the hold exits 9 (infra), not 0" "rc=$RC1"
fi
if grep -q '"env_halt": true' "$STATE1/linear-worker-attempts.json" 2>/dev/null \
   && ! grep -q '"count":' "$STATE1/linear-worker-attempts.json" 2>/dev/null; then
  ok "the hold records env_halt and no attempt charge, so converge charges nothing"
else
  bad "the hold records env_halt, so converge charges nothing" \
      "ledger: $(cat "$STATE1/linear-worker-attempts.json" 2>/dev/null)"
fi
if grep -q 'HALTED on ASK-820 -- the worker'"'"'s commit identity is the founder, not Sana' <<<"$OUT1"; then
  ok "the local halt line names the commit-identity condition"
else
  bad "the local halt line names the commit-identity condition" \
      "output: $(grep 'HALTED' <<<"$OUT1" | head -2)"
fi
if grep -q 'commit identity is the founder, not Sana' <<<"$NOTIFY1_TXT" \
   && ! grep -q 'the runner itself is unavailable' <<<"$NOTIFY1_TXT"; then
  ok "the page names the commit-identity condition, not a dead runner"
else
  bad "the page names the commit-identity condition, not a dead runner" \
      "notify: $(tr '\n' '|' <<<"$NOTIFY1_TXT" | cut -c1-600)"
fi
if grep -Eq 'parked with (NO )?probe' <<<"$OUT1$LOG1"; then
  bad "the identity hold logs no park that never happened" \
      "log: $(grep -E 'parked with (NO )?probe' <<<"$OUT1$LOG1" | head -1)"
else
  ok "the identity hold logs no park that never happened"
fi

# --- case 2: a failed runner exit carrying the commit refusal has its own words ---
write_board ASK-821
SKEL2="$(new_skel "$WORK/run2")"; STATE2="$WORK/state2"; NOTIFY2="$WORK/notify2.log"; : > "$NOTIFY2"
run_worker "$SKEL2" "$STATE2" "$WORK/run2.out" failed-exit "$NOTIFY2"; RC2=$?
OUT2="$(cat "$WORK/run2.out" 2>/dev/null)"
NOTIFY2_TXT="$(cat "$NOTIFY2" 2>/dev/null)"
if grep -q 'HALTED on ASK-821 -- the worker'"'"'s commit identity is the founder, not Sana' <<<"$OUT2"; then
  ok "the failed-exit halt line names the commit-identity condition"
else
  bad "the failed-exit halt line names the commit-identity condition" \
      "output: $(grep 'HALTED' <<<"$OUT2" | head -2)"
fi
if grep -q 'linear-identity commit refusal:' <<<"$NOTIFY2_TXT" \
   && ! grep -q 'the runner itself is unavailable' <<<"$NOTIFY2_TXT"; then
  ok "the failed-exit page names the commit-identity condition, not a dead runner"
else
  bad "the failed-exit page names the commit-identity condition, not a dead runner" \
      "notify: $(tr '\n' '|' <<<"$NOTIFY2_TXT" | cut -c1-600)"
fi
if grep -q "NOT ATTEMPTED -- the worker's commit identity is the founder, not Sana (linear-identity commit refusal:" <<<"$OUT2"; then
  ok "the failed-exit hold names the commit-identity condition, not a dead runner"
else
  bad "the failed-exit hold names the commit-identity condition, not a dead runner" \
      "output: $(grep 'NOT ATTEMPTED' <<<"$OUT2" | head -2)"
fi
if grep -q 'NOT ATTEMPTED -- the runner itself is unavailable' <<<"$OUT2"; then
  bad "the failed-exit hold never calls the commit-identity condition a dead runner" \
      "output: $(grep 'NOT ATTEMPTED' <<<"$OUT2" | head -2)"
else
  ok "the failed-exit hold never calls the commit-identity condition a dead runner"
fi
if [ "$RC2" = 9 ]; then
  ok "the failed-exit hold exits 9 (infra), not 0"
else
  bad "the failed-exit hold exits 9 (infra), not 0" "rc=$RC2"
fi

echo "PASS $PASS  FAIL $FAIL"
[ "$FAIL" -eq 0 ]