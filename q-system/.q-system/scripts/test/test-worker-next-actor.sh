#!/usr/bin/env bash
# One question before every pick: who takes the next step on this ticket (ASK-7814).
#
# WHY THIS EXISTS. After two rounds of single-shape guards merged (PR #1438, #1440),
# 5 of the next 7 worker runs (2:11 to 2:50 AM PT 2026-12-22) ended with no new code
# and no review verdict, because kipi-dispatch.sh takes the first `[dry] would work`
# line and the gate that knew better runs on --apply only. The four real tickets,
# with their log lines in fixtures/worker-next-actor/worker-log-2026-12-22.txt:
#   ASK-7589  PR #1067 APPROVE at its head, DIRTY, 2 of 2 conflict rounds
#   ASK-7590  PR #1068 no verdict, its one review start at cd49b7fc spent
#   ASK-7564  PR #1452 no verdict, the work at 4 review rounds
#   ASK-7587  no open PR, remote branch at closed PR #1048's head ac3959bc
# plus a Backlog ticket under a live lane mark, which the pick did not ask.
# RCA: q-system/output/rca/rca-worker-picks-what-cannot-move-2026-12-22.md.
#
# WHAT IS REAL. next_actor and every helper it calls are lifted from the worker
# under test; the real pr-verdict-lib.sh, repo-slug-lib.sh, attempts-ledger.py,
# review-rounds.py, cap-ladder.py (reviewed_head_pr) and linear-sync.py
# (lane_marker) run. Stubbed: gh, answering from one world dir per row. HOME,
# the ledger, the review records and the lane markers are temp dirs.
#
# RED ON origin/main: with KIPI_WORKER_UNDER_TEST pointing at a worker that has
# no next_actor, the pick asks capped_rework_why as it did, and the rows marked
# red_on_main come back "worker" (a pick) where the run could not move them.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SCRIPTS="$ROOT/q-system/.q-system/scripts"
WORKER="${KIPI_WORKER_UNDER_TEST:-$SCRIPTS/linear-worker.sh}"
FIX="$SCRIPTS/test/fixtures/worker-next-actor"
REVFIX="$SCRIPTS/test/fixtures/worker-capped-pick"
PASS=0; FAIL=0
ok()  { PASS=$((PASS + 1)); echo "  ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL $1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export HOME="$WORK/home"; mkdir -p "$HOME"

lift() {  # lift <fn>: eval the function from the worker; 1 when it is not there
  local body
  body="$(awk -v f="$1" '$0 ~ "^"f"\\(\\) *\\{" {on=1; first=NR} on {print} on && (/^}/ || (NR == first && /\}[[:space:]]*$/)) {exit}' "$WORKER")"
  [ -n "$body" ] || return 1
  eval "$body"
}
for f in attempts_for approved_head_why approved_conflict_why restack_conflicted wip_move_why unreviewed_reason ladder_owner_why \
         conflict_rounds_for drift_rounds_for closed_head_why; do
  lift "$f" || { bad "$f() exists in the worker"; echo "PASS: $PASS  FAIL: $FAIL"; exit 1; }
done
MODE=new
if ! { lift pr_armed; lift next_actor; }; then
  MODE=old
  lift capped_rework_why || { bad "the worker has neither next_actor nor capped_rework_why"; exit 1; }
fi
# shellcheck disable=SC1091
. "$SCRIPTS/repo-slug-lib.sh"
# shellcheck disable=SC1091
. "$SCRIPTS/pr-verdict-lib.sh"

SCRIPT_DIR="$SCRIPTS"; LEDGER="$SCRIPTS/attempts-ledger.py"; SYNC="$SCRIPTS/linear-sync.py"
STATE="$WORK/state"; STATE_DIR="$STATE"; REVIEWS_DIR="$STATE/pr-reviews"; ATTEMPTS="$STATE/linear-worker-attempts.json"
CAP_LADDER_STATE="$STATE/ladder-state.json"; export CAP_LADDER_STATE
TARGET_SLUG="assafkip/kipi-system"; TARGET_REPO="$WORK/repo"   # one real repo per row, cut in the loop
REVIEW_MAX_ROUNDS=3; MAX_ATTEMPTS=3; MAX_CONFLICT_ROUNDS=2; MAX_DRIFT_ROUNDS=2
CODEX_OUTAGE_MAX_AGE=86400; KIPI_GH_REPO_ARGS=""; LOG="$WORK/worker.log"
say() { echo "$*"; }
road_open_order() { :; }   # no row carries an open order; test_worker_red_round.py runs the one that does
export KIPI_LANES_DIR="$WORK/lanes" GH_WORLD="$WORK/world"

STUBS="$WORK/bin"; mkdir -p "$STUBS"
cat > "$STUBS/gh" <<'GH'
#!/usr/bin/env bash
W="$GH_WORLD"
case "$*" in
  *"pr list"*"--state closed"*) cat "$W/closed.json" ;;
  *"pr list"*)                  [ -f "$W/gh_fail" ] && { echo "gh: network down" >&2; exit 1; }
                                cat "$W/open_pr" ;;
  *"pr view"*headRefName,headRefOid*) printf '%s\t%s\n' "$(cat "$W/branch")" "$(cat "$W/head")" ;;
  *"pr view"*headRefOid*)       cat "$W/head" ;;
  *"pr view"*autoMergeRequest*) cat "$W/armed" ;;
  *"pr view"*mergeStateStatus*) cat "$W/merge" ;;
  *"pr checks"*)              cat "$W/checks" ;;
  *"api repos/"*"/branches/"*)  [ -f "$W/no_branch" ] && { echo "gh: Branch not found (HTTP 404)" >&2; exit 1; }
                                cat "$W/branch" ;;
  *"api repos/"*"/commits/"*)   cat "$W/remote_head" ;;
  *"api repos/"*"matching-refs"*) printf 'refs/heads/%s\n' "$(cat "$W/branch")" ;;
