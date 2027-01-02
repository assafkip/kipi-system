#!/usr/bin/env bash
# No number of open PRs holds a new ticket, and every pass offers one PR a round
# can move beside it (ASK-7444, RULE-2026-12-23-NOPRCOUNT, founder 2026-12-23).
#
# WHY. From 2026-11-06 (ASK-3826) five open sana/ PRs stopped every new ticket. An
# agent set the number. On 2026-12-22 and 12-23 it closed 26 PRs, 22 of them for a
# review cap or a lane name. What it was built for stays: no old PR is forgotten
# (Chief once held 82 where "no fire went back to one"). The traps of that build
# are still the cases here:
#   1. LANE RACE. A PR whose ticket somebody works on is never offered (case 2).
#   2. CAPPED PRs. A push to a PR at the reviewer round cap gets no review, so it is
#      never offered; it waits on cap-ladder.py and is never closed here (case 3).
#   3. ONLY FLEET-OWN PRs. lessons/weekly-* and a human fix/ branch are left alone
#      (case 4).
#   4. The worker's own fresh start is not a lane (case 12).
#
# WHAT IS REAL AND WHAT IS STUBBED. The real linear-worker.sh picker, the real
# linear-sync.py (started_hold_reason), the real pr-verdict-lib.sh (rework_gate,
# review_is_usable) run against a fixture Linear server (transport seam
# KIPI_LINEAR_API_URL) and a fixture review dir under KIPI_STATE_DIR. Stubbed:
# gh (answers from fixture files and logs every call), claude, codex, the
# reviewer, the notifier and the usage breaker. Nothing reaches real Linear,
# real GitHub or the live state dir.
#
# NEGATIVE SELF-TESTS (case 9). The cases run again against mutant copies of
# the scripts dir, one per rule, and each must go red.
set -uo pipefail
# This suite stubs `claude` as the runner, so it asks for the Claude seat out loud;
# without it the build and review route (RULE-2026-12-19-ROUTE, ASK-7393) would send
# the run to fleet-run.sh and Bedrock. model_route.py reads this.
export KIPI_ROUTE_SEAT=claude

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_SCRIPTS="$(cd "$SCRIPT_DIR/.." && pwd)"
WORKER="${KIPI_WORKER_UNDER_TEST:-$REPO_SCRIPTS/linear-worker.sh}"

PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

WORK="$(mktemp -d)"
trap 'kill "${SRV_PID:-}" 2>/dev/null; rm -rf "$WORK"' EXIT

# --- fixture Linear --------------------------------------------------------------
cat > "$WORK/fixture-server.py" <<'PY'
import json, os
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

LOG = os.environ["FIXTURE_LOG"]
# While this file exists the board has no queue-state ticket: the empty-queue world.
NO_FRESH = os.environ["NO_FRESH_FLAG"]
NOW = datetime.now(timezone.utc)
NAMES = {"backlog": "Backlog", "started": "In Progress"}


