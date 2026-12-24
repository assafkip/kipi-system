#!/usr/bin/env bash
# A PR is closed by the worker for one reason only: its ticket is done or canceled.
# It happens on every pass, whatever the number of open PRs, and every other hold
# names the script that moves the PR (ASK-3866, RULE-2026-11-07-A; ASK-7444,
# RULE-2026-12-23-NOPRCOUNT).
#
# WHY. On 2026-11-07 8 PRs no round could move held a limit of 5 and nothing said so
# (rca-worker-wip-deadlock-2026-11-07.md, Q3). The answer then was to close one PR a
# tick at the limit: 26 on 2026-12-22 and 12-23, one of them (#1508) while its lane
# was working on it. The limit is gone, and the closes for a cap, a lane name or age
# went with it.
#
# THE FIXTURE IS THAT DAY'S 8 SHAPES (case L1):
#   #543 cap, #559 alert ticket, #584 ticket Done -> the one close, #606 #609 #614
#   #618 #621 lanes nobody is on.
#
# WHAT IS REAL AND WHAT IS STUBBED. The real linear-worker.sh, linear-sync.py,
# attempts-ledger.py and pr-verdict-lib.sh run against a fixture Linear server
# (KIPI_LINEAR_API_URL) and fixture review records under a scratch
# KIPI_STATE_DIR. Stubbed: gh (fixture answers, every call logged), claude,
# the reviewer, the notifier and the usage breaker. Nothing reaches real
# Linear, real GitHub or the live state dir.
#
# NEGATIVE SELF-TESTS: L11b and L11c (the table check), L12 (no close call), L12b (a
# close that deletes its branch), L13d (no dispatcher block), L5m and L18m.

set -uo pipefail
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud;
# without it the build and review route (RULE-2026-12-19-ROUTE, ASK-7393) would send
# the run to fleet-run.sh and Bedrock. model_route.py reads this.
export KIPI_ROUTE_SEAT=claude

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$REPO_SCRIPTS/../../.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"
TABLE="$REPO_SCRIPTS/../terminal-states.json"
DISPATCH="$REPO_ROOT/kipi-dispatch.sh"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
printf 'echo 9\n' > "$WORK/lanes.sh"   # room for 9 more runs: never the reason here
# attempts-ledger.py files an alert when it refuses a corrupt ledger (ASK-4143),
# so every direct ledger call below needs a notifier stub too. Calls that set
# their own KIPI_NOTIFY still override this.
export KIPI_NOTIFY=/usr/bin/true
trap 'kill "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT

# --- fixture Linear: reads answered from the board below, writes logged -----------
cat > "$WORK/fixture-server.py" <<'PY'
import json, os
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

LOG = os.environ["FIXTURE_LOG"]
NOW = datetime.now(timezone.utc)
NAMES = {"backlog": "Backlog", "started": "In Progress", "completed": "Done", "canceled": "Canceled"}
STATES = [{"id": "st-backlog", "type": "backlog", "name": "Backlog", "position": 0},
          {"id": "st-doing", "type": "started", "name": "In Progress", "position": 1},
          {"id": "st-done", "type": "completed", "name": "Done", "position": 2},
          {"id": "st-cancel", "type": "canceled", "name": "Canceled", "position": 3}]
ALERT = "\n<!-- kipi-alert-fingerprint: fixture-fp -->"


def ago(hours):
    return (NOW - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def issue(ident, state, started_hours=None, alert=False, dor=True, project="kipi-system"):
    return {"id": "uuid-" + ident, "identifier": ident, "title": "fixture " + ident,
            "description": ("## Definition of Ready\nOutcome: x" if dor else "Outcome: x") + (ALERT if alert else ""),
            "state": {"name": NAMES[state], "type": state},
             "startedAt": ago(started_hours) if started_hours is not None else None,
             "project": {"name": project} if project else None,
             "team": {"id": "team-fixture", "states": {"nodes": STATES}},
             "labels": {"nodes": [{"id": "lab-owner", "name": "owner:sana"}]}}


def pr(branch, n):
    return {"url": "https://github.com/x/kipi-system/pull/%d" % n,
            "metadata": {"status": "open", "branch": branch, "number": n}}


MONTH = 24 * 30
# ASK-900 FIRST: it is the fresh ready issue a tick under the ceiling names.
TICKETS = [issue("ASK-900", "backlog")]
TICKETS.append(issue("ASK-2810", "started", MONTH))               # PR 543
TICKETS.append(issue("ASK-2058", "started", MONTH, alert=True))   # PR 559
TICKETS.append(issue("ASK-3574", "completed", MONTH))             # PR 584
TICKETS.append(issue("ASK-3575", "canceled", MONTH))              # PR 1308 (L18)
for n in (3823, 3821, 3827, 3830, 3829):                          # the 5 lanes
    TICKETS.append(issue("ASK-%d" % n, "backlog"))
TICKETS.append(issue("ASK-971", "started", 1))                    # a LIVE lane
# L15 (ASK-4057): live tickets a lane is on, one with no DoR, one with no project.
TICKETS.append(issue("ASK-981", "started", 1, dor=False))
TICKETS.append(issue("ASK-982", "started", 1, project=None))
TICKETS.append(issue("ASK-983", "started", 1))
TICKETS.append(issue("ASK-984", "started", 1))
# L15c (PR #671 round 1, major): started, start stamp unreadable, no DoR.
TICKETS.append(issue("ASK-985", "started", None, dor=False))
# L15e (ASK-4068): started, start stamp unreadable, nothing else wrong.
TICKETS.append(issue("ASK-986", "started", None))
# L15f (ASK-7814): started 1h ago by a lane whose lane-mark.py marker has ENDED.
TICKETS.append(issue("ASK-987", "started", 1))
# L16 (ASK-4111): PR #666 as it was at 2026-11-09T00:36:40Z. Its ticket ASK-4011
# was in Backlog (a failed run put it there at 23:55:28Z) and Linear kept its
# start stamp, 6.5h old. Ready by the picker, so the PR-side kinds judged it.
# Three shapes of it: ASK-991 a lane started and the fleet never ran (no ledger
# row); ASK-992 a redrive ran too (a ledger row, as on #666 at 23:25Z) and the
# lane holds a lane-mark.py marker; ASK-993 the worker ran and nobody marked.
TICKETS.append(issue("ASK-991", "backlog", 6.6))
TICKETS.append(issue("ASK-992", "backlog", 6.6))
TICKETS.append(issue("ASK-993", "backlog", 6.6))
for n in (901, 902, 903, 904, 905, 961, 962, 963, 964, 965):
    TICKETS.append(issue("ASK-%d" % n, "started", MONTH))
BOARD = {i["identifier"]: i for i in TICKETS}
ATTACH = {"uuid-ASK-2810": [pr("sana/ask-2810", 543)],
          "uuid-ASK-2058": [pr("sana/ask-2058", 559)]}
for n in (901, 902, 903, 904, 905, 961, 962, 963, 964, 965):
    ATTACH["uuid-ASK-%d" % n] = [pr("sana/ask-%d" % n, n)]
# L18 (ASK-3866): the worker-own PRs of the approved-at-head tick, one ticket each.
for n in (1301, 1302, 1304, 1305, 1306, 1307, 1309):
    TICKETS.append(issue("ASK-%d" % n, "started", MONTH))
    BOARD["ASK-%d" % n] = TICKETS[-1]
    ATTACH["uuid-ASK-%d" % n] = [pr("sana/ask-%d" % n, n)]
# L19 (ASK-3866): a Done ticket never takes an open PR that holds work with it.
for ident in ("ASK-7217", "ASK-7854", "ASK-6861", "ASK-4630", "ASK-4631"):
    TICKETS.append(issue(ident, "completed", MONTH))
    BOARD[ident] = TICKETS[-1]
TICKETS.append(issue("ASK-4627", "canceled", MONTH))
BOARD["ASK-4627"] = TICKETS[-1]


def find(ref):
    for i in BOARD.values():
        if ref in (i["id"], i["identifier"]):
            return i
    return None


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, payload):
        out = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
        q, v = req.get("query", ""), req.get("variables") or {}
        if q.lstrip().startswith("mutation"):
            with open(LOG, "a") as fh:
                fh.write(json.dumps({"mutation": q.split("(")[1].split("{")[-1].strip()
                                     if "(" in q else q[:40], "q": q[:120], "variables": v}) + "\n")
            if "commentCreate" in q:
                return self.reply({"data": {"commentCreate": {"success": True, "comment": {"id": "c1"}}}})
            if "issueUpdate" in q:
                return self.reply({"data": {"issueUpdate": {"success": True,
                                   "issue": {"id": v.get("id"), "identifier": "x"}}}})
            return self.reply({"errors": [{"message": "fixture: unknown mutation"}]})
        if "teams(" in q:
            return self.reply({"data": {"teams": {"nodes": [{"id": "team-fixture", "key": "ASK"}]}}})
        if "attachments(" in q:
            return self.reply({"data": {"issue": {"attachments": {"nodes": ATTACH.get(v.get("id"), [])}}}})
        if "issues(filter" in q:
            return self.reply({"data": {"issues": {"nodes": list(BOARD.values()),
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}})
        if "team(id" in q and "states" in q:
            return self.reply({"data": {"team": {"states": {"nodes": [
                {"id": "st-backlog", "name": "Backlog", "type": "backlog", "position": 0}]}}}})
        if "issue(id" in q:
            i = find(v.get("id", ""))
            return self.reply({"data": {"issue": i}})
        return self.reply({"errors": [{"message": "fixture: unknown query"}]})


srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY
FIXLOG="$WORK/linear-writes.jsonl"; : > "$FIXLOG"
FIXTURE_LOG="$FIXLOG" python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err")"; exit 1; }

