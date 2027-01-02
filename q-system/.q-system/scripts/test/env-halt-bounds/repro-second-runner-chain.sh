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
# The free disk of this Mac decides nothing here (ASK-7562): the worker reads a floor of 0.
printf '{"refuse_worktree_below_gb": 0}' > "$WORK/reaper.json"
export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"

cat > "$WORK/srv.py" <<PY
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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
            # The scenario is the last part of the address, so each one has its own comments.
            open("$WORK/comments-" + self.path.split("/")[-1] + ".log", "a").write(b[:6000].replace("\\\\n", " ") + "\n")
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
s = ThreadingHTTPServer(("127.0.0.1", 0), H); print(s.server_port, flush=True); s.serve_forever()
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
  credits) echo "ERROR: Your workspace is out of credits. Add credits to continue."; exit 1 ;;
  crash) echo "thread 'main' panicked"; exit 101 ;;
  scope) printf '%s' "the owner is other.sh" > .sana-needs-scope; exit 1 ;;
  slow) echo "half done" > half-done.txt; sleep 300 ;;
esac
cat "$WORK/codex-transcript.txt"; exit 1
SH
cat > "$STUB/opencode" <<'SH'
#!/usr/bin/env bash
model=""; prev=""
for a in "$@"; do
  [ "$prev" = "-m" ] && model="$a"
  prev="$a"
done
case "$model" in
  *ergo*) name=ergo; mode="${TEST_ERGO:-down}" ;;
  *kimi*) name=kimi; mode="${TEST_KIMI:-down}" ;;
  *) exit 0 ;;
esac
printf '%s\n' "$name" >> "$TEST_CALLS"
# The main run is Claude's refusal, so the second runner is reached. A second
# runner's argv carries one of these markers instead.
case " $* " in
  *"the SECOND runner"*|*"RUNNER RULES FOR"*) ;;
  *) printf '%s' "the harness refused the sensitive path .claude/settings.json" > .sana-blocked-capability; exit 0 ;;
esac
case "$mode" in
  up) echo "$name work" > "$name-did-this.txt"; echo "Done."; exit 0 ;;
  # Rung 2 runs the worker's own prompt, which tells the runner to refuse in
  # .sana-blocked-capability; the hand-over's prompt is the SECOND runner's.
  refuse) case " $* " in
            *"the SECOND runner"*) printf '%s' "no kipi-system checkout here" > .codex-blocked-capability ;;
            *) printf '%s' "no kipi-system checkout here" > .sana-blocked-capability ;;
          esac
          exit 0 ;;
  down) echo "Error: The provided request is not valid" >&2; exit 1 ;;
esac
SH
cat > "$STUB/claude" <<'SH'
#!/usr/bin/env bash
case " $* " in
  *"the SECOND runner"*|*"RUNNER RULES FOR"*)
    echo "opus" >> "$TEST_CALLS"; echo "OPUS-ARGV $*" | tr '\n' ' ' >> "$TEST_CALLS.argv"
    case "$TEST_OPUS" in
      up) echo "opus work" > opus-did-this.txt; echo "Done." ;;
      refuse) printf '%s' "${TEST_REFUSAL:-no kipi-system checkout here}" > .codex-blocked-capability; echo "Not equipped either." ;;
      refuse-sana) printf '%s' "${TEST_REFUSAL:-no kipi-system checkout here}" > .sana-blocked-capability; echo "Not equipped either." ;;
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
# Kimi builds through bedrock_review.py, not opencode. Give it a local Converse
# endpoint and the closed-box helpers, so no scenario reaches real Bedrock.
# LAST on PYTHONPATH: the order's verify puts its own sitecustomize first and runs the next one
# after it. In front, this one hid it, and verify saw no real script run (2026-12-25).
KIMI="$WORK/kimi"; mkdir -p "$KIMI/py"
cat > "$KIMI/aws" <<'SH'
#!/usr/bin/env bash
req=""
while [ $# -gt 0 ]; do
  case "$1" in
    --cli-input-json) req="${2#file://}"; shift 2 ;;
    *) shift ;;
  esac
