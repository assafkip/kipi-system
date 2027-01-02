#!/usr/bin/env bash
# A verified no-op is a correct outcome, not a failed attempt (ASK-7448).
#
# THE SCAR, measured 2026-12-19: ASK-7377 was dispatched 5 times on Ergo, 23
# minutes apart. Runs 1 to 3 each ended "Verified ASK-7377 without a code change
# ... The branch has no diff". The worker had no exit for that answer, so each run
# was pr=none -> bump_attempt -> converge STOP exit-7 -> requeue, and run 5
# fabricated an RCA doc (PR #1292) only so a diff could exist.
#
# WHAT THIS SUITE PROVES
# ----------------------
# 1. the stub agent writes .sana-already-done and leaves NO diff: the worker posts
#    the evidence as a Linear comment, moves the issue to the team's completed
#    state, sets the already_done_no_pr ledger flag, and charges NO attempt
# 2. the sentinel is consumed, so the reused worktree is not left dirty
# 3. THE NEGATIVE: the agent writes .sana-already-done AND commits a change. The
#    diff wins: no Done move, the normal no-PR path charges its attempt, and the
#    log says the file was ignored
#
# The fixture Linear is a RECORDING ROUTER: every GraphQL operation lands in
# ops.jsonl and the assertions read what Linear was asked to do, not what the
# worker said it did.
set -uo pipefail
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud
# (RULE-2026-12-19-ROUTE, ASK-7393); model_route.py reads this.
export KIPI_ROUTE_SEAT=claude
# NOT A BILLING TEST (ASK-4311): plan path, `env -u ANTHROPIC_API_KEY claude`.
export KIPI_FLEET_API_KEYS=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"
LEDGER="$REPO_SCRIPTS/attempts-ledger.py"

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
BOARD_FILE="$WORK/board.json"

cat > "$WORK/fixture-server.py" <<'PY'
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer

OPS = os.environ["OPS_FILE"]
BOARD_FILE = os.environ["BOARD_FILE"]
TEAM_LABELS = {"owner:sana": "lid-owner-sana"}
# The completed state is NOT first by position on purpose: a picker that took
# nodes[0] would move the issue to Backlog and still "succeed".
TEAM_STATES = [
    {"id": "sid-backlog", "name": "Backlog", "type": "backlog", "position": 0},
    {"id": "sid-started", "name": "In Progress", "type": "started", "position": 2},
    {"id": "sid-done", "name": "Done", "type": "completed", "position": 3},
    {"id": "sid-canceled", "name": "Canceled", "type": "canceled", "position": 4},
]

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
            record("teams", v); data = {"teams": {"nodes": [{"id": "t"}]}}
        elif "issueUpdate" in q:
            record("issueUpdate", v)
            data = {"issueUpdate": {"success": True,
                                    "issue": {"id": v.get("id"), "identifier": v.get("id")}}}
        elif "commentCreate" in q:
            record("commentCreate", v)
            data = {"commentCreate": {"success": True, "comment": {"id": "c1"}}}
        elif "states(" in q and "team(" in q:
            record("teamStates", v)
            data = {"team": {"states": {"nodes": TEAM_STATES}}}
        elif "labels(first:" in q and "team(" in q:
            record("teamLabels", v)
            data = {"team": {"labels": {"nodes": [{"id": i, "name": n} for n, i in TEAM_LABELS.items()]}}}
        elif "issue(id:" in q:
            record("issueRead", v)
            found = [i for i in board() if i["identifier"] == v.get("id")]
            data = {"issue": (dict(found[0], team={"id": "t"}) if found else None)}
        else:
            record("issues", v)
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

issue_json() {  # issue_json <ident>
  printf '{"id":"%s","identifier":"%s","title":"fixture %s",' "$1" "$1" "$1"
  printf '"description":"## Definition of Ready\\nOutcome: x",'
  printf '"state":{"name":"Backlog","type":"backlog"},'
  printf '"project":{"name":"kipi-system"},'
  printf '"labels":{"nodes":[{"name":"owner:sana"}]}}'
}
printf '[%s]' "$(issue_json ASK-820)" > "$BOARD_FILE"

OPS_FILE="$OPS" BOARD_FILE="$BOARD_FILE" \
  python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err")"; exit 1; }

