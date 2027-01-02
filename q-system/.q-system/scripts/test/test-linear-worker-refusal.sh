#!/usr/bin/env bash
# A blocked:capability refusal must STOP re-dispatch (ASK-2199).
#
# WHY A SECOND REFUSAL SUITE, next to test-worker-refusal.sh
# ----------------------------------------------------------
# That suite proves the worker REACHES the label call. It cannot prove the label
# LANDS, because its fixture Linear answers every non-teams query with the board
# list -- so `linear-sync.py label` reads no `issue` key, exits BLOCK: no issue,
# and the worker takes its own failure branch. That branch is inside the pass
# set there:
#
#   grep -q "label ASK-802 blocked:capability\
#            |ASK-802 labelled blocked:capability\
#            |ASK-802 REFUSED but the blocked:capability"   <-- the failure text
#
# So the single state this whole protocol exists to prevent -- the label did not
# apply, the issue returns as the top pick -- reads GREEN over there, and has
# since the assertion was written. ASK-1168 is what that costs: four dispatches
# on 2026-08-30 (19:42, 20:07, 20:28, 20:38) on a spec that was correct.
#
# WHAT THIS SUITE PROVES INSTEAD
# ------------------------------
# 1. the refusal ISSUES the label mutation: an `issueUpdate` really reaches
#    Linear, carrying the blocked:capability label id, and the run says so
# 2. the mutation is a UNION, so owner:sana survives -- stripping it drops the
#    issue out of the queue for the wrong reason and makes it un-findable
# 3. the picker then SKIPS that issue: it is not dispatched on the next pass
# 4. THE NEGATIVE, in the same pass: an issue with NO sentinel is still picked
#    up. This is how a refusal branch that exits too early would show, and it is
#    the control that keeps case 3 from passing on a worker that picks nothing
#
# The fixture Linear here is a RECORDING ROUTER, not a stub that swallows: every
# GraphQL operation is written to ops.jsonl and the assertions read that file.
# "The worker said it labelled it" is the claim under test; what Linear was
# actually asked to do is the answer.
set -uo pipefail
# Three parts keep each run below 60 s: on 2026-12-26, PR 1788 was red with
# every check ok, cut off at 60.0 s; earlier runs took 42.9, 48.2 and 49.5 s.
# Case bodies are not indented on purpose, to keep this split small. WANT makes
# a case that no part runs fail the count; a new case raises WANT of its part.
PART="${1:-refusal}"
case "$PART" in
  refusal) WANT=16 ;;
  cut) WANT=12 ;;
  join) WANT=8 ;;
  *) printf 'unknown part %s; expected refusal, cut or join\n' "$PART" >&2; exit 2 ;;
esac
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud;
# without it the build and review route (RULE-2026-12-19-ROUTE, ASK-7393) would send
# the run to fleet-run.sh and Bedrock. model_route.py reads this.
export KIPI_ROUTE_SEAT=claude
# NOT A BILLING TEST (ASK-4311). This suite stubs `claude` on PATH and tests its
# own subject, so its runs take the plan path: KIPI_FLEET_API_KEYS=0 makes the
# worker, the reviewer and the dispatcher call `env -u ANTHROPIC_API_KEY claude`
# exactly as before the fleet door. The door has its own suites
# (test_fleet_api_credit.py, test-dispatch-api-key-gate.sh, test-worker-usage-brake.sh).
export KIPI_FLEET_API_KEYS=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for part in cut join; do
  # A missing or wrong runner must not silently drop this part's checks.
  grep -Fqx 'exec bash "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/test-linear-worker-refusal.sh" '"$part" \
    <<< "$(tail -n 1 "$SCRIPT_DIR/test-linear-worker-refusal-$part.sh" 2>/dev/null)" || {
    printf '  FAIL no file starts the part %s\n' "$part"
    exit 1
  }
done
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
# The free disk of this Mac decides nothing here (ASK-7562): the worker reads a floor of 0.
printf '{"refuse_worktree_below_gb": 0}' > "$WORK/reaper.json"
export KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json"
trap 'kill "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT

OPS="$WORK/ops.jsonl"
: > "$OPS"

# --- fixture Linear: a real router over the four operations cmd_label uses ---
# BOARD_FILE is re-read on every request, so a second run can serve a DIFFERENT
# board (ASK-810 now carrying the label) without restarting the server. That is
# what makes case 3 a test of the PICKER rather than of a fresh fixture.
cat > "$WORK/fixture-server.py" <<'PY'
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer

OPS = os.environ["OPS_FILE"]
BOARD_FILE = os.environ["BOARD_FILE"]

# The team's label catalogue. blocked:capability and needs-scope already exist
# here on purpose: they have existed on team ASK since 2026-07-30 (a3e6f4bf), so
# a fixture that forced cmd_label down its create-the-label branch would be
# testing a path production never takes.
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
        q = payload.get("query", "")
        v = payload.get("variables", {}) or {}

        if "teams(" in q:
            record("teams", q, v)
            data = {"teams": {"nodes": [{"id": "t"}]}}

        elif "issueUpdate" in q:
            # THE OPERATION UNDER TEST. Recorded with its full variables so the
            # assertions can read WHICH label ids were sent, not merely that
            # something was mutated.
            record("issueUpdate", q, v)
            data = {"issueUpdate": {"success": not os.path.exists(BOARD_FILE + ".refuse"),
                                    "issue": {"id": v.get("id"), "identifier": v.get("id")}}}

        elif "issueLabelCreate" in q:
            record("issueLabelCreate", q, v)
            data = {"issueLabelCreate": {"success": True,
                                         "issueLabel": {"id": "lid-invented",
                                                        "name": v["input"]["name"]}}}

        elif "commentCreate" in q:
            record("commentCreate", q, v)
            data = {"commentCreate": {"success": True, "comment": {"id": "c1"}}}

        elif "labels(first:" in q and "team(" in q:
            record("teamLabels", q, v)
            data = {"team": {"labels": {"nodes": [{"id": i, "name": n}
                                                  for n, i in TEAM_LABELS.items()]}}}

        elif q.strip().startswith("query($id:String!)") and "issue(id:" in q:
            # ISSUE_LABELS: the read half of cmd_label's read-modify-write.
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
            # cmd_progress reads the issue before commenting.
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

BOARD_FILE="$WORK/board.json"

write_board() {  # write_board <json>
  printf '%s' "$1" > "$BOARD_FILE"
}

issue_json() {  # issue_json <ident> [extra-label]
  local ident="$1" extra="${2:-}" labels='{"name":"owner:sana"}'
  [ -n "$extra" ] && labels="$labels,{\"name\":\"$extra\"}"
  printf '{"id":"%s","identifier":"%s","title":"fixture %s",' "$ident" "$ident" "$ident"
  printf '"description":"## Definition of Ready\\nOutcome: x",'
  printf '"state":{"name":"backlog","type":"backlog"},'
  printf '"project":{"name":"kipi-system"},'
  printf '"labels":{"nodes":[%s]}}' "$labels"
}

# Run 1's board: one clean capability-refusing issue.
write_board "[$(issue_json ASK-810)]"

OPS_FILE="$OPS" BOARD_FILE="$BOARD_FILE" \
  python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err")"; exit 1; }

# --- stubs ------------------------------------------------------------------
STUB="$WORK/stub"; mkdir -p "$STUB"
BLOCK_REASON="Edit(.claude/rules/**) refused by the Claude Code sensitive-path guard"
cat > "$STUB/claude" <<SH
#!/usr/bin/env bash
# ASK-810 blocks on CAPABILITY. ASK-811 does nothing at all -- it is the control
# that proves the picker still dispatches an unrefused issue.
[ ! -s "$WORK/build.sh" ] || . "$WORK/build.sh"
if grep -q 'ASK-810' <<<"\$*"; then
  printf '%s' "$BLOCK_REASON" > .sana-blocked-capability
fi
exit 0
SH
cat > "$STUB/gh" <<'SH'
#!/usr/bin/env bash
# No PR exists until a run writes pr-number (the size runs below); every call is recorded.
W="$(dirname "$(dirname "$0")")"; echo "$*" >> "$W/gh.calls"
# With a pr-branch file the PR is on that branch only: a question for another one finds nothing.
if [ -s "$W/pr-branch" ]; then B="$(cat "$W/pr-branch")"; case "$*" in
  "pr list"*headRefOid*) [ ! -s "$W/pr-list" ] || { cat "$W/pr-list"; exit 0; }
    [ ! -s "$W/pr-number" ] || printf '[{"number":%s,"headRefName":"%s","headRefOid":"%s"}]' "$(cat "$W/pr-number")" "$B" "$(cat "$W/pr-head")"; exit 0 ;;
  "pr list"*"--head $B "*) ;;
  "pr list"*"--head "*) exit 0 ;;