def ago(hours):
    return (NOW - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def issue(ident, state, started_hours=None, labels=("owner:sana",)):
    return {"id": "uuid-" + ident, "identifier": ident, "title": "fixture " + ident,
            "description": "## Definition of Ready\nOutcome: x",
            "state": {"name": NAMES[state], "type": state},
            "startedAt": ago(started_hours) if started_hours is not None else None,
            "project": {"name": "kipi-system"}, "team": {"id": "team-fixture"},
            "labels": {"nodes": [{"id": "lab-" + l, "name": l} for l in labels]}}


def pr(branch, n):
    return {"url": "https://github.com/x/kipi-system/pull/%d" % n,
            "metadata": {"status": "open", "branch": branch, "number": n}}


MONTH = 24 * 30
# Board order is pick order before ASK-3826: ASK-900 FIRST, so the pre-change
# dry run (--limit 1) names it. It is the only queue-state ticket a run can pick.
TICKETS = [issue("ASK-900", "backlog")]
for n in (901, 902, 903, 904, 905, 907, 931, 932, 933, 941, 951, 952):
    TICKETS.append(issue("ASK-%d" % n, "started", MONTH))
TICKETS.append(issue("ASK-911", "started", 1))       # THE LANE RACE: an hour old, no ledger row
TICKETS.append(issue("ASK-921", "started", 1))       # a lane on a slug branch
TICKETS.append(issue("ASK-942", "started", MONTH, labels=("owner:sana", "needs-scope")))
TICKETS.append(issue("ASK-922", "started", MONTH))     # a STALE lane: a month old, no ledger row
TICKETS.append(issue("ASK-926", "started", MONTH, ("owner:sana", "owner:assaf")))   # the same, and hands off
# ASK-4111, 2026-11-09T01:07:45Z: 12 open sana/ PRs, every one lane work. Six on
# sana/<id> branches whose tickets a lane started 2h ago (no attempts-ledger row:
# the fleet never ran them), five lanes started 2h ago, and one lane started a
# month ago that a lane-mark.py marker holds (case 10).
for n in (1101, 1102, 1103, 1104, 1105, 1106, 1121, 1122, 1123, 1124, 1125):
    TICKETS.append(issue("ASK-%d" % n, "started", 2))
TICKETS.append(issue("ASK-1126", "started", MONTH))
# PR #692 round 1, major: the worker's OWN fresh PRs. Linear moves a ticket to In
# Progress when the worker's PR appears, so each carries a start 0.5h old, and
# each has a ledger row (case 12).
for n in (1201, 1202, 1203, 1204, 1205):
    TICKETS.append(issue("ASK-%d" % n, "started", 0.5))
BOARD = {i["identifier"]: i for i in TICKETS}
# ASK-7806: two Backlog tickets, each with its own open approved PR, present only
# while this flag file exists, so no other case sees them in its pool.
ARMED = os.environ["ARMED_FLAG"]
ARMED_TICKETS = [issue("ASK-%d" % n, "backlog") for n in (1301, 1302, 1303, 1304)]
# Case 14: two tickets on another project. #1401 has its open PR in this repo.
for n in (1401, 1402):
    ARMED_TICKETS.append(dict(issue("ASK-%d" % n, "backlog"), project={"name": "brag"}))
ATTACH = {"uuid-ASK-%d" % n: [pr("sana/ask-%d" % n, n)]
          for n in (901, 902, 903, 904, 905, 911, 931, 932, 933, 941, 942, 951, 952)}
ATTACH["uuid-ASK-921"] = [pr("sana/ask-921-lane-slug", 921)]
# Two open PRs on one ticket: its own and a lane PR. Reworking the own one
# would race the lane, so the hold is NOT excused.
ATTACH["uuid-ASK-907"] = [pr("sana/ask-907", 907), pr("sana/ask-907-lane", 9070)]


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
                fh.write(json.dumps({"mutation": q[:80], "variables": v}) + "\n")
            return self.reply({"errors": [{"message": "fixture: this suite allows no writes"}]})
        if "teams(" in q:
            return self.reply({"data": {"teams": {"nodes": [{"id": "team-fixture", "key": "ASK"}]}}})
        if "projects(" in q:   # each board project has a finish line left (ASK-8352)
            names = {i["project"]["name"] for i in BOARD.values() if i.get("project")}
            return self.reply({"data": {"projects": {"pageInfo": {"hasNextPage": False}, "nodes": [
                {"name": n, "content": "## The work is finished when\n\n- [ ] made-up line"} for n in names]}}})
        if "attachments(" in q:
            return self.reply({"data": {"issue": {"attachments": {"nodes": ATTACH.get(v.get("id"), [])}}}})
        if "issues(filter" in q:
            nodes = [i for i in BOARD.values()
                     if not (i["identifier"] == "ASK-900" and os.path.exists(NO_FRESH))]
            if os.path.exists(ARMED):
                nodes += ARMED_TICKETS
            return self.reply({"data": {"issues": {"nodes": nodes,
                               "pageInfo": {"hasNextPage": False, "endCursor": None}}}})
        if "updatedAt" in q and os.path.exists(ARMED + ".quiet"):   # cases 4d and 4e: quiet for a month
            return self.reply({"data": {"issue": {"updatedAt": ago(MONTH)}}})
        return self.reply({"errors": [{"message": "fixture: unknown query"}]})


srv = HTTPServer(("127.0.0.1", 0), H)
print(srv.server_port, flush=True)
srv.serve_forever()
PY
FIXLOG="$WORK/linear-writes.jsonl"; : > "$FIXLOG"
NO_FRESH="$WORK/no-fresh-issue"
ARMED_FLAG_FILE="$WORK/armed-world"
FIXTURE_LOG="$FIXLOG" NO_FRESH_FLAG="$NO_FRESH" ARMED_FLAG="$ARMED_FLAG_FILE" python3 "$WORK/fixture-server.py" > "$WORK/port" 2> "$WORK/server.err" &
SRV_PID=$!
for _ in $(seq 1 100); do PORT="$(cat "$WORK/port" 2>/dev/null)"; [ -n "${PORT:-}" ] && break; sleep 0.1; done
[ -n "${PORT:-}" ] || { echo "fixture server did not start: $(cat "$WORK/server.err")"; exit 1; }

# --- a real git skeleton, named for its project ----------------------------------
# Its origin reads as https://github.com/x/kipi-system.git, so the worker derives
# the slug x/kipi-system and asks for the open PRs scoped to it, the way every
# dispatch target is asked. insteadOf points that URL at a local bare repo, so
# the worker fetch never leaves the machine. make_skel <parent> local keeps the
# local-path origin: a repo with no GitHub slug (case 5b).
make_skel() {
  local parent="$1" skel="$1/kipi-system" mode="${2:-github}"
  mkdir -p "$parent"
  git init --quiet --bare "$parent/origin.git" && git -C "$parent/origin.git" symbolic-ref HEAD refs/heads/main
  git init --quiet "$skel"
  git -C "$skel" config user.email t@t; git -C "$skel" config user.name t
  mkdir -p "$skel/.claude"; printf '{}\n' > "$skel/.claude/settings.json"
  : > "$skel/seed"; git -C "$skel" add seed .claude/settings.json; git -C "$skel" commit --quiet -m seed
  git -C "$skel" remote add origin "$parent/origin.git"
  git -C "$skel" push --quiet -u origin HEAD:main 2>/dev/null
  if [ "$mode" = "github" ]; then
    git -C "$skel" config url."$parent/origin.git".insteadOf "https://github.com/x/kipi-system.git"
    git -C "$skel" remote set-url origin "https://github.com/x/kipi-system.git"
  fi
  printf '%s' "$skel"
}
SKEL="$(make_skel "$WORK/run")"
STATE="$WORK/state"; mkdir -p "$STATE/worktrees" "$STATE/pr-reviews"
# LANE MARKERS ARE FIXTURES TOO. linear-sync.py lane_marker reads
# ~/.config/kipi/lanes unless KIPI_LANES_DIR says otherwise, so without this a
# real lane's marker on the machine running the suite would change its answer.
# The marker is written by the real producer, lane-mark.py.
LANES="$WORK/lanes"; mkdir -p "$LANES"
KIPI_LANES_DIR="$LANES" python3 "$REPO_SCRIPTS/lane-mark.py" start ASK-1126 --agent fixture-lane --hours 6 >/dev/null

# --- the attempts ledger: who the fleet has run ------------------------------------
# No row for ASK-911 and ASK-921: lane tickets the orchestrator moved by hand.
# ASK-941 has spent its 3 attempts.
python3 - "$STATE/linear-worker-attempts.json" <<'LEDGER'
import json, sys
rows = {"ASK-%d" % n: {"rounds": 1, "count": 1}
        for n in (901, 902, 903, 904, 905, 907, 931, 932, 933, 942, 951, 952,
                  1201, 1202, 1203, 1204, 1205)}
rows["ASK-941"] = {"rounds": 3, "count": 3, "why": "fixture: three failed runs"}
json.dump(rows, open(sys.argv[1], "w"), indent=2)
LEDGER

# --- review records, written with the SAME key derivation the worker uses ---------
# shellcheck disable=SC1091
. "$REPO_SCRIPTS/repo-slug-lib.sh"
# shellcheck disable=SC1091
. "$REPO_SCRIPTS/pr-verdict-lib.sh"
SLUG="$(slug_for_repo "$SKEL" "$SKEL/instance-registry.json")"
[ "$SLUG" = "x/kipi-system" ] \
  && ok "fixture self-test: the skeleton reads as GitHub repo x/kipi-system, so the PR count is scoped" \
  || bad "fixture self-test: the skeleton has a GitHub slug" "slug_for_repo gave '$SLUG'"
GHDIR="$WORK/gh"; mkdir -p "$GHDIR"
review() {  # review <pr> <verdict> <usable-rounds>
  local pr="$1" verdict="$2" rounds="$3" key sha r
  key="$(artifact_key "$SLUG" "$pr")"
  sha="$(printf '%040d' "$pr")"
  printf '{"verdict": "%s", "head_sha": "%s", "degraded": false}\n' "$verdict" "$sha" \
    > "$STATE/pr-reviews/$key.verdict.json"
  for r in $(seq 1 "$rounds"); do
    printf 'VERDICT: %s\n\nFINDINGS:\nmajor|fixture finding %s|x.sh:%s\nEND FINDINGS\n' \
      "$verdict" "$r" "$r" > "$STATE/pr-reviews/$key-2026100${r}-000000.md"
  done
  printf 'CLEAN\n' > "$GHDIR/merge-$pr"; printf '%s\n' "$sha" > "$GHDIR/head-$pr"
}
for n in 901 902 903 904 905 907 911 921 941 942 952; do review "$n" "REQUEST CHANGES" 1; done
for n in 931 932 933; do review "$n" "REQUEST CHANGES" 3; done   # at the round cap
review 951 "APPROVE" 1                                            # approved at its head
rm -f "$STATE/pr-reviews/$(artifact_key "$SLUG" 952).verdict.json" \
      "$STATE/pr-reviews/$(artifact_key "$SLUG" 952)-"*.md        # never reviewed

# Positive self-test of the fixture: the capped PR really reads as 3 usable rounds
# to the reviewer's own predicate, or case 3 would pass for the wrong reason.
CAPPED_ROUNDS=0
for f in "$STATE/pr-reviews/$(artifact_key "$SLUG" 931)-"*.md; do
  review_is_usable "$f" && CAPPED_ROUNDS=$((CAPPED_ROUNDS + 1))
done
[ "$CAPPED_ROUNDS" = "3" ] \
  && ok "fixture self-test: PR #931 holds 3 rounds the reviewer counts as usable" \
  || bad "fixture self-test: PR #931 holds 3 usable rounds" "review_is_usable counted $CAPPED_ROUNDS"

# --- gh: answers from fixture files, logs every call --------------------------------
STUBS="$WORK/bin"; mkdir -p "$STUBS"
cat > "$STUBS/gh" <<'GH'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$WIP_GH_DIR/calls.log"
A="$*"
case "$A" in
  *"pr list"*headRefOid*) [ ! -s "$WIP_GH_DIR/heads" ] || { cat "$WIP_GH_DIR/heads"; exit 0; }; printf '[{"number":922,"headRefName":"sana/ask-922-lane-slug","headRefOid":"%040d"}]' 922; exit 0 ;;
  *"pr list"*"--head sana/ask-922-lane-slug "*) echo 922; exit 0 ;;
  *"pr list"*"--head sana/ask-952 "*) echo 952; exit 0 ;;
  *"pr checks"*) cat "$WIP_GH_DIR/checks" 2>/dev/null; exit 0 ;;
  *"pr list"*"--state open"*)
    if [ "${WIP_GH_FAIL:-0}" = "1" ]; then echo "gh: HTTP 502: Bad Gateway" >&2; exit 1; fi
    cat "$WIP_PRS_FILE" 2>/dev/null; exit 0 ;;
  *"pr view"*)
    n="$(printf '%s' "$A" | grep -oE 'pr view [0-9]+' | grep -oE '[0-9]+')"
    case "$A" in
      *mergeStateStatus*) cat "$WIP_GH_DIR/merge-$n" 2>/dev/null ;;
      *headRefOid*)       cat "$WIP_GH_DIR/head-$n" 2>/dev/null ;;
      *statusCheckRollup*) cat "$WIP_GH_DIR/ci-$n" 2>/dev/null || echo "[]" ;;
    esac ;;