# --- a real git skeleton whose origin reads as github.com/x/kipi-system ------------
SKEL_PARENT="$WORK/run"; SKEL="$SKEL_PARENT/kipi-system"
mkdir -p "$SKEL_PARENT"
git init --quiet --bare "$SKEL_PARENT/origin.git" && git -C "$SKEL_PARENT/origin.git" symbolic-ref HEAD refs/heads/main
git init --quiet "$SKEL"
git -C "$SKEL" config user.email t@t; git -C "$SKEL" config user.name t
mkdir -p "$SKEL/.claude"; printf '{}\n' > "$SKEL/.claude/settings.json"
: > "$SKEL/seed"; git -C "$SKEL" add seed .claude/settings.json; git -C "$SKEL" commit --quiet -m seed
git -C "$SKEL" remote add origin "$SKEL_PARENT/origin.git"
git -C "$SKEL" push --quiet -u origin HEAD:main 2>/dev/null
git -C "$SKEL" config url."$SKEL_PARENT/origin.git".insteadOf "https://github.com/x/kipi-system.git"
git -C "$SKEL" remote set-url origin "https://github.com/x/kipi-system.git"
# PR #584 is already in main: its head is a merged branch, not an unreadable
# fake sha. The close cases still prove a Done ticket closes a PR whose work
# main already has.
SKEL_BRANCH="$(git -C "$SKEL" symbolic-ref --short HEAD)"
git -C "$SKEL" checkout --quiet -b fixture/pr-584
printf 'PR 584 work\n' > "$SKEL/pr-584.txt"
git -C "$SKEL" add pr-584.txt
git -C "$SKEL" commit --quiet -m "fixture PR 584 work"
git -C "$SKEL" push --quiet origin HEAD:refs/pull/584/head 2>/dev/null
PR584_HEAD="$(git -C "$SKEL" rev-parse HEAD)"
printf '%s\n' "$PR584_HEAD" > "$WORK/pr584.head"
git -C "$SKEL" checkout --quiet "$SKEL_BRANCH"
git -C "$SKEL" merge --quiet --no-ff fixture/pr-584 -m "fixture merge PR 584"
git -C "$SKEL" push --quiet origin HEAD:main 2>/dev/null
STATE="$WORK/state"; mkdir -p "$STATE/worktrees" "$STATE/pr-reviews"

# --- the attempts ledger: who the fleet has run (lanes have no row) ----------------
ledger_seed() {  # ledger_seed <path>
  python3 - "$1" <<'LEDGER'
import json, sys
rows = {"ASK-%d" % n: {"rounds": 1, "count": 1}
        for n in (2810, 2058, 901, 902, 903, 904, 905, 961, 962, 963, 964, 965, 992, 993,
                  1301, 1302, 1304, 1305, 1306, 1307, 1309)}
json.dump(rows, open(sys.argv[1], "w"), indent=2)
LEDGER
}
ledger_seed "$STATE/linear-worker-attempts.json"
# Lane markers are fixtures too: lane_marker reads ~/.config/kipi/lanes otherwise.
# Written by the real producer, lane-mark.py.
LANES="$WORK/lanes"; mkdir -p "$LANES"
KIPI_LANES_DIR="$LANES" python3 "$REPO_SCRIPTS/lane-mark.py" start ASK-992 --agent fixture-lane --hours 6 >/dev/null
KIPI_LANES_DIR="$LANES" python3 "$REPO_SCRIPTS/lane-mark.py" start ASK-987 --agent fixture-lane --hours 6 >/dev/null
KIPI_LANES_DIR="$LANES" python3 "$REPO_SCRIPTS/lane-mark.py" end ASK-987 >/dev/null

# --- review records, keyed the way the worker keys them ----------------------------
# shellcheck disable=SC1091
. "$REPO_SCRIPTS/repo-slug-lib.sh"
# shellcheck disable=SC1091
. "$REPO_SCRIPTS/pr-verdict-lib.sh"
SLUG="$(slug_for_repo "$SKEL" "$SKEL/instance-registry.json")"
[ "$SLUG" = "x/kipi-system" ] \
  && ok "fixture self-test: the skeleton reads as GitHub repo x/kipi-system" \
  || bad "fixture self-test: the skeleton has a GitHub slug" "slug_for_repo gave '$SLUG'"
GHDIR="$WORK/gh"; mkdir -p "$GHDIR"
review() {  # review <pr> <verdict> <usable-rounds> <merge-state> [head-moved]
  local pr="$1" verdict="$2" rounds="$3" merge="$4" moved="${5:-}" key sha r
  key="$(artifact_key "$SLUG" "$pr")"
  sha="$(printf '%040d' "$pr")"
  printf '{"verdict": "%s", "head_sha": "%s", "degraded": false}\n' "$verdict" "$sha" \
    > "$STATE/pr-reviews/$key.verdict.json"
  # One mtime per round, as real rounds are written minutes apart. Written in
  # one clock tick, CI's filesystem gave the three files one mtime, `ls -t`
  # broke the tie by name, and the release read round 1's findings (L7b red on
  # PR #629 validate; green on macOS, whose mtimes differed by nanoseconds).
  for r in $(seq 1 "$rounds"); do
    printf 'VERDICT: %s\n\nFINDINGS:\nmajor|fixture finding %s on PR %s|x.sh:%s\nEND FINDINGS\n' \
      "$verdict" "$r" "$pr" "$r" > "$STATE/pr-reviews/$key-2026100${r}-000000.md"
    touch -t "2026100${r}0000" "$STATE/pr-reviews/$key-2026100${r}-000000.md"
  done
  printf '%s\n' "$merge" > "$GHDIR/merge-$pr"
  if [ -n "$moved" ]; then printf '%040d\n' "$((pr + 1))" > "$GHDIR/head-$pr"
  else printf '%s\n' "$sha" > "$GHDIR/head-$pr"; fi
}
# make_open_work_head <pr> <file>: a real commit main does not have, published
# at refs/pull/<pr>/head and reported as the PR head. No stub of wip_open_work.
make_open_work_head() {
  local pr="$1" file="$2" base branch
  base="$(git -C "$SKEL" rev-parse HEAD)"
  branch="fixture/pr-$pr"
  git -C "$SKEL" checkout --quiet -b "$branch" "$base"
  printf 'PR %s work\n' "$pr" > "$SKEL/$file"
  git -C "$SKEL" add "$file"
  git -C "$SKEL" commit --quiet -m "fixture PR $pr work"
  git -C "$SKEL" push --quiet origin "HEAD:refs/pull/$pr/head" 2>/dev/null
  git -C "$SKEL" rev-parse HEAD > "$GHDIR/head-$pr"
  git -C "$SKEL" checkout --quiet "$SKEL_BRANCH"
}
# #543's approval sits at an OLDER head (ASK-7814): an approval AT the head is never a
# WIP close any more (test-worker-wip-approved-conflict.sh), so the cap-close shape
# this suite releases is an approval the head has moved past.
review 543 "APPROVE" 3 DIRTY moved
review 559 "REQUEST CHANGES" 3 BLOCKED
review 584 "APPROVE" 3 BLOCKED moved
cp "$WORK/pr584.head" "$GHDIR/head-584"   # #584's change is already in main
for n in 606 614; do review "$n" "REQUEST CHANGES" 3 DIRTY; done
review 609 "APPROVE WITH NITS" 3 BLOCKED
for n in 618 621; do review "$n" "REQUEST CHANGES" 2 DIRTY; done
review 971 "REQUEST CHANGES" 1 CLEAN
for n in 901 902 903 904 905; do review "$n" "REQUEST CHANGES" 1 CLEAN; done
for n in 961 962 963 964 965; do review "$n" "APPROVE" 1 BLOCKED; done   # CI pending
for n in 991 992 993; do review "$n" "APPROVE WITH NITS" 3 CLEAN moved; done   # PR #666: at the cap, verdict at an old head

CAPPED=0
for f in "$STATE/pr-reviews/$(artifact_key "$SLUG" 543)-"*.md; do
  review_is_usable "$f" && CAPPED=$((CAPPED + 1))