esac; fi
case "$*" in
  "pr close"*) cp "$W/pr-number" "$W/pr-was"; : > "$W/pr-number"; [ ! -s "$W/on-close.sh" ] || . "$W/on-close.sh" ;;
  "pr reopen"*) cp "$W/pr-was" "$W/pr-number" ;;
  "pr view"*headRefOid*) cat "$W/pr-head" 2>/dev/null ;;
  "pr list"*"--json number"*) cat "$W/pr-number" 2>/dev/null ;;
esac
exit 0
SH
chmod +x "$STUB/claude" "$STUB/gh"

# Codex refuses too, so the park really happens rather than being continued away.
# Injected for the same reason the sibling suite injects it: asserting against
# the real binary would bill a model run per case, so the branch would stay
# untested.
cat > "$WORK/fake-codex.sh" <<'SH'
#!/usr/bin/env bash
printf '%s' "codex has no credential for the target host either" > .codex-blocked-capability
exit 0
SH

# --- a real git repo for SKEL ------------------------------------------------
new_skel() {  # new_skel <parent-dir>  -> echoes the skeleton path
  local parent="$1" skel="$1/kipi-system"
  mkdir -p "$parent"
  git init --quiet --bare "$parent/origin.git" && git -C "$parent/origin.git" symbolic-ref HEAD refs/heads/main
  git init --quiet "$skel"
  git -C "$skel" config user.email t@t; git -C "$skel" config user.name t
  : > "$skel/seed"; git -C "$skel" add seed; git -C "$skel" commit --quiet -m seed
  git -C "$skel" remote add origin "$parent/origin.git"
  git -C "$skel" push --quiet -u origin HEAD:main 2>/dev/null
  printf '%s' "$skel"
}

run_worker() {  # run_worker <skel> <state-dir> <out-file> [limit]
  PATH="$STUB:$PATH" \
    KIPI_SKEL="$1" KIPI_STATE_DIR="$2" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="${REVIEWER:-/usr/bin/true}" KIPI_DOR_DRAFTER="$STUB/drafter" \
    KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" \
    KIPI_NOTIFY="/usr/bin/true" \
    bash "$WORKER" --apply --limit "${4:-1}" > "$3" 2>&1
}

echo "== blocked:capability stops re-dispatch (worker under test: $WORKER)"

