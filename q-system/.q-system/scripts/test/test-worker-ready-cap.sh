#!/usr/bin/env bash
# The ready queue is capped at 35 and the overflow waits in `icebox` (ASK-3950,
# NEW-6 of the stuck-work synthesis 2026-11-07).
#
# WHY THIS EXISTS. 215 tickets were ready while the worker merges about 2.4 a
# day. That queue hides months of wait. The picker now sees at most 35 (two weeks
# of merges); the rest carry `icebox`, ordered by priority then age, and return as
# the ready set drains. A ticket stays iceboxed 30 days, then hands to `parked`
# so chief E2 (ASK-3955) closes it, reversibly.
#
# THE SEAM is test-worker-priority-order.sh's: the REAL linear-worker.sh picker
# against a fixture Linear server (KIPI_LINEAR_API_URL), never a copy of the
# picker. The writes are checked on the same fixture through linear-sync.py's own
# icebox_apply. This file never reaches live Linear: the URL is a 127.0.0.1 port.
#
# REF HATCH: KIPI_WORKER_UNDER_TEST points at another copy of linear-worker.sh,
# so the pre-fix worker (origin/main) can be watched to FAIL.
#
# NEGATIVE SELF-TEST, in this file: a copy of the scripts directory with the
# refill line dropped must FAIL the refill assertion. A check that cannot fail is
# not a check (fable-discipline).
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

# Independent derivation of the expected view: the live tickets by priority then
# oldest, cut at 35, then the top of the icebox by the same order for any room left.
want_view() {
  python3 - "$WORK" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
from boards import rank
nodes = json.load(open(sys.argv[1] + "/board.json"))
cold = lambda i: "icebox" in [l["name"] for l in i["labels"]["nodes"]]
live = sorted([i for i in nodes if not cold(i)], key=rank)[:35]
back = sorted([i for i in nodes if cold(i)], key=rank)[:35 - len(live)]
print(" ".join(i["identifier"] for i in sorted(live + back, key=rank)) + " ")
PY
}

# The refill assertion, as a function, so the mutant is judged by the same code.
refill_holds() {  # refill_holds <worker>  -> 0 when the 5 top iceboxed tickets return
  board drained
  local out got want
  out="$(run_worker "$1" 99)"; got="$(picks "$out")"
  want="$(want_view)"
  [ "$got" = "$want" ]
}

echo "== ready cap (worker under test: $WORKER)"

# --- 1. 215 ready: the picker sees 35, in priority-then-age order ------------
board full
: > "$WORK/mut.log"
OUT="$(run_worker "$WORKER" 999)"
GOT="$(picks "$OUT")"
WANT="$(want_view)"
N="$(printf '%s' "$GOT" | wc -w | tr -d ' ')"
if [ "$GOT" = "$WANT" ]; then
  ok "215 ready tickets: the picker sees exactly the top 35, priority then age"
else
  bad "215 ready tickets: the picker sees the top 35" "saw $N picks
     got  [$(printf '%s' "$GOT" | cut -c1-120)...]
     want [$(printf '%s' "$WANT" | cut -c1-120)...]"
fi
[ ! -s "$WORK/mut.log" ] \
  && ok "a dry run writes nothing to Linear" \
  || bad "a dry run writes nothing to Linear" "$(wc -l < "$WORK/mut.log") writes"

# --- 2. the labels: 180 parked icebox, in order, each stamped +30 days -------
board full
: > "$WORK/mut.log"
RES="$(KIPI_LINEAR_API_URL="$URL" KIPI_LINEAR_API_KEY=fixture python3 - "$REPO_SCRIPTS" "$WORK" 1000 <<'PY'
import importlib.util, json, sys, datetime
scripts, work, limit = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, work)
from boards import rank
spec = importlib.util.spec_from_file_location("ls", scripts + "/linear-sync.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)
nodes = json.load(open(work + "/board.json"))
today = datetime.date.today().isoformat()
plan = ls.icebox_plan(nodes, 35, today, rank)
done = ls.icebox_apply(plan, today, "team-fixture", limit)
print(json.dumps({"view": len(plan["view"]), "park": [i["identifier"] for i in plan["park"]], "done": done}))
PY
)"
python3 - "$WORK" "$RES" <<'PY' && ok "180 overflow tickets are parked icebox, lowest priority and newest first, each stamped +30 days" || bad "180 overflow tickets are parked icebox" "$RES"
import json, sys, datetime
sys.path.insert(0, sys.argv[1])
from boards import rank
work, res = sys.argv[1], json.loads(sys.argv[2])
nodes = json.load(open(work + "/board.json")); nodes.sort(key=rank)
want = [i["identifier"] for i in nodes[35:]]
log = [json.loads(l) for l in open(work + "/mut.log")]
labelled = [l["vars"]["id"] for l in log if l["op"] == "add" and l["vars"]["labelId"] == "L-icebox"]
exit_date = (datetime.date.today() + datetime.timedelta(days=30)).isoformat()
dues = [l for l in log if l["op"] == "update"]
assert res["view"] == 35 and len(want) == 180, res["view"]
assert res["park"] == want, "plan order"
assert sorted(labelled) == sorted(want), "labels written"
assert len(dues) == 180 and all(d["vars"]["input"]["dueDate"] == exit_date for d in dues), "stamp"
assert res["done"]["parked"] == 180 and res["done"]["failed"] == 0, res["done"]
PY