done
[ "$CAPPED" = "3" ] \
  && ok "fixture self-test: PR #543 holds 3 rounds the reviewer counts as usable" \
  || bad "fixture self-test: PR #543 holds 3 usable rounds" "review_is_usable counted $CAPPED"
NEWEST="$(ls -t "$STATE/pr-reviews/$(artifact_key "$SLUG" 543)-"*.md | head -1)"
case "$NEWEST" in
  *-20261003-000000.md) ok "fixture self-test: by mtime the newest review of PR #543 is round 3" ;;
  *) bad "fixture self-test: the newest review of PR #543 is round 3" "ls -t gave $(basename "$NEWEST")" ;;
esac

# --- gh: fixture answers, every call logged ----------------------------------------
STUBS="$WORK/bin"; mkdir -p "$STUBS"
cat > "$STUBS/gh" <<'GH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$WIP_GH_DIR/calls.log"
A="$*"
case "$A" in
  *"pr list"*"--state open"*) cat "$WIP_PRS_FILE" 2>/dev/null; exit 0 ;;
  *"pr list"*"--state merged"*) cat "${WIP_MERGED_FILE:-/dev/null}" 2>/dev/null; exit 0 ;;
  *"pr close"*)
    [ "${WIP_GH_CLOSE_FAIL:-0}" = "1" ] && { echo "gh: HTTP 502" >&2; exit 1; }
    exit 0 ;;
  *"pr view"*)
    n="$(printf '%s' "$A" | grep -oE 'pr view [0-9]+' | grep -oE '[0-9]+')"
    case "$A" in
      *mergeStateStatus*) cat "$WIP_GH_DIR/merge-$n" 2>/dev/null ;;
      *headRefOid*)       cat "$WIP_GH_DIR/head-$n" 2>/dev/null ;;
      *"--json title"*)   cat "$WIP_GH_DIR/title-$n" 2>/dev/null ;;
    esac ;;
esac
exit 0
GH
printf '#!/usr/bin/env bash\nprintf "ran %%s\\n" "$*" >> "%s/claude-ran.log"\nexit 0\n' "$WORK" > "$STUBS/claude"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-reviewer.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-codex.sh"
printf '#!/usr/bin/env bash\nprintf "NOTIFY %%s\\n" "$*" >> "%s/pages.log"\nexit 0\n' "$WORK" > "$WORK/notify.sh"
chmod +x "$STUBS/gh" "$STUBS/claude" "$WORK/fake-reviewer.sh" "$WORK/fake-codex.sh" "$WORK/notify.sh"