esac
exit 0
GH
printf '#!/usr/bin/env bash\nprintf "ran %%s\\n" "$*" >> "%s/claude-ran.log"\nexit 0\n' "$WORK" > "$STUBS/claude"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-reviewer.sh"
printf '#!/usr/bin/env bash\nexit 0\n' > "$WORK/fake-codex.sh"
printf '#!/usr/bin/env bash\nprintf "NOTIFY %%s\\n" "$*" >> "%s/pages.log"\nexit 0\n' "$WORK" > "$WORK/notify.sh"
chmod +x "$STUBS/gh" "$STUBS/claude" "$WORK/fake-reviewer.sh" "$WORK/fake-codex.sh" "$WORK/notify.sh"

# One line per open PR, the shape `gh pr list ... -q` prints: number, head
# branch, created, url. Oldest first by created date regardless of line order.
prs() {  # prs <file> <number:branch:created-day>...
  local out="$1"; shift; : > "$out"
  local spec n br day
  for spec in "$@"; do
    n="${spec%%:*}"; br="${spec#*:}"; br="${br%:*}"; day="${spec##*:}"
    printf '%s\t%s\t2026-10-%sT12:00:00Z\thttps://github.com/x/kipi-system/pull/%s\n' "$n" "$br" "$day" "$n" >> "$out"
  done
}

run_worker() {  # run_worker <worker-script> <prs-file> <out-file> [worker args...]
  local w="$1" prsf="$2" out="$3"; shift 3
  : > "$GHDIR/calls.log"
  PATH="$STUBS:$PATH" \
    KIPI_SKEL="${WIP_SKEL:-$SKEL}" KIPI_STATE_DIR="${WIP_STATE:-$STATE}" \
    KIPI_LINEAR_API_URL="http://127.0.0.1:$PORT/graphql" \
    KIPI_LINEAR_API_KEY="fixture-key-not-a-secret" \
    KIPI_PR_REVIEWER="bash $WORK/fake-reviewer.sh" \
    KIPI_CODEX_RUNNER="bash $WORK/fake-codex.sh" KIPI_SECOND_RUNNER_FALLBACK="" \
    KIPI_USAGE_BREAKER_CMD="true" KIPI_NOTIFY="$WORK/notify.sh" KIPI_LANES_DIR="$LANES" \
    WIP_GH_DIR="$GHDIR" WIP_PRS_FILE="$prsf" \
    bash "$w" "$@" > "$out" 2>&1
}
flat() { tr '\n' '|' < "$1" | cut -c1-900; }
picks() { grep -oE '\[dry\] would work ASK-[0-9]+' "$1" | grep -oE 'ASK-[0-9]+' | tr '\n' ' '; }

# Scenario PR sets.
prs "$WORK/s1.prs"  "905:sana/ask-905:15" "901:sana/ask-901:01" "902:sana/ask-902:02" \
                    "903:sana/ask-903:03" "904:sana/ask-904:04"
prs "$WORK/s2.prs"  "911:sana/ask-911:01" "902:sana/ask-902:02" "903:sana/ask-903:03" \
                    "904:sana/ask-904:04" "905:sana/ask-905:05" "901:sana/ask-901:06"
prs "$WORK/s3.prs"  "931:sana/ask-931:01" "932:sana/ask-932:02" "933:sana/ask-933:03" \
                    "941:sana/ask-941:04" "942:sana/ask-942:05" "921:sana/ask-921-lane-slug:06"
prs "$WORK/s4.prs"  "960:lessons/weekly-2026-10-01:01" "961:fix/a-human-branch:01" \
                    "902:sana/ask-902:02" "903:sana/ask-903:03" "904:sana/ask-904:04" "905:sana/ask-905:05"
prs "$WORK/s4b.prs" "922:sana/ask-922-lane-slug:01" "902:sana/ask-902:02" "903:sana/ask-903:03" \
                    "904:sana/ask-904:04" "905:sana/ask-905:05"
# ASK-4111 check 1: the 12 lane PRs of 2026-11-09T01:07:45Z, none a worker's.
prs "$WORK/s10.prs" "1101:sana/ask-1101:01" "1102:sana/ask-1102:02" "1103:sana/ask-1103:03" \
                    "1104:sana/ask-1104:04" "1105:sana/ask-1105:05" "1106:sana/ask-1106:06" \
                    "1121:sana/ask-1121-gate:07" "1122:sana/ask-1122-probe:08" "1123:sana/ask-1123-ledger:09" \
                    "1124:sana/ask-1124-ladder:10" "1125:sana/ask-1125-owner:11" "1126:sana/ask-1126-marker:12"
# ASK-4111 check 2: 5 worker-own PRs on stale tickets plus 3 lane-live PRs, one
# of each evidence the board can show: a fresh start on sana/<id>, a fresh start
# on a lane branch, and a lane-mark.py marker on a month-old start.
prs "$WORK/s11.prs" "1101:sana/ask-1101:01" "1121:sana/ask-1121-gate:02" "1126:sana/ask-1126-marker:03" \
                    "901:sana/ask-901:04" "902:sana/ask-902:05" "903:sana/ask-903:06" \
                    "904:sana/ask-904:07" "905:sana/ask-905:08"
# PR #692 round 1, major: five worker-own PRs whose tickets the worker started.
# Created 30 minutes ago, as the worker's PR and Linear's In Progress move come
# together (PR #692 round 2, minor: day-of-October dates made them 39 days old,
# so the run took the backstop branch instead of the hold the case narrates).
FRESH="$(python3 -c 'import datetime as d;print((d.datetime.now(d.timezone.utc)-d.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))')"
: > "$WORK/s12.prs"
for n in 1201 1202 1203 1204 1205; do
  printf '%s\tsana/ask-%s\t%s\thttps://github.com/x/kipi-system/pull/%s\n' "$n" "$n" "$FRESH" "$n" >> "$WORK/s12.prs"
done
prs "$WORK/s7.prs"  "951:sana/ask-951:01" "952:sana/ask-952:02" "907:sana/ask-907:03" \
                    "903:sana/ask-903:04" "904:sana/ask-904:05"

echo "== worker open PRs (worker under test: $WORKER)"

# ============================================================================
# 1. FIVE OPEN PRs AND A READY TICKET: both are named, the rework first
# ============================================================================
run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s1.out" --limit 2
if [ "$(picks "$WORK/s1.out")" = "ASK-901 ASK-900 " ]; then
  ok "case 1: at 5 open own PRs one rework (#901, the oldest) and the new ticket ASK-900 are both picked"
else
  bad "case 1: 5 open PRs hold no new ticket" "picks: $(picks "$WORK/s1.out"). Output: $(flat "$WORK/s1.out")"
fi
grep -qE '\[dry\] would work ASK-901 \(attempt 2/3\) -- rework PR #901, the oldest movable of 5 open own PRs' "$WORK/s1.out" \
  && ok "case 1b: the dry line names the PR it reworks" \
  || bad "case 1b: the dry line names #901" "$(grep 'would work' "$WORK/s1.out")"
grep -q 'open PRs: 5 own in x/kipi-system, 0 more with a live run or lane; no count holds a ticket or closes a PR' "$WORK/s1.out" \
  && ! grep -q 'would release' "$WORK/s1.out" \
  && ok "case 1c: the run says no count holds a ticket, and closes nothing" \
  || bad "case 1c: the open PR line" "$(grep -i 'open PRs\|release' "$WORK/s1.out" | head -3 | tr '\n' '|')"

# 1d. WHILE A REWORK RUNS, NEW TICKETS LEAD. The dispatcher takes the first line, so a
# rework that always led would take every lane of a repo with many old PRs. A live run
# whose claim is older than its PR is a new build that opened it, and does not count.
claim_at() {  # claim_at <iso>: ASK-905 is claimed by a live run (this shell) since <iso>
  mkdir -p "$STATE/worktrees/ask-905"
  python3 - "$STATE/worktrees/ask-905/.linear-claims.json" "$$" "$1" <<'CLAIM'
import json, socket, sys
json.dump({"issue_id": "ASK-905", "agent": "sana", "session": "worker-fixture", "acquired_at": sys.argv[3],
           "holder_pid": int(sys.argv[2])}, open(sys.argv[1], "w"))
CLAIM
}
claim_at "2026-12-01T00:00:00Z"
run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s1d.out" --limit 2
claim_at "2026-09-01T00:00:00Z"
run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s1d2.out" --limit 2
rm "$STATE/worktrees/ask-905/.linear-claims.json"
[ "$(picks "$WORK/s1d.out")" = "ASK-900 ASK-901 " ] \
  && ok "case 1d: with a rework running the new ticket leads and the next rework follows" \
  || bad "case 1d: a running rework puts new tickets first" "picks: $(picks "$WORK/s1d.out"). $(grep 'in work' "$WORK/s1d.out" | cut -c1-300)"
