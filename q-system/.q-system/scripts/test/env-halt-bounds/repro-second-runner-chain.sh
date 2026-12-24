#!/usr/bin/env bash
# WHEN ONE RUNNER IS DOWN THE NEXT ONE TAKES THE TICKET, IN THE SAME PASS
# (RULE-2026-11-06-C, ASK-3817; founder 2026-12-23: "if codex is down, you switch to
# opus. that is already in canon"). The real worker and the real fleet-run.sh, with
# the model binaries stubbed: `codex` answers per login (CODEX_HOME), `claude` is the
# main run and the Opus link. A down Codex prints a REAL outage transcript (fixture
# run ASK-1126). One row per scenario; test-worker-env-halt-bounds.sh asserts them.
# Until ASK-3817 this file was repro-opus-fallback.sh, and its `refuse` row pinned the
# opposite: a stand-in's own answer held the ticket "for Codex".
set -uo pipefail
# The main run is the Claude seat here, so no case reaches Bedrock (ASK-7393).
export KIPI_ROUTE_SEAT=claude
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../../.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$ROOT/q-system/.q-system/scripts/linear-worker.sh}"

WORK="$(mktemp -d)"
cleanup() { kill "${SRV_PID:-}" 2>/dev/null; /bin/rm -rf "$WORK"; }
trap cleanup EXIT

cat > "$WORK/srv.py" <<PY
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
LOG = "$WORK/comments.log"
def mk(i):
    return {"id": i, "identifier": i, "title": "fixture " + i,
            "description": "## Definition of Ready\nOutcome: x",
            "state": {"name": "backlog", "type": "backlog"},
            "project": {"name": "kipi-system"},
            "labels": {"nodes": [{"name": "owner:sana"}]}}
BOARD = [mk("ASK-811"), mk("ASK-812")]
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        b = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if "commentCreate" in b:
            open(LOG, "a").write(b[:6000].replace("\\\\n", " ") + "\n")
            d = {"commentCreate": {"success": True, "comment": {"id": "c1"}}}
        elif "teams(" in b:
            d = {"teams": {"nodes": [{"id": "t"}]}}
        elif '"id"' in b and "issues(" not in b:
            d = {"issue": BOARD[0]}
        else:
            d = {"issues": {"nodes": BOARD,
                            "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        o = json.dumps({"data": d}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(o))); self.end_headers(); self.wfile.write(o)
s = HTTPServer(("127.0.0.1", 0), H); print(s.server_port, flush=True); s.serve_forever()
PY
python3 "$WORK/srv.py" > "$WORK/port" 2>"$WORK/srv.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done

STUB="$WORK/stub"; mkdir -p "$STUB"
printf '#!/usr/bin/env bash\nexit 0\n' > "$STUB/gh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-reviewer.sh"
printf '#!/usr/bin/env bash\nprintf "NOTIFY %%s\\n" "$*" >> "$TEST_NOTIFY_LOG"\n' > "$WORK/notify.sh"
FIX="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/fixtures/worker-env-halt/codex-outages-2026-09-23.json"
python3 - "$FIX" > "$WORK/codex-transcript.txt" <<'PYX'
import json, sys
fx = json.load(open(sys.argv[1]))
r = next(x for x in fx["runs"] if x["issue"] == "ASK-1126" and x["label"] == "outage")
print("\n".join(fx["banner"] + ["You are Codex, the SECOND runner on Linear issue ASK-811."] + r["tail"]))
PYX
# up: does the work. down: the real outage transcript. crash: dies with no answer.
cat > "$STUB/codex" <<SH
#!/usr/bin/env bash
case "\${CODEX_HOME:-}" in *.codex-alt) acct=secondary; m="\$TEST_SECONDARY" ;; *) acct=primary; m="\$TEST_PRIMARY" ;; esac
echo "codex:\$acct" >> "\$TEST_CALLS"
case "\$m" in
  up) echo "codex work" > codex-did-this.txt; echo "Done."; exit 0 ;;
  crash) echo "thread 'main' panicked"; exit 101 ;;
  slow) echo "half done" > half-done.txt; sleep 300 ;;