# ============================================================================
# RUN 1 -- the refusal issues the label mutation
# ============================================================================
run_refusal() {
SKEL1="$(new_skel "$WORK/run1")"
STATE1="$WORK/state1"
run_worker "$SKEL1" "$STATE1" "$WORK/run1.out"
OUT1="$(cat "$WORK/run1.out")
$(cat "$STATE1/linear-worker.log" 2>/dev/null)"

# 1a. POSITIVE SELF-TEST FIRST. Everything below reads the ops log; a run that
# never dispatched ASK-810 leaves an ops log that fails every assertion for a
# reason that has nothing to do with the label.
if grep -q "ASK-810 BLOCKED on a missing capability" <<<"$OUT1"; then
  ok "self-test: the run really entered the capability-refusal path for ASK-810"
else
  bad "self-test: the run entered the capability-refusal path" \
      "no BLOCKED line for ASK-810 -- every assertion below is vacuous. Output: $(tr '\n' '|' <<<"$OUT1" | cut -c1-600)"
fi

# 1b. THE ASSERTION THIS ISSUE EXISTS FOR. Not "the worker tried to label it" --
# an issueUpdate really reached Linear for ASK-810.
UPDATES="$(grep '"op": "issueUpdate"' "$OPS" 2>/dev/null)"
if grep -q 'ASK-810' <<<"$UPDATES"; then
  ok "the refusal ISSUES an issueUpdate mutation against ASK-810"
else
  bad "the refusal issues an issueUpdate mutation against ASK-810" \
      "THE DEFECT: no issueUpdate reached Linear, so the label never landed and the picker hands the issue back. Ops: '$(tr '\n' '|' < "$OPS" | cut -c1-600)'"
fi

# 1c. ...carrying the blocked:capability label id. An issueUpdate that mutated
# something else entirely would satisfy 1b.
if grep 'ASK-810' <<<"$UPDATES" | grep -q 'lid-blocked-capability'; then
  ok "the mutation carries the blocked:capability label id"
else
  bad "the mutation carries the blocked:capability label id" \
      "issueUpdate was issued without lid-blocked-capability: '$UPDATES'"
fi

# 1d. UNION, NOT REPLACE. Linear's issueUpdate takes labelIds as the COMPLETE
# set, so a mutation that sent only the new id would strip owner:sana -- and an
# issue with no owner label is out of the queue for the wrong reason and
# un-findable. The read-modify-write in cmd_label is what this pins.
if grep 'ASK-810' <<<"$UPDATES" | grep -q 'lid-owner-sana'; then
  ok "the mutation is a UNION: owner:sana survives the label write"
else
  bad "the mutation is a union" \
      "owner:sana is missing from labelIds -- the write replaced the label set instead of adding to it: '$UPDATES'"
fi

# 1e. ...and the run REPORTS the landing, not the failure branch. This is the
# exact text the sibling suite accepts as a pass; here it is a failure, because
# it is the state ASK-1168 was actually in.
if grep -q "ASK-810 labelled blocked:capability" <<<"$OUT1"; then
  ok "the run reports the label as applied"
elif grep -q "ASK-810 REFUSED but the blocked:capability label did NOT apply" <<<"$OUT1"; then
  bad "the run reports the label as applied" \
      "THE DEFECT: the worker took its own did-NOT-apply branch. It says so honestly and the issue still returns as the top pick next run."
else
  bad "the run reports the label as applied" "neither the applied nor the did-NOT-apply line is present"
fi

# 1f. NEGATIVE SELF-TEST for 1b-1d. All three grep a file that may be empty or
# absent; prove the greps can miss by running them against nothing.
if grep -q 'lid-blocked-capability' <<<"" 2>/dev/null; then
  bad "negative self-test (ops log)" "an empty ops log satisfied the mutation assertion -- the check is inert"
else
  ok "negative self-test: the mutation assertions reject an empty ops log"
fi

# ============================================================================
# RUN 2 -- the picker skips the labelled issue, AND still picks a clean one
# ============================================================================
# A SECOND SKELETON AND STATE DIR, not a re-run of the first: run 1 left
# sana/ask-810 checked out in its own worktree and git refuses to check one
# branch out twice. The BASENAME stays kipi-system -- the worker derives the
# repo identity from the checkout's directory name and filters the board to the
# matching Linear project, so a differently-named skeleton picks nothing and
# every assertion below goes vacuous. Same name, different parent.
#
# The board now holds BOTH: ASK-810 carrying the label the run above applied,
# and ASK-811 carrying nothing. One run answers both halves, and 811 is the live
# control -- without it, "810 was not dispatched" passes on a worker that
# dispatches nothing at all.
write_board "[$(issue_json ASK-810 blocked:capability),$(issue_json ASK-811)]"

SKEL2="$(new_skel "$WORK/run2")"
STATE2="$WORK/state2"
run_worker "$SKEL2" "$STATE2" "$WORK/run2.out" 2
OUT2="$(cat "$WORK/run2.out")
$(cat "$STATE2/linear-worker.log" 2>/dev/null)"

# 2a. THE NEGATIVE CASE, ASSERTED FIRST because it is the control. A refusal
# branch that exits too early stalls the whole queue, and that failure is
# invisible if the only assertion is an absence.
if grep -q "start ASK-811" <<<"$OUT2"; then
  ok "an issue with no refusal label is STILL dispatched (the queue is not stalled)"
else
  bad "an issue with no refusal label is still dispatched" \
      "THE DEFECT: ASK-811 carries no refusal label and was never dispatched -- the refusal path is stopping legitimate work. Output: $(tr '\n' '|' <<<"$OUT2" | cut -c1-600)"
fi

# 2b. AND THE EXCLUSION. ready() drops blocked:capability, so the labelled issue
# is never handed back.
if grep -q "start ASK-810" <<<"$OUT2"; then
  bad "a blocked:capability issue is NOT dispatched again" \
      "THE DEFECT: the picker handed back an issue carrying blocked:capability -- this is ASK-1168's third dispatch"
else
  ok "a blocked:capability issue is NOT dispatched again (ready() excludes it)"
fi

# 2c. ...and no Sana session was spent on it. The dispatch line is the loop's
# own report; the agent stub writing a sentinel into the tree is the machine
# fact underneath it. A worker that skipped the say line but ran the agent
# anyway would satisfy 2b and still burn the budget.
if find "$STATE2" -name '.sana-blocked-capability' 2>/dev/null | grep -q .; then
  bad "no agent run is spent on a blocked:capability issue" \
      "a sentinel was written under $STATE2 -- the agent ran on the parked issue"
else
  ok "no agent run is spent on a blocked:capability issue (no sentinel was written)"
fi

}