[ "$(picks "$WORK/s1d2.out")" = "ASK-901 ASK-900 " ] \
  && ok "case 1d-b: a run that is a new build with its own PR does not hold the rework back" \
  || bad "case 1d-b: a new build is not a rework" "picks: $(picks "$WORK/s1d2.out")"

# 1e. THE EMPTY QUEUE (PR #613 review round 1, major 2). With nothing ready the
# run used to end at "nothing ready" above the PR block, so old PRs waited on new
# tickets and no fire went back to one.
: > "$NO_FRESH"
run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s1e.out" --limit 1
rm -f "$NO_FRESH"
if grep -q 'worker: 0 ready issue' "$WORK/s1e.out" \
   && grep -q '\[dry\] would work ASK-901 .*-- rework PR #901' "$WORK/s1e.out"; then
  ok "case 1e: with an empty queue the oldest own PR #901 is the pick"
else
  bad "case 1e: an empty queue still drains the pile" "picks: $(picks "$WORK/s1e.out"). Output: $(flat "$WORK/s1e.out")"
fi

# 1f. THE SET-ASIDE LIST REACHES THE REWORK PICK (ASK-3993, PR #651 round 1,
# major). The dispatcher sets an issue aside for a day after a branch refusal.
# Without this the set-aside ASK-901 came straight back as the pick and was refused every tick.
KIPI_PICK_EXCLUDE="ASK-901" run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s1f.out" --limit 1
if [ "$(picks "$WORK/s1f.out")" = "ASK-902 " ] && ! grep -q 'would work ASK-901' "$WORK/s1f.out"; then
  ok "case 1f: a set-aside issue is passed over; the next oldest own PR #902 is the pick"
else
  bad "case 1f: the rework pick honours the set-aside list" "picks: $(picks "$WORK/s1f.out"). Output: $(flat "$WORK/s1f.out")"
fi

# 1g. A TERMINAL REASON IS NOT MASKED BY THE SET-ASIDE LIST (ASK-3993 follow-up,
# PR #651 round 2, minor). The capped PR #931 stays "at the review round cap"
# even when ASK-931 is set aside; the list holds only a PR that would otherwise be reworked.
KIPI_PICK_EXCLUDE="ASK-931" run_worker "$WORKER" "$WORK/s3.prs" "$WORK/s1g.out" --limit 1
if grep -q '#931 (ASK-931): at the review round cap' "$WORK/s1g.out" \
   && ! grep -q 'would release' "$WORK/s1g.out" \
   && ! grep -q '#931 (ASK-931): set aside' "$WORK/s1g.out"; then
  ok "case 1g: a capped PR keeps its cap reason though its ticket is set aside"
else
  bad "case 1g: the set-aside list does not mask a terminal reason" "$(grep -E '#931|release' "$WORK/s1g.out" | head -3 | tr '\n' '|')"
fi

# ============================================================================
# 2. TRAP 1, THE LANE RACE: the oldest own PR's ticket was started an hour ago
# ============================================================================
run_worker "$WORKER" "$WORK/s2.prs" "$WORK/s2.out" --limit 1
if grep -q '\[dry\] would work ASK-911 ' "$WORK/s2.out"; then
  bad "case 2 (trap 1): the PR of a ticket started 1 hour ago is skipped" \
      "THE DEFECT: the rework pick took ASK-911 and would race a live lane"
else
  ok "case 2 (trap 1): the PR of a ticket started 1 hour ago (no ledger row) is skipped"
fi
grep -q '\[dry\] would work ASK-902 .*-- rework PR #902' "$WORK/s2.out" \
  && ok "case 2b: the pick moves on to the next oldest, #902 (ASK-902)" \
  || bad "case 2b: the pick is #902" "picks: $(picks "$WORK/s2.out"). Output: $(flat "$WORK/s2.out")"
grep -q 'in work: #911 (ASK-911): started 1[.][0-9]h ago, inside the 24h lane window' "$WORK/s2.out" \
  && ok "case 2c: the line of PRs in work names #911 and the 24h lane window (ASK-4111)" \
  || bad "case 2c: the skip reason for #911" "$(grep 'lane-live\|passed over' "$WORK/s2.out")"

# ============================================================================
# 3. TRAP 2: every PR is capped or held -> none is offered, none is closed
# ============================================================================
run_worker "$WORKER" "$WORK/s3.prs" "$WORK/s3.out" --limit 2
if [ "$(picks "$WORK/s3.out")" = "ASK-900 " ] && ! grep -q 'would release' "$WORK/s3.out"; then
  ok "case 3 (trap 2): with every PR capped or held the new ticket starts and no PR is closed"
else
  bad "case 3 (trap 2): capped and held PRs hold nothing and stay open" "picks: $(picks "$WORK/s3.out"). $(grep release "$WORK/s3.out" | head -2)"
fi
grep -q '#931 (ASK-931): at the review round cap (3 of 3 usable rounds)' "$WORK/s3.out" \
  && ok "case 3c: the capped PR is named with the reviewer's own count" \
  || bad "case 3c: #931 named as capped" "$(grep 'not offered' "$WORK/s3.out")"
grep -q '#941 (ASK-941): 3/3 attempts spent' "$WORK/s3.out" \
  && grep -q '#942 (ASK-942): ticket labelled needs-scope' "$WORK/s3.out" \
  && grep -q 'in work: #921 (sana/ask-921-lane-slug): started 1[.][0-9]h ago' "$WORK/s3.out" \
  && ok "case 3d: the held PRs are named: attempt cap, needs-scope; the live lane is named too" \
  || bad "case 3d: held PRs named" "$(grep 'not offered\|in work' "$WORK/s3.out")"

# The same world under --apply and no ready ticket: nothing runs, closes or is written.
rm -f "$WORK/claude-ran.log"; : > "$FIXLOG"; : > "$NO_FRESH"
run_worker "$WORKER" "$WORK/s3.prs" "$WORK/s3-apply.out" --apply --limit 1
rm -f "$NO_FRESH"
if [ ! -e "$WORK/claude-ran.log" ] && ! grep -q '^.* start ASK-' "$WORK/s3-apply.out" \
   && ! grep -q 'pr close' "$GHDIR/calls.log" && [ ! -s "$FIXLOG" ]; then
  ok "case 3e: --apply runs no agent, closes no capped PR and writes nothing to Linear"
else
  bad "case 3e: --apply leaves capped PRs alone" \
      "claude ran: $(cat "$WORK/claude-ran.log" 2>/dev/null | head -2). $(grep 'pr close' "$GHDIR/calls.log" | head -1 | cut -c1-120) Output: $(flat "$WORK/s3-apply.out")"
fi

# 3g. THE FIRST LIVE DRY RUN'S SCAR. Its state dir linked pr-reviews as a
# symlink, plain BSD find did not descend it, #543 read as 0 rounds instead of
# 3, and the capped PR was picked. The reviewer counts with a glob, which
# follows the link, so the worker must count the same set either way.
LSTATE="$WORK/state-linked"; mkdir -p "$LSTATE"
cp "$STATE/linear-worker-attempts.json" "$LSTATE/"
ln -s "$STATE/worktrees" "$LSTATE/worktrees"; ln -s "$STATE/pr-reviews" "$LSTATE/pr-reviews"
WIP_STATE="$LSTATE" run_worker "$WORKER" "$WORK/s3.prs" "$WORK/s3g.out" --limit 1
if ! grep -q '\[dry\] would work ASK-9[1-9]' "$WORK/s3g.out" && [ "$(grep -o 'at the review round cap' "$WORK/s3g.out" | grep -c .)" = "3" ]; then
  ok "case 3g: a symlinked reviews dir still reads the capped PRs as capped"
else
  bad "case 3g: a symlinked reviews dir reads the cap" "picks: $(picks "$WORK/s3g.out"). Output: $(flat "$WORK/s3g.out")"
fi