esac
cat "$WORK/codex-transcript.txt"; exit 1
SH
cat > "$STUB/claude" <<'SH'
#!/usr/bin/env bash
case " $* " in
  *"the SECOND runner"*|*"RUNNER RULES FOR"*)
    echo "opus" >> "$TEST_CALLS"; echo "OPUS-ARGV $*" | tr '\n' ' ' >> "$TEST_CALLS.argv"
    case "$TEST_OPUS" in
      up) echo "opus work" > opus-did-this.txt; echo "Done." ;;
      refuse) printf '%s' "no kipi-system checkout here" > .codex-blocked-capability; echo "Not equipped either." ;;
      crash) exit 1 ;;
      down) echo "You've hit your weekly limit · resets Sep 29 at 2pm (America/Los_Angeles)" ;;
    esac
    exit 0 ;;
esac
# The main run: equipped runner, honest capability refusal, so the second runner is reached.
printf '%s' "the harness refused the sensitive path .claude/settings.json" > .sana-blocked-capability
printf 'Not equipped for this one; wrote the capability sentinel.\n'
SH
chmod +x "$STUB"/* "$WORK/notify.sh"
mkdir -p "$WORK/home/.codex" "$WORK/home/.codex-alt"
: > "$WORK/home/.codex/auth.json"; : > "$WORK/home/.codex-alt/auth.json"

mkrepo() { mkdir -p "$1"; git init --quiet --bare "$1/origin.git" && git -C "$1/origin.git" symbolic-ref HEAD refs/heads/main; git init --quiet "$1/kipi-system"
  git -C "$1/kipi-system" config user.email t@t; git -C "$1/kipi-system" config user.name t
  : > "$1/kipi-system/seed"; git -C "$1/kipi-system" add seed
  git -C "$1/kipi-system" commit --quiet -m seed
  git -C "$1/kipi-system" remote add origin "$1/origin.git"
  git -C "$1/kipi-system" push --quiet -u origin HEAD:main 2>/dev/null; }

cnt() { local n; n="$(grep -c -- "$1" "$2" 2>/dev/null)"; printf '%s' "${n:-0}"; }
pass() {  # pass <name> <worker args...>: one worker pass on this scenario's repo and state
  local name="$1"; shift
  env HOME="$WORK/home" PATH="$STUB:$PATH" KIPI_SKEL="$WORK/t-$name/kipi-system" KIPI_STATE_DIR="$WORK/state-$name" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="bash $WORK/fake-reviewer.sh" KIPI_FLEET_CLAUDE="$STUB/claude" KIPI_FLEET_API_KEYS=1 \
    TEST_CALLS="$WORK/calls-$name" KIPI_NOTIFY="$WORK/notify.sh" TEST_NOTIFY_LOG="$WORK/notify-$name.log" \
    bash "$WORKER" "$@" 2>&1
}
scenario() {  # scenario <name> <primary> <secondary> <opus> [seed-ledger-json]
  local name="$1"; export TEST_PRIMARY="$2" TEST_SECONDARY="$3" TEST_OPUS="$4"
  local st="$WORK/state-$name" out="$WORK/run-$name.out"; mkdir -p "$st"
  : > "$WORK/comments.log"; : > "$WORK/calls-$name"; : > "$WORK/calls-$name.argv"; : > "$WORK/notify-$name.log"
  [ -z "${5:-}" ] || printf '%s\n' "$5" > "$st/linear-worker-attempts.json"
  mkrepo "$WORK/t-$name"
  # slow: the wall clock ends the runner in the middle of its edits, and the hook refuses them.
  [ "$2" != slow ] || { printf '#!/bin/sh\necho refused by the fixture hook\nexit 1\n' > "$WORK/t-$name/kipi-system/.git/hooks/pre-commit"
    chmod +x "$WORK/t-$name/kipi-system/.git/hooks/pre-commit"; }
  pass "$name" --apply --limit 1 --issue ASK-811 > "$out"
  printf '%s calls=%s continued=%s parked=%s down=%s attempts=%s pages=%s\n' "$name" \
    "$(tr '\n' ',' < "$WORK/calls-$name" | sed 's/,$//')" \
    "$(cnt 'CONTINUED the work' "$out")" "$(cnt 'labelled blocked:capability\|-- parking' "$out")" \
    "$(cnt 'every second runner is down' "$out")" \
    "$(python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("ASK-811",{}).get("count",0))
except OSError: print(0)' "$st/linear-worker-attempts.json")" \
    "$(cnt NOTIFY "$WORK/notify-$name.log")"
}
picks() { pass "$1" --limit 2 | sed -n 's/.*\[dry\] would work \(ASK-[0-9]*\).*/\1/p' | tr '\n' ' '; }