# --- 3. one tick writes at most 100; the view is cut regardless -------------
: > "$WORK/mut.log"
RES2="$(KIPI_LINEAR_API_URL="$URL" KIPI_LINEAR_API_KEY=fixture python3 - "$REPO_SCRIPTS" "$WORK" <<'PY'
import importlib.util, json, sys, datetime
scripts, work = sys.argv[1], sys.argv[2]
sys.path.insert(0, work)
from boards import rank
spec = importlib.util.spec_from_file_location("ls", scripts + "/linear-sync.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)
nodes = json.load(open(work + "/board.json"))
today = datetime.date.today().isoformat()
plan = ls.icebox_plan(nodes, 35, today, rank)
print(json.dumps({"view": len(plan["view"]), "done": ls.icebox_apply(plan, today, "team-fixture")}))
PY
)"
python3 -c 'import json,sys; r=json.loads(sys.argv[1]); assert r["view"]==35 and r["done"]["parked"]==100, r' "$RES2" \
  && ok "one tick writes at most 100 parks; the view is still 35" \
  || bad "one tick writes at most 100 parks" "$RES2"

# --- 4. ready dropped to 30: the top 5 iceboxed tickets return ---------------
if refill_holds "$WORKER"; then
  ok "ready at 30 with 40 iceboxed: the picker sees 35, the 5 extra are the top of the icebox"
else
  bad "ready at 30: the top 5 iceboxed tickets return" "$(picks "$(run_worker "$WORKER" 99)" | wc -w) picks"
fi
board drained
: > "$WORK/mut.log"
RES3="$(KIPI_LINEAR_API_URL="$URL" KIPI_LINEAR_API_KEY=fixture python3 - "$REPO_SCRIPTS" "$WORK" <<'PY'
import importlib.util, json, sys, datetime
scripts, work = sys.argv[1], sys.argv[2]
sys.path.insert(0, work)
from boards import rank
spec = importlib.util.spec_from_file_location("ls", scripts + "/linear-sync.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)
nodes = json.load(open(work + "/board.json"))
today = datetime.date.today().isoformat()
plan = ls.icebox_plan(nodes, 35, today, rank)
ls.icebox_apply(plan, today, "team-fixture")
print(json.dumps([i["identifier"] for i in plan["refill"]]))
PY
)"
python3 - "$WORK" "$RES3" <<'PY' && ok "the refill removes icebox from exactly those 5 and clears their stamp" || bad "the refill writes" "$RES3"
import json, sys
sys.path.insert(0, sys.argv[1])
from boards import rank
work, refill = sys.argv[1], json.loads(sys.argv[2])
nodes = [n for n in json.load(open(work + "/board.json")) if "icebox" in [l["name"] for l in n["labels"]["nodes"]]]
nodes.sort(key=rank)
assert refill == [i["identifier"] for i in nodes[:5]] and len(refill) == 5, refill
log = [json.loads(l) for l in open(work + "/mut.log")]
assert sorted(l["vars"]["id"] for l in log if l["op"] == "remove") == sorted(refill)
assert all(l["vars"]["input"]["dueDate"] is None for l in log if l["op"] == "update")
PY