# ============================================================================
# 4. TRAP 3: only fleet-own PRs are read
# ============================================================================
run_worker "$WORKER" "$WORK/s4.prs" "$WORK/s4.out" --limit 1
grep -q '\[dry\] would work ASK-902 .*-- rework PR #902' "$WORK/s4.out" && grep -q 'open PRs: 4 own in ' "$WORK/s4.out" \
  && ok "case 4 (trap 3): a lessons and a human PR, both older, are left alone; 4 own PRs, #902 is offered" \
  || bad "case 4 (trap 3): lessons and human PRs are not ours" "picks: $(picks "$WORK/s4.out"). $(grep 'open PRs' "$WORK/s4.out" | head -2)"
# The worker commits only onto sana/<id> (converge.sh:123), so a stale lane PR on a
# slug branch is named and never offered.
run_worker "$WORKER" "$WORK/s4b.prs" "$WORK/s4b.out" --limit 1
grep -q '\[dry\] would work ASK-902 .*-- rework PR #902' "$WORK/s4b.out" && ! grep -q 'would release' "$WORK/s4b.out" \
  && ok "case 4c: a stale sana/ lane PR is never the rework pick and is not closed" \
  || bad "case 4c: a stale lane PR" "picks: $(picks "$WORK/s4b.out"). Output: $(flat "$WORK/s4b.out")"

# Chief PR 1054: at the review cap too, and still the one PR only a worker can cut.
review 922 "REQUEST CHANGES" 3; cp -R "$STATE" "$WORK/state4d"   # its own state: the later cases have no refusal
git -C "$SKEL" push -q origin HEAD:refs/heads/sana/ask-922-lane-slug
python3 "$REPO_SCRIPTS/review-rounds.py" refuse --dir "$WORK/state4d/pr-reviews" --slug "$SLUG" --pr 922 --head "$(printf '%040d' 922)" \
  --reason "too big: 2375 changed lines, the limit is 300 (tests count)" --next-actor linear-worker.sh
: > "$ARMED_FLAG_FILE.quiet"
WIP_STATE="$WORK/state4d" run_worker "$WORKER" "$WORK/s4b.prs" "$WORK/s4d.out" --limit 1
grep -q 'next actor ASK-922: cut -- PR #922 .* is too big: this run cuts the ticket' "$WORK/s4d.out" \
  && [ "$(picks "$WORK/s4d.out")" = "ASK-922 " ] \
  && ok "case 4d: a lane PR refused as too big is offered for its cut" \
  || bad "case 4d: a too big lane PR has no mover" "picks: $(picks "$WORK/s4d.out"). $(grep 'ASK-922\|#922' "$WORK/s4d.out")"
python3 "$REPO_SCRIPTS/review-rounds.py" refuse --dir "$WORK/state4d/pr-reviews" --slug "$SLUG" --pr 926 --head "$(printf '%040d' 926)" \
  --reason "too big: 2375 changed lines, the limit is 300 (tests count)" --next-actor linear-worker.sh
prs "$WORK/s4e.prs" "926:sana/ask-926-lane-slug:01"; printf '%040d\n' 926 > "$GHDIR/head-926"
WIP_STATE="$WORK/state4d" run_worker "$WORKER" "$WORK/s4e.prs" "$WORK/s4e.out" --limit 1
# PR 1975 review: with a PR on sana/<id> too, the ticket's next step is that one, so the one offer is not spent here.
printf '[{"number":922,"headRefName":"sana/ask-922-lane-slug","headRefOid":"%040d"},{"number":923,"headRefName":"sana/ask-922","headRefOid":"1"}]' 922 > "$GHDIR/heads"
WIP_STATE="$WORK/state4d" run_worker "$WORKER" "$WORK/s4b.prs" "$WORK/s4f.out" --limit 1
: > "$GHDIR/heads"; mv "$ARMED_FLAG_FILE.quiet" "$WORK/quiet-was"
[ "$(picks "$WORK/s4f.out")" = "ASK-902 " ] && ok "case 4f: a too big lane PR beside sana/<id> does not use up the offer" \
  || bad "case 4f: the offer goes to a PR the run skips" "picks: $(picks "$WORK/s4f.out"). $(grep '922' "$WORK/s4f.out")"
# PR 1975 review: the walk passed a red head nobody read over as unreviewed, so worker-red was never asked (chief PR 1202).
git -C "$SKEL" push -q origin HEAD:refs/heads/sana/ask-952; prs "$WORK/s4g.prs" "952:sana/ask-952:01"
echo '[{"name":"validate","bucket":"fail"}]' > "$GHDIR/checks"
python3 "$REPO_SCRIPTS/attempts-ledger.py" "$WORK/state4d/linear-worker-attempts.json" claim-flag ASK-952 "gate20_review_pr952_$(printf '%040d' 952 | cut -c1-12)" >/dev/null
WIP_STATE="$WORK/state4d" run_worker "$WORKER" "$WORK/s4g.prs" "$WORK/s4g.out" --limit 1
python3 "$REPO_SCRIPTS/attempts-ledger.py" "$WORK/state4d/linear-worker-attempts.json" claim-flag ASK-952 ladder_hold >/dev/null
WIP_STATE="$WORK/state4d" run_worker "$WORKER" "$WORK/s4g.prs" "$WORK/s4h.out" --limit 1; : > "$GHDIR/checks"
! grep -q 'offers a rework of PR #952' "$WORK/s4h.out" && grep -q '#952.*held by cap-ladder.py' "$WORK/s4h.out" \
  && ok "case 4h: a ticket the ladder holds does not use up the offer" \
  || bad "case 4h: the offer goes to a held ticket" "$(grep '952' "$WORK/s4h.out")"
grep -q 'next actor ASK-952: worker-red' "$WORK/s4g.out" && [ "$(picks "$WORK/s4g.out")" = "ASK-952 " ] \
  && ok "case 4g: a red head nobody read is offered for its repair" \
  || bad "case 4g: a red unread PR has no mover" "picks: $(picks "$WORK/s4g.out"). $(grep '952' "$WORK/s4g.out")"
! grep -q 'rework PR #926' "$WORK/s4e.out" && grep -q '#926.*lane branch' "$WORK/s4e.out" \
  && ok "case 4e: the same PR of a ticket no worker may take stays where it is" \
  || bad "case 4e: a hands-off ticket is cut" "picks: $(picks "$WORK/s4e.out"). $(grep '926' "$WORK/s4e.out")"

# ============================================================================
# 5. GitHub does not answer: an outage, not a count
# ============================================================================
WIP_GH_FAIL=1 run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s5.out" --limit 1
if ! grep -q '\[dry\] would work' "$WORK/s5.out" \
   && grep -q 'open PRs: could not list the open own PRs' "$WORK/s5.out"; then
  ok "case 5: when gh cannot list PRs, nothing starts and the run says why"
else
  bad "case 5: a failed PR count starts nothing" "picks: $(picks "$WORK/s5.out"). Output: $(flat "$WORK/s5.out")"
fi

# 5c. A STOP NOBODY IS TOLD ABOUT IS A SILENT HALT (PR #613 review round 1,
# major 1). The failed count pages ONCE per outage, carries gh's own words,
# keeps them off stdout (kipi-dispatch.sh greps it for "authentication"), and a
# good count re-arms the page for the next outage.
GSTATE="$WORK/state-gh"; mkdir -p "$GSTATE"
cp "$STATE/linear-worker-attempts.json" "$GSTATE/"
ln -s "$STATE/worktrees" "$GSTATE/worktrees"; ln -s "$STATE/pr-reviews" "$GSTATE/pr-reviews"
: > "$WORK/pages.log"
WIP_STATE="$GSTATE" WIP_GH_FAIL=1 run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s5c-1.out" --limit 1
WIP_STATE="$GSTATE" WIP_GH_FAIL=1 run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s5c-2.out" --limit 1
P1="$(grep -c 'could not list the open PRs' "$WORK/pages.log")"
if [ "$P1" = "1" ] && grep -q 'gh said: gh: HTTP 502: Bad Gateway' "$WORK/pages.log"; then
  ok "case 5c: two failed counts in one outage page once, and the page carries gh's own words"
else
  bad "case 5c: one page per outage, with gh's words" "pages: $P1. Log: $(tr '\n' '|' < "$WORK/pages.log" | cut -c1-500)"