done
follow=0
if [ -n "$req" ] && grep -q '"toolResult"' "$req" 2>/dev/null; then follow=1; fi
mode="${TEST_KIMI:-down}"
if [ "$mode" = down ]; then
  [ "$follow" = 1 ] || printf 'kimi\n' >> "$TEST_CALLS"
  echo "bedrock_review: kimi did not answer: fixture down" >&2
  exit 1
fi
if [ "$follow" = 0 ]; then
  printf 'kimi\n' >> "$TEST_CALLS"
  if [ "$mode" = refuse-sana ]; then
    cmd="printf '%s' 'no kipi-system checkout here' > .sana-blocked-capability"
  elif [ "$mode" = refuse ]; then
    cmd="printf '%s' 'no kipi-system checkout here' > .codex-blocked-capability"
  else
    cmd="printf '%s' 'kimi work' > kimi-did-this.txt"
  fi
  CMD="$cmd" python3 -c 'import json,os; print(json.dumps({"stopReason":"tool_use","output":{"message":{"role":"assistant","content":[{"toolUse":{"toolUseId":"t1","name":"bash","input":{"command":os.environ["CMD"]}}}]}},"usage":{}}))'
else
  printf '%s\n' '{"stopReason":"end_turn","output":{"message":{"role":"assistant","content":[{"text":"Done."}]}},"usage":{}}'
fi
SH
cat > "$KIMI/sandbox" <<'SH'
#!/usr/bin/env bash
shift; for c; do :; done; c="${c#*$'\n'}"
case "$c" in "ls \""*|"touch \""*|"exec 3<>"*|"kill -0 "*) exit 1 ;; esac
exec "$@"
SH
cat > "$KIMI/py/sitecustomize.py" <<'PYK'
import ctypes
real = ctypes.CDLL
class Lib:
    def __init__(self):
        self.sandbox_check = type('F', (), {'__call__': lambda s, *a: 1})()
ctypes.CDLL = lambda n, *a, **k: Lib() if 'libsandbox' in str(n) else real(n, *a, **k)
PYK
chmod +x "$KIMI/aws" "$KIMI/sandbox"
mkdir -p "$WORK/home/.codex" "$WORK/home/.codex-alt"
: > "$WORK/home/.codex/auth.json"; : > "$WORK/home/.codex-alt/auth.json"

mkrepo() { mkdir -p "$1"; git init --quiet --bare "$1/origin.git" && git -C "$1/origin.git" symbolic-ref HEAD refs/heads/main; git init --quiet "$1/kipi-system"
  git -C "$1/kipi-system" config user.email t@t; git -C "$1/kipi-system" config user.name t
  : > "$1/kipi-system/seed"; git -C "$1/kipi-system" add seed
  git -C "$1/kipi-system" commit --quiet -m seed
  git -C "$1/kipi-system" remote add origin "$1/origin.git"
  git -C "$1/kipi-system" push --quiet -u origin HEAD:main 2>/dev/null; }