# --- stubs ------------------------------------------------------------------
STUB="$WORK/stub"; mkdir -p "$STUB"
EVIDENCE="ran: the updates job status probe -> last exit code = 0"
# Real texts (ASK-7734): the ASK-7663 closeout from PR #1406 in the held-block format,
# a prose-only claim, and the won't-fix prose exit. A learned-lesson ticket's one
# ending is a reviewed PR, so NONE of them may close it here, not even a held block
# whose test really goes red on its break (rca-lesson-held-check-two-rounds-2026-12-22).
LESSON_HELD="linear-sync.py started_hold_reason handles the 24h started window, then requeues.
held-by: test-worker-state-round-trip.sh
break-file: started.sh
break-line: STARTED_STALE_HOURS=24
break-with: STARTED_STALE_HOURS=1000000"
# The verifier's won't-fix attack: it closed a lesson ticket with no reason at all.
LESSON_WONTFIX="won't-fix: x"
LESSON_PROSE="The lesson file q-system/lessons/auto-release-stuck-started.md already covers this; nothing to build."
cat > "$STUB/claude" <<SH
#!/usr/bin/env bash
# ASK-820: recon proves the outcome holds; evidence in the file, no diff.
# ASK-821: the same file, AND a committed change. The diff must win.
if grep -q 'ASK-820' <<<"\$*"; then
  printf '%s' "\$*" > "$WORK/prompt-820.txt"
  printf '%s' "$EVIDENCE" > .sana-already-done
fi
if grep -q 'ASK-821' <<<"\$*"; then
  printf '%s' "$EVIDENCE" > .sana-already-done
  echo change > real-change.txt
  git add real-change.txt >/dev/null 2>&1
  git commit --quiet -m "ASK-821 a real change" >/dev/null 2>&1
fi
# ASK-823: the chief shape (ASK-7806). Recon proves it, evidence in the file, no
# diff. The repo tracks .sana-blocked-capability, which the dispatch clear deletes.
if grep -q 'ASK-823' <<<"\$*"; then
  printf '%s' "$EVIDENCE" > .sana-already-done
fi
# ASK-824 / 825 / 826: learned-lesson tickets (ASK-7734). 824 claims "held" in prose,
# 825 writes a real held block, 826 writes the won't-fix prose exit.
if grep -q 'ASK-824' <<<"\$*"; then
  printf '%s' "$LESSON_PROSE" > .sana-already-done
fi
if grep -q 'ASK-825' <<<"\$*"; then
  printf '%s' "$LESSON_HELD" > .sana-already-done
fi
if grep -q 'ASK-826' <<<"\$*"; then
  printf '%s' "$LESSON_WONTFIX" > .sana-already-done
fi
# ASK-827 / 828 / 829: resumed on a closed PR's head (ASK-7814). 829 also commits.
if grep -qE 'ASK-82[789]|ASK-83[01]' <<<"\$*"; then
  printf '%s' "$EVIDENCE" > .sana-already-done
fi
if grep -q 'ASK-829' <<<"\$*"; then
  echo more > more.txt; git add more.txt; git commit --quiet -m "ASK-829 more work" >/dev/null 2>&1
fi
# ASK-822: the claim with NO evidence. Not a verified no-op.
if grep -q 'ASK-822' <<<"\$*"; then
  : > .sana-already-done
fi
# ASK-832: the second part of three; the prompt must name it as this run's work.
if grep -q 'ASK-832' <<<"\$*"; then
  printf '%s' "\$*" > "$WORK/prompt-832.txt"
  printf '%s' "$EVIDENCE" > .sana-already-done
fi
exit 0
SH
cat > "$STUB/gh" <<'SH'
#!/usr/bin/env bash
# No PRs exist in this world: `pr create` is a no-op, `pr list` answers nothing.
# Run 14 sets LANDED_OID: "<merge commit> <PR head>" of the part that landed, as the real query answers.
case "$*" in *"--state merged"*mergeCommit*) [ -z "${LANDED_OID:-}" ] || echo "$LANDED_OID" ;; esac
# Runs 9 to 13 set CLOSED_HEAD: one closed PR sits at that head of the ticket's branch.
if [ -n "${CLOSED_HEAD:-}" ]; then
  case "$*" in
    *"/commits/"*) echo "$CLOSED_HEAD" ;;
    *"/branches/"*) echo "$CLOSED_BRANCH" ;;
    *"matching-refs"*) echo "refs/heads/$CLOSED_BRANCH" ;;
    *"--state closed"*) printf '[{"number":1223,"headRefOid":"%s","headRefName":"%s","state":"CLOSED","mergedAt":null}]\n' "$CLOSED_HEAD" "$CLOSED_BRANCH" ;;
  esac
fi
exit 0
SH
chmod +x "$STUB/claude" "$STUB/gh"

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

run_worker() {  # run_worker <skel> <state-dir> <out-file>
  PATH="$STUB:$PATH" \
    KIPI_SKEL="$1" KIPI_STATE_DIR="$2" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="/usr/bin/true" \
    KIPI_CODEX_RUNNER="/usr/bin/true" \
    KIPI_NOTIFY="/usr/bin/true" \
    bash "$WORKER" --apply --limit 1 > "$3" 2>&1
}

att_count() {  # att_count <state-dir> <issue>
  KIPI_NOTIFY=/usr/bin/true python3 "$LEDGER" "$1/linear-worker-attempts.json" get "$2" count 0 2>/dev/null || echo 0
}