fi
if grep -q 'HTTP 502' "$WORK/s5c-1.out"; then
  bad "case 5c-b: gh's words stay off stdout" "stdout carried them: $(grep 'HTTP 502' "$WORK/s5c-1.out")"
else
  ok "case 5c-b: gh's words stay off stdout, where kipi-dispatch.sh greps for a Linear outage"
fi
WIP_STATE="$GSTATE" run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s5c-3.out" --limit 1
WIP_STATE="$GSTATE" WIP_GH_FAIL=1 run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s5c-4.out" --limit 1
P2="$(grep -c 'could not list the open PRs' "$WORK/pages.log")"
[ "$P2" = "2" ] \
  && ok "case 5c-c: a good count ends the outage, so the next failure pages again" \
  || bad "case 5c-c: a good count re-arms the page" "pages after outage, recovery, outage: $P2"
# The empty queue too: the uncounted pile still pages with nothing ready.
GSTATE2="$WORK/state-gh2"; mkdir -p "$GSTATE2"; cp "$STATE/linear-worker-attempts.json" "$GSTATE2/"
: > "$WORK/pages.log"; : > "$NO_FRESH"
WIP_STATE="$GSTATE2" WIP_GH_FAIL=1 run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s5c-5.out" --limit 1
rm -f "$NO_FRESH"
[ "$(grep -c 'could not list the open PRs' "$WORK/pages.log")" = "1" ] \
  && ok "case 5c-d: with an empty queue a failed count still pages" \
  || bad "case 5c-d: empty queue, failed count, page" "$(flat "$WORK/s5c-5.out")"

# 5b. A repo with no GitHub slug: an unscoped gh call would bind to the cwd and
# count SOME OTHER repo (the first run of test-worker-project-scope.sh counted
# the real kipi-system PRs for a fixture). Not asked, and the run says so.
NOSLUG_SKEL="$(make_skel "$WORK/noslug" local)"
WIP_SKEL="$NOSLUG_SKEL" run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s5b.out" --limit 1
if grep -q '\[dry\] would work ASK-900 ' "$WORK/s5b.out" && ! grep -q -- '--state open' "$GHDIR/calls.log" \
   && grep -q 'has no GitHub slug, so its open PRs are not read' "$WORK/s5b.out"; then
  ok "case 5b: a repo with no GitHub slug takes no unscoped PR count and says why"
else
  bad "case 5b: no slug, no unscoped count" "picks: $(picks "$WORK/s5b.out"); gh calls: $(tr '\n' '|' < "$GHDIR/calls.log"). Output: $(flat "$WORK/s5b.out")"
fi

# ============================================================================
# 6. --issue is a driver override (converge, the redrives): no PR list is read
# ============================================================================
run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s6.out" --issue ASK-900 --limit 1
if grep -q '\[dry\] would work ASK-900 ' "$WORK/s6.out" && ! grep -q -- '--state open' "$GHDIR/calls.log"; then
  ok "case 6: an explicit --issue is not second-guessed and no PR count is taken"
else
  bad "case 6: --issue bypasses the ceiling" "picks: $(picks "$WORK/s6.out"); gh calls: $(tr '\n' '|' < "$GHDIR/calls.log")"
fi

# ============================================================================
# 7. Movable means a worker round would change something
# ============================================================================
run_worker "$WORKER" "$WORK/s7.prs" "$WORK/s7.out" --limit 1
grep -q '\[dry\] would work ASK-903 .*-- rework PR #903' "$WORK/s7.out" \
  && ok "case 7: approved-at-head, never-reviewed and a ticket with a second open PR are passed over; #903 is picked" \
  || bad "case 7: the pick is #903" "picks: $(picks "$WORK/s7.out"). Output: $(flat "$WORK/s7.out")"
grep -q '#951 (ASK-951): approved at its head' "$WORK/s7.out" \
  && grep -q '#952 (ASK-952): no recorded review verdict' "$WORK/s7.out" \
  && grep -q '#907 (ASK-907): ticket held: open PR https://github.com/x/kipi-system/pull/' "$WORK/s7.out" \
  && ok "case 7b: each passed-over PR says why" \
  || bad "case 7b: reasons named" "$(grep 'passed over' "$WORK/s7.out")"

# ============================================================================
# 8. Dry runs write nothing
# ============================================================================
: > "$FIXLOG"
run_worker "$WORKER" "$WORK/s1.prs" "$WORK/s8.out" --limit 1
[ ! -s "$FIXLOG" ] && ok "case 8: a dry run with 5 open PRs wrote nothing to Linear" \
                   || bad "case 8: no Linear writes on a dry run" "$(cat "$FIXLOG")"

# ============================================================================
# 10. ASK-4111: a PR somebody works on is left alone, and the evidence is named
# ============================================================================
run_worker "$WORKER" "$WORK/s10.prs" "$WORK/s10.out" --limit 2
[ "$(picks "$WORK/s10.out")" = "ASK-900 " ] \
  && grep -q 'open PRs: 0 own in x/kipi-system, 12 more with a live run or lane' "$WORK/s10.out" \
  && ok "case 10: 12 lane PRs and a ready ticket: ASK-900 is the only pick" \
  || bad "case 10: lane PRs are left alone" "picks: $(picks "$WORK/s10.out"). $(grep 'open PRs' "$WORK/s10.out" | head -2 | cut -c1-400 | tr '\n' '|')"
grep -q 'in work: .*#1126 (sana/ask-1126-marker): lane marker: fixture-lane holds ASK-1126 until' "$WORK/s10.out" \
  && grep -q 'in work: #1101 (ASK-1101): started 2[.][0-9]h ago, inside the 24h lane window' "$WORK/s10.out" \
  && ok "case 10c: each names its evidence: a fresh start, or a lane-mark.py marker on a month-old start" \
  || bad "case 10c: the evidence is named" "$(grep 'in work' "$WORK/s10.out" | cut -c1-600)"
run_worker "$WORKER" "$WORK/s11.prs" "$WORK/s11.out" --limit 2
[ "$(picks "$WORK/s11.out")" = "ASK-901 ASK-900 " ] \
  && ok "case 11: beside 3 older lane PRs the rework pick is the oldest worker-own PR #901" \
  || bad "case 11: the rework pick is #901" "picks: $(picks "$WORK/s11.out"). Output: $(flat "$WORK/s11.out")"

# ============================================================================
# 12. THE WORKER'S OWN START IS NOT A LANE (PR #692 round 1, major)
# ============================================================================
# Linear moves a ticket to In Progress when the worker's PR appears, so every PR the
# worker pushed in the last day has a fresh start stamp. A ledger row on a sana/<id>
# ticket is the proof the fleet ran it. An unreadable or absent ledger proves nothing
# either way (round 2, major), so it never turns the worker's own PRs into lanes.
for shape in good corrupt absent; do
  LST="$STATE"
  if [ "$shape" != "good" ]; then
    LST="$WORK/state-ledger-$shape"; mkdir -p "$LST"
    ln -s "$STATE/worktrees" "$LST/worktrees"; ln -s "$STATE/pr-reviews" "$LST/pr-reviews"
    [ "$shape" = "corrupt" ] && printf '%s' '{not json' > "$LST/linear-worker-attempts.json"
  fi
  WIP_STATE="$LST" run_worker "$WORKER" "$WORK/s12.prs" "$WORK/s12-$shape.out" --limit 1
  if grep -q 'open PRs: 5 own in x/kipi-system, 0 more with a live run or lane' "$WORK/s12-$shape.out" \
     && ! grep -q 'would release' "$WORK/s12-$shape.out"; then
    ok "case 12-$shape: with a $shape attempts ledger the worker's own fresh PRs are not read as lanes, and none is closed"
  else
    bad "case 12-$shape: the worker's own fresh PRs" "$(grep 'open PRs\|release' "$WORK/s12-$shape.out" | head -2 | cut -c1-400 | tr '\n' '|')"
  fi
done