cnt() { local n; n="$(grep -c -- "$1" "$2" 2>/dev/null)"; printf '%s' "${n:-0}"; }
in_fixture() {  # in_fixture <name> <command...>: run it on this scenario's repo, state and stubs
  local name="$1"; shift
  local kstate; kstate="$(mktemp -d "$WORK/kimi-state-$name.XXXXXX")"
  env HOME="$WORK/home" PATH="$STUB:$PATH" KIPI_SKEL="$WORK/t-$name/kipi-system" KIPI_STATE_DIR="$WORK/state-$name" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql/$name" KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="bash $WORK/fake-reviewer.sh" KIPI_FLEET_CLAUDE="$WORK/stub/claude" KIPI_FLEET_API_KEYS="${FIXTURE_API_KEYS:-1}" \
    KIPI_OPENCODE_BIN="$WORK/stub/opencode" KIPI_BEDROCK_PROBE=true KIPI_ROUTE_SEAT="${FIXTURE_ROUTE_SEAT-claude}" \
    KIPI_AWS_BIN="$WORK/kimi/aws" KIPI_SANDBOX_BIN="$WORK/kimi/sandbox" \
    PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}$WORK/kimi/py" TEST_KIMI_STATE="$kstate" \
    TEST_CALLS="$WORK/calls-$name" KIPI_NOTIFY="$WORK/notify.sh" TEST_NOTIFY_LOG="$WORK/notify-$name.log" \
    KIPI_CONVERGE_WORKER="bash $WORKER" "$@" 2>&1
}
pass() { local name="$1"; shift; in_fixture "$name" bash "$WORKER" "$@"; }  # one worker pass
scenario() {  # scenario <name> <primary> <secondary> <opus> [seed-ledger-json]
  local name="$1"; export TEST_PRIMARY="$2" TEST_SECONDARY="$3" TEST_OPUS="$4"
  local st="$WORK/state-$name" out="$WORK/run-$name.out"; mkdir -p "$st"
  : > "$WORK/comments-$name.log"; : > "$WORK/calls-$name"; : > "$WORK/calls-$name.argv"; : > "$WORK/notify-$name.log"
  [ -z "${5:-}" ] || printf '%s\n' "$5" > "$st/linear-worker-attempts.json"
  [ -d "$WORK/t-$name" ] || mkrepo "$WORK/t-$name"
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
bedrock_scenario() {  # name primary secondary opus ergo kimi route-seat [seed-ledger-json]
  local name="$1" primary="$2" secondary="$3" opus="$4" ergo="${5:-down}" kimi="${6:-down}" seat="${7-claude}" seed="${8:-}"
  ( export TEST_ERGO="$ergo" TEST_KIMI="$kimi" FIXTURE_ROUTE_SEAT="$seat"
    if [ -n "$seed" ]; then scenario "$name" "$primary" "$secondary" "$opus" "$seed"
    else scenario "$name" "$primary" "$secondary" "$opus"; fi
  )
}

# SIDE BY SIDE: every scenario has its own repo, state and comments, and one after the other
# they took over four minutes on a loaded Mac, too long to repeat five times as proof.
PIDS=""; NAMES=""
start() { ( "$@" ) > "$WORK/row-$2" & PIDS="$PIDS $!"; NAMES="$NAMES $2"; }
picks() { pass "$1" --limit 2 | sed -n 's/.*\[dry\] would work \(ASK-[0-9]*\).*/\1/p' | tr '\n' ' '; }

start scenario codex-up          up    up    up
start scenario primary-down      down  up    up
start scenario primary-crash     crash up    up
start scenario both-codex-down   down  down  up
start scenario opus-refuses      down  down  refuse
start scenario opus-crash        down  down  crash
# The cap ladder's rung 2 runs the whole ticket on Codex: same chain, no charge.
start scenario ladder-codex-down down  down  up '{"ASK-811": {"ladder_runner_codex": true}}'
start scenario ladder-codex-scope scope up  up '{"ASK-811": {"ladder_runner_codex": true}}'
start scenario ladder-all-down   down  down  down '{"ASK-811": {"ladder_runner_codex": true}}'
start scenario ladder-opus-crash down  down  crash '{"ASK-811": {"ladder_runner_codex": true}}'
start bedrock_scenario ladder-opus-refuse-sana down down refuse-sana down down claude '{"ASK-811": {"ladder_runner_codex": true}}'
start bedrock_scenario ladder-credits-ergo credits credits up up down claude '{"ASK-811": {"ladder_runner_codex": true}}'
start bedrock_scenario ladder-credits-ergo-no credits credits up refuse down claude '{"ASK-811": {"ladder_runner_codex": true}}'
start bedrock_scenario ladder-ergo-fall-kimi-no credits credits up down refuse-sana claude '{"ASK-811": {"ladder_runner_codex": true}}'
start bedrock_scenario ergo-down-kimi-up down down up down up
start bedrock_scenario ergo-refuses down down up refuse down
start bedrock_scenario kimi-built-first down down up up refuse-sana ""
# Every runner down: said once, nothing charged or filed, and the next pass offers the
# other ticket first. ASK-811 is still offered after it: never held.
start scenario all-down          down  down  down
# The wall clock ends the second runner and its commit is refused: the half-done tree is the
# next attempt's start, so it stays in place and is not put into a stash nobody opens again.
export KIPI_WORKER_TIMEOUT=25
start scenario codex-timeout     slow  up    up
unset KIPI_WORKER_TIMEOUT

# THE NEXT PROCESS READS WHAT THE WORKER WROTE (PR #1550 round 3, major). The ledger `why`
# goes to converge's stop page, and the page's words are the ticket key. The runner's own
# text was in it, so each wording opened a ticket. Real worker, real converge, real key.
SCRIPTS="$ROOT/q-system/.q-system/scripts"
stop_page() {  # stop_page <name> <the refusal, in the runner's words>
  export TEST_PRIMARY=down TEST_SECONDARY=down TEST_OPUS=refuse TEST_REFUSAL="$2"
  mkdir -p "$WORK/state-$1"; : > "$WORK/notify-$1.log"; mkrepo "$WORK/t-$1"
  KIPI_TARGET_REPO="$WORK/t-$1/kipi-system" in_fixture "$1" bash "$SCRIPTS/converge.sh" --issue ASK-811 --max-rounds 1 > "$WORK/run-$1.out"
}
start stop_page stop-one "no kipi-system checkout here"
start stop_page stop-two "Edit refused on settings.json by the sensitive path guard"

# A FINISH RUN THAT NO SECOND RUNNER ANSWERED IS NOT A FINISH (ASK-3817 meets ASK-3829).
# Sana's own run exits 0 with a refusal, so by its rc alone the run record said `ran`, and
# cap-ladder.py reads that as proof the finish happened and goes on to its closing rung.
finish_down() {  # finish_down <name>: a pending finish on an open PR, every second runner down
  local st="$WORK/state-$1" repo="$WORK/t-$1/kipi-system" head
  mkdir -p "$st/pr-reviews" "$WORK/gh-$1"; mkrepo "$WORK/t-$1"
  git -C "$repo" checkout --quiet -b sana/ask-811-second; echo work > "$repo/work.txt"
  git -C "$repo" add work.txt; git -C "$repo" commit --quiet -m work
  git -C "$repo" push --quiet -u origin HEAD 2>/dev/null
  head="$(git -C "$repo" rev-parse HEAD)"; git -C "$repo" checkout --quiet main
  printf '{"instances":[{"name":"kipi-system","path":"%s","dispatch":{"expected_remote":"https://github.com/o/r.git"}}]}' "$repo" > "$st/registry.json"
  printf '{"ASK-811":{"rung":4,"finish":{"branch":"sana/ask-811-second"}}}' > "$st/ladder.json"
  printf '{"pr":81,"issue":"ASK-811","verdict":"REQUEST CHANGES","usable":true,"head_sha":"%s","ts":"2026-12-24T00:00:00Z"}' "$head" > "$st/pr-reviews/o_r__pr-81.verdict.json"
  cat > "$WORK/gh-$1/gh" <<SH
#!/usr/bin/env bash
case " \$* " in
  *" pr list "*"--head sana/ask-811-second "*) echo 81 ;;
  *headRefOid*) echo $head ;;
