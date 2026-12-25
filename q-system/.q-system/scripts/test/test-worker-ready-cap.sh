#!/usr/bin/env bash
# No ready cap: the picker sees every ready ticket, and every `icebox` ticket comes
# back (founder ruling 2026-12-21, ASK-7444, RULE-2026-12-21-NOCAPS).
#
# WHY THIS CHANGED. ASK-3950 capped the ready queue at 35 (two weeks of merges at
# 2.4 a day) and labelled the overflow `icebox`, then handed it to the park close
# after 30 days. The cap hid work and never limited work in progress: the WIP
# ceiling and the lanes do that. On 2026-12-22T00:06:49Z the worker log read
# "14 to icebox ... (61 were already iceboxed and waiting)". This suite now pins
# the opposite contract and uses that board as its fixture.
#
# THE SEAM: the REAL linear-worker.sh picker against a fixture Linear server
# (KIPI_LINEAR_API_URL), and linear-sync.py's own icebox_apply on the same fixture.
# Never live Linear: the URL is a 127.0.0.1 port.
#
# REF HATCH: KIPI_WORKER_UNDER_TEST points at another copy of linear-worker.sh.
#
# NEGATIVE SELF-TEST, in this file: a mutant that drops the refill, and one that
# cuts the view at 35 again, must each turn their own check red.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
trap 'kill "${SRV_PID:-}" 2>/dev/null; wait "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT
: > "$WORK/mut.log"

cat > "$WORK/boards.py" <<'PY'
import json, sys, datetime
# Linear priority: 1 Urgent, 2 High, 3 Medium, 4 Low, 0 No priority.
PRIO = [1, 2, 3, 4, 0]
def issue(n, labels=(), due=None, state="backlog"):
    ident = "ASK-%d" % n
    created = (datetime.datetime(2026, 1, 1) + datetime.timedelta(hours=n)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return {"id": ident, "identifier": ident, "title": "fixture " + ident,
            "description": "## Definition of Ready\nOutcome: x",
            "state": {"name": state.title(), "type": state}, "startedAt": None,
            "project": {"name": "kipi-system"},
            "labels": {"nodes": [{"name": x} for x in ("owner:sana",) + tuple(labels)]},
            "createdAt": created, "priority": PRIO[n % 5], "dueDate": due}
def rank(i):
    return ({1: 0, 2: 1, 3: 2, 4: 3}.get(i["priority"], 4), i["createdAt"], i["identifier"])
def write(path, nodes):
    nodes = list(nodes); nodes.reverse()          # Linear answers newest first
    json.dump(nodes, open(path, "w"))
if __name__ == "__main__":
    kind, path = sys.argv[1], sys.argv[2]
    today = datetime.date.today()
    if kind == "full":            # 215 ready, nothing iceboxed yet
        write(path, [issue(n) for n in range(1, 216)])
    elif kind == "drained":       # 30 live, 40 iceboxed: ready dropped below the cap
        live = [issue(n) for n in range(1, 31)]
        due = (today + datetime.timedelta(days=20)).isoformat()
        cold = [issue(n, ("icebox",), due) for n in range(31, 71)]
        write(path, live + cold)
    elif kind == "real":          # linear-worker.log 2026-12-22T00:06:49Z: 49 live, 61 iceboxed
        due = (today + datetime.timedelta(days=20)).isoformat()
        write(path, [issue(n) for n in range(1, 50)] + [issue(n, ("icebox",), due) for n in range(50, 111)])
    elif kind == "expired":       # one iceboxed ticket past its 30 days
        past = (today - datetime.timedelta(days=1)).isoformat()
        write(path, [issue(n) for n in range(1, 11)] + [issue(11, ("icebox",), past)])
PY

cat > "$WORK/fixture-server.py" <<'PY'
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
WORK = sys.argv[1]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        req = json.loads(body); q = req.get("query", "")
        if "issueAddLabel" in q or "issueRemoveLabel" in q or "issueUpdate" in q:
            op = "add" if "issueAddLabel" in q else "remove" if "issueRemoveLabel" in q else "update"
            with open(WORK + "/mut.log", "a") as f:
                f.write(json.dumps({"op": op, "vars": req.get("variables")}) + "\n")
            key = {"add": "issueAddLabel", "remove": "issueRemoveLabel", "update": "issueUpdate"}[op]
            data = {key: {"success": True}}
        elif "labels(first" in q:
            data = {"team": {"labels": {"nodes": [{"id": "L-" + n, "name": n} for n in ("owner:sana", "icebox", "parked")]}}}
        elif "teams(" in q:
            data = {"teams": {"nodes": [{"id": "team-fixture"}]}}
        else:
            nodes = json.load(open(WORK + "/board.json"))
            for n in nodes:
                for field in ("priority", "createdAt", "dueDate"):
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

python3 "$WORK/fixture-server.py" "$WORK" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do
  PORT="$(cat "$WORK/port" 2>/dev/null)"
  [ -n "${PORT:-}" ] && break
  sleep 0.1
done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err" 2>/dev/null)"; exit 1; }
URL="http://127.0.0.1:$PORT/graphql"