ago() { python3 -c 'import datetime,sys;print((datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(hours=float(sys.argv[1]))).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$1"; }
# prs <file> <number:branch:created-iso>...  The shape `gh pr list -q` prints.
prs() {
  local out="$1"; shift; : > "$out"
  local spec n br at
  for spec in "$@"; do
    n="${spec%%:*}"; br="${spec#*:}"; br="${br%%:*}"; at="${spec#*:*:}"
    printf '%s\t%s\t%s\thttps://github.com/x/kipi-system/pull/%s\n' "$n" "$br" "$at" "$n" >> "$out"
  done
}

run_worker() {  # run_worker <worker-script> <prs-file> <out-file> [worker args...]
  local w="$1" prsf="$2" out="$3"; shift 3
  : > "$GHDIR/calls.log"
  PATH="$STUBS:$PATH" \
    KIPI_SKEL="$SKEL" KIPI_STATE_DIR="${WIP_STATE:-$STATE}" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="bash $WORK/fake-reviewer.sh" \
    KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" KIPI_SECOND_RUNNER_FALLBACK="" \
    KIPI_USAGE_BREAKER_CMD="true" KIPI_NOTIFY="$WORK/notify.sh" KIPI_LANES_DIR="$LANES" \
    WIP_GH_DIR="$GHDIR" WIP_PRS_FILE="$prsf" \
    bash "$w" "$@" > "$out" 2>&1
}
flat() { tr '\n' '|' < "$1" | cut -c1-1200; }
releases() { grep -oE '\[dry\] would release PR #[0-9]+ \([^)]*\)' "$1" | tr '\n' ';'; }
fresh_state() {  # fresh_state <dir>: a scratch state dir with the seed ledger and reviews
  mkdir -p "$1/worktrees"; ledger_seed "$1/linear-worker-attempts.json"
  ln -s "$STATE/pr-reviews" "$1/pr-reviews"
}

# The 8 shapes, oldest first.
TODAY=("543:sana/ask-2810:2026-10-22T12:00:00Z" "559:sana/ask-2058:2026-10-23T12:00:00Z"
       "584:sana/ask-3574:2026-10-24T12:00:00Z"
       "606:sana/ask-3823-promoter:2026-11-06T10:00:00Z" "609:sana/ask-3821-kipi-update:2026-11-06T11:00:00Z"
       "614:sana/ask-3827-slot-status:2026-11-06T12:00:00Z" "618:sana/ask-3830-live-receipt:2026-11-06T13:00:00Z"
       "621:sana/ask-3829-fragments:2026-11-06T14:00:00Z")
prs "$WORK/today.prs" "${TODAY[@]}"

echo "== worker PR exits (worker under test: $WORKER)"

# ============================================================================
# L1. 8 open PRs and one dry tick: the Done ticket's PR closes, the new ticket starts
# ============================================================================
run_worker "$WORKER" "$WORK/today.prs" "$WORK/l1.out" --limit 12
REL="$(releases "$WORK/l1.out")"
[ "$REL" = "[dry] would release PR #584 (ticket-closed);" ] \
  && ok "L1: one close, the PR whose ticket is Done: #584; no cap, alert or lane PR closes" \
  || bad "L1: only a closed ticket closes a PR" "releases: ${REL:-none}. Output: $(flat "$WORK/l1.out")"
grep -q '\[dry\] would work ASK-900' "$WORK/l1.out" \
  && ok "L1b: 8 open PRs, none movable, and the new ticket ASK-900 starts" \
  || bad "L1b: no count holds a new ticket" "$(flat "$WORK/l1.out")"
grep '^584	' "$WORK/today.prs" > "$WORK/one.prs"
run_worker "$WORKER" "$WORK/one.prs" "$WORK/l2.out" --limit 1
[ "$(releases "$WORK/l2.out")" = "[dry] would release PR #584 (ticket-closed);" ] \
  && ok "L2: the same close with one open PR in the repo" \
  || bad "L2: a closed ticket's PR closes at any count" "releases: $(releases "$WORK/l2.out")"

# ============================================================================
# L3. NEGATIVE: 5 movable PRs release nothing
# ============================================================================
prs "$WORK/movable.prs" "901:sana/ask-901:2026-10-01T12:00:00Z" "902:sana/ask-902:2026-10-02T12:00:00Z" \
    "903:sana/ask-903:2026-10-03T12:00:00Z" "904:sana/ask-904:2026-10-04T12:00:00Z" "905:sana/ask-905:2026-10-05T12:00:00Z"
run_worker "$WORKER" "$WORK/movable.prs" "$WORK/l3.out" --limit 1
if grep -q '\[dry\] would work ASK-901 .*rework PR #901' "$WORK/l3.out" && ! grep -q 'would release' "$WORK/l3.out"; then
  ok "L3 (negative): 5 movable PRs: the oldest is reworked and nothing is released"
else
  bad "L3 (negative): 5 movable PRs release nothing" "releases: $(releases "$WORK/l3.out"). Output: $(flat "$WORK/l3.out")"
fi

# ============================================================================
# L4. NEGATIVE: age closes nothing. Five approved PRs, the oldest 4 days old
# ============================================================================
H1="$(ago 1)"
prs "$WORK/old.prs" "961:sana/ask-961:$(ago 96)" "962:sana/ask-962:$H1" "963:sana/ask-963:$H1" \
    "964:sana/ask-964:$H1" "965:sana/ask-965:$H1"
run_worker "$WORKER" "$WORK/old.prs" "$WORK/l4.out" --limit 12
if ! grep -q 'would release' "$WORK/l4.out" && grep -q '\[dry\] would work ASK-900' "$WORK/l4.out"; then
  ok "L4 (negative): 5 approved PRs waiting on CI, one 4 days old: none closes, the new ticket starts"
else
  bad "L4 (negative): age closes no PR here" "$(flat "$WORK/l4.out")"
fi

# ============================================================================
# L5. SPENT CONFLICT ROUNDS HAVE A MOVER: cap-ladder.py reads only conflict_paged
# ============================================================================
# The run's own gate sets that flag, so the PR is offered until it is set, and waits
# on cap-ladder.py after. drift_paged works the same way for review-redrive.py.
review 905 "APPROVE" 1 DIRTY   # only an approved PR counts conflict rounds
prs "$WORK/conflict.prs" "905:sana/ask-905:2026-10-05T12:00:00Z"
XST="$WORK/state-conflict"; fresh_state "$XST"
conflict_ledger() {  # conflict_ledger <true|false>: is conflict_paged set
  python3 - "$XST/linear-worker-attempts.json" "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
d["ASK-905"] = {"rounds": 1, "count": 1, "conflict_rounds": 9}
if sys.argv[2] == "true":
    d["ASK-905"]["conflict_paged"] = True
json.dump(d, open(sys.argv[1], "w"), indent=2)
PY
}
export KIPI_PR_OWNER_STATE="$WORK/pr-owner.json"   # pr-owner's free merge hit a text conflict here
printf '{"restacks": {"x/kipi-system#905": {"head": "%040d", "outcome": "conflicted"}}}\n' 905 > "$KIPI_PR_OWNER_STATE"
conflict_ledger false; WIP_STATE="$XST" run_worker "$WORKER" "$WORK/conflict.prs" "$WORK/l5.out" --limit 1
grep -q '\[dry\] would work ASK-905 .*rework PR #905' "$WORK/l5.out" \
  && ok "L5: rounds spent and the flag not set: the PR is offered, so its run can hand it over" \
  || bad "L5: spent rounds with no flag have a mover" "$(flat "$WORK/l5.out")"
conflict_ledger true; WIP_STATE="$XST" run_worker "$WORKER" "$WORK/conflict.prs" "$WORK/l5b.out" --limit 1
! grep -q 'would work ASK-905' "$WORK/l5b.out" && grep -q '#905 (ASK-905): still DIRTY after' "$WORK/l5b.out" \
  && ok "L5b: the flag is set: the PR waits on cap-ladder.py and is not offered" \
  || bad "L5b: a handed-over PR is not offered again" "$(flat "$WORK/l5b.out")"
review 905 "REQUEST CHANGES" 1 CLEAN

# ============================================================================
# L6. NEGATIVE: a live lane (ticket started an hour ago) is never released
# ============================================================================
prs "$WORK/live.prs" "971:sana/ask-971-live-lane:2026-10-01T12:00:00Z" \
    "606:sana/ask-3823-promoter:2026-11-06T10:00:00Z" "609:sana/ask-3821-kipi-update:2026-11-06T11:00:00Z" \
    "614:sana/ask-3827-slot-status:2026-11-06T12:00:00Z" "618:sana/ask-3830-live-receipt:2026-11-06T13:00:00Z" \
    "621:sana/ask-3829-fragments:2026-11-06T14:00:00Z"
run_worker "$WORKER" "$WORK/live.prs" "$WORK/l6.out" --limit 1
REL="$(releases "$WORK/l6.out")"
[ -z "$REL" ] && grep -q 'in work: #971' "$WORK/l6.out" \
  && ok "L6 (negative): neither the live lane #971 nor a lane nobody is on (#606) is closed" \
  || bad "L6 (negative): a lane is never closed here" "releases: ${REL:-none}. Output: $(flat "$WORK/l6.out")"

# ============================================================================
# L8. --apply, close + comment: the oldest PR's ticket is Done
# ============================================================================
prs "$WORK/done.prs" "584:sana/ask-3574:2026-10-24T12:00:00Z" "606:sana/ask-3823-promoter:2026-11-06T10:00:00Z" \
    "609:sana/ask-3821-kipi-update:2026-11-06T11:00:00Z" "614:sana/ask-3827-slot-status:2026-11-06T12:00:00Z" \
    "618:sana/ask-3830-live-receipt:2026-11-06T13:00:00Z"
DST="$WORK/state-done"; fresh_state "$DST"; : > "$FIXLOG"
WIP_STATE="$DST" run_worker "$WORKER" "$WORK/done.prs" "$WORK/l8.out" --apply --limit 1
if grep -q '^pr close 584 ' "$GHDIR/calls.log" && [ "$(grep 'commentCreate' "$FIXLOG" | grep -c 'uuid-ASK-3574')" = "1" ] \
   && ! grep '"issueUpdate' "$FIXLOG" | grep -q 'uuid-ASK-3574'; then
  ok "L8: a Done ticket's PR is closed and the ticket gets one comment and no state change"
else
  bad "L8: close + comment, no requeue" "gh: $(grep 'pr close' "$GHDIR/calls.log" | cut -c1-80). Linear: $(cut -c1-300 < "$FIXLOG")"
fi
if grep -qE -- '--delete-branch|^api .*(-X|--method) *DELETE' "$GHDIR/calls.log"; then
  bad "L7c: the release never deletes a branch" "$(grep -E -- '--delete-branch|DELETE' "$GHDIR/calls.log")"
else
  ok "L7c: the release never deletes a branch (no --delete-branch, no DELETE call)"
fi
FLAG="$(python3 "$REPO_SCRIPTS/attempts-ledger.py" "$DST/linear-worker-attempts.json" get ASK-3574 wip_released_pr584 "")"
[ "$FLAG" = "True" ] && ok "L8b: the release writes one attempts-ledger row through the ledger writer" \
                     || bad "L8b: a ledger row for the release" "wip_released_pr584 is '$FLAG'"

# ============================================================================
# L10. A dry run stays dry
# ============================================================================
: > "$FIXLOG"; cp "$STATE/linear-worker-attempts.json" "$WORK/ledger.before"
run_worker "$WORKER" "$WORK/today.prs" "$WORK/l10.out" --limit 1
if ! grep -q 'pr close' "$GHDIR/calls.log" && [ ! -s "$FIXLOG" ] \
   && cmp -s "$WORK/ledger.before" "$STATE/linear-worker-attempts.json"; then
  ok "L10: a dry tick closes nothing, writes nothing to Linear and leaves the ledger alone"
else
  bad "L10: dry stays dry" "gh: $(grep 'pr close' "$GHDIR/calls.log" | head -1). Linear: $(head -c 200 "$FIXLOG")"
fi
CST="$WORK/state-cf"; fresh_state "$CST"; : > "$FIXLOG"
WIP_GH_CLOSE_FAIL=1 WIP_STATE="$CST" run_worker "$WORKER" "$WORK/today.prs" "$WORK/l10b.out" --apply --limit 1
grep -q 'could not close PR #584' "$WORK/l10b.out" && ! grep -q '"issueUpdate' "$FIXLOG" \
  && ok "L10b: a failed close is said and writes nothing to Linear" \
  || bad "L10b: a failed close is said" "$(grep -i 'release\|close' "$WORK/l10b.out" | head -3 | tr '\n' '|')"

# ============================================================================
# L11. THE COVERAGE LINT: every hold kind has an exit row, and no row is stale
# ============================================================================
lint() {  # lint <worker> <table> -> prints problems, exit 1 on any
  python3 - "$1" "$2" <<'PY'
import json, re, sys
src = open(sys.argv[1]).read()
emitted = set(re.findall(r'hold\("([a-z][a-z-]*)"', src))
emitted |= set(re.findall(r"printf '([a-z][a-z-]*)\|", src))
emitted |= set(re.findall(r'w_why="([a-z][a-z-]*)\|', src))
try:
    rows = json.load(open(sys.argv[2]))["wip_release"]["kinds"]
except Exception as exc:
    print("no wip_release.kinds table: %s" % exc); sys.exit(1)
vocab = {"close-comment", "reopen-ticket", "wait"}
bad = []
if len(emitted) < 10:
    bad.append("only %d hold kinds found in the worker; the lint is not reading it" % len(emitted))
bad += ["kind %r has no exit row" % k for k in sorted(emitted - set(rows))]
bad += ["row %r names no kind the worker emits" % k for k in sorted(set(rows) - emitted)]
bad += ["row %r has exit %r, not one of %s" % (k, v.get("exit"), sorted(vocab))
        for k, v in rows.items() if v.get("exit") not in vocab]
closers = sorted(k for k, v in rows.items() if v.get("exit") == "close-comment")
if closers != ["ticket-closed"]:
    bad.append("only ticket-closed may close a PR, the table says %s" % closers)
bad += ["row %r names no consumer" % k for k, v in rows.items() if not str(v.get("consumer") or "").strip()]
print("\n".join(bad))
sys.exit(1 if bad else 0)
PY
}
if OUT="$(lint "$WORKER" "$TABLE")"; then
  ok "L11: every hold kind the picker and wip_move_why emit has an exit row, and every row is live"
else
  bad "L11: the coverage lint" "$OUT"
fi
cp "$TABLE" "$WORK/table-minus.json"
python3 - "$WORK/table-minus.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
try:
    d["wip_release"]["kinds"].pop("alert", None)
except Exception:
    pass
json.dump(d, open(sys.argv[1], "w"))
PY
lint "$WORKER" "$WORK/table-minus.json" >/dev/null \
  && bad "L11b (negative): the lint goes red when a kind loses its row" "a table without 'alert' passed" \
  || ok "L11b (negative): the lint goes red when the alert kind loses its exit row"
sed "s/printf 'drift|/printf 'drift-new|/" "$WORKER" > "$WORK/worker-newkind.sh"
lint "$WORK/worker-newkind.sh" "$TABLE" >/dev/null \
  && bad "L11c (negative): the lint goes red on a new kind with no row" "a worker emitting drift-new passed" \
  || ok "L11c (negative): the lint goes red on a new hold kind with no row"

# ============================================================================
# L12. MUTANT: the wip_release call deleted
# ============================================================================
MUT="$WORK/mut/scripts"; mkdir -p "$WORK/mut"
cp -R "$REPO_SCRIPTS" "$MUT"; cp "$TABLE" "$WORK/mut/terminal-states.json"
# The copy sits outside the repo, so claude_failover.py cannot find plugins/kipi-core beside it
# (ASK-7551: fleet_door.py died on that import and every mutant read as survived).
export PYTHONPATH="$REPO_SCRIPTS/../../../plugins/kipi-core${PYTHONPATH:+:$PYTHONPATH}"
if python3 - "$MUT/linear-worker.sh" <<'PY'
import sys
p = sys.argv[1]
s = open(p).read()
old = '      wip_release "$r_pr"'
assert s.count(old) == 1, "mutation anchor not found exactly once"
open(p, "w").write(s.replace(old, '      : "$r_pr"'))
PY
then
  run_worker "$MUT/linear-worker.sh" "$WORK/today.prs" "$WORK/m12.out" --limit 1
  grep -q 'would release' "$WORK/m12.out" \
    && bad "mutant L12 survived" "a release was named with the call cut out" \
    || ok "mutant killed: without the wip_release call nothing is released, so L1 can go red"
else
  bad "mutant L12: anchor" "the wip_release call site moved"
fi

# L12b. MUTANT: a close with --delete-branch must turn L7c red.
cp "$REPO_SCRIPTS/linear-worker.sh" "$MUT/linear-worker.sh"
if python3 - "$MUT/linear-worker.sh" <<'PY2'
import sys
p = sys.argv[1]
s = open(p).read()
old = 'gh pr close "$pr" $KIPI_GH_REPO_ARGS --comment'
assert s.count(old) == 1, "mutation anchor not found exactly once"
open(p, "w").write(s.replace(old, 'gh pr close "$pr" $KIPI_GH_REPO_ARGS --delete-branch --comment'))
PY2
then
  MST="$WORK/state-m12b"; fresh_state "$MST"
  WIP_STATE="$MST" run_worker "$MUT/linear-worker.sh" "$WORK/today.prs" "$WORK/m12b.out" --apply --limit 1
  grep -qE -- '--delete-branch|^api .*(-X|--method) *DELETE' "$GHDIR/calls.log" \
    && ok "mutant killed: a release that deletes its branch is caught by the L7c check" \
    || bad "mutant L12b survived" "the --delete-branch close was not seen: $(grep 'pr close' "$GHDIR/calls.log" | head -1 | cut -c1-120)"
else
  bad "mutant L12b: anchor" "the gh pr close call moved"
fi

# ============================================================================
# L13. THE LIVE PATH: the dispatcher applies a release its dry pick named
# ============================================================================
# kipi-dispatch.sh runs `kipi work` WITHOUT --apply to pick, then launches
# converge --issue, which never reaches the WIP block. So a release the dry pick
# names must be applied by the dispatcher itself, or it never happens live.
DROOT="$WORK/dispatch"; DREPO="$DROOT/repo"
mkdir -p "$DREPO" "$DROOT/home/.config/kipi" "$DROOT/bin"
printf '#!/bin/sh\nexit 0\n' > "$DROOT/bin/gh"; chmod +x "$DROOT/bin/gh"
printf '#!/bin/sh\nexit 0\n' > "$DROOT/notify.sh"; chmod +x "$DROOT/notify.sh"
make_kipi() {  # make_kipi <release|norelease>
  cat > "$DREPO/kipi" <<SH
printf '%s\n' "\$*" >> "$DROOT/kipi-calls.log"
case "\$1 \$*" in
  *--release-only*) printf 'apply-excl=[%s]\n' "\${KIPI_PICK_EXCLUDE:-}" >> "$DROOT/kipi-calls.log"; echo "release PR #584 (ticket-closed): closed" ;;
  work*) if [ "$1" = "release" ]; then echo "[dry] would release PR #584 (ticket-closed): close it"; else echo "nothing ready."; fi ;;
