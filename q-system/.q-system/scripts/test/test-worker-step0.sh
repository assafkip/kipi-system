#!/usr/bin/env bash
# Step 0 in the worker: a ticket for something already built stops before the
# build prompt, a new ticket passes untouched, and a broken check passes loudly
# (ASK-5802).
#
# WHY THIS EXISTS. Founder, 2026-11-26: "chekcing if the ticket should exist
# should be step 0" and "improve_ground.py must be wired to run on its own
# before new scripts or gates get built". Before this, the worker reached the
# build prompt for any ready ticket, including one whose file already exists.
#
# THE SEAM is test-worker-priority-order.sh's: the REAL picker against a fixture
# Linear through KIPI_LINEAR_API_URL, dry runs only. A dry run prints
# `[dry] would work ASK-<n>`, the line kipi-dispatch.sh picks from, and it sits
# AFTER step 0, so a stopped ticket never reaches it and so never reaches the
# build prompt of an --apply run either.
#
# FIXTURES FROM THE PRODUCER: "risk-scored auto-merge for low-risk PRs" is
# improve_ground.py's own already-built case (test_improve_ground.py). The
# lessons corpus is an empty tmp dir, never the live one.
#
# REF HATCH: KIPI_WORKER_UNDER_TEST points at another copy of linear-worker.sh,
# so the pre-fix worker can be watched to FAIL.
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
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer

def issue(ident, title, created):
    return {"id": ident, "identifier": ident, "title": title,
            "description": "## Definition of Ready\nOutcome: x",
            "state": {"name": "Backlog", "type": "backlog"},
            "startedAt": None, "project": {"name": "kipi-system"},
            "labels": {"nodes": [{"name": "owner:sana"}]},
            "createdAt": created, "priority": 2, "dueDate": None}

# The built one is OLDER, so without step 0 it is the first pick.
BOARD = [
    issue("ASK-961", "Build review-tier.py for risk-scored auto-merge", "2026-08-01T10:00:00.000Z"),
    issue("ASK-962", "usage-pacer.py usage_pct() crashes on TimeoutExpired instead of returning None",
          "2026-08-02T10:00:00.000Z"),
]

# FIXTURE_BOARD=built-only: the --apply case. Step 0 sits before any claim
# or model call, so an --apply run over only the built ticket spends nothing
# and writes only the label and its one comment.
# FIXTURE_BOARD=labelled: the same ticket carrying step0:already-built, as
# Linear shows it after that --apply run.
if os.environ.get("FIXTURE_BOARD") in ("built-only", "labelled"):
    BOARD = BOARD[:1]
if os.environ.get("FIXTURE_BOARD") == "no-list":
    BOARD = BOARD[1:]
    BOARD[0]["description"] = "## Definition of Ready\n\n* **Files:** a.py\n"
if os.environ.get("FIXTURE_BOARD") == "labelled":
    BOARD[0]["labels"]["nodes"].append({"name": "step0:already-built"})

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if "teams(" in body:
            data = {"teams": {"nodes": [{"id": "team-fixture"}]}}
        else:
            data = {"issues": {"nodes": BOARD, "pageInfo": {"hasNextPage": False, "endCursor": None}}}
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

python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do
  PORT="$(cat "$WORK/port" 2>/dev/null)"
  [ -n "${PORT:-}" ] && break
  sleep 0.1
done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err" 2>/dev/null)"; exit 1; }

ROOT="$WORK/kipi-system"
git init --quiet --bare "$WORK/origin.git" && git -C "$WORK/origin.git" symbolic-ref HEAD refs/heads/main
git init --quiet "$ROOT"
git -C "$ROOT" config user.email t@t; git -C "$ROOT" config user.name t
: > "$ROOT/seed"; git -C "$ROOT" add seed; git -C "$ROOT" commit --quiet -m seed
git -C "$ROOT" remote add origin "$WORK/origin.git"
git -C "$ROOT" push --quiet -u origin HEAD:main 2>/dev/null
mkdir -p "$WORK/lessons"
printf 'import sys\nsys.exit(1)\n' > "$WORK/broken.py"
printf 'import time\ntime.sleep(30)\n' > "$WORK/hang.py"