# ============================================================================
# RUNS 3 to 7 -- a change built over 300 lines is cut, not opened or left (ASK-4617)
# ============================================================================
printf '#!/bin/sh\necho "$*" >> "%s/drafter.calls"\n' "$WORK" > "$STUB/drafter"
cat > "$STUB/door" <<SH
#!/bin/sh
python3 "$REPO_SCRIPTS/review-rounds.py" refuse --dir "\$KIPI_STATE_DIR/pr-reviews" --slug "" --pr "\$1" \
  --head "\$(cat "$WORK/pr-head")" --reason "too big: 400 changed lines, the limit is 300 (tests count)" --next-actor "agent sana"
exit 14
SH
chmod +x "$STUB/drafter" "$STUB/door"
size_run() {  # size_run <run> <issue> <build script>: one worker run, OUT3 is all it said
  : > "$OPS"; : > "$WORK/gh.calls"; : > "$WORK/drafter.calls"
  write_board "[$(issue_json "$2")]"; printf '%s\n' "$3" > "$WORK/build.sh"
  run_worker "$WORK/$1/kipi-system" "$WORK/$1/state" "$WORK/$1/out"
  OUT3="$(cat "$WORK/$1/out")"
}
BIG='seq 400 > big.txt; mkdir -p data; (echo "["; seq 899 | sed "s/$/,/"; echo 900; echo "]") > data/rows.json; git add big.txt data; git commit -qm "big build"; git rev-parse HEAD > "'"$WORK"'/pr-head"'
is_cut() {  # is_cut <run> <issue>: label, note, drafter, and main's tree on top of the kept commits
  local o="$WORK/$1/origin.git" b sha; b="${3:-sana/$(tr 'A-Z' 'a-z' <<<"$2")}"; sha="$(cat "$WORK/pr-head")"
  grep '"op": "issueUpdate"' "$OPS" | grep "$2" | grep -q lid-needs-scope || { WHY="no needs-scope label"; return 1; }
  grep commentCreate "$OPS" | grep 'Refused as unexecutable' | grep "$sha" | grep '400 changed lines' \
    | grep -q 'big.txt (400)' || { WHY="the note lacks the sha, the count or the largest file"; return 1; }
  ! grep commentCreate "$OPS" | grep -q 'rows.json (' || { WHY="the note names a data file the limit does not count"; return 1; }
  grep -q -- "--issue $2 .*--apply" "$WORK/drafter.calls" || { WHY="the drafter was not started"; return 1; }
  git -C "$o" merge-base --is-ancestor "$sha" "$b" || { WHY="the commits left the branch"; return 1; }
  git -C "$o" diff --quiet main "$b" || { WHY="the branch still holds the big change"; return 1; }
  [ "$(python3 "$REPO_SCRIPTS/attempts-ledger.py" "$WORK/$1/state/linear-worker-attempts.json" get "$2" count 0)" = 0 ] \
    || { WHY="an attempt was charged"; return 1; }
}
check() { WHY=""; if "${@:2}"; then ok "$1"; else bad "$1" "$WHY $(tr '\n' '|' <<<"$OUT3" | tail -c 900)"; fi; }
said() { grep -q "$1" "$WORK/gh.calls"; }
unsaid() { ! said "$1"; }
# A PR refused in an earlier run is cut by the next one, with no build.
refused_pr() {  # refused_pr <run> <branch> <pr>: an open PR with 400 lines and a refusal at its head
  ( cd "$(new_skel "$WORK/$1")" && git checkout -qb "$2" && eval "$BIG" && git push -q origin "$2" && git checkout -q main )
  echo "$3" > "$WORK/pr-number"; echo "$2" > "$WORK/pr-branch"; KIPI_STATE_DIR="$WORK/$1/state" "$STUB/door" "$3"
}