esac
exit 0
SH
  chmod +x "$DREPO/kipi"
}
run_dispatch() {  # run_dispatch <dispatch-script>
  rm -rf "$DROOT/home/.config/kipi"; mkdir -p "$DROOT/home/.config/kipi"
  date -u +%s > "$DROOT/home/.config/kipi/dispatch-lastbeat"; : > "$DROOT/kipi-calls.log"
  [ -z "${SEED_SET_ASIDE:-}" ] || printf '%s\t%s\n' "$SEED_SET_ASIDE" "$(date +%s)" \
    > "$DROOT/home/.config/kipi/dispatch-branch-refused.tsv"
  ( cd "$DREPO" && HOME="$DROOT/home" PATH="$DROOT/bin:$PATH" \
      KIPI_REPO="$DREPO" KIPI_NOTIFY="$DROOT/notify.sh" \
      KIPI_DISPATCH_DAILY_MAX=9 KIPI_DISPATCH_MAX=999 \
      KIPI_DISPATCH_LANES_SH="$WORK/lanes.sh" \
      bash "$1" >/dev/null 2>&1 )
}
make_kipi release; run_dispatch "$DISPATCH"
grep -q -- 'work --release-only --apply' "$DROOT/kipi-calls.log" \
  && ok "L13: a dry pick that names a release makes the dispatcher run kipi work --release-only --apply" \
  || bad "L13: the dispatcher applies the named release" "kipi calls: $(tr '\n' '|' < "$DROOT/kipi-calls.log")"
# L13c. THE APPLY PASS SEES THE SAME SET-ASIDE LIST AS THE DRY PICK (ASK-3993
# follow-up, PR #651 round 2, major). Without it the apply pass recomputes the
# hold kinds without the list and closes a different PR than the log names.
make_kipi release; SEED_SET_ASIDE="ASK-931" run_dispatch "$DISPATCH"
grep -q '^apply-excl=\[ASK-931\]$' "$DROOT/kipi-calls.log" \
  && ok "L13c: the release-apply pass carries the set-aside list the dry pick used" \
  || bad "L13c: the release-apply pass carries the set-aside list" "kipi calls: $(tr '\n' '|' < "$DROOT/kipi-calls.log")"
make_kipi norelease; run_dispatch "$DISPATCH"
grep -q -- '--release-only' "$DROOT/kipi-calls.log" \
  && bad "L13b (negative): no release named, no apply pass" "$(tr '\n' '|' < "$DROOT/kipi-calls.log")" \
  || ok "L13b (negative): a dry pick with no release runs no apply pass"
sed '/WIP-RELEASE-APPLY:BEGIN/,/WIP-RELEASE-APPLY:END/d' "$DISPATCH" > "$WORK/dispatch-mut.sh"
if cmp -s "$DISPATCH" "$WORK/dispatch-mut.sh"; then
  bad "mutant L13c: anchor" "kipi-dispatch.sh has no WIP-RELEASE-APPLY block to cut"
else
  make_kipi release; run_dispatch "$WORK/dispatch-mut.sh"
  grep -q -- '--release-only' "$DROOT/kipi-calls.log" \
    && bad "mutant L13c survived" "the apply pass ran with its block cut out" \
    || ok "mutant killed: without the dispatcher block the release is never applied live, so L13 can go red"
fi

# ============================================================================
# L15. A LIVE TICKET'S PR IS NEVER A RELEASE TARGET (ASK-4057, D34; ASK-4111)
# ============================================================================
# 2026-11-08 21:58:58Z: the release closed PR #664 as kind no-dor while ASK-4013
# was In Progress with a lane on it, because refusal() read the DoR and project
# before it asked whether the ticket was live. Two live tickets, older than every PR
# in today's set: one with no DoR, one with no project. The walk leaves both out.
prs "$WORK/live.prs" "981:sana/ask-981:2026-10-01T12:00:00Z" "982:sana/ask-982:2026-10-02T12:00:00Z" "${TODAY[@]}"
run_worker "$WORKER" "$WORK/live.prs" "$WORK/l15.out" --limit 1
REL15="$(releases "$WORK/l15.out")"
[ "$REL15" = "[dry] would release PR #584 (ticket-closed);" ] \
  && ok "L15: live tickets with no DoR or no project are left alone; the one close is the Done ticket's PR #584" \
  || bad "L15: a live ticket's PR is never a release target" "releases: ${REL15:-none}. Output: $(flat "$WORK/l15.out")"
grep -q 'in work: #981 (ASK-981): started 1[.][0-9]h ago' "$WORK/l15.out" \
  && grep -q '#982 (ASK-982): started 1[.][0-9]h ago' "$WORK/l15.out" \
  && ok "L15b: both live PRs are named, with their start" \
  || bad "L15b: both live PRs are named as left out" "$(grep 'in work' "$WORK/l15.out" | cut -c1-600)"