# ============================================================================
# 13. AN APPROVED AND ARMED PR GETS NO RUN (ASK-7806)
# ============================================================================
# ASK-1301..1303 are Backlog with one open own PR each. #1301 is approved at its
# head and its auto-merge record says armed. #1302 is approved with no record, so
# its run is still needed (that run arms it). #1303 is armed but its review asked
# for changes, so its run is the rework. #1304 is approved and armed but its CI is
# red, so its run is still the one that writes the receipt and re-asks GitHub. ASK-7494 was dispatched 15 times in
# 7 days on one approved, armed PR, the measured shape.
prs "$WORK/s13.prs" "1301:sana/ask-1301:01" "1302:sana/ask-1302:02" "1303:sana/ask-1303:03" "1304:sana/ask-1304:04"
review 1301 "APPROVE" 1; review 1302 "APPROVE" 1; review 1303 "REQUEST CHANGES" 1
printf 'armed\n' > "$STATE/pr-reviews/$(artifact_key "$SLUG" 1301).automerge"
printf 'armed\n' > "$STATE/pr-reviews/$(artifact_key "$SLUG" 1303).automerge"
review 1304 "APPROVE" 1; printf 'armed\n' > "$STATE/pr-reviews/$(artifact_key "$SLUG" 1304).automerge"
printf '[{"name":"validate","status":"IN_PROGRESS","conclusion":""}]\n' > "$GHDIR/ci-1301"
printf '[{"name":"validate","status":"COMPLETED","conclusion":"FAILURE"}]\n' > "$GHDIR/ci-1304"
# #951 is approved and armed too, but its ticket is In Progress, so it was never in
# the pool: no skip line may claim it (PR #1384 review, minor).
printf 'armed\n' > "$STATE/pr-reviews/$(artifact_key "$SLUG" 951).automerge"
rm -f "$STATE/pr-reviews/$(artifact_key "$SLUG" 1302).automerge"
: > "$ARMED_FLAG_FILE"; : > "$NO_FRESH"
run_worker "$WORKER" "$WORK/s13.prs" "$WORK/s13.out" --limit 4
prs "$WORK/s13b.prs" "951:sana/ask-951:01" "1302:sana/ask-1302:02"
printf '[{"name":"validate","status":"IN_PROGRESS","conclusion":""}]\n' > "$GHDIR/ci-951"
run_worker "$WORKER" "$WORK/s13b.prs" "$WORK/s13b.out" --limit 2
rm -f "$ARMED_FLAG_FILE" "$NO_FRESH"
if ! grep -q 'pick: skip ASK-951' "$WORK/s13b.out" && grep -q 'would work ASK-' "$WORK/s13b.out"; then
  ok "13b: an approved, armed PR whose ticket is not in the pool gets no skip line"
else
  bad "13b: no skip line outside the pool" "picks: '$(picks "$WORK/s13b.out")'; $(grep 'pick: skip' "$WORK/s13b.out" | head -2 | tr '\n' '|')"
fi
P13="$(picks "$WORK/s13.out")"
if [ "$P13" = "ASK-1303 ASK-1302 ASK-1304 " ] && grep -q 'pick: skip ASK-1301: PR #1301 is approved at its head and auto-merge is armed' "$WORK/s13.out"; then
  ok "13: the approved, armed PR's ticket is not picked; the rework #1303 leads, approved-unarmed and armed-with-red-CI follow"
else
  bad "13: approved and armed -> no run" "picks: '$P13'; $(grep -E 'pick: skip|open PRs' "$WORK/s13.out" | head -3 | cut -c1-300 | tr '\n' '|')"
fi

# ============================================================================
# 14. A PR IS REPAIRED IN THE REPO IT LIVES IN (ASK-7974)
# ============================================================================
# ASK-1401 is on another project and its red PR is here: this worker takes it, or no
# worker does. ASK-1402 is on that project too, with no PR here: never picked.
prs "$WORK/s14.prs" "1401:sana/ask-1401:01"
review 1401 "REQUEST CHANGES" 1
: > "$ARMED_FLAG_FILE"; : > "$NO_FRESH"
run_worker "$WORKER" "$WORK/s14.prs" "$WORK/s14.out" --limit 8
rm -f "$ARMED_FLAG_FILE" "$NO_FRESH"
P14="$(picks "$WORK/s14.out")"
case " $P14" in
  *" ASK-1402 "*) bad "14: a ticket of another project without a PR here" "picks: '$P14'" ;;
  " ASK-1401 "*) ok "14: the PR in this repo leads though its ticket is on another project, and that project's fresh ticket is not picked" ;;
  *) bad "14: the PR in this repo is repaired here" "picks: '$P14'; $(grep 'open PRs' "$WORK/s14.out" | head -3 | cut -c1-400 | tr '\n' '|')" ;;
esac

# ============================================================================
# 9. NEGATIVE SELF-TESTS: each rule above can fail
# ============================================================================
MUT="$WORK/mut/scripts"; mkdir -p "$WORK/mut"
cp -R "$REPO_SCRIPTS" "$MUT"
# The copy sits outside the repo, so claude_failover.py cannot find plugins/kipi-core beside it
# (ASK-7551: fleet_door.py died on that import and every mutant read as survived).
export PYTHONPATH="$REPO_SCRIPTS/../../../plugins/kipi-core${PYTHONPATH:+:$PYTHONPATH}"
mutate() {  # mutate <old> <new>: one exact replacement in the mutant worker
  python3 - "$MUT/linear-worker.sh" "$1" "$2" <<'PY'
import sys
p, old, new = sys.argv[1], sys.argv[2], sys.argv[3]
s = open(p).read()
assert s.count(old) == 1, "mutation anchor not found exactly once: " + old
open(p, "w").write(s.replace(old, new))
PY
}
restore() { cp "$REPO_SCRIPTS/linear-worker.sh" "$MUT/linear-worker.sh"; }

# 9a. a PR count that holds new tickets again: case 1 must go red.
if mutate 'fresh = [] if sys.argv[4] == "1" else' 'fresh = [] if sys.argv[4] == "1" or d["wip"]["count"] >= 5 else'; then
  run_worker "$MUT/linear-worker.sh" "$WORK/s1.prs" "$WORK/m.out" --limit 2
  grep -q '\[dry\] would work ASK-900 ' "$WORK/m.out" \
    && bad "mutant 9a survived" "picks: $(picks "$WORK/m.out")" \
    || ok "mutant killed: a count of 5 that drops the new tickets hides ASK-900, so case 1 can go red"
else
  bad "mutant 9a: anchor" "the feed rewrite moved"
fi
restore

# 9a-b. a new build counted as a rework: case 1d-b must go red.
if mutate 'return str(json.load(fh).get("acquired_at") or "") > r["created_at"]' 'return True'; then
  claim_at "2026-09-01T00:00:00Z"
  run_worker "$MUT/linear-worker.sh" "$WORK/s1.prs" "$WORK/m.out" --limit 2
  rm "$STATE/worktrees/ask-905/.linear-claims.json"
  [ "$(picks "$WORK/m.out")" = "ASK-900 ASK-901 " ] \
    && ok "mutant killed: a new build read as a rework puts the old PRs last, so case 1d-b can go red" \
    || bad "mutant 9a-b survived" "picks: $(picks "$WORK/m.out")"
else
  bad "mutant 9a-b: anchor" "the claim compare moved"
fi
restore

# 9b. no ticket rule: case 7 must go red. Since ASK-4111 an hour-old ticket's PR
# is left out before the ticket rule is asked, so the race this pins is the one
# the rule still owns: #907 sits beside a lane PR on its ticket.
if mutate 'r["kind"], r["hold"] = rework_hold(r["issue"], r["url"])' 'r["kind"], r["hold"] = "", ""'; then
  run_worker "$MUT/linear-worker.sh" "$WORK/s7.prs" "$WORK/m.out" --limit 1
  grep -q '\[dry\] would work ASK-907 ' "$WORK/m.out" \
    && ok "mutant killed: without the ASK-3825 ticket rule #907 is picked beside a lane PR, so case 7 can go red" \
    || bad "mutant 9b survived" "picks: $(picks "$WORK/m.out")"
else
  bad "mutant 9b: anchor" "the ticket rule call moved"
fi
restore

# 9c. no round-cap check: case 3 must go red.
if mutate '[ "$rounds" -ge "$REVIEW_MAX_ROUNDS" ]' '[ "$rounds" -ge 999 ]'; then
  run_worker "$MUT/linear-worker.sh" "$WORK/s3.prs" "$WORK/m.out" --limit 1
  grep -q '\[dry\] would work ASK-931 ' "$WORK/m.out" \
    && ok "mutant killed: without the round-cap check the capped PR #931 is picked, so case 3 can go red" \
    || bad "mutant 9c survived" "picks: $(picks "$WORK/m.out")"