echo "== a verified no-op exits to Done (worker under test: $WORKER)"

# ============================================================================
# RUN 1 -- .sana-already-done, no diff
# ============================================================================
SKEL1="$(new_skel "$WORK/run1")"
STATE1="$WORK/state1"
run_worker "$SKEL1" "$STATE1" "$WORK/run1.out"
OUT1="$(cat "$WORK/run1.out")
$(cat "$STATE1/linear-worker.log" 2>/dev/null)"

# Self-test first: the agent really ran on ASK-820, or every assertion is vacuous.
if grep -q "start ASK-820" <<<"$OUT1"; then
  ok "self-test: the run dispatched ASK-820"
else
  bad "self-test: the run dispatched ASK-820" "Output: $(tr '\n' '|' <<<"$OUT1" | cut -c1-800)"
fi

DONE_MOVES="$(grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-820' | grep 'sid-done')"
if [ -n "$DONE_MOVES" ]; then
  ok "the issue is moved to the team's completed state (stateId sid-done)"
else
  bad "the issue is moved to the completed state" \
      "THE DEFECT: no issueUpdate to sid-done for ASK-820. Ops: $(tr '\n' '|' < "$OPS" | cut -c1-900)"
fi

if grep '"op": "commentCreate"' "$OPS" | grep 'ASK-820' | grep 'Verified with no repo change' | grep -q 'last exit code = 0'; then
  ok "the evidence is posted as a Linear comment on the issue"
else
  bad "the evidence is posted as a comment" \
      "no commentCreate carrying the evidence text. Ops: $(tr '\n' '|' < "$OPS" | cut -c1-900)"
fi

# The comment lands BEFORE the move: a Done with no reason on it is a silent close.
FIRST_COMMENT="$(grep -n '"op": "commentCreate"' "$OPS" | grep 'last exit code' | head -1 | cut -d: -f1)"
FIRST_DONE="$(grep -n '"op": "issueUpdate"' "$OPS" | grep 'sid-done' | head -1 | cut -d: -f1)"
if [ -n "$FIRST_COMMENT" ] && [ -n "$FIRST_DONE" ] && [ "$FIRST_COMMENT" -lt "$FIRST_DONE" ]; then
  ok "the evidence comment lands before the state move"
else
  bad "the evidence comment lands before the state move" "comment line=${FIRST_COMMENT:-none} done line=${FIRST_DONE:-none}"
fi

N1="$(att_count "$STATE1" ASK-820)"
if [ "$N1" = "0" ]; then
  ok "no attempt is charged for a verified no-op (count=0)"
else
  bad "no attempt is charged for a verified no-op" "THE DEFECT: attempt count is $N1, the ASK-7377 shape"
fi

FLAG="$(KIPI_NOTIFY=/usr/bin/true python3 "$LEDGER" "$STATE1/linear-worker-attempts.json" get ASK-820 already_done_no_pr "" 2>/dev/null)"
if [ -n "$FLAG" ] && [ "$FLAG" != "None" ]; then
  ok "the already_done_no_pr ledger flag is set (converge reads it)"
else
  bad "the already_done_no_pr ledger flag is set" "flag read back as '${FLAG}'"
fi

if find "$STATE1" -name '.sana-already-done' 2>/dev/null | grep -q .; then
  bad "the sentinel is consumed" "a .sana-already-done survived under $STATE1"
else
  ok "the sentinel is consumed, the reused tree is not left dirty"
fi

# Negative self-test of the ops grep: it must be able to miss.
if grep '"op": "issueUpdate"' <<<"" | grep -q 'sid-done'; then
  bad "negative self-test" "an empty ops log satisfied the Done assertion"
else
  ok "negative self-test: the Done assertion rejects an empty ops log"
fi

# RUN 1b -- the same claim, but another branch of the ticket holds unmerged work (ASK-7747).
: > "$OPS"
SKEL1B="$(new_skel "$WORK/run1b")"
git -C "$SKEL1B" checkout --quiet -b sana/ask-820-other-half; echo half > "$SKEL1B/half.txt"
git -C "$SKEL1B" add half.txt; git -C "$SKEL1B" commit --quiet -m "the other half"; git -C "$SKEL1B" checkout --quiet -
mkdir -p "$WORK/stub1b"; printf '#!/bin/sh\ncase "$*" in *"--head sana/ask-820-other-half --state all"*) echo "[]" ;; esac\n' > "$WORK/stub1b/gh"; chmod +x "$WORK/stub1b/gh"
STUB="$WORK/stub1b:$STUB" run_worker "$SKEL1B" "$WORK/state1b" "$WORK/run1b.out"
if grep -q 'unmerged work of this ticket: sana/ask-820-other-half' "$WORK/run1b.out" && ! grep -q 'sid-done' "$OPS"; then
  ok "a ticket with an unmerged branch of its own does not go to Done"