# L15c. An unreadable start stamp is not evidence anyone is on the ticket: the PR is
# judged and named with its reason, never listed as somebody's (PR #671 round 1).
prs "$WORK/nostamp.prs" "985:sana/ask-985:2026-09-30T12:00:00Z" "986:sana/ask-986:2026-09-29T12:00:00Z" "${TODAY[@]}"
run_worker "$WORKER" "$WORK/nostamp.prs" "$WORK/l15c.out" --limit 1
grep -q 'not offered.*#986 (ASK-986).*#985 (ASK-985)' "$WORK/l15c.out" && ! grep -q 'in work:.*#98[56]' "$WORK/l15c.out" \
  && ok "L15c: started tickets with an unreadable start stamp are judged, each with its reason" \
  || bad "L15c: an unreadable stamp is not a lane" "$(grep 'not offered\|in work' "$WORK/l15c.out" | cut -c1-400)"
# L15f (ASK-7814). AN ENDED LANE MARK ENDS THE LANE WINDOW IN THE WIP WALK TOO.
# Real case, 2026-12-22 2:39 AM PT: "8 more left out as lane-live (ceiling 5)"
# named #1409 and #1447 "inside the 24h lane window" after their marks ended at
# 1:33 and 2:32 AM PT, so both sat outside the count and outside every exit.
prs "$WORK/ended.prs" "987:sana/ask-987:2026-09-28T12:00:00Z" "${TODAY[@]}"
run_worker "$WORKER" "$WORK/ended.prs" "$WORK/l15f.out" --limit 1
if ! grep -q 'in work:.*#987 (ASK-987)' "$WORK/l15f.out" \
   && grep -q '#987' "$WORK/l15f.out"; then
  ok "L15f: a PR whose lane mark ended is judged again, not read as a live lane"
else
  bad "L15f: an ended lane mark ends the lane window" "$(grep 'in work\|not offered' "$WORK/l15f.out" | head -3 | cut -c1-500 | tr '\n' '|')"
fi

# ============================================================================
# L16. ASK-4111 CHECK 3: PR #666, closed as cap while its lane was coming
# ============================================================================
# 2026-11-09T00:36:40Z the release closed PR #666 as kind cap. Its ticket was in
# Backlog after a failed run, so the picker called it ready and the PR-side kinds
# (wip_move_why: attempts, codex, cap, conflict, drift) judged it; the ASK-4057
# live check sits in refusal() and never ran. The start stamp was 6.5h old, and a
# lane moved the ticket back to In Progress 14 minutes later. The same shape here
# is the oldest PR, at the cap: it is left alone.
prs "$WORK/pr666.prs" "991:sana/ask-991:2026-10-01T12:00:00Z" "${TODAY[@]}"
run_worker "$WORKER" "$WORK/pr666.prs" "$WORK/l16.out" --limit 1
REL16="$(releases "$WORK/l16.out")"
if [ "$REL16" = "[dry] would release PR #584 (ticket-closed);" ] \
   && grep -q 'in work: #991 (ASK-991): started 6[.][0-9]h ago, inside the 24h lane window' "$WORK/l16.out"; then
  ok "L16 (ASK-4111 check 3): the #666 shape at the cap is not released; it is listed with who is on it and only #584 closes"
else
  bad "L16 (ASK-4111 check 3): a live ticket's capped PR is never released" \
      "THE DEFECT: releases: ${REL16:-none}. $(grep 'in work\|not offered' "$WORK/l16.out" | head -3 | cut -c1-400 | tr '\n' '|')"
fi
# L16b. #666 had a ledger row too: the red-CI redrive ran converge on it at
# 23:25Z while the lane worked it by hand. Once the fleet has run a sana/<id>
# ticket its start stamp proves nothing about a lane (PR #692 round 1, major), so
# a lane says so with lane-mark.py (ASK-4095). Marked, it is left out.
prs "$WORK/pr666b.prs" "992:sana/ask-992:2026-10-01T12:00:00Z" "${TODAY[@]}"
run_worker "$WORKER" "$WORK/pr666b.prs" "$WORK/l16b.out" --limit 1
REL16B="$(releases "$WORK/l16b.out")"
if [ "$REL16B" = "[dry] would release PR #584 (ticket-closed);" ] \
   && grep -q 'in work: #992 (ASK-992): lane marker: fixture-lane holds ASK-992 until' "$WORK/l16b.out"; then
  ok "L16b: the #666 shape with a ledger row and a lane marker is left out by the marker, not released"
else
  bad "L16b: a marked lane's capped PR is never released" \
      "releases: ${REL16B:-none}. $(grep 'in work\|not offered' "$WORK/l16b.out" | head -3 | cut -c1-400 | tr '\n' '|')"
fi
# L16c (NEGATIVE). The worker's own capped PR: a ledger row, no marker, no claim.
# The fresh stamp is the worker's own start, so the PR is judged: at the cap, it waits
# on cap-ladder.py.
prs "$WORK/pr666c.prs" "993:sana/ask-993:2026-10-01T12:00:00Z" "${TODAY[@]}"
run_worker "$WORKER" "$WORK/pr666c.prs" "$WORK/l16c.out" --limit 1
REL16C="$(releases "$WORK/l16c.out")"
if [ "$REL16C" = "[dry] would release PR #584 (ticket-closed);" ] && grep -q '#993 (ASK-993): at the review round cap' "$WORK/l16c.out"; then
  ok "L16c (negative): the worker's own capped PR is named as capped and stays open; its own start is not a lane"
else
  bad "L16c (negative): the worker's own capped PR waits on the ladder" \
      "releases: ${REL16C:-none}. $(grep 'in work\|not offered' "$WORK/l16c.out" | head -3 | cut -c1-400 | tr '\n' '|')"
fi

# ============================================================================
# L17. NEGATIVE SELF-TESTS
# ============================================================================
# Each mutant is one exact replacement in a copy of the worker inside the copied
# scripts tree (L12), beside the libraries it sources. A missed anchor is its own
# failure, never a kill.
mutate() {  # mutate <old> <new>: one exact replacement in the mutant worker
  python3 - "$MUT/linear-worker.sh" "$1" "$2" <<'PY'
import sys
p, old, new = sys.argv[1], sys.argv[2], sys.argv[3]
s = open(p).read()
if s.count(old) != 1:
    sys.exit("mutation anchor not found exactly once: " + old[:80])
open(p, "w").write(s.replace(old, new))
PY
}
restore() { cp "$WORKER" "$MUT/linear-worker.sh"; }

# L17b. NO LIVE EVIDENCE AT ALL: L15 must go red, the live #981 is judged.
restore
L17B='r["live"] = live_ticket(r["ticket"], r["issue"])'
if mutate "$L17B" 'r["live"] = ""'; then
  run_worker "$MUT/linear-worker.sh" "$WORK/live.prs" "$WORK/m17b.out" --limit 1
  grep -q 'not offered.*#981 (ASK-981)' "$WORK/m17b.out" \
    && ok "mutant killed: without the live check the live PR #981 is judged, so L15b can go red" \
    || bad "mutant L17b survived" "$(flat "$WORK/m17b.out" | cut -c1-300)"
else
  bad "mutant L17b: anchor" "the walk has no live check to cut"
fi
# L5m. The flag is not asked: a PR with spent rounds and no flag is left with no mover.
restore
if mutate '"${w_why%%|*}_paged" "" 2>/dev/null </dev/null)" = "True" ] || w_why="" ;;' '"${w_why%%|*}_paged" "" 2>/dev/null </dev/null)" = "True" ] || : ;;'; then
  review 905 "APPROVE" 1 DIRTY; conflict_ledger false
  WIP_STATE="$XST" run_worker "$MUT/linear-worker.sh" "$WORK/conflict.prs" "$WORK/m5.out" --limit 1
  review 905 "REQUEST CHANGES" 1 CLEAN
  grep -q 'would work ASK-905' "$WORK/m5.out" \
    && bad "mutant L5m survived" "$(flat "$WORK/m5.out" | cut -c1-300)" \
    || ok "mutant killed: with the flag not asked the PR is never offered, so L5 can go red"
else
  bad "mutant L5m: anchor" "the flag check moved"
fi
restore