# --- 5. past 30 days: icebox hands to parked, which chief E2 closes ----------
board expired
: > "$WORK/mut.log"
RES4="$(KIPI_LINEAR_API_URL="$URL" KIPI_LINEAR_API_KEY=fixture python3 - "$REPO_SCRIPTS" "$WORK" <<'PY'
import importlib.util, json, sys, datetime
scripts, work = sys.argv[1], sys.argv[2]
sys.path.insert(0, work)
from boards import rank
spec = importlib.util.spec_from_file_location("ls", scripts + "/linear-sync.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)
nodes = json.load(open(work + "/board.json"))
today = datetime.date.today().isoformat()
plan = ls.icebox_plan(nodes, 35, today, rank)
ls.icebox_apply(plan, today, "team-fixture")
print(json.dumps({"expire": [i["identifier"] for i in plan["expire"]], "view": [i["identifier"] for i in plan["view"]]}))
PY
)"
python3 - "$WORK" "$RES4" <<'PY' && ok "an icebox ticket past 30 days gets parked (E2's label) and leaves icebox, and is not worked" || bad "icebox expiry hands to parked" "$RES4"
import json, sys
work, r = sys.argv[1], json.loads(sys.argv[2])
assert r["expire"] == ["ASK-11"] and "ASK-11" not in r["view"], r
log = [json.loads(l) for l in open(work + "/mut.log")]
assert {"op": "add", "vars": {"id": "ASK-11", "labelId": "L-parked"}} in log
assert {"op": "remove", "vars": {"id": "ASK-11", "labelId": "L-icebox"}} in log
PY

# --- 6. the label pass: --icebox-only writes, starts no work ----------------
# PR #1018 codex P1: the dry pick and converge --issue never write the labels, so
# the dispatcher runs this pass. It must write and must not start an issue.
board full
: > "$WORK/mut.log"
OUT6="$(env KIPI_SKEL="$ROOT" KIPI_STATE_DIR="$WORK/state" KIPI_LINEAR_API_URL="$URL" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" KIPI_NOTIFY="/usr/bin/true" \
    bash "$WORKER" --icebox-only 2>&1)"
NADD="$(python3 -c 'import json,sys; print(sum(1 for l in open(sys.argv[1]) if json.loads(l)["op"]=="add" and json.loads(l)["vars"]["labelId"]=="L-icebox"))' "$WORK/mut.log")"
if [ "$NADD" = "100" ] && ! printf '%s' "$OUT6" | grep -q 'would work\|starting\|claim'; then
  ok "--icebox-only labels 100 overflow tickets in one tick and starts no issue"
else
  bad "--icebox-only labels the overflow and starts nothing" "icebox adds=$NADD
     $(printf '%s\n' "$OUT6" | tail -4 | cut -c1-200)"
fi

# --- 7. producer and consumer agree: the dispatcher greps what the worker says -
DISPATCH="$(git -C "$REPO_SCRIPTS" rev-parse --show-toplevel 2>/dev/null)/kipi-dispatch.sh"
board full
DRYOUT="$(run_worker "$WORKER" 999)"
PAT="$(grep -o "grep -q 'worker: ready cap: '" "$DISPATCH" | sed "s/grep -q '//;s/'$//")"
if [ -n "$PAT" ] && printf '%s' "$DRYOUT" | grep -qF "$PAT" \
   && grep -q 'kipi work \$WORK_ARGS --icebox-only' "$DISPATCH"; then
  ok "the dispatcher runs --icebox-only exactly when the dry pick prints the cap line"
else
  # THE EVIDENCE RIDES ON THE FAIL LINE (ASK-6627). This assertion went red once
  # in validate (PR #1202 attempt 1, 2026-12-15) and green on a rerun of the same
  # sha, and the log kept only the FAIL line: the detail line below it is not
  # printed by capability-gate, so the dry output that would name the cause was
  # lost. Each leg is named, and the head of the dry output and its size are on
  # the one line the gate keeps.
  _cap_seen=no; printf '%s' "$DRYOUT" | grep -qF "$PAT" && _cap_seen=yes
  _icebox_wired=no; grep -q 'kipi work \$WORK_ARGS --icebox-only' "$DISPATCH" && _icebox_wired=yes
  bad "the dispatcher is wired to the worker's cap line [pat-found=$([ -n "$PAT" ] && echo yes || echo no) cap-line-in-dry-output=$_cap_seen icebox-only-wired=$_icebox_wired dry-bytes=${#DRYOUT} dry-head=$(printf '%s\n' "$DRYOUT" | head -12 | cut -c1-160 | tr '\n' '|')]" "pattern [$PAT] in $DISPATCH"
fi