else
  bad "a ticket with an unmerged branch of its own does not go to Done" "$(tr '\n' '|' < "$WORK/run1b.out" | tail -c 900)"
fi

# ============================================================================
# RUN 2 -- .sana-already-done AND a diff: the diff wins
# ============================================================================
: > "$OPS"
printf '[%s]' "$(issue_json ASK-821)" > "$BOARD_FILE"
SKEL2="$(new_skel "$WORK/run2")"
STATE2="$WORK/state2"
run_worker "$SKEL2" "$STATE2" "$WORK/run2.out"
OUT2="$(cat "$WORK/run2.out")
$(cat "$STATE2/linear-worker.log" 2>/dev/null)"

if grep -q "start ASK-821" <<<"$OUT2"; then
  ok "self-test: the run dispatched ASK-821"
else
  bad "self-test: the run dispatched ASK-821" "Output: $(tr '\n' '|' <<<"$OUT2" | cut -c1-800)"
fi

if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-821' | grep -q 'sid-done'; then
  bad "a run that left a diff is NOT moved to Done" "THE DEFECT: the file beat a real diff"
else
  ok "a run that left a diff is NOT moved to Done (the diff wins)"
fi

if grep -q "ASK-821.*already-done.*ignored" <<<"$OUT2"; then
  ok "the log says the .sana-already-done file was ignored because of the diff"
else
  bad "the log says the file was ignored" "Output: $(tr '\n' '|' <<<"$OUT2" | cut -c1-800)"
fi

N2="$(att_count "$STATE2" ASK-821)"
if [ "$N2" = "1" ]; then
  ok "the diff run takes the normal no-PR path and charges its attempt (count=1)"
else
  bad "the diff run charges its attempt" "count=$N2"
fi

# ============================================================================
# RUN 3 -- an EMPTY .sana-already-done is no evidence (PR #1293 review r1)
# ============================================================================
: > "$OPS"
printf '[%s]' "$(issue_json ASK-822)" > "$BOARD_FILE"
SKEL3="$(new_skel "$WORK/run3")"
STATE3="$WORK/state3"
run_worker "$SKEL3" "$STATE3" "$WORK/run3.out"
OUT3="$(cat "$WORK/run3.out")
$(cat "$STATE3/linear-worker.log" 2>/dev/null)"

if grep -q "start ASK-822" <<<"$OUT3"; then
  ok "self-test: the run dispatched ASK-822"
else
  bad "self-test: the run dispatched ASK-822" "Output: $(tr '\n' '|' <<<"$OUT3" | cut -c1-800)"
fi
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-822' | grep -q 'sid-done'; then
  bad "an empty claim is NOT moved to Done" "THE DEFECT: a claim with no evidence closed the issue"
else
  ok "an empty claim is NOT moved to Done"
fi
N3="$(att_count "$STATE3" ASK-822)"
if [ "$N3" = "1" ]; then
  ok "an empty claim takes the normal no-PR path and charges its attempt (count=1)"
else
  bad "an empty claim charges its attempt" "count=$N3"
fi

# ============================================================================
# RUN 4 -- the repo TRACKS a sentinel the dispatch clear deletes (ASK-7806)
# ============================================================================
# THE SCAR, measured 2026-12-21: chief origin/main tracks .sana-blocked-capability
# (84eb26ca, ASK-1432). The worker deletes it before every dispatch, so the tree
# shows " D .sana-blocked-capability", already_done_exit read that as a diff, and
# every no-change Chief answer was charged. ASK-7669 got through only because its
# runner hid the file with assume-unchanged by hand. The shape here is chief's:
# that file tracked on origin/main, and the main checkout carrying a human's
# uncommitted files, which the worker must leave alone.
: > "$OPS"
printf '[%s]' "$(issue_json ASK-823)" > "$BOARD_FILE"
SKEL4="$(new_skel "$WORK/run4")"
printf 'BLOCKED at the PR step. (ASK-1432 refusal text, tracked by accident)\n' > "$SKEL4/.sana-blocked-capability"
git -C "$SKEL4" add -f .sana-blocked-capability
git -C "$SKEL4" commit --quiet -m "ASK-1432: record the focus-gate block (the chief commit that tracked it)"
git -C "$SKEL4" push --quiet origin HEAD:main 2>/dev/null
echo "human draft" > "$SKEL4/notes-in-progress.md"
echo "human edit" >> "$SKEL4/seed"
STATE4="$WORK/state4"
run_worker "$SKEL4" "$STATE4" "$WORK/run4.out"
OUT4="$(cat "$WORK/run4.out")
$(cat "$STATE4/linear-worker.log" 2>/dev/null)"