# ============================================================================
# L18. APPROVED AT ITS HEAD WAITS ON GITHUB (ASK-3866, 2026-12-21)
# ============================================================================
# An approved PR under a completed ticket is about to merge, so it stays open; under a
# canceled one it closes. Every other kind waits, approved or not, and is named.
for n in 1301 1300 1310; do review "$n" "APPROVE" 3 CLEAN; done   # capped / completed ticket / lane
review 1302 "APPROVE" 1 CLEAN                                     # out of attempts
review 1303 "APPROVE" 1 BLOCKED                                   # the #1346 shape, CI running
review 1309 "APPROVE" 3 CLEAN                                     # capped, record has no head_sha
printf '{"verdict": "APPROVE", "degraded": false}\n' > "$STATE/pr-reviews/$(artifact_key "$SLUG" 1309).verdict.json"
review 1304 "APPROVE" 3 CLEAN moved                               # capped, head moved after the approval
review 1305 "APPROVE" 3 DIRTY                                     # capped, conflicting: kept since ASK-7814
review 1311 "APPROVE" 3 DIRTY                                     # lane, conflicting (#1439)
review 1306 "REQUEST CHANGES" 3 CLEAN                             # capped, not approved
review 1308 "APPROVE" 1 CLEAN                                     # its ticket was canceled
review 1307 "REQUEST CHANGES" 1 CLEAN                             # movable
review 1312 "APPROVE" 3 DIRTY                                     # completed ticket, conflicting: kept too
prs "$WORK/approved.prs" "1312:sana/ask-3574-again:2026-09-30T12:00:00Z" "1301:sana/ask-1301:2026-10-01T12:00:00Z" "1302:sana/ask-1302:2026-10-02T12:00:00Z" \
    "1303:sana/review-escape-diff:2026-10-03T12:00:00Z" "1300:sana/ask-3574:2026-10-04T12:00:00Z" \
    "1310:sana/ask-3830-approved-lane:2026-10-05T12:00:00Z" "1309:sana/ask-1309:2026-10-06T12:00:00Z" \
    "1311:sana/ask-3830-conflict-lane:2026-10-05T18:00:00Z" "1304:sana/ask-1304:2026-10-07T12:00:00Z" "1305:sana/ask-1305:2026-10-08T12:00:00Z" \
    "1306:sana/ask-1306:2026-10-09T12:00:00Z" "1308:sana/ask-3575:2026-10-10T12:00:00Z" \
    "1307:sana/ask-1307:2026-10-11T12:00:00Z"
APS="$WORK/state-approved"; fresh_state "$APS"
python3 - "$APS/linear-worker-attempts.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["ASK-1302"] = {"rounds": 3, "count": 3}
json.dump(d, open(sys.argv[1], "w"), indent=2)
PY
approved_case() {  # approved_case <worker> <out> -> prints the problems, none when the rule holds
  WIP_STATE="$APS" run_worker "$1" "$WORK/approved.prs" "$2" --limit 1
  [ "$(releases "$2")" = "[dry] would release PR #1308 (ticket-closed);" ] || echo "release: $(releases "$2")"
  grep -q '#1312 (sana/ask-3574-again): approved at its head .* but DIRTY' "$2" || echo "not kept: #1312"
  grep -q '#1300 (ASK-3574): approved at its head' "$2" || echo "not kept: #1300"
  grep -q '#1301 (ASK-1301): approved at its head' "$2" || echo "#1301 is not named as approved"
  grep -q '#1309 (ASK-1309): at the review round cap.*#1304 (ASK-1304): at the review round cap.*#1306 (ASK-1306): at the review round cap' "$2" \
    || echo "#1309, #1304 or #1306 is not named as capped"
  grep -q '\[dry\] would work ASK-1307 .*rework PR #1307' "$2" || echo "the movable #1307 is not reworked"
}
P18="$(approved_case "$WORKER" "$WORK/l18.out")"
[ -z "$P18" ] \
  && ok "L18: approved under a completed ticket stays open, clean or DIRTY; the canceled ticket's PR closes; a moved head or no head_sha is not approved; #1307 is offered" \
  || bad "L18: approved at its head waits on GitHub" "$(printf '%s' "$P18" | tr '\n' '|') $(grep 'not offered' "$WORK/l18.out" | cut -c1-900)"
# L18m. One mutant per decision point, each must turn L18 red.
l18_mutant() {  # l18_mutant <name> <old> <new>
  restore
  if mutate "$2" "$3"; then
    [ -n "$(approved_case "$MUT/linear-worker.sh" "$WORK/m18.out")" ] \
      && ok "mutant killed: $1" || bad "mutant survived: $1" "$(grep 'not offered' "$WORK/m18.out" | head -1 | cut -c1-300)"
  else
    bad "mutant anchor: $1" "the line moved"
  fi
}
l18_mutant "approval asked after the cap (#1301 is named as capped)" \
  '  approved_head_why "$pr" && return 0
' ''
l18_mutant "a completed ticket's approved PR is closed" \
  '          w_ap="$(approved_head_why "$w_pr" || approved_conflict_why "$w_pr")" && w_why="$w_ap"' '          :'
l18_mutant "a completed ticket's approved PR that went DIRTY is closed" \
  ' || approved_conflict_why "$w_pr")"' ')"'
l18_mutant "an absent head_sha reads as approved (#1309)" \
  '[ -n "$reviewed" ] || return 1' ':'
l18_mutant "a moved head reads as approved (#1304)" \
  '[ "$g" = "10" ] || return 1' '[ "$g" != "0" ] || return 1'
l18_mutant "a canceled ticket's PR is spared (#1308)" \
  '"$w_kind:$w_state" = "ticket-closed:completed"' '"$w_kind" = "ticket-closed"'
restore

# ============================================================================
# L19. A DONE TICKET NEVER TAKES AN OPEN PR WITH WORK DOWN WITH IT
# ============================================================================
# Real commits in the target checkout: the merge-tree check itself runs. The
# three 2026-12-24 cases are oldest first, each with its ticket already Done.
make_open_work_head 912 "l19-912.txt"
make_open_work_head 1570 "l19-1570.txt"
make_open_work_head 1626 "l19-1626.txt"
make_open_work_head 1627 "l19-1627.txt"   # its ticket is Canceled
printf '%040d\n' 1630 > "$GHDIR/head-1630"  # no such object and no refs/pull/1630/head
: > "$GHDIR/head-1631"                    # gh answers with an empty head
prs "$WORK/l19-work.prs" "912:sana/ask-7217-shared-lessons:2026-12-24T08:47:20Z" \
  "1570:sana/ask-7854-seal:2026-12-24T08:49:39Z" "1626:sana/ask-6861-old-names:2026-12-24T08:51:47Z"
prs "$WORK/l19-two.prs" "912:sana/ask-7217-shared-lessons:2026-12-24T08:47:20Z" \
  "1570:sana/ask-7217-shared-lessons-second:2026-12-24T08:49:39Z"
prs "$WORK/l19-landed.prs" "584:sana/ask-3574:2026-12-24T09:00:00Z"
prs "$WORK/l19-canceled.prs" "1627:sana/ask-4627:2026-12-24T09:01:00Z"
prs "$WORK/l19-unreadable.prs" "1630:sana/ask-4630:2026-12-24T09:02:00Z"
prs "$WORK/l19-empty.prs" "1631:sana/ask-4631:2026-12-24T09:03:00Z"
# PR 1645's shape: the branch names a Done ticket, the title another one. 1646 names both.
echo "Tests no longer read the free disk (ASK-7562)" > "$GHDIR/title-1645"
echo "The seal of the record (ASK-7562, ASK-7854)" > "$GHDIR/title-1646"
make_open_work_head 1645 "l19-1645.txt"
make_open_work_head 1646 "l19-1646.txt"
prs "$WORK/l19-other.prs" "1645:sana/ask-7854-machine-free:2026-12-24T10:41:00Z" \
  "1646:sana/ask-7854-seal-two:2026-12-24T10:42:00Z"
L19ST="$WORK/state-l19"; fresh_state "$L19ST"
cat > "$WORK/l19-fake-sync.py" <<'PYFAKE'
import os
import sys

if __name__ == "__main__":
    log = os.environ.get("L19_SYNC_LOG")
    if log:
        with open(log, "a") as fh:
            fh.write(" ".join(sys.argv[1:]) + "\n")
    if len(sys.argv) > 1 and sys.argv[1] == "back-in-progress":
        print("ASK-7217: looked at after it was put back, so Done holds and PR #912 may close")
        raise SystemExit(int(os.environ.get("L19_SYNC_RC", "0")))