run_cut() {
new_skel "$WORK/run3" >/dev/null
size_run run3 ASK-812 "$BIG"
check "a built change of 400 lines is cut before it has a PR" is_cut run3 ASK-812
check "no PR is opened for it" unsaid "pr create"
# The tree may be gone by the time the parts are written: the reaper takes it.
git -C "$WORK/run3/kipi-system" worktree remove --force "$WORK/run3/state/worktrees/ask-812"
size_run run3 ASK-812 '[ ! -e big.txt ] && seq 9 > part.txt; git add -A; git commit -qm "part one"'
check "the next run starts from main's tree and its part gets a PR" said "pr create"
check "the part is pushed on top, without force" git -C "$WORK/run3/origin.git" cat-file -e sana/ask-812:part.txt

new_skel "$WORK/run4" >/dev/null
REVIEWER="$STUB/door" size_run run4 ASK-813 "$BIG; echo 77 > $WORK/pr-number"
check "a PR the review door refuses as too big is cut in the same run" is_cut run4 ASK-813
check "its PR is closed" said "pr close 77"
size_run run4 ASK-813 '[ ! -e big.txt ] && seq 9 > part.txt; git add -A; git commit -qm "part one"'
check "a kept worktree moves to main's tree too, and the part is pushed" \
  git -C "$WORK/run4/origin.git" cat-file -e sana/ask-813:part.txt

refused_pr run5 sana/ask-814 78
size_run run5 ASK-814 "echo built > $WORK/built"
check "a PR refused earlier is cut by the next run" is_cut run5 ASK-814
check "without another build" test ! -e "$WORK/built"

# Chief PR 1054 and consulting PR 1215: refused as too big on sana/<id>-<suffix>. The worker asked for
# sana/<id>, found no PR and would build again beside it; the ladder waited 35 runs for "agent sana".
# Its three attempts are spent: that cap waited for the ladder, and the ladder waited for this cut.
refused_pr run13 sana/ask-823-shown-per-bot 83
printf '[{"number":83,"headRefName":"sana/ask-823-shown-per-bot","headRefOid":"%s"},{"number":84,"headRefName":"sana/ask-823","headRefOid":"1"}]' \
  "$(cat "$WORK/pr-head")" > "$WORK/pr-list"
check "a PR on sana/<id> keeps its ticket: the too big one beside it is not named" sh -c '[ -z "$(PATH="$1:$PATH" KIPI_STATE_DIR="$2" CAP_LADDER_STATE="$2/none.json" \
  python3 "$3" finish-branch --issue ASK-823 --slug "")" ]' _ "$STUB" "$WORK/run13/state" "$REPO_SCRIPTS/cap_states.py"
: > "$WORK/pr-list"
for _ in 1 2 3; do python3 "$REPO_SCRIPTS/attempts-ledger.py" "$WORK/run13/state/linear-worker-attempts.json" bump-attempt ASK-823 "no PR" >/dev/null; done
size_run run13 ASK-823 "echo built > $WORK/built"
check "a PR refused on a branch with a suffix is cut there" is_cut run13 ASK-823 sana/ask-823-shown-per-bot
check "that PR is closed, and nothing is built beside it" sh -c 'grep -q "pr close 83" "$1" && [ ! -e "$2" ]' _ "$WORK/gh.calls" "$WORK/built"
}