if grep -q "start ASK-823" <<<"$OUT4"; then
  ok "self-test: the run dispatched ASK-823 in a repo that tracks .sana-blocked-capability"
else
  bad "self-test: the run dispatched ASK-823" "Output: $(tr '\n' '|' <<<"$OUT4" | cut -c1-800)"
fi
TREE4="$(grep -o 'start ASK-823 on [^ ]* in [^ ]*' <<<"$OUT4" | head -1 | awk '{print $NF}')"
if [ -n "$TREE4" ] && git -C "$TREE4" ls-files --error-unmatch .sana-blocked-capability >/dev/null 2>&1 \
   && [ ! -e "$TREE4/.sana-blocked-capability" ]; then
  ok "control: the tree tracks .sana-blocked-capability and the dispatch clear deleted it"
else
  bad "control: tracked sentinel deleted in the tree" "tree=${TREE4:-none}; without this the case cannot fail"
fi
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-823' | grep -q 'sid-done'; then
  ok "a deleted tracked sentinel is not a diff: the no-change answer is moved to Done"
else
  bad "a deleted tracked sentinel is not a diff" \
      "THE DEFECT: $(grep -o 'ASK-823[^|]*the diff wins' <<<"$OUT4" | head -1)"
fi
N4="$(att_count "$STATE4" ASK-823)"
if [ "$N4" = "0" ]; then
  ok "and no attempt is charged (count=0)"
else
  bad "no attempt charged for the chief-shaped no-op" "count=$N4"
fi
if [ "$(cat "$SKEL4/notes-in-progress.md" 2>/dev/null)" = "human draft" ] && grep -q "human edit" "$SKEL4/seed"; then
  ok "the human's uncommitted files in the main checkout are untouched"
else
  bad "human files untouched" "notes=$(cat "$SKEL4/notes-in-progress.md" 2>/dev/null) seed=$(tr '\n' '|' < "$SKEL4/seed")"
fi

# ============================================================================
# PROMPT: the sentinel covers every no-diff right answer (ASK-7806)
# ============================================================================
# 31 runs in 7 days ended with no diff and no file: ASK-7373 "No repo edits, tests,
# or PR", ASK-7668 a won't-fix comment. The prompt named the file only for "already
# true", so a ticket answered by a job run or by "no change needed" had no exit.
P820="$(cat "$WORK/prompt-820.txt" 2>/dev/null)"
if grep -q "THE RIGHT ANSWER IS NOT A REPO CHANGE" <<<"$P820" \
   && grep -q "a step outside the repo" <<<"$P820" \
   && grep -q "no change is the right answer" <<<"$P820" \
   && grep -q "Ending with no diff and NO file is the one wrong ending" <<<"$P820"; then
  ok "the runner prompt sends all three no-diff answers to .sana-already-done and names the wrong ending"
else
  bad "prompt names the no-diff answers" "prompt had $(printf '%s' "$P820" | wc -c | tr -d ' ') bytes; section: $(grep -o 'c) THE [A-Z ]*' <<<"$P820" | head -1)"
fi