# KIPI_NOTIFY=/usr/bin/true: a suite that can reach slack-notify.sh pages the founder.
# The stand-ins for the CLIs stand first on PATH: the worker builds through fleet-run.sh, which reads no
# seam of its own, so an --apply run here started a real bot turn, and two of them wrote on the live ASK-961.
mkdir -p "$WORK/bin"
for cli in claude codex opencode; do printf '#!/bin/sh\necho %s >> "%s/cli-called"\nexit 1\n' "$cli" "$WORK" > "$WORK/bin/$cli"; done
chmod +x "$WORK/bin/"*
printf '#!/bin/sh\necho asked >> "%s/asked"\necho "{\\"new\\": false, \\"candidates\\": []}"\n' "$WORK" > "$WORK/ask-door"
run_worker() {  # run_worker <limit> [args]
  env PATH="$WORK/bin:$PATH" KIPI_CODE_ASK_DOOR="$WORK/ask-door" KIPI_SKEL="$ROOT" KIPI_STATE_DIR="$WORK/state" \
      KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
      KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" KIPI_FLEET_API_KEYS=0 KIPI_AWS_BIN=/usr/bin/false KIPI_NOTIFY="/usr/bin/true" \
      KIPI_LESSONS_CORPORA="$WORK/lessons" \
      bash "$WORKER" --limit "$@" 2>&1
}
picks() { printf '%s\n' "$1" | grep -o '\[dry\] would work ASK-[0-9]*' | sed 's/.*would work //' | tr '\n' ' '; }

echo "== worker step 0 (worker under test: $WORKER)"

OUT="$(run_worker 5)"
GOT="$(picks "$OUT")"
[ "$GOT" = "ASK-962 " ] \
  && ok "the built ticket never reaches the pick (so never the build prompt); the new one does" \
  || bad "only the new ticket reaches the pick" "got [$GOT], want [ASK-962 ]
     $(printf '%s\n' "$OUT" | grep -E 'step 0|Traceback|Error' | head -3)"
grep -q 'step 0 ASK-961: STOP, already built: q-system/.q-system/scripts/review-tier.py' <<<"$OUT" \
  && ok "the stop line names the file that already does it" \
  || bad "the stop line names review-tier.py" "$(printf '%s\n' "$OUT" | grep -E 'ASK-961' | head -3)"
grep -q 'step 0 ASK-962: pass' <<<"$OUT" \
  && ok "the new ticket's line says it was checked and passed" \
  || bad "the new ticket's line says pass" "$(printf '%s\n' "$OUT" | grep -E 'ASK-962' | head -3)"

GOT1="$(picks "$(run_worker 1)")"
[ "$GOT1" = "ASK-962 " ] \
  && ok "the dispatcher's one pick (--limit 1) moves past the stopped ticket" \
  || bad "the dispatcher's one pick moves past the stopped ticket" "got [$GOT1], want [ASK-962 ]"

[ ! -e "$WORK/state/linear-worker-attempts.json" ] || ! grep -q 'capout\|step0_' "$WORK/state/linear-worker-attempts.json" \
  && ok "a dry run records no capout and no step-0 flag (dry changes nothing)" \
  || bad "a dry run records nothing" "$(cat "$WORK/state/linear-worker-attempts.json")"
grep -q 'skip ASK-961: stopped at step 0, already built; labelled step0:already-built' <<<"$OUT" \
  && ok "the skip names the label as the stop" \
  || bad "the skip names the label" "$(printf '%s\n' "$OUT" | grep -E 'skip ASK-961' | head -2)"

