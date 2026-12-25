#!/usr/bin/env bash
# A critical ticket in the fleet queue is picked first (ASK-7452).
#
# WHY THIS EXISTS. Founder, 2026-12-19: critical tickets stay out of the fleet,
# "and if they are in the fleet, that they must go first." Measured that day:
# ASK-7444 went on kipi-system's critical list at about 3:35 PM PT and was still
# Todo with no run at 9:07 PM PT, behind 25 ready tickets, because the worker's
# pick_order_key never read the critical list.
#
# THE SEAM is test-worker-priority-order.sh's: the REAL linear-worker.sh picker
# against a loopback fixture Linear server, never a copy of the picker. The
# critical list is a temp focus gate handed in through KIPI_FOCUS_GATE, the same
# file shape fleet_door.critical_ticket reads; the live gate is never read.
#
# REF HATCH: KIPI_WORKER_UNDER_TEST points at another copy of linear-worker.sh,
# so the pre-fix worker (origin/main) can be watched to FAIL.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
trap 'kill "${SRV_PID:-}" 2>/dev/null; wait "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT

cat > "$WORK/fixture-server.py" <<'PY'
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

def issue(ident, created, priority):
    return {"id": ident, "identifier": ident, "title": "fixture " + ident,
            "description": "## Definition of Ready\nOutcome: x",
            "state": {"name": "Backlog", "type": "backlog"}, "startedAt": None,
            "project": {"name": "kipi-system"},
            "labels": {"nodes": [{"name": "owner:sana"}]},
            "createdAt": created, "priority": priority}

# Linear priority: 1 Urgent, 2 High, 3 Medium, 4 Low, 0 No priority.
# Listed NEWEST FIRST, the order Linear itself returns (measured 2026-11-08).
BOARD = [
    # The critical one is the NEWEST and has NO priority: every other rule ranks
    # it last, so only the critical list can put it first.
    issue("ASK-903", "2026-12-19T10:00:00.000Z", 0),
    issue("ASK-902", "2026-10-01T10:00:00.000Z", 2),
    issue("ASK-901", "2026-09-01T10:00:00.000Z", 1),
]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if "teams(" in body:
            data = {"teams": {"nodes": [{"id": "team-fixture"}]}}
        else:
            nodes = json.loads(json.dumps(BOARD))
            q = json.loads(body).get("query", "")
            for n in nodes:
                for field in ("priority", "createdAt"):
                    if field not in q:
                        n.pop(field, None)
            data = {"issues": {"nodes": nodes, "pageInfo": {"hasNextPage": False, "endCursor": None}}}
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

# stderr to a file: a child holding the suite's stderr keeps a caller's pipe open.
python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do
  PORT="$(cat "$WORK/port" 2>/dev/null)"
  [ -n "${PORT:-}" ] && break
  sleep 0.1
done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err" 2>/dev/null)"; exit 1; }

# The worker fetches origin before it picks, and repo identity is the directory
# name, so SKEL is a real repo called kipi-system with a real bare remote.
ROOT="$WORK/kipi-system"
git init --quiet --bare "$WORK/origin.git" && git -C "$WORK/origin.git" symbolic-ref HEAD refs/heads/main
git init --quiet "$ROOT"
git -C "$ROOT" config user.email t@t; git -C "$ROOT" config user.name t
: > "$ROOT/seed"; git -C "$ROOT" add seed; git -C "$ROOT" commit --quiet -m seed
git -C "$ROOT" remote add origin "$WORK/origin.git"
git -C "$ROOT" push --quiet -u origin HEAD:main 2>/dev/null

# KIPI_NOTIFY=/usr/bin/true: a suite that can reach slack-notify.sh pages the founder.
run_worker() {  # run_worker <limit>
  env KIPI_SKEL="$ROOT" KIPI_STATE_DIR="$WORK/state" \
      KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
      KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" KIPI_NOTIFY="/usr/bin/true" \
      bash "$WORKER" --limit "$@" 2>&1
}
picks() { printf '%s\n' "$1" | grep -o '\[dry\] would work ASK-[0-9]*' | sed 's/.*would work //' | tr '\n' ' '; }

echo "== critical first (worker under test: $WORKER)"

gate() {  # gate <file> <active> <ids...>
  local f="$1" a="$2"; shift 2
  python3 -c 'import json,sys; json.dump({"active": sys.argv[2]=="1", "critical": sys.argv[3:]}, open(sys.argv[1],"w"))' "$f" "$a" "$@"
}
gate "$WORK/gate-on.json" 1 ASK-903
gate "$WORK/gate-off.json" 0 ASK-903

OUT="$(KIPI_FOCUS_GATE="$WORK/gate-on.json" run_worker 1)"
GOT="$(picks "$OUT")"
[ "$GOT" = "ASK-903 " ] \
  && ok "the critical ticket is picked first, though it is the newest and has no priority" \
  || bad "the critical ticket is picked first" "got [$GOT], want [ASK-903 ]
     $(printf '%s\n' "$OUT" | grep -E 'ready issue|Traceback|Error' | head -3)"

GOTA="$(picks "$(KIPI_FOCUS_GATE="$WORK/gate-on.json" run_worker 99)")"
[ "$GOTA" = "ASK-903 ASK-901 ASK-902 " ] \
  && ok "after the critical ticket, the usual priority order holds" \
  || bad "after the critical ticket, the usual priority order holds" "got [$GOTA], want [ASK-903 ASK-901 ASK-902 ]"

GOTI="$(picks "$(KIPI_FOCUS_GATE="$WORK/gate-off.json" run_worker 1)")"
[ "$GOTI" = "ASK-901 " ] \
  && ok "an inactive focus gate ranks nothing first" \
  || bad "an inactive focus gate ranks nothing first" "got [$GOTI], want [ASK-901 ]"

GOTX="$(picks "$(KIPI_FOCUS_GATE="$WORK/gate-on.json" KIPI_PICK_EXCLUDE="ASK-903" run_worker 1)")"
[ "$GOTX" = "ASK-901 " ] \
  && ok "a set-aside critical ticket is still skipped (the other pick rules hold)" \
  || bad "a set-aside critical ticket is still skipped" "got [$GOTX], want [ASK-901 ]"

# A FIXTURE BOARD NEVER READS THE LIVE GATE. With no KIPI_FOCUS_GATE and a loopback
# Linear URL, the worker must not fall back to ~/.config/kipi/focus-gate/focus.json:
# a fake HOME holds a gate naming ASK-903, and the pick must ignore it.
mkdir -p "$WORK/home/.config/kipi/focus-gate"
gate "$WORK/home/.config/kipi/focus-gate/focus.json" 1 ASK-903
GOTH="$(picks "$(HOME="$WORK/home" run_worker 1)")"
[ "$GOTH" = "ASK-901 " ] \
  && ok "a fixture board never reads the gate under HOME" \
  || bad "a fixture board never reads the gate under HOME" "got [$GOTH], want [ASK-901 ]"

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" = "0" ]