esac
exit 0
GH
chmod +x "$STUBS/gh"
export PATH="$STUBS:$PATH"

world() {  # world <case-index>: one row of cases.json made into records and gh answers
  rm -rf "$STATE" "$KIPI_LANES_DIR" "$WORK/world"; mkdir -p "$REVIEWS_DIR" "$KIPI_LANES_DIR" "$WORK/world"
  python3 - "$FIX/cases.json" "$1" "$WORK/world" "$REVIEWS_DIR" "$ATTEMPTS" "$REVFIX" "$TARGET_SLUG" <<'PY'
import glob, json, os, shutil, sys
cases, idx, w, rev, att, revfix, slug = sys.argv[1:8]
c = json.load(open(cases))["cases"][int(idx)]
put = lambda n, v: open(os.path.join(w, n), "w").write(v)
branch = c.get("pr_branch") or ("sana/" + c["issue"].lower())
put("branch", branch); put("open_pr", c.get("pr", "")); put("head", c.get("head", ""))
put("merge", c.get("merge", "")); put("remote_head", c.get("remote_head", c.get("head", "")))
put("armed", "true" if c.get("armed") else "false")
put("checks", json.dumps(c.get("checks", [])))
put("closed.json", json.dumps(c.get("closed", [])))
for flag in ("gh_fail", "no_branch"):
    if c.get(flag): put(flag, "1")
row = {"count": 0}; row.update(c.get("ledger", {}))
json.dump({c["issue"]: row}, open(att, "w"))
state_path = os.environ["CAP_LADDER_STATE"]
if c.get("bad_finish_state"):
    open(state_path, "w").write("{not json")
else:
    state = {c["issue"]: {"finish": c["finish"]}} if c.get("finish") else {}
    json.dump(state, open(state_path, "w"))
key = slug.replace("/", "_") + "__pr-" + c.get("pr", "")
if c.get("pr") and c.get("verdict"):
    json.dump({"pr": c["pr"], "verdict": c["verdict"], "head_sha": c["reviewed"], "usable": True},
              open(os.path.join(rev, key + ".verdict.json"), "w"))
# Round count: the real review prose files of PR #1418, copied under this PR's key.
for n, f in enumerate(sorted(glob.glob(os.path.join(revfix, "*.md")))[: int(c.get("rounds", 0))]):
    shutil.copy(f, os.path.join(rev, key + "-2026122%d-000000.md" % n))
print(c["issue"] + "\t" + c["want"] + "\t" + ("1" if c.get("red_on_main") else "0") + "\t"
      + ("1" if c.get("lane") else "0") + "\t" + c["row"])
PY
}

ask() {  # ask <issue>: the actor the pick gets
  if [ "$MODE" = new ]; then
    next_actor "$1"
  else
    local pr why
    pr="$(gh pr list --head "sana/$(echo "$1" | tr 'A-Z' 'a-z')" --json number -q '.[0].number' 2>/dev/null)"
    why=""; [ -n "$pr" ] && why="$(capped_rework_why "$1" "$pr")"
    [ -n "$why" ] && printf 'cap-ladder|%s' "$why" || printf 'worker|the old pick'
  fi
}

echo "== fixture self-test: the four real chains are in the log copy"
LOGFIX="$FIX/worker-log-2026-12-22.txt"
grep -q "PR #1067 is 'APPROVE' but DIRTY after 2/2 conflict round" "$LOGFIX" \
  && grep -q "a review was already started for head cd49b7fc" "$LOGFIX" \
  && grep -q "REFUSING: PR #1452 already has 4 claude review round" "$LOGFIX" \
  && grep -q "closed PR #1048 already had head ac3959bc" "$LOGFIX" \
  && grep -q '\[dry\] would work ASK-7589' "$LOGFIX" \
  && ok "the log copy holds all four refusals and the dry pick under a lane mark" \
  || bad "the log copy is missing a real chain"