# --apply over only the built ticket: one comment and the label, through the
# stubbed Linear writer, nothing canceled, and no capout.
printf 'import json, sys\nopen("%s/sync.log", "a").write(json.dumps(sys.argv[1:]) + "\\n")\n' "$WORK" > "$WORK/sync-stub.py"
export KIPI_STEP0_SYNC="python3 $WORK/sync-stub.py"
kill "$SRV_PID" 2>/dev/null; wait "$SRV_PID" 2>/dev/null
FIXTURE_BOARD=built-only python3 "$WORK/fixture-server.py" > "$WORK/port2" 2> "$WORK/server2.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port2" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
# THE CLAUDE SEAM IS A RECORDING STUB HERE, never fleet-claude.sh. Round 2 scar:
# a mutant worker that did not stop went on to a real bounded `claude -p` run
# and sat in run_bounded's 1800 s watchdog. A worker that fails to stop must
# fail this test fast and spend nothing.
printf '#!/bin/sh\necho called >> "%s/claude-called"\nexit 1\n' "$WORK" > "$WORK/claude-stub"
chmod +x "$WORK/claude-stub"
# KIPI_NOTIFY stubbed on every ledger read: attempts-ledger.py can reach slack-notify.sh.
led_get() { KIPI_NOTIFY=/usr/bin/true python3 "$REPO_SCRIPTS/attempts-ledger.py" "$WORK/state/linear-worker-attempts.json" get ASK-961 "$1" "" 2>/dev/null; }
apply_worker() { KIPI_FLEET_CLAUDE="$WORK/claude-stub" KIPI_CODEX_RUNNER="$WORK/claude-stub" \
  run_worker 1 --apply; }
# To a file, not $(...): run_bounded's watchdog `sleep` outlives a killed
# watchdog subshell and holds a captured stdout open for 1800 s (seen under the
# rc mutant, round 2). A plain redirect returns when the worker does.
apply_worker > "$WORK/apply.out" 2>&1
OUTA="$(cat "$WORK/apply.out")"
grep -q 'ASK-961.*code search: none' <<<"$OUTA" && [ "$(cat "$WORK/asked" 2>/dev/null)" = asked ] \
  && ok "--apply asks once which code already does it, and the dry runs before asked nothing" \
  || bad "only --apply asks" "asked [$(cat "$WORK/asked" 2>/dev/null)] $(grep 'step 0' <<<"$OUTA" | head -2)"
# Each call as "verb issue [label]": the comment's text is checked below.
CALLS="$(python3 -c 'import json,sys
print("|".join(" ".join(c[:2] + (c[2:3] if c[0] == "label" else [])) for c in map(json.loads, open(sys.argv[1]))))' "$WORK/sync.log" 2>/dev/null)"
[ "$CALLS" = 'progress ASK-961|label ASK-961 step0:already-built' ] \
  && grep -q 'review-tier.py' "$WORK/sync.log" \
  && ok "--apply on a match posts one comment naming the file, then adds step0:already-built, nothing else" \
  || bad "--apply comments then labels, nothing else" "calls [$CALLS] $(printf '%s\n' "$OUTA" | grep -E 'step 0|WARN' | head -3)"
[ "$(led_get step0_labelled)" = "True" ] && [ -z "$(led_get capout)" ] \
  && ok "--apply records step0_labelled and no capout (no cancel path is fed)" \
  || bad "--apply records the flag, no capout" "flag [$(led_get step0_labelled)] capout [$(led_get capout)]"
[ ! -e "$WORK/claude-called" ] \
  && ok "--apply spends nothing on the stopped ticket (the claude seam was never called)" \
  || bad "--apply spends nothing on the stopped ticket" "the claude stub was called $(wc -l < "$WORK/claude-called") time(s)"

# Linear now shows the label: the worker never offers the ticket, so step 0
# never runs on it and nothing more is written.
kill "$SRV_PID" 2>/dev/null; wait "$SRV_PID" 2>/dev/null
FIXTURE_BOARD=labelled python3 "$WORK/fixture-server.py" > "$WORK/port4" 2> "$WORK/server4.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port4" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
: > "$WORK/sync.log"
OUTL="$(run_worker 5)"
[ -z "$(picks "$OUTL")" ] && ! grep -q 'step 0 ASK-961' <<<"$OUTL" && [ ! -s "$WORK/sync.log" ] \
  && ok "a labelled ticket is not offered: no pick, no step 0, no second comment" \
  || bad "the label holds the ticket" "picks [$(picks "$OUTL")] sync [$(cat "$WORK/sync.log")]"
grep -q 'worker: 1 issue(s) held at step0:already-built .*ASK-961' <<<"$OUTL" \
  && ok "the run line counts the step-0 hold, like every other hold bucket" \
  || bad "the run line counts the step-0 hold" "$(printf '%s\n' "$OUTL" | grep -E 'held at' | head -3)"