PYFAKE
l19_work_case() {  # <worker> <tag>
  local w="$1" tag="$2" out rel
  out="$WORK/$tag-work.out"; WIP_STATE="$L19ST" run_worker "$w" "$WORK/l19-work.prs" "$out" --limit 12
  rel="$(releases "$out")"
  [ "$rel" = "[dry] would release PR #912 (work-left);" ] || echo "work rows: $rel"
  grep -q '(ticket-closed)' "$out" && echo "work rows: a Done ticket closed its PR"
  grep -q '\[dry\] would release PR #1570 ' "$out" && echo "work rows: more than one release"
}
l19_landed_case() {  # <worker> <tag>
  local w="$1" tag="$2" out rel
  out="$WORK/$tag-landed.out"; WIP_STATE="$L19ST" run_worker "$w" "$WORK/l19-landed.prs" "$out" --limit 12
  rel="$(releases "$out")"
  [ "$rel" = "[dry] would release PR #584 (ticket-closed);" ] || echo "landed: $rel"
}
l19_canceled_case() {  # <worker> <tag>
  local w="$1" tag="$2" out rel
  out="$WORK/$tag-canceled.out"; WIP_STATE="$L19ST" run_worker "$w" "$WORK/l19-canceled.prs" "$out" --limit 12
  rel="$(releases "$out")"
  [ "$rel" = "[dry] would release PR #1627 (ticket-closed);" ] || echo "canceled: $rel"
}
l19_unreadable_case() {  # <worker> <tag>
  local w="$1" tag="$2" out rel
  out="$WORK/$tag-unreadable.out"; WIP_STATE="$L19ST" run_worker "$w" "$WORK/l19-unreadable.prs" "$out" --limit 12
  rel="$(releases "$out")"
  [ "$rel" = "[dry] would release PR #1630 (work-left);" ] || echo "unreadable head: $rel"
}
l19_empty_case() {  # <worker> <tag>
  local w="$1" tag="$2" out rel
  out="$WORK/$tag-empty.out"; WIP_STATE="$L19ST" run_worker "$w" "$WORK/l19-empty.prs" "$out" --limit 12
  rel="$(releases "$out")"
  [ "$rel" = "[dry] would release PR #1631 (work-left);" ] || echo "empty head: $rel"
}
l19_apply_case() {  # <worker> <tag>
  local w="$1" tag="$2" out
  out="$WORK/$tag-apply.out"; : > "$FIXLOG"
  WIP_STATE="$L19ST" run_worker "$w" "$WORK/l19-work.prs" "$out" --release-only --apply --limit 12
  grep -q '^pr close ' "$GHDIR/calls.log" && echo "apply: gh pr close was called"
  grep -q 'Back to In Progress: PR #912 still open' "$FIXLOG" \
    || echo "apply: the fake Linear saw no back-in-progress comment"
  grep 'uuid-ASK-7217' "$FIXLOG" | grep -q 'issueUpdate' \
    || echo "apply: the fake Linear saw no back-in-progress state write"
  grep -q 'release PR #912 (work-left): it stays open; ASK-7217: back to In Progress' "$out" \
    || echo "apply: the work-left release line is missing"
}
l19_two_case() {  # <worker> <tag>
  local w="$1" tag="$2" out n
  out="$WORK/$tag-two.out"; : > "$FIXLOG"
  WIP_STATE="$L19ST" run_worker "$w" "$WORK/l19-two.prs" "$out" --release-only --apply --limit 12
  n="$(grep 'commentCreate' "$FIXLOG" | grep -c 'uuid-ASK-7217')"
  [ "$n" = "1" ] || echo "two PRs: one back-in-progress comment, got $n"
  grep -q 'PR #912, #1570 still open' "$FIXLOG" \
    || echo "two PRs: the comment does not name both"
  grep -q '^pr close ' "$GHDIR/calls.log" && echo "two PRs: apply closed a PR"
}
l19_look_case() {  # <worker> <tag>
  local w="$1" tag="$2" out
  out="$WORK/$tag-look.out"
  cp "$w" "$MUT/linear-worker-look.sh"
  python3 - "$MUT/linear-worker-look.sh" "$WORK/l19-fake-sync.py" <<'PYLOOK'
import sys
p, fake = sys.argv[1], sys.argv[2]
s = open(p).read()
old = 'SYNC="$SCRIPT_DIR/linear-sync.py"'
assert s.count(old) == 1, "SYNC anchor"
open(p, "w").write(s.replace(old, 'SYNC="%s"' % fake))
PYLOOK
  : > "$WORK/l19-sync.log"
  L19_SYNC_LOG="$WORK/l19-sync.log" L19_SYNC_RC=12 WIP_STATE="$L19ST" \
    run_worker "$MUT/linear-worker-look.sh" "$WORK/l19-two.prs" "$out" --release-only --apply --limit 12
  grep -q '^pr close 912 ' "$GHDIR/calls.log" \
    || echo "look: the oldest PR was not closed"
  grep -q '^pr close 1570 ' "$GHDIR/calls.log" \
    && echo "look: the second PR was closed in the same pass"
  [ "$(grep -c '^back-in-progress ASK-7217 --pr 912 --pr 1570 --agent ' "$WORK/l19-sync.log")" = "1" ] \
    || echo "look: back-in-progress did not get both PR numbers exactly once"
  grep -q 'release PR #912 (ticket-closed): closed' "$out" \
    || echo "look: the close was not released as ticket-closed"
}
l19_other_case() {  # <worker> <tag>
  local w="$1" tag="$2" out rel
  out="$WORK/$tag-other.out"; WIP_STATE="$L19ST" run_worker "$w" "$WORK/l19-other.prs" "$out" --limit 12
  rel="$(releases "$out")"
  [ "$rel" = "[dry] would release PR #1646 (work-left);" ] || echo "other ticket: $rel"
  grep -q 'its title names ASK-7562, not ASK-7854' "$out" || echo "other ticket: PR #1645 is not named with its reason"
}
l19_checks() {  # l19_checks <worker> <tag>: prints every broken expectation, nothing when green
  l19_work_case "$@"
  l19_landed_case "$@"
  l19_canceled_case "$@"
  l19_unreadable_case "$@"
  l19_empty_case "$@"
  l19_apply_case "$@"
  l19_two_case "$@"
  l19_look_case "$@"
  l19_other_case "$@"
}
L19_PROBLEMS="$(l19_checks "$WORKER" l19)"
[ -z "$L19_PROBLEMS" ] \
  && ok "L19: a Done ticket's open PR keeps its work: the oldest of 912/1570/1626 is work-left, a landed or canceled PR closes, an unreadable head is work-left, and apply never closes" \
  || bad "L19: a Done ticket never takes an open PR with work down" "$L19_PROBLEMS"

M19N=0
l19_mutant() {  # l19_mutant <case-fn> <name> <old> <new>
  local case_fn="$1" name="$2" old="$3" new="$4"
  restore
  M19N=$((M19N + 1))
  if mutate "$old" "$new"; then
    [ -n "$("$case_fn" "$MUT/linear-worker.sh" "m19-$M19N")" ] \
      && ok "mutant killed: $name" || bad "mutant survived: $name" "L19 stayed green"
  else
    bad "mutant anchor: $name" "the line moved"
  fi
}
l19_mutant l19_work_case "wip_open_work always returns 1" \
  '  local pr="$1" head base_tree merged' '  return 1
  local pr="$1" head base_tree merged'
l19_mutant l19_canceled_case "the canceled guard is gone" \
  '"$w_kind:$w_state" = "ticket-closed:completed"' '"$w_kind" = "ticket-closed"'
l19_mutant l19_unreadable_case "an unreadable head reads as nothing new" \
  'git -C "$TARGET_REPO" fetch --quiet origin "refs/pull/$pr/head" </dev/null 2>/dev/null || return 0' \
  'git -C "$TARGET_REPO" fetch --quiet origin "refs/pull/$pr/head" </dev/null 2>/dev/null || return 1'
l19_mutant l19_work_case "reopen-ticket is not taken by the one-action choice" \
  'close-comment|reopen-ticket)' 'close-comment)'
l19_mutant l19_work_case "lane branches are skipped again" \
  '            if wip_open_work "$w_pr"; then' \
  '            if [ "$w_issue" != "-" ] && wip_open_work "$w_pr"; then'
l19_mutant l19_other_case "the title is not asked" \
  '[ "$w_kind" = "ticket-closed" ] && w_other=' 'false && w_other='
l19_mutant l19_other_case "a title that names this ticket too counts as another's" \
  'case " $ids" in *" $2 "*) return 1 ;; esac' ':'
l19_mutant l19_look_case "the look exit code is ignored" \
  '  if [ "$rc" -eq 12 ]; then' '  if false; then'
l19_mutant l19_look_case "only the first PR number is passed" \
  '        wip_ticket_back "$r_pr" "$r_ticket" "$r_kind" "$r_branch" "$r_why" "${r_prs[@]}"' \
  '        wip_ticket_back "$r_pr" "$r_ticket" "$r_kind" "$r_branch" "$r_why" "$r_pr"'
restore

# ============================================================================
# L14. --release-only stops before the issue loop
# ============================================================================
run_worker "$WORKER" "$WORK/movable.prs" "$WORK/l14.out" --release-only --limit 1; RC14=$?
if [ "$RC14" = "0" ] && ! grep -q '\[dry\] would work' "$WORK/l14.out" \
   && grep -q 'release-only: the run stops before the issue loop' "$WORK/l14.out"; then
  ok "L14: --release-only names no issue and no rework, and says why it stopped"
else
  bad "L14: --release-only stops before the issue loop" "$(flat "$WORK/l14.out")"
fi

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" -eq 0 ] || exit 1
echo "PASS: only a closed ticket closes a PR, on every pass; every other hold names its mover"