# --- 8. tickets the loop skips take no slot ----------------------------------
# PR #1018 codex P2: 3 capped tickets in the top of the view would leave 32
# workable picks while ticket 36 waits outside it.
held_holds() {  # held_holds <worker>
  board full
  mkdir -p "$WORK/state"
  python3 - "$WORK" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
from boards import rank
nodes = sorted(json.load(open(sys.argv[1] + "/board.json")), key=rank)
json.dump({n["identifier"]: {"count": 3} for n in nodes[:3]}, open(sys.argv[1] + "/state/linear-worker-attempts.json", "w"))
open(sys.argv[1] + "/capped.txt", "w").write(" ".join(n["identifier"] for n in nodes[:3]))
PY
  local got n
  got="$(picks "$(run_worker "$1" 999)")"; n="$(printf '%s' "$got" | wc -w | tr -d ' ')"
  python3 -c 'import os,sys; os.path.exists(sys.argv[1]) and os.unlink(sys.argv[1])' "$WORK/state/linear-worker-attempts.json"
  [ "$n" = "35" ] && ! printf '%s' "$got" | grep -qE "(^| )($(sed 's/ /|/g' "$WORK/capped.txt")) "
}
if held_holds "$WORKER"; then
  ok "3 capped tickets take no slot: the run still has 35 workable picks"
else
  bad "capped tickets take no slot" "fewer than 35 workable picks"
fi

# --- 8b. the report sees the whole queue; a due date is never overwritten ------
# PR #1018 review round 2: --ready-json feeds the daily tickets-left count, and a
# ticket with its own due date is a deadline the morning brief reads.
board full
JSON7="$(env KIPI_SKEL="$ROOT" KIPI_STATE_DIR="$WORK/state" KIPI_LINEAR_API_URL="$URL" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" KIPI_NOTIFY="/usr/bin/true" \
    bash "$WORKER" --ready-json 2>/dev/null)"
NREADY="$(printf '%s' "$JSON7" | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["ready"]))' 2>/dev/null)"
[ "$NREADY" = "215" ] \
  && ok "--ready-json (the daily report) still counts all 215 tickets left" \
  || bad "--ready-json counts the whole queue" "ready=$NREADY"
RES8="$(python3 - "$REPO_SCRIPTS" "$WORK" <<'PY'
import importlib.util, json, sys, datetime
scripts, work = sys.argv[1], sys.argv[2]
sys.path.insert(0, work)
from boards import rank
spec = importlib.util.spec_from_file_location("ls", scripts + "/linear-sync.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)
nodes = json.load(open(work + "/board.json"))
worst = max(nodes, key=rank)     # the last in order: the first to be parked
worst["dueDate"] = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
plan = ls.icebox_plan(nodes, 35, datetime.date.today().isoformat(), rank)
print(json.dumps({"id": worst["identifier"], "parked": [i["identifier"] for i in plan["park"]],
                  "view": [i["identifier"] for i in plan["view"]], "n": len(plan["park"])}))
PY
)"
python3 -c 'import json,sys; r=json.loads(sys.argv[1]); assert r["id"] in r["view"] and r["id"] not in r["parked"] and r["n"]==180, r' "$RES8" \
  && ok "a ticket with its own due date stays in view and is never parked" \
  || bad "a due-dated ticket is never parked" "$RES8"

# --- 9. NEGATIVE SELF-TEST: each mutant must turn its own check red ----------
MUT="$WORK/mutant-scripts"
mkdir -p "$MUT"
(cd "$REPO_SCRIPTS" && tar --exclude=./test --exclude=./__pycache__ -cf - .) | tar -xf - -C "$MUT"
if grep -q 'refill = waiting\[:max(0, room - len(keep))\]' "$MUT/linear-sync.py"; then
  sed -i.bak 's/refill = waiting\[:max(0, room - len(keep))\]/refill = []/' "$MUT/linear-sync.py"
  if refill_holds "$MUT/linear-worker.sh"; then
    bad "mutant (refill dropped) is caught" "the refill assertion stayed green on a worker that never refills"
  else
    ok "mutant (refill dropped): the queue stays at 30 and the refill assertion goes red"
  fi
else
  bad "mutant (refill dropped) is caught" "the refill line was not found to mutate; update this test with the code"
fi
if grep -q 'pick_order_key, _held)' "$MUT/linear-worker.sh"; then
  sed -i.bak 's/pick_order_key, _held)/pick_order_key)/' "$MUT/linear-worker.sh"
  if held_holds "$MUT/linear-worker.sh"; then
    bad "mutant (held tickets counted) is caught" "the held assertion stayed green"
  else
    ok "mutant (held tickets counted against the cap): the held assertion goes red"
  fi
else
  bad "mutant (held tickets counted) is caught" "the held call was not found to mutate; update this test with the code"
fi

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" = "0" ]