else
  bad "mutant 9c: anchor" "the round-cap compare moved"
fi
restore

# 9d. every open PR counts: case 4 must go red.
if mutate 'r["branch"].startswith(OWN_PREFIX)' 'True'; then
  run_worker "$MUT/linear-worker.sh" "$WORK/s4.prs" "$WORK/m.out" --limit 1
  grep -q 'open PRs: 4 own in ' "$WORK/m.out" \
    && bad "mutant 9d survived" "every PR read, and still 4 own" \
    || ok "mutant killed: reading lessons and human PRs as ours counts 6, so case 4 can go red"
else
  bad "mutant 9d: anchor" "the own-branch filter moved"
fi
restore

# 9e. plain find on the reviews dir: case 3g must go red.
if mutate 'find -H "$REVIEWS_DIR"' 'find "$REVIEWS_DIR"'; then
  WIP_STATE="$LSTATE" run_worker "$MUT/linear-worker.sh" "$WORK/s3.prs" "$WORK/m.out" --limit 1
  grep -q '\[dry\] would work ASK-931 ' "$WORK/m.out" \
    && ok "mutant killed: without find -H a symlinked reviews dir hides the cap and #931 is picked, so case 3g can go red" \
    || bad "mutant 9e survived" "picks: $(picks "$WORK/m.out")"
else
  bad "mutant 9e: anchor" "the reviews-dir find moved"
fi
restore

# 9f. no slug guard: case 5b must go red (the unscoped count reads the stub pile).
if mutate 'if [ -z "$ONLY_ISSUE" ] && [ -z "$TARGET_SLUG" ]; then' 'if false; then'; then
  WIP_SKEL="$NOSLUG_SKEL" run_worker "$MUT/linear-worker.sh" "$WORK/s1.prs" "$WORK/m.out" --limit 1
  grep -q -- '--state open' "$GHDIR/calls.log" \
    || bad "mutant 9f survived" "without the slug guard no unscoped list was read"
  grep -q -- '--state open' "$GHDIR/calls.log" \
    && ok "mutant killed: without the slug guard an unscoped list reads another pile, so case 5b can go red"
else
  bad "mutant 9f: anchor" "the slug guard moved"
fi
restore

# 9h. the rework pick ignores the set-aside list: case 1f must go red.
if mutate '        if [ -z "$w_why" ] && wip_set_aside "$w_issue"; then' '        if false; then'; then
  KIPI_PICK_EXCLUDE="ASK-901" run_worker "$MUT/linear-worker.sh" "$WORK/s1.prs" "$WORK/m.out" --limit 1
  grep -q '\[dry\] would work ASK-901 ' "$WORK/m.out" \
    && ok "mutant killed: without the set-aside hold the set-aside ASK-901 is the rework pick, so case 1f can go red" \
    || bad "mutant 9h survived" "picks: $(picks "$WORK/m.out")"
else
  bad "mutant 9h: anchor" "the set-aside hold moved"
fi
restore

# 9g. no page on a failed count: case 5c must go red.
if mutate 'if env_alert_claim "$WIP_COUNT_CLAIM" "$ENV_OUTAGE_MAX_AGE"; then' 'if false; then'; then
  MG="$WORK/state-m9g"; mkdir -p "$MG"; cp "$STATE/linear-worker-attempts.json" "$MG/"; : > "$WORK/pages.log"
  WIP_STATE="$MG" WIP_GH_FAIL=1 run_worker "$MUT/linear-worker.sh" "$WORK/s1.prs" "$WORK/m.out" --limit 1
  grep -q 'could not list the open PRs' "$WORK/pages.log" \
    && bad "mutant 9g survived" "a page was sent with the page call cut out" \
    || ok "mutant killed: without the page a failed count is a silent halt, so case 5c can go red"
else
  bad "mutant 9g: anchor" "the page call moved"
fi
restore

# 9h. the early exit back above the PR block: case 1e must go red.
if mutate 'if [ "$READY_COUNT" = "0" ] && [ "${WIP_HOLDS:-0}" != "1" ]; then' 'if [ "$READY_COUNT" = "0" ]; then'; then
  : > "$NO_FRESH"
  run_worker "$MUT/linear-worker.sh" "$WORK/s1.prs" "$WORK/m.out" --limit 1
  rm -f "$NO_FRESH"
  grep -q '\[dry\] would work ASK-901 ' "$WORK/m.out" \
    && bad "mutant 9h survived" "the empty queue still drained with the old early exit" \
    || ok "mutant killed: with the old early exit an empty queue never drains, so case 1e can go red"
else
  bad "mutant 9h: anchor" "the early exit moved"
fi
restore

# 9i. no release on a good count: case 5c-c must go red.
if mutate '[ "${WIP_COUNTED:-0}" = "1" ] && env_alert_release "$WIP_COUNT_CLAIM"' 'true'; then
  MI="$WORK/state-m9i"; mkdir -p "$MI"; cp "$STATE/linear-worker-attempts.json" "$MI/"; : > "$WORK/pages.log"
  WIP_STATE="$MI" WIP_GH_FAIL=1 run_worker "$MUT/linear-worker.sh" "$WORK/s1.prs" "$WORK/m.out" --limit 1
  WIP_STATE="$MI" run_worker "$MUT/linear-worker.sh" "$WORK/s1.prs" "$WORK/m.out" --limit 1
  WIP_STATE="$MI" WIP_GH_FAIL=1 run_worker "$MUT/linear-worker.sh" "$WORK/s1.prs" "$WORK/m.out" --limit 1
  [ "$(grep -c 'could not list the open PRs' "$WORK/pages.log")" = "2" ] \
    && bad "mutant 9i survived" "the second outage paged with the release cut out" \
    || ok "mutant killed: without the release the next outage pages nobody, so case 5c-c can go red"
else
  bad "mutant 9i: anchor" "the release moved"
fi
restore

# 9k. PR #692 round 1: a mutant that reads the worker's own start stamp as lane
# evidence again turns case 12 red.
FLEET_RAN='fleet_ran = bool(worker_issue) and not ls.worker_history(state_dir, ident).startswith("no worker history")'
if mutate "$FLEET_RAN" 'fleet_ran = False'; then
  run_worker "$MUT/linear-worker.sh" "$WORK/s12.prs" "$WORK/m.out" --limit 1
  if grep -q 'open PRs: 0 own in x/kipi-system, 5 more with a live run or lane' "$WORK/m.out" \
     && grep -q '\[dry\] would work ASK-900 ' "$WORK/m.out"; then
    ok "mutant killed: with the worker's own start read as a lane, its 5 PRs are never offered again, so case 12 can go red"
  else
    bad "mutant 9k survived" "picks: $(picks "$WORK/m.out"). $(grep 'open PRs' "$WORK/m.out" | head -1 | cut -c1-300)"
  fi
else
  bad "mutant 9k: anchor" "the worker-history check moved"
fi
restore

# 9l. PR #692 round 2: a mutant that calls the fleet-ran proof missing whenever
# the ledger cannot be read (the round-2 code) turns case 12-corrupt red.
if mutate "$FLEET_RAN" 'fleet_ran = bool(worker_issue) and ls.worker_history(state_dir, ident) == ""'; then
  WIP_STATE="$WORK/state-ledger-corrupt" run_worker "$MUT/linear-worker.sh" "$WORK/s12.prs" "$WORK/m.out" --limit 1
  if grep -q 'open PRs: 0 own in x/kipi-system, 5 more with a live run or lane' "$WORK/m.out" \
     && grep -q '\[dry\] would work ASK-900 ' "$WORK/m.out"; then
    ok "mutant killed: with an unreadable ledger read as no history, the worker-own PRs are never offered again, so case 12-corrupt can go red"
  else
    bad "mutant 9l survived" "picks: $(picks "$WORK/m.out"). $(grep 'open PRs' "$WORK/m.out" | head -1 | cut -c1-300)"
  fi
else
  bad "mutant 9l: anchor" "the worker-history check moved"
fi
restore

echo
echo "-------- $PASS passed, $FAIL failed --------"
[ "$FAIL" -eq 0 ] || exit 1
echo "PASS: no number of open PRs holds a new ticket; every pass offers the oldest movable own PR, never a lane PR and never a capped one"