# ============================================================================
# RUN 6 -- a learned-lesson ticket never closes through the already-done exit (ASK-7734)
# ============================================================================
lesson_json() {  # lesson_json <ident>  (the real ASK-7663 title shape)
  printf '{"id":"%s","identifier":"%s","title":"Lesson: Auto release queue tickets that sat stuck in started status with no real activity [learned-lesson:cd2587ff]",' "$1" "$1"
  printf '"description":"## Definition of Ready\\nOutcome: x",'
  printf '"state":{"name":"Backlog","type":"backlog"},'
  printf '"project":{"name":"kipi-system"},'
  printf '"labels":{"nodes":[{"name":"owner:sana"},{"name":"learned-lesson"}]}}'
}
: > "$OPS"
printf '[%s]' "$(lesson_json ASK-824)" > "$BOARD_FILE"
SKEL6="$(new_skel "$WORK/run6")"; STATE6="$WORK/state6"
run_worker "$SKEL6" "$STATE6" "$WORK/run6.out"
OUT6="$(cat "$WORK/run6.out")
$(cat "$STATE6/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-824" <<<"$OUT6"; then
  ok "self-test: the run dispatched lesson ticket ASK-824"
else
  bad "self-test: the run dispatched ASK-824" "Output: $(tr '\n' '|' <<<"$OUT6" | cut -c1-800)"
fi
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-824' | grep -q 'sid-done'; then
  bad "a prose-only held claim never closes a lesson ticket" "THE DEFECT: ASK-824 moved to Done on prose"
else
  ok "a prose-only held claim never closes a lesson ticket"
fi
if grep -q "ASK-824: .sana-already-done refused, a learned-lesson ticket never closes on a run's own evidence" <<<"$OUT6" && grep -q 'Open one small PR' <<<"$OUT6"; then
  ok "the refusal says why, in the worker log"
else
  bad "the refusal says why" "no ASK-7734 refusal line in the log"
fi
# A refusal is a normal no-PR run: it charges the attempt (already_done_exit
# returned 1). A refusal read as 0 would skip the charge and dispatch forever.
N6="$(att_count "$STATE6" ASK-824)"
if [ "$N6" = "1" ]; then
  ok "a refused held claim charges its attempt, like any no-PR run"
else
  bad "a refused held claim charges its attempt" "count=$N6"
fi
if ls "$STATE6"/already-done.* >/dev/null 2>&1; then
  bad "a refusal leaves no evidence temp file" "left: $(ls "$STATE6"/already-done.* | tr '\n' ' ')"
else
  ok "a refusal leaves no evidence temp file"
fi

lesson_skel() {  # lesson_skel <parent-dir>: a code line and the test that holds it
  local skel; skel="$(new_skel "$1")"
  printf '%s\n' 'STARTED_STALE_HOURS=24' > "$skel/started.sh"
  printf '%s\n' '. ./started.sh; [ "$STARTED_STALE_HOURS" -le 48 ] || { echo "FAIL stale window never ends"; exit 1; }; echo "ok - stale started ticket requeued"' > "$skel/test-worker-state-round-trip.sh"
  printf '%s\n' 'echo "ok - 82 passed"; exit 0' > "$skel/test-unrelated.sh"
  git -C "$skel" add started.sh test-worker-state-round-trip.sh test-unrelated.sh
  git -C "$skel" commit --quiet -m "held test"
  git -C "$skel" push --quiet origin HEAD:main 2>/dev/null
  printf '%s' "$skel"
}

: > "$OPS"
printf '[%s]' "$(lesson_json ASK-825)" > "$BOARD_FILE"
SKEL7="$(lesson_skel "$WORK/run7")"; STATE7="$WORK/state7"
run_worker "$SKEL7" "$STATE7" "$WORK/run7.out"
OUT7="$(cat "$WORK/run7.out")
$(cat "$STATE7/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-825" <<<"$OUT7"; then
  ok "self-test: the run dispatched lesson ticket ASK-825"
else
  bad "self-test: the run dispatched ASK-825" "Output: $(tr '\n' '|' <<<"$OUT7" | cut -c1-800)"
fi
# The block is TRUE in this tree (the test goes red on the break), and it still
# does not close: whether that test is this lesson's is the reviewer's call.
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-825' | grep -q 'sid-done'; then
  bad "a real held block never closes a lesson ticket" "THE DEFECT: ASK-825 moved to Done on its own block"
elif grep -q "ASK-825: .sana-already-done refused, a learned-lesson ticket never closes on a run's own evidence" <<<"$OUT7"; then
  ok "a real held block never closes a lesson ticket, and the log names the PR to open"
else
  bad "the held-block refusal says why" "Output: $(tr '\n' '|' <<<"$OUT7" | grep -o 'ASK-825[^|]*' | head -5 | tr '\n' '|')"
fi

: > "$OPS"
printf '[%s]' "$(lesson_json ASK-826)" > "$BOARD_FILE"
SKEL8="$(lesson_skel "$WORK/run8")"; STATE8="$WORK/state8"
run_worker "$SKEL8" "$STATE8" "$WORK/run8.out"
OUT8="$(cat "$WORK/run8.out")
$(cat "$STATE8/linear-worker.log" 2>/dev/null)"
if grep -q "start ASK-826" <<<"$OUT8"; then
  ok "self-test: the run dispatched lesson ticket ASK-826"
else
  bad "self-test: the run dispatched ASK-826" "Output: $(tr '\n' '|' <<<"$OUT8" | cut -c1-800)"
fi
if grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-826' | grep -q 'sid-done'; then
  bad "a won't-fix prose claim never closes a lesson ticket" "THE DEFECT: ASK-826 moved to Done on won't-fix: x"
elif grep -q "ASK-826: .sana-already-done refused, a learned-lesson ticket never closes on a run's own evidence" <<<"$OUT8"; then
  ok "a won't-fix prose claim never closes a lesson ticket, and the log names the PR to open"
else
  bad "the won't-fix refusal says why" "Output: $(tr '\n' '|' <<<"$OUT8" | grep -o 'ASK-826[^|]*' | head -5 | tr '\n' '|')"
fi

# ============================================================================
# RUNS 9 to 13 -- a tree resumed on a closed PR's head starts ahead of main (ASK-7814)
# ============================================================================
# ASK-2551, 2026-12-22 19:15Z: resumed at closed PR #1223's head 1e7434ec, the run
# proved the work had merged as #1231, and "1 commit(s) ahead ... the diff wins".
resumed_run() {  # resumed_run <n> <issue> <merged on main: yes (later) | earlier | reverted | no (only cited)>
  local n="$1" id="$2" low skel head
  low="$(echo "$id" | tr 'A-Z' 'a-z')"
  : > "$OPS"
  printf '[%s]' "$(issue_json "$id")" > "$BOARD_FILE"
  skel="$(new_skel "$WORK/run$n")"
  git -C "$skel" checkout --quiet -b "sana/$low"
  echo old > "$skel/old.txt"; git -C "$skel" add old.txt
  GIT_COMMITTER_DATE="2026-12-15T21:28:40-08:00" git -C "$skel" commit --quiet -m "old work ($id)"
  head="$(git -C "$skel" rev-parse HEAD)"
  git -C "$skel" push --quiet origin "sana/$low" 2>/dev/null
  git -C "$skel" checkout --quiet main 2>/dev/null || git -C "$skel" checkout --quiet master
  if [ "$3" != "no" ]; then
    echo merged > "$skel/merged.txt"; git -C "$skel" add merged.txt
    GIT_COMMITTER_DATE="$([ "$3" = "earlier" ] && echo 2026-12-14T02:36:12-08:00 || echo 2026-12-16T02:36:12-08:00)" git -C "$skel" commit --quiet -m "the recovered lane ($id) (#1231)"
    git -C "$skel" push --quiet origin HEAD:main 2>/dev/null
  else   # main moves on with another ticket's work, as it always does
    echo other > "$skel/other.txt"; git -C "$skel" add other.txt
    git -C "$skel" commit --quiet -m "another ticket (ASK-8280) (#1240)" -m "The same shape as ($id) (#1223)."
    git -C "$skel" push --quiet origin HEAD:main 2>/dev/null
  fi
  if [ "$3" = "reverted" ]; then
    git -C "$skel" rm --quiet merged.txt
    GIT_COMMITTER_DATE="2026-12-17T02:36:12-08:00" git -C "$skel" commit --quiet -m "Revert \"the recovered lane ($id) (#1231)\" (#1239)"
    git -C "$skel" push --quiet origin HEAD:main 2>/dev/null
  fi
  git -C "$skel" fetch --quiet origin
  export CLOSED_HEAD="$head" CLOSED_BRANCH="sana/$low"
  run_worker "$skel" "$WORK/state$n" "$WORK/run$n.out"
  unset CLOSED_HEAD CLOSED_BRANCH
  OUTR="$(cat "$WORK/run$n.out") $(cat "$WORK/state$n/linear-worker.log" 2>/dev/null)"
  if grep -q "$id: no open PR; resuming on origin/sana/$low" <<<"$OUTR"; then
    ok "self-test: $id resumed on the closed PR's head"
  else
    bad "self-test: $id resumed on the closed PR's head" "$(grep -a "$id" <<<"$OUTR" | tail -6 | cut -c1-260 | tr '\n' '|')"
  fi
}
moved_done() { grep '"op": "issueUpdate"' "$OPS" | grep "$1" | grep -q 'sid-done'; }

resumed_run 9 ASK-827 yes
if moved_done ASK-827 && [ "$(att_count "$WORK/state9" ASK-827)" = "0" ]; then
  ok "merged later under another branch, no new commit: the claim closes the ticket, no attempt charged"
else
  bad "a resumed no-op closes" "count=$(att_count "$WORK/state9" ASK-827); $(grep -o 'ASK-827: .sana-already-done[^|]*' <<<"$OUTR" | head -1)"
fi
resumed_run 10 ASK-828 no
if moved_done ASK-828; then
  bad "work that never merged is not already done" "THE DEFECT: the run read its own unmerged branch and closed the ticket"
else
  ok "main only cites the ticket in another commit's body: the claim is still ignored"
fi
resumed_run 13 ASK-831 reverted
if moved_done ASK-831; then
  bad "a reverted merge is not already done" "THE DEFECT: the merge is off main again and the ticket closed"
else
  ok "the ticket's merge was reverted later: the claim is still ignored"
fi
resumed_run 12 ASK-830 earlier
if moved_done ASK-830; then
  bad "a merge older than the closed head is not its merge" "THE DEFECT: an earlier part of the ticket closed it"
else
  ok "only an older commit on main for the ticket: the claim is still ignored"
fi
resumed_run 11 ASK-829 yes
if moved_done ASK-829; then
  bad "a resumed run that committed keeps its diff" "THE DEFECT: the claim beat a new commit"
else
  ok "a resumed run that added a commit: the diff still wins"
fi

: > "$OPS"
cat > "$BOARD_FILE" <<'JSON'
[{"id":"ASK-832","identifier":"ASK-832","title":"fixture ASK-832",
"description":"## Definition of Ready\n- **Parts:**\n  - [x] Part 1: one\n  - [ ] Part 2: two\n  - [ ] Part 3: three",
"state":{"name":"Backlog","type":"backlog"},"project":{"name":"kipi-system"},
"labels":{"nodes":[{"name":"owner:sana"}]}}]
JSON
# The kept tree and the old remote branch still stand on part one, as in a repo that keeps merged branches.
SKEL14="$(new_skel "$WORK/run14")"
echo one > "$SKEL14/part1.txt"; git -C "$SKEL14" add part1.txt; git -C "$SKEL14" commit --quiet -m "Part 1"
git -C "$SKEL14" push --quiet origin HEAD:refs/heads/sana/ask-832
git -C "$SKEL14" worktree add --quiet -b sana/ask-832 "$WORK/state14/worktrees/ask-832" 2>/dev/null
git -C "$SKEL14" commit --quiet --amend -m "Part 1, squashed"; git -C "$SKEL14" push --quiet origin HEAD:main
mkdir "$WORK/salvage"
printf '{"salvage_dir":"%s/none","salvage_fallback_dir":"%s/salvage","refuse_worktree_below_gb":0}' "$WORK" "$WORK" > "$WORK/reaper.json"
KIPI_WORKTREE_REAPER_CONFIG="$WORK/reaper.json" LANDED_OID="$(git -C "$SKEL14" rev-parse HEAD) $(git -C "$SKEL14" rev-parse sana/ask-832)" \
  run_worker "$SKEL14" "$WORK/state14" "$WORK/run14.out"
if grep -q "This run's only work: Part 2: two" "$WORK/prompt-832.txt" \
  && ! grep -q "ASK-832: .* pushed but no PR; opening it" "$WORK/run14.out" \
  && ! grep -q "moved after its PR merged" "$WORK/run14.out" \
  && grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-832' | grep 'sid-backlog' \
    | grep -q '\[x\] Part 2' \
  && ! grep '"op": "issueUpdate"' "$OPS" | grep 'ASK-832' | grep -q 'sid-done' \
  && [ "$(att_count "$WORK/state14" ASK-832)" = "0" ]; then
  ok "ASK-4617 run 14 lands Part 2, returns it to Backlog, and charges no attempt"
else
  bad "ASK-4617 run 14 lands one part and returns the rest" \
    "ops: $(tr '\n' '|' < "$OPS" | cut -c1-700); count=$(att_count "$WORK/state14" ASK-832)"
fi
# RUN 15 -- a failed merged-PR read is an uncharged environmental halt (ASK-832)
mkdir "$WORK/stub15"
cat > "$WORK/stub15/gh" <<'SH'
#!/usr/bin/env bash
case "$*" in
  *"--state merged"*mergeCommit*) exit 1 ;;
  *"--state merged"*) echo '[{"number":1,"createdAt":"2026-01-01T00:00:00Z","mergedAt":"2026-01-01T01:00:00Z"}]' ;;