# ASK-8277: no builder starts on a ticket that does not say when its work is finished.
kill "$SRV_PID" 2>/dev/null; wait "$SRV_PID" 2>/dev/null
FIXTURE_BOARD=no-list python3 "$WORK/fixture-server.py" > "$WORK/port5" 2> "$WORK/server5.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port5" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
OUTN="$(run_worker 5)"
# The dispatcher starts only what the dry run offers, so the dry run offers it and the real run hands it over.
printf '#!/bin/sh\necho "$@" >> "%s/drafted"\n' "$WORK" > "$WORK/drafter"; chmod +x "$WORK/drafter"
KIPI_DOR_DRAFTER="$WORK/drafter" apply_worker > "$WORK/no-list.out" 2>&1
[ "$(picks "$OUTN")" = "ASK-962 " ] && grep -q -- '--issue ASK-962' "$WORK/drafted" && [ ! -e "$WORK/claude-called" ] \
  && ok "a ticket without a finish list is offered, goes to the drafter and is not built" \
  || bad "a ticket without a finish list goes to the drafter" "picks [$(picks "$OUTN")] $(grep ASK-962 "$WORK/no-list.out" | head -3)"

# The label removed: step 0 stands down (step0_labelled) and the ticket is picked.
kill "$SRV_PID" 2>/dev/null; wait "$SRV_PID" 2>/dev/null
python3 "$WORK/fixture-server.py" > "$WORK/port3" 2> "$WORK/server3.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port3" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
OUTR="$(run_worker 5)"
grep -q 'step 0 ASK-961: stands down, its step0:already-built label was removed' <<<"$OUTR" \
  && [ "$(picks "$OUTR")" = "ASK-961 ASK-962 " ] && [ ! -s "$WORK/sync.log" ] \
  && ok "a removed label lets the ticket through: step 0 stands down and it is picked" \
  || bad "a removed label lets the ticket through" "got [$(picks "$OUTR")] $(printf '%s\n' "$OUTR" | grep ASK-961 | head -2)"
KIPI_NOTIFY=/usr/bin/true python3 "$REPO_SCRIPTS/attempts-ledger.py" "$WORK/state/linear-worker-attempts.json" clear-flag ASK-961 step0_labelled >/dev/null 2>&1

for kind in broken hang; do
  OUTB="$(KIPI_STEP0_GROUND="$WORK/$kind.py" KIPI_STEP0_TIMEOUT=1 run_worker 5)"
  GOTB="$(picks "$OUTB")"
  [ "$GOTB" = "ASK-961 ASK-962 " ] \
    && ok "a $kind check holds nothing: both tickets proceed" \
    || bad "a $kind check holds nothing" "got [$GOTB], want [ASK-961 ASK-962 ]"
  grep -q 'step 0 ASK-961: NOT CHECKED' <<<"$OUTB" \
    && ok "a $kind check says NOT CHECKED, never a silent pass" \
    || bad "a $kind check says NOT CHECKED" "$(printf '%s\n' "$OUTB" | grep -E 'ASK-961' | head -3)"
done

# PR #893 round 3, minor 4: step0_labelled expires on a CHECKED pass and only
# then. A NOT CHECKED fail-open keeps it, or a working check would re-label a
# ticket whose label was removed. --apply with the claude seam stubbed.
# LAST in the file: these --apply runs bump ASK-961's attempts, which would
# make every later case see it as STUCK.
KIPI_NOTIFY=/usr/bin/true python3 "$REPO_SCRIPTS/attempts-ledger.py" "$WORK/state/linear-worker-attempts.json" claim-flag ASK-961 step0_labelled >/dev/null 2>&1
printf 'import json\nprint(json.dumps({"verdict": "adopt"}))\n' > "$WORK/adopt.py"
for kind in broken adopt; do
  KIPI_STEP0_GROUND="$WORK/$kind.py" apply_worker > "$WORK/expiry-$kind.out" 2>&1
  eval "FLAG_$kind=\"\$(led_get step0_labelled)\""
done
[ "$FLAG_broken" = "True" ] && [ -z "$FLAG_adopt" ] \
  && ok "step0_labelled survives a NOT CHECKED run and expires on a checked pass" \
  || bad "step0_labelled expires on a checked pass only" "after broken [$FLAG_broken] after adopt [$FLAG_adopt]"

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" = "0" ]