# The worker fetches origin before it picks, and repo identity is the directory
# name, so SKEL is a real repo called kipi-system with a real bare remote.
ROOT="$WORK/kipi-system"
git init --quiet --bare "$WORK/origin.git" && git -C "$WORK/origin.git" symbolic-ref HEAD refs/heads/main
git init --quiet "$ROOT"
git -C "$ROOT" config user.email t@t; git -C "$ROOT" config user.name t
: > "$ROOT/seed"; git -C "$ROOT" add seed; git -C "$ROOT" commit --quiet -m seed
git -C "$ROOT" remote add origin "$WORK/origin.git"
git -C "$ROOT" push --quiet -u origin HEAD:main 2>/dev/null

board() { python3 "$WORK/boards.py" "$1" "$WORK/board.json"; }

# STEP 0 ANSWERS AT ONCE HERE (ASK-7719). This suite walks 215 tickets, and searching the
# lessons for each took half of its 154 s. What step 0 decides is not the subject: that is
# test-worker-step0.sh and test_ticket_step0.py. Here it still runs, once per ticket.
printf '%s\n' 'print("""{"verdict": "adopt", "cites": []}""")' > "$WORK/ground.py"
export KIPI_STEP0_GROUND="$WORK/ground.py"

# KIPI_NOTIFY=/usr/bin/true: a suite that can reach slack-notify.sh pages the founder.
run_worker() {  # run_worker <worker> <limit>   (dry: no --apply, ever, in this suite)
  local w="$1"; shift
  env KIPI_SKEL="$ROOT" KIPI_STATE_DIR="$WORK/state" \
      KIPI_LINEAR_API_URL="$URL" \
      KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" KIPI_NOTIFY="/usr/bin/true" \
      bash "$w" --limit "$@" 2>&1
}
picks() { printf '%s\n' "$1" | grep -o '\[dry\] would work ASK-[0-9]*' | sed 's/.*would work //' | tr '\n' ' '; }
count() { printf '%s\n' "$1" | grep -c . ; }

# Independent derivation of the expected view: every ticket on the board, iceboxed
# or not, by priority then oldest. No cap since the founder ruling of 2026-12-21.
want_view() {
  python3 - "$WORK" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
from boards import rank
nodes = json.load(open(sys.argv[1] + "/board.json"))
print(" ".join(i["identifier"] for i in sorted(nodes, key=rank)), end=" ")
PY
}