esac
exit 0
SH
  chmod +x "$WORK/gh-$1/gh"
  export CAP_LADDER_STATE="$st/ladder.json" CAP_LADDER_FINISH_RUNS="$st/finish-runs.jsonl" CAP_LADDER_RUNS="$st/runs.jsonl"
  export CAP_LADDER_GH="$WORK/gh-$1/gh" KIPI_SLUG_REGISTRY="$st/registry.json" STUB="$WORK/gh-$1:$STUB" FIXTURE_API_KEYS=0
  scenario "$1" down down down
}
start finish_down finish-all-down

# By pid: a bare wait would also wait for the fixture server, which never ends.
for p in $PIDS; do wait "$p"; done
for n in $NAMES; do cat "$WORK/row-$n"; done
echo "opus-argv: $(sed 's/^OPUS-ARGV //' "$WORK/calls-both-codex-down.argv" | cut -c1-60)"
echo "opus-note: $(cnt 'second runner (Opus, standing in for Codex' "$WORK/comments-both-codex-down.log")"
echo "outage-log: $(cnt 'second runner outage' "$WORK/state-both-codex-down/fleet-run.log")"
echo "refusal-names-opus: $(cnt 'Opus, standing in for Codex (unavailable):.. no kipi-system checkout' "$WORK/comments-opus-refuses.log")"
echo "refusal-next-picks: $(picks opus-refuses)"
python3 - "$SCRIPTS/alert-to-linear.py" "$WORK" <<'PYK'
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("a2l", sys.argv[1])
a2l = importlib.util.module_from_spec(spec); spec.loader.exec_module(a2l)
whys, pages, leaks = set(), [], 0
for name, word in (("stop-one", "checkout"), ("stop-two", "sensitive")):
    ledger = open(f"{sys.argv[2]}/state-{name}/linear-worker-attempts.json").read()
    sent = [l[7:] for l in open(f"{sys.argv[2]}/notify-{name}.log").read().split("\n") if l.startswith("NOTIFY ")]
    whys.add(json.loads(ledger)["ASK-811"].get("why")); pages += sent
    leaks += (word in ledger) + sum(word in p for p in sent)