esac
SH
chmod +x "$WORK/stub15/gh"
SKEL15="$(new_skel "$WORK/run15")"
echo one > "$SKEL15/part1.txt"; git -C "$SKEL15" add part1.txt; git -C "$SKEL15" commit --quiet -m "Part 1"
git -C "$SKEL15" push --quiet origin HEAD:refs/heads/sana/ask-832
git -C "$SKEL15" worktree add --quiet -b sana/ask-832 "$WORK/state15/worktrees/ask-832" 2>/dev/null
git -C "$SKEL15" commit --quiet --amend -m "Part 1, squashed"; git -C "$SKEL15" push --quiet origin HEAD:main
rm -f "$WORK/prompt-832.txt"
PATH="$WORK/stub15:$STUB:$PATH" KIPI_SKEL="$SKEL15" KIPI_TARGET_REPO="$SKEL15" KIPI_STATE_DIR="$WORK/state15" \
  KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
  KIPI_PR_REVIEWER="/usr/bin/true" KIPI_CODEX_RUNNER="/usr/bin/true" KIPI_NOTIFY="/usr/bin/true" \
  bash "$REPO_SCRIPTS/converge.sh" --issue ASK-832 --max-rounds 1 > "$WORK/run15.out" 2>&1
RC15=$?
if [ "$RC15" = 9 ] && [ "$(att_count "$WORK/state15" ASK-832)" = 0 ] \
  && grep -q 'the next part cannot start: gh could not read' "$WORK/run15.out" \
  && ! grep -q 'STOP exit-7' "$WORK/run15.out" && [ ! -e "$WORK/prompt-832.txt" ]; then
  ok "run 15 returns 9 with no attempt, no builder, and the next-part reason"
else
  bad "run 15 reports the worker's environmental halt" "rc=$RC15 count=$(att_count "$WORK/state15" ASK-832); $(tr '\n' '|' < "$WORK/run15.out" | cut -c1-800)"
fi
echo
echo "  $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