echo "== one row per state (worker under test: $MODE)"
N="$(python3 -c 'import json,sys;print(len(json.load(open(sys.argv[1]))["cases"]))' "$FIX/cases.json")"
RED=0
for i in $(seq 0 $((N - 1))); do
  IFS=$'\t' read -r issue want red lane row < <(world "$i")
  # next_actor asks gh only when the fetched origin/<branch> ref exists, so each row
  # gets a fresh real repo with that ref, except the no_branch rows.
  TARGET_REPO="$WORK/repo-$i"
  git init -q "$TARGET_REPO"
  git -C "$TARGET_REPO" -c user.email=t@t -c user.name=t commit -q --allow-empty -m base
  if [ ! -f "$WORK/world/no_branch" ]; then
    branch="$(cat "$WORK/world/branch")"
    git -C "$TARGET_REPO" update-ref -- "refs/remotes/origin/$branch" HEAD
  fi
  if [ "$lane" = "1" ]; then python3 "$SCRIPTS/lane-mark.py" start "$issue" --agent fixture-lane --hours 6 >/dev/null 2>&1; fi
  got="$(ask "$issue")"
  actor="${got%%|*}"
  if [ "$actor" = "$want" ]; then
    ok "$row -> $want"
  else
    bad "$row: want $want" "got: $got"
    [ "$red" = "1" ] && RED=$((RED + 1))
  fi
done

if [ "$MODE" = new ]; then
  echo "== the pick asks it before the dry line, and builds only for worker or reviewer"
  CALL="$(grep -n '^  NEXT_ACTOR="$(next_actor "$ISSUE")"$' "$WORKER" | head -1 | cut -d: -f1)"
  DRY="$(grep -n 'say "\[dry\] would work \$ISSUE' "$WORKER" | head -1 | cut -d: -f1)"
  if [ -n "$CALL" ] && [ -n "$DRY" ] && [ "$CALL" -lt "$DRY" ]; then
    ok "next_actor runs before the dry pick line (line $CALL < $DRY)"
  else
    bad "next_actor runs before the dry pick line" "call=${CALL:-none} dry=${DRY:-none}"
  fi
  BLOCK="$(awk '/^  NEXT_ACTOR="\$\(next_actor/ {on=1} on {print} on && /^  esac$/ {exit}' "$WORKER")"
  grep -qxF '    worker|worker-resume|worker-red|reviewer|handoff|cut) ;;' <<<"$BLOCK" \
    && grep -q 'continue ;;' <<<"$BLOCK" \
    && ok "only worker and reviewer pass; every other actor is said and skipped" \
    || bad "the call site passes only worker and reviewer" "$BLOCK"
  # worker-resume is only true if the tree really starts from the branch. This pins
  # the wiring (the apply path is not run here): the BASE block reads the actor and
  # sits before the worktree is cut.
  RES="$(grep -nF '"${NEXT_ACTOR%%|*}" = "worker-resume"' "$WORKER" | head -1 | cut -d: -f1)"
  CUT="$(grep -n 'worktree add -q -B "$BRANCH" "$TREE" "$BASE"' "$WORKER" | head -1 | cut -d: -f1)"
  BLK="$(awk '/"\$\{NEXT_ACTOR%%\|\*\}" = "worker-resume"/ {on=1} on {print} on && /^  fi$/ {exit}' "$WORKER")"
  if [ -n "$RES" ] && [ -n "$CUT" ] && [ "$RES" -lt "$CUT" ] && grep -qxF '    BASE="origin/$BRANCH"' <<<"$BLK"; then
    ok "worker-resume sets BASE to origin/<branch> before the worktree is cut (line $RES < $CUT)"
  else
    bad "worker-resume starts the tree from the branch" "resume=${RES:-none} cut=${CUT:-none}"
  fi

  echo "== a crash of the finish-branch reader exits 1, as every Python crash does"
  printf '{"ASK-7814":{"finish":{"pr":1482,"branch":"sana/ask-7814-base-red"}}}\n' > "$CAP_LADDER_STATE"
  # An unbalanced quote makes the real reader die on its own command line.
  CRASH="$(export CAP_LADDER_GH='"'; next_actor ASK-7814)"
  case "$CRASH" in
    unknown\|*"could not be read"*) ok "next_actor: a crash is unknown, not a first build" ;;
    *) bad "next_actor: a crash is unknown, not a first build" "$CRASH" ;;
  esac
  READ="$(awk '/^  FINISH_RC=0$/ {on=1} on {print} on && /^  BRANCH="sana/ {exit}' "$WORKER")"
  LOOP="$(export CAP_LADDER_GH='"'; eval "for ISSUE in ASK-7814; do
$READ
echo LANE-CHOSEN
done")"
  if [ -n "$READ" ] && grep -q 'could not be read' <<<"$LOOP" && ! grep -q LANE-CHOSEN <<<"$LOOP"; then
    ok "the issue loop skips the ticket before it picks a lane"
  else
    bad "the issue loop skips the ticket before it picks a lane" "$LOOP"
  fi
fi

echo
echo "PASS: $PASS  FAIL: $FAIL  (red_on_main rows failed: $RED)"
[ "$FAIL" -eq 0 ]