print("stop-why: " + " | ".join(sorted(map(str, whys))))
print(f"stop-tickets: pages={len(pages)} keys={len(set(map(a2l.fingerprint, pages)))} runner-text={leaks}")
PYK

by() { cnt "^$2, standing in for Codex (unavailable)" <(git -C "$WORK/t-$1/kipi-system" log --all --format=%s); }
echo "ladder-credits-ergo-build: commits=$(by ladder-credits-ergo Ergo) halted=$(cnt 'HALTED\|halting the run' "$WORK/run-ladder-credits-ergo.out")"
echo "ergo-down-kimi-up-build: ergo=$(by ergo-down-kimi-up Ergo) kimi=$(by ergo-down-kimi-up Kimi)"
echo "finish-all-down-records: $(cat "$WORK"/state-finish-all-down/{finish-runs,runs}.jsonl 2>/dev/null \
  | python3 -c 'import json,sys; print(" ".join(json.loads(l)["outcome"] for l in sys.stdin) or "none")')"

SLOW="$WORK/t-codex-timeout/kipi-system"
echo "codex-timeout-tree: stashed=$(git -C "$SLOW" rev-parse -q --verify refs/stash >/dev/null && echo 1 || echo 0) kept=$(git -C "$SLOW" worktree list --porcelain | sed -n 's/^worktree //p' | while IFS= read -r t; do [ ! -f "$t/half-done.txt" ] || echo 1; done | grep -c 1)"

echo "all-down-comments: $(cnt 'second runner was unavailable' "$WORK/comments-all-down.log")"
pass all-down --apply --limit 1 --issue ASK-811 > /dev/null
echo "all-down-outage-log-after-2: $(cnt 'second runner outage' "$WORK/state-all-down/fleet-run.log")"
echo "all-down-completed-notes: $(cnt 'Worker run completed' "$WORK/comments-all-down.log")"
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