plan_apply() {  # plan_apply <scripts-dir>  -> JSON of the plan and the writes
  KIPI_LINEAR_API_URL="$URL" KIPI_LINEAR_API_KEY=fixture python3 - "$1" "$WORK" <<'PY'
import importlib.util, json, sys, datetime
scripts, work = sys.argv[1], sys.argv[2]
sys.path.insert(0, work)
from boards import rank
spec = importlib.util.spec_from_file_location("ls", scripts + "/linear-sync.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)
nodes = json.load(open(work + "/board.json"))
today = datetime.date.today().isoformat()
plan = ls.icebox_plan(nodes, 35, today, rank)
done = ls.icebox_apply(plan, today, "team-fixture")
print(json.dumps({"view": len(plan["view"]), "park": len(plan["park"]),
                  "expire": len(plan["expire"]), "refill": [i["identifier"] for i in plan["refill"]],
                  "done": done}))
PY
}

# The refill assertion, as a function, so the mutant is judged by the same code.
refill_holds() {  # refill_holds <scripts-dir>  -> 0 when all 61 iceboxed tickets come back
  board real
  : > "$WORK/mut.log"
  local res; res="$(plan_apply "$1")"
  python3 - "$res" "$WORK/mut.log" <<'PY'
import json, sys
r = json.loads(sys.argv[1])
log = [json.loads(l) for l in open(sys.argv[2])]
removed = [l for l in log if l["op"] == "remove" and l["vars"]["labelId"] == "L-icebox"]
added = [l for l in log if l["op"] == "add"]
cleared = [l for l in log if l["op"] == "update" and l["vars"]["input"].get("dueDate", "x") is None]
assert r["view"] == 110 and r["park"] == 0, r
assert len(r["refill"]) == 61 and len(removed) == 61 and len(cleared) == 61, (len(removed), len(cleared))
assert added == [], added
PY
}

echo "== no ready cap (worker under test: $WORKER)"

# --- 1. 215 ready: the picker sees all 215, in priority-then-age order -------
# Was "the picker sees exactly the top 35". Founder ruling 2026-12-21 (ASK-7444):
# the ready cap hid work and never limited work in progress; it goes.
board full
: > "$WORK/mut.log"
OUT="$(run_worker "$WORKER" 999)"
GOT="$(picks "$OUT")"
WANT="$(want_view)"
N="$(printf '%s' "$GOT" | wc -w | tr -d ' ')"
if [ "$GOT" = "$WANT" ]; then
  ok "215 ready tickets: the picker sees all 215, priority then age"
else
  bad "215 ready tickets: the picker sees all 215" "saw $N picks"
fi
[ ! -s "$WORK/mut.log" ] \
  && ok "a dry run writes nothing to Linear" \
  || bad "a dry run writes nothing to Linear" "$(wc -l < "$WORK/mut.log") writes"

# --- 2. the real board of 2026-12-21: every iceboxed ticket comes back -------
# Real line, linear-worker.log 2026-12-22T00:06:49Z: "ready cap: 14 to icebox, ...
# (61 were already iceboxed and waiting)". So 49 live (35 in view + 14 overflow)
# and 61 iceboxed. Now: all 110 in view, 61 unlabelled with their stamp cleared,
# none parked.
if refill_holds "$REPO_SCRIPTS"; then
  ok "the real board: 110 in view, 61 iceboxed unlabelled and unstamped, 0 parked"
else
  bad "the real board: every iceboxed ticket comes back" "$(plan_apply "$REPO_SCRIPTS" | cut -c1-300)"
fi
board real
OUT2="$(run_worker "$WORKER" 999)"
N2="$(picks "$OUT2" | wc -w | tr -d ' ')"
[ "$N2" = "110" ] \
  && ok "the picker sees all 110 tickets of the real board, iceboxed ones included" \
  || bad "the picker sees the iceboxed tickets" "saw $N2 picks"

# --- 3. past its due date: an iceboxed ticket comes back, never to the park close
board expired
: > "$WORK/mut.log"
RES3="$(plan_apply "$REPO_SCRIPTS")"
python3 - "$RES3" "$WORK/mut.log" <<'PY' \
  && ok "an expired icebox ticket is unlabelled, never labelled parked" \
  || bad "an expired icebox ticket comes back, not to the park close" "$RES3"
import json, sys
r = json.loads(sys.argv[1])
log = [json.loads(l) for l in open(sys.argv[2])]
assert r["expire"] == 0 and r["refill"] == ["ASK-11"], r
assert not [l for l in log if l["op"] == "add"], log
PY

# --- 4. the label pass: --icebox-only unlabels, adds nothing, starts no work --
board real
: > "$WORK/mut.log"
OUT4="$(env KIPI_SKEL="$ROOT" KIPI_STATE_DIR="$WORK/state" KIPI_LINEAR_API_URL="$URL" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" KIPI_NOTIFY="/usr/bin/true" \
    bash "$WORKER" --icebox-only 2>&1)"