run_join() {
# No join on the branch, no cut (PR #1781 round 1, major): the PR was closed and the ticket went to
# the drafter while the branch still held the big change.
refused_pr run8 sana/ask-817 80
printf '#!/bin/sh\nexit 1\n' > "$WORK/run8/origin.git/hooks/pre-receive"; chmod +x "$WORK/run8/origin.git/hooks/pre-receive"
size_run run8 ASK-817 ':'
check "a join that cannot be pushed: the PR is opened again" said "pr reopen 80"
# The failed cut was read as "not too big", so the same run asked for a review and cut once more.
check "it is closed and opened again one time in that run" \
  sh -c '[ "$(grep -c "pr close 80" "$1")" = 1 ] && [ "$(grep -c "pr reopen 80" "$1")" = 1 ]' _ "$WORK/gh.calls"
check "no drafter is started and nothing says the cut is finished" \
  sh -c '! grep -q "cut finished" "$1" && [ ! -s "$2" ] && ! grep -q "Refused as unexecutable" "$3"' _ "$WORK/run8/out" "$WORK/drafter.calls" "$OPS"
printf '#!/bin/sh\nexit 0\n' > "$WORK/run8/origin.git/hooks/pre-receive"
size_run run8 ASK-817 ':'
check "the next run cuts it" is_cut run8 ASK-817

# A cut that failed with no PR held nothing, so the run may not say so (PR 1791, second seat).
new_skel "$WORK/run10" >/dev/null; : > "$WORK/pr-number"
printf '#!/bin/sh\nexit 1\n' > "$WORK/run10/origin.git/hooks/pre-receive"; chmod +x "$WORK/run10/origin.git/hooks/pre-receive"
size_run run10 ASK-819 "$BIG"
check "self-test: this run reached a cut that failed" grep -q "could not push the cut join" "$WORK/run10/out"
check "a failed cut is counted and not reported as held" \
  sh -c 'grep -q "run-result ASK-819 .*pr=cut-failed" "$1" && ! grep -q "ASK-819.*held at" "$1" && [ "$2" = 1 ]' _ "$WORK/run10/out" \
  "$(python3 "$REPO_SCRIPTS/attempts-ledger.py" "$WORK/run10/state/linear-worker-attempts.json" get ASK-819 count 0)"

# Linear refuses the label: the run may not say the ticket is held, on neither road to it.
touch "$BOARD_FILE.refuse"
for road in "run11 ASK-821 $BIG" "run12 ASK-822 echo why > .sana-needs-scope"; do
  read -r r i b <<<"$road"; new_skel "$WORK/$r" >/dev/null; : > "$WORK/pr-number"
  size_run "$r" "$i" "$b"
  check "$i, label refused: reported as unlabelled, not as held" sh -c 'grep -q "run-result $2 .*pr=refused-scope-unlabelled" "$1" \
    && grep -q "$2 is NOT done and is NOT held" "$1" && ! grep -q "$2.*: held at" "$1" && grep -q "did not apply" "$3"' _ "$WORK/$r/out" "$i" "$OPS"
done
rm "$BOARD_FILE.refuse"
}

run_open_pr() {
# Two workers at one PR: the push has one winner, the other says nothing twice.
refused_pr run9 sana/ask-818 81
cat > "$WORK/on-close.sh" <<'SH'
O="$W/run9/origin.git"; B=sana/ask-818
git -C "$O" update-ref "refs/heads/$B" "$(git -C "$O" -c user.name=t -c user.email=t@t commit-tree 'main^{tree}' -p "$B" -p main \
  -m "Start again from main, the change was too big for one PR (ASK-818)")"
SH
size_run run9 ASK-818 ':'
: > "$WORK/on-close.sh"
check "self-test: this run reached the close" said "pr close 81"
check "a PR another worker cut meanwhile stays closed" unsaid "pr reopen"
check "and gets no second note and no second drafter" \
  sh -c '[ ! -s "$1" ] && ! grep -q "Refused as unexecutable" "$2"' _ "$WORK/drafter.calls" "$OPS"

# An approved PR is never closed by a second read that was refused.
refused_pr run7 sana/ask-816 79
printf '{"verdict":"APPROVE","head_sha":"%s"}' "$(cat "$WORK/pr-head")" > "$WORK/run7/state/pr-reviews/pr-79.verdict.json"
size_run run7 ASK-816 ':'
check "self-test: the run read the approval" grep -q "verdict is 'APPROVE'" "$WORK/run7/out"
check "an approved PR with a refused second read stays open" unsaid "pr close"

new_skel "$WORK/run6" >/dev/null; : > "$WORK/pr-number"
size_run run6 ASK-815 'seq 9 > small.txt; git add small.txt; git commit -qm small'
check "control: a small change gets its PR" said "pr create"
check "control: a small change is not cut" test ! -s "$WORK/drafter.calls"
}

case "$PART" in
  refusal) run_refusal; run_open_pr ;;
  cut) run_cut ;;
  join) run_join ;;
esac

echo
echo "  $PASS passed, $FAIL failed"
N=$((PASS + FAIL))
if [ "$N" -ne "$WANT" ]; then
  printf '  FAIL part %s ran %s checks, it must run %s\n' "$PART" "$N" "$WANT"
  exit 1
fi
[ "$FAIL" -eq 0 ]