scenario codex-up          up    up    up
scenario primary-down      down  up    up
scenario primary-crash     crash up    up
scenario both-codex-down   down  down  up
echo "opus-argv: $(sed 's/^OPUS-ARGV //' "$WORK/calls-both-codex-down.argv" | cut -c1-60)"
echo "opus-note: $(cnt 'second runner (Opus, standing in for Codex' "$WORK/comments.log")"
echo "outage-log: $(cnt 'second runner outage' "$WORK/state-both-codex-down/fleet-run.log")"
scenario opus-refuses      down  down  refuse
echo "refusal-names-opus: $(cnt 'Opus, standing in for Codex (unavailable):.. no kipi-system checkout' "$WORK/comments.log")"
echo "refusal-next-picks: $(picks opus-refuses)"
scenario opus-crash        down  down  crash

# The wall clock ends the second runner and its commit is refused: the half-done tree is the
# next attempt's start, so it stays in place and is not put into a stash nobody opens again.
export KIPI_WORKER_TIMEOUT=25
scenario codex-timeout     slow  up    up
unset KIPI_WORKER_TIMEOUT
SLOW="$WORK/t-codex-timeout/kipi-system"
echo "codex-timeout-tree: stashed=$(git -C "$SLOW" rev-parse -q --verify refs/stash >/dev/null && echo 1 || echo 0) kept=$(git -C "$SLOW" worktree list --porcelain | sed -n 's/^worktree //p' | while IFS= read -r t; do [ ! -f "$t/half-done.txt" ] || echo 1; done | grep -c 1)"

# The cap ladder's rung 2 runs the whole ticket on Codex: same chain, no charge.
scenario ladder-codex-down down  down  up '{"ASK-811": {"ladder_runner_codex": true}}'
scenario ladder-all-down   down  down  down '{"ASK-811": {"ladder_runner_codex": true}}'
scenario ladder-opus-crash down  down  crash '{"ASK-811": {"ladder_runner_codex": true}}'

# Every runner down: said once, nothing charged or filed, and the next pass offers the
# other ticket first. ASK-811 is still offered after it: never held.
scenario all-down          down  down  down
echo "all-down-comments: $(cnt 'second runner was unavailable' "$WORK/comments.log")"
pass all-down --apply --limit 1 --issue ASK-811 > /dev/null
echo "all-down-outage-log-after-2: $(cnt 'second runner outage' "$WORK/state-all-down/fleet-run.log")"
echo "all-down-completed-notes: $(cnt 'Worker run completed' "$WORK/comments.log")"
echo "all-down-parked-lines: $(cnt 'parked with' "$WORK/run-all-down.out")"
echo "all-down-env-halt: $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["ASK-811"].get("env_halt"))' "$WORK/state-all-down/linear-worker-attempts.json")"
echo "all-down-next-picks: $(picks all-down)"
python3 -c 'import os,sys,time; t=time.time()-3700; os.utime(sys.argv[1],(t,t))' "$WORK/state-all-down/second-runner-down/ASK-811" 2>/dev/null
echo "all-down-picks-after-an-hour: $(picks all-down)"

# The live state of 2026-12-23: an outage note on the ticket and a fresh machine claim.
mkdir -p "$WORK/state-noted/codex-outage/env-alert.claim"; mkrepo "$WORK/t-noted"
printf 'pid=1 claimed_at=now epoch=%s\n' "$(date +%s)" > "$WORK/state-noted/codex-outage/env-alert.claim/holder"
printf '{"ASK-811": {"codex_outage_noted": true}}\n' > "$WORK/state-noted/linear-worker-attempts.json"
echo "noted-picks: $(picks noted)"
[ -z "${KEEP_OUT:-}" ] || cp -R "$WORK" "$KEEP_OUT"