NREM="$(python3 -c 'import json,sys; print(sum(1 for l in open(sys.argv[1]) if json.loads(l)["op"]=="remove" and json.loads(l)["vars"]["labelId"]=="L-icebox"))' "$WORK/mut.log")"
NADD="$(python3 -c 'import json,sys; print(sum(1 for l in open(sys.argv[1]) if json.loads(l)["op"]=="add"))' "$WORK/mut.log")"
if [ "$NREM" = "61" ] && [ "$NADD" = "0" ] && ! grep -q 'would work\|starting\|claim' <<<"$OUT4"; then
  ok "--icebox-only unlabels the 61 in one tick, adds none, and starts no issue"
else
  bad "--icebox-only unlabels and starts nothing" "removes=$NREM adds=$NADD $(printf '%s\n' "$OUT4" | tail -3 | cut -c1-200)"
fi

# --- 5. producer and consumer agree while the drain runs ---------------------
# The dispatcher runs the --icebox-only pass when the worker prints its cap line.
# The line still prints while iceboxed tickets remain ("N back from icebox").
DISPATCH="$(git -C "$REPO_SCRIPTS" rev-parse --show-toplevel 2>/dev/null)/kipi-dispatch.sh"
# The dry run of case 2: same board, same worker, and a dry run changes neither.
DRYOUT="$OUT2"
PAT="$(grep -o "grep -q 'worker: ready cap: '" "$DISPATCH" | sed "s/grep -q '//;s/'$//")"
# No pipe into grep -q: it exits at the first match, printf dies on the closed pipe, and
# pipefail reads that as "no match" on a busy runner (validate run 51189308760).
if [ -n "$PAT" ] && grep -qF "$PAT" <<<"$DRYOUT" \
   && grep -q 'ready cap: 0 to icebox, 61 back from icebox' <<<"$DRYOUT" \
   && grep -q 'kipi work \$WORK_ARGS --icebox-only' "$DISPATCH"; then
  ok "the dispatcher sees the drain line (0 to icebox, 61 back) and runs the label pass"
else
  bad "the dispatcher is wired to the drain line" "pattern [$PAT]; dry head: $(printf '%s\n' "$DRYOUT" | grep 'ready cap' | head -2 | cut -c1-200)"
fi

# --- 6. NEGATIVE SELF-TEST: each mutant must turn its own check red ----------
MUT="$WORK/mutant-scripts"
mkdir -p "$MUT"
# Through a file: under pipefail a complete archive piped into tar can read as failed (ASK-7854).
(cd "$REPO_SCRIPTS" && tar --exclude=./test --exclude=./__pycache__ -cf "$MUT.tar" .)
tar -xf "$MUT.tar" -C "$MUT"
if grep -q '"refill": cold, "expire": \[\],' "$MUT/linear-sync.py"; then
  sed -i.bak 's/"refill": cold, "expire": \[\],/"refill": [], "expire": [],/' "$MUT/linear-sync.py"
  if refill_holds "$MUT"; then
    bad "mutant (refill dropped) is caught" "the refill assertion stayed green on a plan that never refills"
  else
    ok "mutant (refill dropped): the 61 stay iceboxed and the refill assertion goes red"
  fi
  cp "$REPO_SCRIPTS/linear-sync.py" "$MUT/linear-sync.py"
else
  bad "mutant (refill dropped) is caught" "the refill line was not found to mutate; update this test with the code"
fi
if grep -q 'return {"view": ranked, "park": \[\],' "$MUT/linear-sync.py"; then
  sed -i.bak 's/return {"view": ranked, "park": \[\],/return {"view": ranked[:35], "park": [],/' "$MUT/linear-sync.py"
  board full
  if [ "$(picks "$(run_worker "$MUT/linear-worker.sh" 999)")" = "$(want_view)" ]; then
    bad "mutant (view cut at 35 again) is caught" "case 1 stayed green on a capped view"
  else
    ok "mutant (view cut at 35 again): case 1 goes red"
  fi
else
  bad "mutant (view cut at 35 again) is caught" "the view line was not found to mutate"
fi

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" = "0" ]
