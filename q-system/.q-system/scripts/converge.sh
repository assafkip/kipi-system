#!/usr/bin/env bash
# Drive one Linear issue to an APPROVED PR: dispatch Sana, review, repeat.
#
# WHY THIS EXISTS
# ---------------
# `linear-worker.sh` runs exactly ONE round: work, then review, then stop. So
# every subsequent round needed a human to type `kipi work --apply --issue X`
# again. That put a person in the loop for the one thing the loop was built to
# remove, and on PR #11 it meant four hand-dispatched rounds across an evening.
# Sana is a robot. She does not need a human to tell her to keep going.
#
# WHAT IT IS NOT
# --------------
# Not a scheduler. This is a foreground driver for ONE issue with a hard round
# cap. It never merges, never closes an issue, and inherits every refusal in
# linear-worker.sh because it drives that script rather than reimplementing it.
#
# EXITS (audited against .claude/rules/loop-exits.md)
#   0 already landed  -> no open PR, but a PR THIS run opened on the branch has
#                        merged (ASK-4112). Past goal met: nothing is left to
#                        review, arm or receipt. Also --dry, which does nothing.
#                        Also a verified no-op (ASK-7448): the worker set
#                        already_done_no_pr and moved the issue to Done.
#   1 goal met        -> verdict record reads APPROVE / APPROVE WITH NITS
#   2 turn cap        -> MAX_ROUNDS (default 4), the ceiling on rounds
#   5 no progress     -> same verdict AND no new commit on the branch two rounds
#                        running: the rework is not moving, stop burning rounds
#   7 error threshold -> no PR, or a review that produced no verdict.
#                        Third meaning (ASK-7765): a hand run (no
#                        KIPI_TARGET_REPO) whose issue's checkout could not be
#                        resolved stops before the worker, charging nothing.
#   4 wall clock      -> inherited: each round is bounded inside the worker
#                        (1800s work) and the reviewer (2400s review)
#   3 budget cap      -> the worker exited 3: the usage breaker is holding this
#                        bot, so the round did NO work by design. Charges no
#                        attempt and pages nobody. NAMED here rather than left
#                        to the branch, for the reason the exit-7 line above
#                        already gives: a contract that lags its code is how the
#                        next reader picks the wrong code (ASK-2010).
#
# Usage: converge.sh --issue ASK-150 [--max-rounds 4] [--dry]
#
# THE BRACE AROUND EVERYTHING BELOW IS LOAD-BEARING (ASK-351). Do not remove it,
# and do not "clean up" the bare `}` on the last line.
#
# bash does not load a script into memory. It reads a chunk, executes ONE command,
# then lseeks back to the byte offset just past that command for the next one.
# This script runs for hours inside a repo that agents edit the whole time, so an
# edit shifts every later byte offset and bash resumes parsing mid-string. Measured
# 2026-08-03, ~/.config/kipi/converge-ASK-288.log, four completed review rounds
# thrown away at the exit:
#
#   converge.sh: line 872: of: command not found
#   converge.sh: line 872: not: command not found
#   converge.sh: line 876: syntax error near unexpected token `fi'
#
# Line 872 on disk is `fi`. `of` and `not` exist only INSIDE the quoted STALL_LOG
# strings, so no correct read can execute them, and `bash -n` passes on every
# committed version -- the file was never syntactically wrong. Commit d142466
# landed seven minutes into that run. That is the edit.
#
# bash must parse a compound command to completion before executing any of it, so
# the brace makes the whole body arrive at startup. The `exit 2` on the last line
# INSIDE the brace is the other half and is not redundant: measured, a brace wrap
# alone still dies rc=2, because bash seeks past the closing brace looking for one
# more command and re-executes leftovers from a file that has grown.
#
# Reproducer for both halves: q-system/.q-system/scripts/test/test-script-stable-under-self-edit.sh
{
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Overridable for the same reason linear-worker.sh:57 makes it overridable: the
# receipt writer below resolves a real worktree from this repo and commits into
# it, so a suite that could not point it elsewhere would write into the founder's
# live checkout and its live .prd-os/receipts.jsonl. Default is always the repo
# this script ships in.
SKEL="${KIPI_SKEL:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
# Overridable so the suite cannot page the founder. A test that Slacks "converge
# stalled" every run is exactly the cry-wolf failure this fleet keeps killing.
NOTIFY="${KIPI_NOTIFY:-$SCRIPT_DIR/slack-notify.sh}"
STATE_DIR="${KIPI_STATE_DIR:-$HOME/.config/kipi}"
REVIEWS_DIR="$STATE_DIR/pr-reviews"
LOG="$STATE_DIR/linear-worker.log"
# THE SAME LEDGER THE WORKER WRITES, AND DELIBERATELY NOT A SECOND ONE (ASK-833).
# The 3-attempt cap keys on this file. converge stops at exit-7 without the worker
# having recorded anything whenever the worker did not RUN TO COMPLETION -- the
# account's usage limit, a timeout, a SIGTERM. The worker's own "exited 0 but
# opened no PR" bump cannot cover that: it is a line inside the worker, and a
# killed worker never reaches its own lines. With no entry the cap never trips, so
# the issue is re-picked every cycle it wins the rotation, spending a budget slot
# each time and producing nothing. Measured 2026-08-15: ASK-128 stopped at exit-7
# twice in one hour and was absent from the ledger entirely; ASK-734, ASK-747 and
# ASK-833 each reached attempt 4 of a 3-attempt cap on empty branches.
ATTEMPTS="$STATE_DIR/linear-worker-attempts.json"
LEDGER="$SCRIPT_DIR/attempts-ledger.py"
attempt_count() { python3 "$LEDGER" "$ATTEMPTS" get "$1" count 0 2>/dev/null || echo 0; }
. "$SCRIPT_DIR/pr-verdict-lib.sh"
# THE ONE SLUG DERIVATION (ASK-738). gh binds to cwd and ignores every path
# variable here, so every gh call below is scoped with -R from this lib.
. "$SCRIPT_DIR/repo-slug-lib.sh"
# The worker's "why no PR" vocabulary, read back at exit-7 (ASK-7748).
# shellcheck source=no-pr-reason-lib.sh
. "$SCRIPT_DIR/no-pr-reason-lib.sh"

# The worker command is injectable ONLY so the test suite can drive this loop
# against a fake that returns scripted verdicts. Testing convergence against the
# real worker would cost an hour and real model spend per case, so the loop
# logic would end up untested -- which is how a driver ships with an infinite
# loop in it. Default is always the real worker.
WORKER_CMD="${KIPI_CONVERGE_WORKER:-bash $SCRIPT_DIR/linear-worker.sh}"

ISSUE=""; MAX_ROUNDS=4; DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --issue) shift; ISSUE="${1:-}" ;;
    --max-rounds) shift; MAX_ROUNDS="${1:-4}" ;;
    --dry) DRY=1 ;;
    *) echo "unknown arg: $1" >&2; exit 1 ;;
  esac
  shift || true
done
[ -n "$ISSUE" ] || { echo "usage: converge.sh --issue ASK-nnn [--max-rounds N] [--dry]" >&2; exit 1; }

TS() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "$(TS) converge[$ISSUE] $*" | tee -a "$LOG"; }

# The ordinary lane, set before the tree lookup below reads it. The finish lane,
# when the ladder named one, replaces it after the repo is known.
BRANCH="sana/$(echo "$ISSUE" | tr 'A-Z' 'a-z')"
# SCOPED TO THE REPO THE WORK IS IN, not to cwd (ASK-738). This driver runs
# from the dispatcher's cwd (the home checkout), so an unqualified `gh pr list`
# asked the HOME repo whether the TARGET's branch had a PR: after the worker
# opened one in the target, converge found none and stopped -- or worse, found
# an unrelated PR of the same branch name at home and drove rounds against it.
# KIPI_TARGET_REPO is the carrier kipi-dispatch.sh uses; it forwards only its
# own arguments to the worker, so the target crosses that boundary by
# inheritance. Derived ONCE, through the shared lib, same as the worker.
# NO CARRIER: ASK THE ISSUE (ASK-7765). A hand-run `kipi converge --issue X` has
# no dispatcher above it, so KIPI_TARGET_REPO was empty and an issue on another
# board project ran against $SKEL. 2026-12-21: ASK-7494 (ASK Consulting) had its
# PR #1036 in ASK_AI_consultant; the worker reviewed kipi-system #1036, the
# reviewer refused, and pr_for_branch below asked kipi-system and stopped at
# exit 7, so no receipt could land. The issue's project, routed by the same
# linear_registry the worker picks with, names the checkout. EXPORTED, because
# the worker and the reviewer read the same carrier by inheritance. A fixture
# run never reaches live Linear (linear_registry.py refuses the call, exit 5; the
# first cut asked live Linear about test-converge.sh's ASK-999). Tests resolve
# through KIPI_CONVERGE_ISSUE_JSON. Any other unresolved lookup stops at exit 7.
if [ -z "${KIPI_TARGET_REPO:-}" ]; then
  mkdir -p "$STATE_DIR" 2>/dev/null || true
  _co_rc=0
  _co_path="$(python3 "$SCRIPT_DIR/linear_registry.py" checkout-for "$ISSUE" \
      ${KIPI_CONVERGE_ISSUE_JSON:+--issue-json "$KIPI_CONVERGE_ISSUE_JSON"} 2>>"$LOG")" || _co_rc=$?
  if [ "$_co_rc" = "0" ] && [ -n "$_co_path" ] && [ -d "$_co_path" ]; then
    KIPI_TARGET_REPO="$_co_path"
    export KIPI_TARGET_REPO
    say "target: $ISSUE lives in $_co_path (its Linear project's checkout); worker, reviewer and PR lookup run there"
  elif [ "$_co_rc" = "5" ]; then
    : # a fixture run: no live Linear, so $SKEL as before (linear_registry.py exit 5)
  else
    # STOP, NEVER FALL BACK (PR #1321 review round 1, major). Falling back to $SKEL
    # for an issue whose checkout is unknown IS the ASK-7494 run: the worker, the
    # reviewer and pr_for_branch all aimed at the home repo. Nothing has run yet,
    # so no attempt is charged. A dispatched run never reaches here: it carries
    # KIPI_TARGET_REPO.
    say "STOP exit-7: could not resolve $ISSUE's checkout (linear_registry.py checkout-for rc=$_co_rc, reason in $LOG); not running against $SKEL. Re-run with KIPI_TARGET_REPO=<checkout> once the issue's project names one"
    exit 7
  fi
fi
TARGET_REPO="${KIPI_TARGET_REPO:-$SKEL}"
# THE TREE SCOPES THE PR LOOKUP, NEVER THE WORKER'S IDENTITY (PR #1533 review
# round 1, major). A linked worktree is not a checkout the registry names:
# exporting it as KIPI_TARGET_REPO made the worker derive its Linear project from
# the worktree basename ("ask-aaa"), so every round on an existing tree paged
# MISCONFIG and exited 9. Converge keeps TARGET_REPO on the tree for its own gh
# and worktree calls, because the tree's origin is the repo the PR lives in. The
# worker inherits the ORIGINAL carrier instead: the dispatched checkout, or the
# checkout-for answer above.
ISSUE_TREE="$STATE_DIR/worktrees/$(echo "$ISSUE" | tr 'A-Z' 'a-z')"
if [ -d "$ISSUE_TREE" ] \
   && git -C "$ISSUE_TREE" rev-parse --verify -q "refs/heads/$BRANCH" >/dev/null 2>&1; then
  TARGET_REPO="$ISSUE_TREE"
fi
TARGET_SLUG="$(slug_for_repo "$TARGET_REPO" "${KIPI_SLUG_REGISTRY:-$SKEL/instance-registry.json}")"
KIPI_GH_REPO_ARGS="$(gh_repo_args "$TARGET_SLUG")"
export KIPI_GH_REPO_ARGS
# THE FINISH LANE (ASK-3829): rung 4 works the PR's own branch, not a fresh
# sana/<id> lane. cap_states.py is the one reader, and a failed read is not a
# missing finish: exit 7 before any attempt is charged.
# The folder comes first: with no log to append to, bash does not start the reader.
mkdir -p "$(dirname "$LOG")"
FINISH_RC=0
FINISH_BRANCH="$(python3 "$SCRIPT_DIR/cap_states.py" finish-branch --issue "$ISSUE" --slug "$TARGET_SLUG" 2>>"$LOG")" \
  || FINISH_RC=$?
if [ "$FINISH_RC" != "0" ] && [ "$FINISH_RC" != "4" ]; then
  say "STOP exit-7: could not read the ladder finish branch for $ISSUE; no attempt charged"
  exit 7
fi
if [ "$FINISH_RC" = "0" ] && [ -n "$FINISH_BRANCH" ]; then
  BRANCH="$FINISH_BRANCH"
fi
# shellcheck disable=SC2086
pr_for_branch() { gh pr list $KIPI_GH_REPO_ARGS --head "$BRANCH" --json number -q '.[0].number' 2>/dev/null; }
# THE MERGED HALF OF THE SAME QUESTION, asked only when pr_for_branch finds no
# open PR (ASK-4112). pr_for_branch uses gh's default state, which is OPEN, so a
# PR that merged before converge looked read as "no PR": 7 of 29 exit-7 stops
# from 2026-11-02 to 2026-11-09 were merged PRs (the ASK-796 PR opened
# 15:29:40Z, merged 15:31:13Z, STOP exit-7 at 15:34:05Z). Each charged an
# attempt and paged on a run whose work had landed. pr_for_branch is left
# byte-identical so an open PR keeps today's path.
#
# ONLY A PR THIS RUN OPENED COUNTS. The branch name is reused (sana/<id>), so a
# reopened ticket can carry an old merged PR. Counting that one would report a
# run that produced nothing as landed. The worker spends minutes before any PR
# exists, so a few seconds of skew between this clock and GitHub's cannot move a
# real PR to the wrong side of the start.
#
# Prints "number<TAB>mergedAt" of the latest such merge, or nothing. A parse failure
# prints nothing, which falls back to exit-7. A read that failed gives gh's own exit
# code: it is no answer, neither a merge nor "no PR" (ASK-7444).
# shellcheck disable=SC2086
merged_pr_for_branch_since() {
  local json
  json="$(gh pr list $KIPI_GH_REPO_ARGS --head "$BRANCH" --state merged \
      --json number,createdAt,mergedAt 2>/dev/null)" || return
  MERGED_JSON="$json" python3 - "$1" <<'PY' 2>/dev/null || true
import json, os, sys
from datetime import datetime

def stamp(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None

start = stamp(sys.argv[1])
try:
    rows = json.loads(os.environ.get("MERGED_JSON") or "[]")
except ValueError:
    rows = []
if start is None or not isinstance(rows, list):
    raise SystemExit(0)
best = None
for row in rows:
    if not isinstance(row, dict) or not isinstance(row.get("number"), int):
        continue
    created, merged = stamp(row.get("createdAt")), stamp(row.get("mergedAt"))
    if created is None or merged is None or created < start:
        continue
    if best is None or merged > best[1]:
        best = (row["number"], merged, row.get("mergedAt"))
if best:
    print("%d\t%s" % (best[0], best[2]))
PY
}
# `gh pr list` exits 0 on an empty list, so any other exit is a read that failed. It used to read as
# "no PR": exit 7, an attempt charged and a page, for a PR that was there (ASK-7444).
# The exit stands at each caller, where the check of terminal-states.json sees it.
say_unread_pr() {
  say "STOP exit-9: could not read from GitHub whether $BRANCH has a PR. A condition of the machine: no attempt charged, no page. The next run asks again."
}
# The head sha comes from pr_head_sha in the shared lib, not a local copy of the
# same `gh pr view`: this driver and linear-worker.sh now BOTH compare it against
# the sha a review pinned, and two private readers of one input is how those two
# comparisons drift apart.

if [ "$DRY" = "1" ]; then
  PR="$(pr_for_branch)" || { say_unread_pr; exit 9; }
  V=""; [ -n "$PR" ] && V="$(verdict_from_record "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$PR")")"
  say "[dry] branch=$BRANCH pr=${PR:-none} verdict=${V:-none} would run up to $MAX_ROUNDS round(s)"
  exit 0
fi

# RELEASE THE CLAIM IF THIS RUN IS KILLED.
#
# linear-claim.py deliberately does NOT pid-check the claim itself (only the
# critical-section guard) -- the claiming python process exits immediately, so
# its pid is meaningless, and the claim is meant to outlive it. Correct design,
# real operational hole: a SIGKILL, a harness timeout, a laptop sleeping, or a
# ctrl-c leaves the lock held with nothing to reclaim it.
#
# Observed 2026-07-27: this driver was killed mid-run on ASK-181 and left
# `ASK-181 claimed by sana (session worker-1785159359-39569)`. Because the lock
# is still repo-root scoped until ASK-188 lands, that one dead session blocked
# EVERY issue on the board until a human released it by hand. In an unattended
# loop, "a human notices and runs release" is not a recovery path -- nobody is
# watching, which is the entire premise.
#
# The trap cannot know the worker's session token (the worker mints its own), so
# it releases by the holder RECORDED IN THE LOCK, which is what the manual fix
# does. Best-effort by design: never let cleanup failure mask the real exit code.
release_stale_claim_for_issue() {
  local held
  held="$(python3 - "$ISSUE" <<'PY' 2>/dev/null || true
import json, os, subprocess, sys
issue = sys.argv[1]
override = os.environ.get("KIPI_LINEAR_CLAIMS")
if override:
    path = override
else:
    try:
        root = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        raise SystemExit(0)
    path = os.path.join(root, ".linear-claims.json")
try:
    rec = json.load(open(path))
except Exception:
    raise SystemExit(0)
# Only speak up for THIS issue: never release a lock another issue legitimately holds.
if rec.get("issue") == issue:
    print("%s\t%s" % (rec.get("agent", ""), rec.get("session", "")))
PY
)"
  [ -n "$held" ] || return 0
  local agent session
  agent="$(printf '%s' "$held" | cut -f1)"
  session="$(printf '%s' "$held" | cut -f2)"
  [ -n "$session" ] || return 0
  python3 "$SCRIPT_DIR/linear-claim.py" release "$ISSUE" \
    --agent "$agent" --session "$session" >/dev/null 2>&1 \
    && say "released the claim this run left on $ISSUE (holder $session)" || true
}

# Exits 128+n directly rather than re-raising the signal at itself. Re-raising is
# the tidier convention, but `kill -TERM $$` from a backgrounded run reached the
# PARENT too and killed the caller: the test suite that drives this exited 143
# with its own later cases never run. A cleanup path that can take down its
# caller is worse than an unconventional exit code.
on_interrupt() {
  local sig="$1" code="$2"
  say "INTERRUPTED by $sig -- releasing any claim so the board is not wedged"
  release_stale_claim_for_issue
  exit "$code"
}
trap 'on_interrupt TERM 143' TERM
trap 'on_interrupt INT  130' INT
trap 'on_interrupt HUP  129' HUP

# THE CREATOR REMOVES ITS OWN TREE (ASK-7790). linear-worker.sh cuts
# $STATE_DIR/worktrees/<issue> with `git worktree add` and nothing removed it, so
# every tree waited for worktree-reaper.py to judge it later: 59 trees and
# about 1 GB of them kept with no exit on 2026-12-21. The worker cannot remove
# it at its own run end: the receipt below (receipt_tree) needs a tree on
# $BRANCH after the worker returns. So the removal is the LAST thing converge
# does, on EXIT, after any receipt is written, on every exit path once this trap
# is armed: goal met, cap, no progress, exit 7, exit 9, interrupted.
# Only when nothing can be lost: clean, HEAD equal to origin/$BRANCH, and no
# process has its cwd inside. Plain `git worktree remove`, never --force. Any
# other state leaves the tree to the reaper's salvage. The next worker run
# re-cuts the tree from origin/$BRANCH when a PR exists (linear-worker.sh, the
# EXISTING_PR start point), so nothing needs the old one.
drop_finished_tree() {
  local tree head remote
  tree="$STATE_DIR/worktrees/$(printf '%s' "$ISSUE" | tr 'A-Z' 'a-z')"
  [ -f "$tree/.git" ] || return 0
  if ! head="$(git -C "$tree" rev-parse -q --verify HEAD 2>/dev/null)"; then
    say "tree kept: git cannot read $tree; worktree-reaper.py reports it"; return 0
  fi
  local st; st="$(git -C "$tree" --no-optional-locks status --porcelain 2>/dev/null)" || {
    say "tree kept: git status failed in $tree; worktree-reaper.py judges it"; return 0; }
  if [ -n "$st" ]; then
    say "tree kept: $tree has uncommitted or untracked files; worktree-reaper.py salvages it"; return 0
  fi
  remote="$(git -C "$tree" rev-parse -q --verify "refs/remotes/origin/$BRANCH" 2>/dev/null || true)"
  if [ -z "$remote" ] || [ "$head" != "$remote" ]; then
    say "tree kept: $tree HEAD ${head:0:8} is not origin/$BRANCH (${remote:0:8}); worktree-reaper.py salvages it"; return 0
  fi
  # lsof prints the resolved path (/private/var/... for /var/...), so compare that.
  local real; real="$(cd "$tree" 2>/dev/null && pwd -P)" || real="$tree"
  # Fail closed, like worktree-reaper.py: a census that cannot answer keeps the
  # tree (review #1352). The awk prints a count, it never calls exit: the exit
  # enumerator in test-terminal-states.sh reads every exit in this file.
  local cwds n
  # Any nonzero status keeps it, even with output: a partial listing can omit the
  # process in this tree (review #1352 round 2). Measured 2026-12-21: lsof exits 0
  # here, and the reaper is the backstop for a tree kept by a flaky census.
  if ! cwds="$(lsof -a -d cwd -Fn 2>/dev/null)"; then
    say "tree kept: the lsof cwd census failed; worktree-reaper.py judges $tree"; return 0
  fi
  n="$(printf '%s\n' "$cwds" | awk -v t="n$real" '$0==t || index($0, t"/")==1 {c++} END {print c+0}')"
  if [ "${n:-1}" != 0 ]; then
    say "tree kept: a process is working in $tree"; return 0
  fi
  if git -C "$TARGET_REPO" worktree remove "$tree" 2>>"$LOG"; then
    say "removed its tree $tree (clean, HEAD ${head:0:8} on origin/$BRANCH; branch kept)"
  else
    say "tree kept: git worktree remove refused $tree (reason in $LOG)"
  fi
}

# The cap ladder turned away from this ticket while this run was alive, and then waited for its
# own two-hour clock (ASK-7973). So the last act of a run is to wake it, once this process has
# left the process list: the ladder reads that list. A ladder without --wake keeps its clock.
wake_ladder() {
  local ladder="$SCRIPT_DIR/cap-ladder.py"
  python3 "$ladder" --help 2>/dev/null | grep -q -- '--wake' || return 0
  nohup bash -c 'for _ in {1..100}; do kill -0 "$1" 2>/dev/null || break; sleep 0.2; done; shift; exec python3 "$@"' \
    wake "$$" "$ladder" --wake "$ISSUE" --if-waiting --why "converge ended rc $1" </dev/null >>"$LOG" 2>&1 &
}
trap 'RUN_RC=$?; drop_finished_tree; wake_ladder "$RUN_RC"' EXIT

# --- THE PRD-OS RECEIPT (ASK-218) -------------------------------------------
#
# WHY THIS LIVES HERE. PR #23 makes `pr-receipt-gate.py` a blocking step in the
# `validate` job -- the single required context on main -- refusing any
# `sana/ask-<n>` branch whose head no prd-os receipt covers. Nothing in the
# autonomous path wrote one: the only writer is kipi-dsse's issue_runner, reached
# through /issue-closeout, and linear-worker.sh:637 explicitly tells the agent NOT
# to run it. So the gate would have refused 100% of worker PRs the day it merged.
#
# The alternative was to tell the agent to run closeout. An agent remembering to
# do a thing is not enforcement (q-system/CLAUDE.md rule 3), and that exact
# instruction already sits in the worker saying the opposite.
#
# THE MOMENT. This driver already knows the one instant the claim becomes true: a
# terminal approving verdict recorded at the PR's CURRENT head (gate 10, which is
# sha-matched since ASK-216 -- a stale approval leaves through 40, never here).
# Writing at any earlier moment, or from any other gate, would stamp a receipt on
# code no reviewer read, and the gate would then rubber-stamp fleet-wide through
# `kipi update` exactly what it exists to refuse. One writer, one moment.
#
# WHAT IT MAY HONESTLY CLAIM. `commit_sha` is the head the verdict pinned, reused
# from the one `gh pr view` this loop already made -- never a fresh lookup, which
# could answer a different sha than the one that cleared the gate. `reviewed_at`
# is the verdict record's own timestamp. Everything else a prd-os receipt can
# carry is LEFT OUT and named on stdout rather than stamped to fill a schema:
#   verified_at        converge reads no CI, and `validate` is the job that runs
#                      this very gate -- gating the receipt on it deadlocks.
#   findings_triaged_at the reviewer captures minors to spillover; this driver
#                      never observes whether that capture landed.
#   closed_at          converge never closes an issue, by design.
# A receipt that lies is worse than a missing one: the gate then passes on a
# claim nobody made.

# receipt_tree <branch> -- the worktree checked out on that branch, or empty.
# Read from git rather than rebuilt from linear-worker.sh's path convention: a
# convention with two implementations is a convention with two meanings, and this
# one already burned ASK-210 (the gate carrying its own copy of the branch regex).
# THE TARGET REPO, NOT THE SKELETON (ASK-821). linear-worker.sh cuts the issue
# branch in the repo the work is FOR, so a cross-repo run's branch never exists in
# the skeleton's worktree list. Searching $SKEL there found nothing, the receipt
# was skipped, and the PR went green and sat with nothing proving it was reviewed.
#
# Measured on the first real cross-repo run, 2026-08-15T00:21:54Z, ASK-144 in
# a non-home dispatch repo: "no worktree under .../dispatch-checkout is on
# sana/ask-144" while the branch was sitting in THAT repo's worktrees the whole
# time. (No instance is named here on purpose: this file ships to every instance
# and validate-separation Gate 1.2 refuses a live instance name. The measurement
# is the durable part; the repo name belongs in the PR body.) Post-ASK-447 $SKEL is
# the PINNED kipi-system checkout, so this was guaranteed to miss for every
# cross-repo issue -- and it was unreachable before, because dispatch was capped
# at 1 and bound to the home repo, so no cross-repo run had ever finished.
#
# TARGET_REPO is already derived at the top of this file from KIPI_TARGET_REPO,
# the carrier kipi-dispatch.sh sets. The information was here; this line was
# reading the wrong variable.
# NEVER THE MAIN CHECKOUT (ASK-3526, PR #579 review). The callers add, commit
# and reset in the tree this returns. `worktree list` puts the main checkout
# first, so a human with this branch checked out there would have had a receipt
# commit and a reset land in their working tree. preflight check 5 no longer
# refuses a dirty main checkout, so this line is part of what keeps human work
# out of reach. The main checkout is skipped by position, the one fact git
# guarantees about it.
receipt_tree() {
  git -C "$TARGET_REPO" worktree list --porcelain 2>/dev/null \
    | awk -v want="branch refs/heads/$1" \
        '/^worktree /{n++; p=substr($0,10)} n>1 && $0==want{print p; exit}'
}

# receipt_append <ledger> <issue> <sha> <verdict-record> <tree-head>
#   0 appended   3 already receipted   4 could not write   5 tree is not at <sha>
# One process reads the ledger AND decides, so there is no window where a second
# reader could disagree about whether the head is already receipted.
receipt_append() {
  python3 - "$1" "$2" "$3" "$4" "$5" <<'PY'
import json, os, re, sys
ledger, issue, sha, record, tree_head = sys.argv[1:6]
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")

def records(path):
    try:
        handle = open(path, encoding="utf-8")
    except OSError:
        return
    with handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue          # not a receipt; the gate agrees
            if isinstance(rec, dict):
                yield rec

# Dedup FIRST. converge is re-run by hand and by the dispatcher, and a ledger
# that grows a line per invocation is a ledger nobody can audit. Same predicate
# the gate matches on: the issue id in some string field, plus the commit.
for rec in records(ledger):
    if rec.get("commit_sha") != sha:
        continue
    if any(isinstance(v, str) and v.upper() == issue.upper() for v in rec.values()):
        print("already receipted at %s -- nothing appended" % sha[:12])
        raise SystemExit(3)

# The receipt is committed onto this tree, so the tree must BE at the sha the
# review approved. A tree a later run repositioned would carry the line onto
# another line of history, where the gate's ancestry check refuses it anyway.
if tree_head != sha:
    print("the worktree stands at %s, not the reviewed head %s -- no receipt written"
          % ((tree_head or "nothing")[:12], sha[:12]))
    raise SystemExit(5)

reviewed_at = ""
try:
    with open(record, encoding="utf-8") as handle:
        reviewed_at = json.load(handle).get("ts", "") or ""
except (OSError, ValueError):
    reviewed_at = ""

receipt = {"commit_sha": sha, "issue_id": issue}
unclaimed = [
    "verified_at (converge reads no CI, and `validate` is the job that runs this gate)",
    "findings_triaged_at (the reviewer captures minors; converge never sees whether it landed)",
    "closed_at (converge never closes an issue)",
]
if ISO.match(reviewed_at):
    receipt["reviewed_at"] = reviewed_at
    # THE ARTIFACT DECLARES ITS OWN SCOPE (round 3, finding 2 -- major). The
    # omissions above were named on STDOUT only, so the receipt itself was
    # indistinguishable from a full prd-os closeout receipt: a consumer saw
    # commit_sha + issue_id and could not tell "checked and absent" from "never
    # considered". A receipt that can be written without the work is a claim, and
    # a claim that does not say what it covers is the false green this whole
    # mechanism exists to prevent.
    #
    # `receipts` is prd-os's own nested block and the ONLY structural way to say
    # this inside the ledger's closed key allowlist (receipts-ledger-check.py,
    # which is not this PR's to edit). Writing `reviewed` and NOTHING else states
    # positively that exactly one of the three receipts is carried, so a gate
    # requiring verified / findings_triaged can refuse it on what is present
    # rather than infer scope from what is missing.
    receipt["receipts"] = {"reviewed": reviewed_at}
else:
    unclaimed.insert(0, "reviewed_at (the verdict record carries no usable timestamp)")

try:
    parent = os.path.dirname(ledger)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(ledger, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(receipt, sort_keys=True) + "\n")
except OSError as exc:
    print("could not append to the ledger: %s" % exc)
    raise SystemExit(4)

print("wrote %s at %s; left unclaimed: %s"
      % (", ".join(sorted(receipt)), sha[:12], "; ".join(unclaimed)))
PY
}

# receipt_only_ahead <tree> <sha>
#   0 when everything this tree carries beyond <sha> is the receipt ledger and
#   nothing else -- so the ONLY thing a push can add to the PR branch is a
#   receipt. Anything else is code no reviewer read.
#
# WHY A SECOND GATE ON TOP OF "did the writer get somewhere" (PR #42 review
# round 2, finding 1). receipt_append dedups on the ledger FILE (exit 3) BEFORE
# it checks the tree head, so "a receipt for this head exists" does not mean the
# tree stands where the reviewer stood. Gating only on the writer's exit code
# would still hand origin a tree carrying unreviewed source whenever a receipt
# happened to be sitting in the ledger next to it. The question that decides a
# push is not "is there a receipt" but "what does origin GAIN", and the answer
# has to be the ledger.
#
# Same shape as PR #23's own LEDGER_PREFIX allowance, deliberately: converge may
# only ever add to a reviewed head the receipt paths that gate lets past.
#
# ONE RULE, ASKED, NOT COPIED (PR #621 round 2, finding 1). This was its own
# string compare against .prd-os/receipts.jsonl, and receipt-carry-approval.sh
# kept a second copy. When ASK-3829 moved close receipts into
# .prd-os/receipts.d/ fragments, both copies read a fragment as unreviewed code:
# "receipt: NOT pushing", RECEIPT_MISS, and the approval carry never reached.
# What counts as a receipt path now lives in the carry script's delta_kind
# alone, and this asks it. A carry script that cannot be run answers nothing,
# which refuses the push: the safe side.
receipt_only_ahead() {
  local tree="$1" sha="$2" gained head
  git -C "$tree" merge-base --is-ancestor "$sha" HEAD 2>/dev/null || return 1
  gained="$(git -C "$tree" diff --name-only "$sha" HEAD 2>/dev/null)" || return 1
  [ -z "$gained" ] && return 0
  head="$(git -C "$tree" rev-parse HEAD 2>/dev/null)" || return 1
  [ "$(bash "$SCRIPT_DIR/receipt-carry-approval.sh" --delta-kind "$tree" "$sha" "$head" 2>>"$LOG")" = "receipt-only" ]
}

# WHY THE RECEIPT NEEDS A CHANNEL OUT OF THIS FUNCTION (PR #42 review, finding 1
# -- major). Every failure path below reports through `say`, which reaches stdout
# and the run log. The terminal report under it then paged the founder
# "auto-merge armed -- GitHub lands it, no human merge needed" whether or not a
# receipt existed, so the ONE thing that reaches a phone at 3am said the opposite
# of what `validate` was about to do. Same inversion the no-progress guard's own
# comment was written to fix ("THE PAGE HAS TO CARRY THE DRIFT, because it is the
# only thing that reaches the founder's phone").
#
# RECEIPT_MISS is the reason no receipt covers the head, empty when one does.
# RECEIPT_FIX is the command that fixes it. Both are read by the terminal page.
RECEIPT_MISS=""; RECEIPT_FIX=""

# THE RECEIPT COMMIT NEEDS AN IDENTITY OF ITS OWN, BECAUSE HEADLESS IT HAS NONE
# (ASK-218). This commit inherited whatever identity was ambient. A developer
# machine always has one -- git falls back to the passwd gecos field -- so every
# local run passed and the gap was invisible here for seven CI runs. Anywhere
# gecos is empty and $HOME carries no .gitconfig (a CI runner, a container, any
# sandboxed HOME), git resolves nothing and refuses:
#   fatal: empty ident name (for <runner@host.(none)>) not allowed
# converge then rolled the ledger line back and reported a receipt miss, so the
# PR could never satisfy PR #23's gate -- a live failure mode, not a test artifact.
# `validate.yml` already carries this exact scar for kipi-update.sh, and its fix
# (`git config --global` on the runner) cannot reach here: the suite redirects
# HOME, which is where --global writes.
#
# ONLY WHEN GIT HAS NOTHING. Gated on the probe rather than set unconditionally,
# so a receipt written on the founder's machine still carries the founder's name
# instead of being silently re-attributed to a bot.
#
# ENV, NOT `git -c`. Config loses to the environment: with GIT_COMMITTER_NAME
# exported empty, `git -c user.name=x commit` still dies with the same
# `empty ident name`. A config-level fallback would fix the runner and leave the
# exported-empty case broken, and that is the case a fixture can actually create.
RECEIPT_IDENT_NAME="kipi-converge"
RECEIPT_IDENT_EMAIL="converge@kipi.invalid"

# receipt_commit <tree> <message>
# The one place a receipt commit is authored. No --no-verify: the pre-commit
# ledger check (receipts-ledger-check.py) is what keeps this public repo's one
# allowed .jsonl to a closed key allowlist, and a receipt that has to bypass its
# own content gate is not a receipt.
receipt_commit() {
  local tree="$1" msg="$2"
  if git -C "$tree" var GIT_COMMITTER_IDENT >/dev/null 2>&1; then
    git -C "$tree" commit -q -m "$msg" -- .prd-os/receipts.jsonl 2>>"$LOG"
    return $?
  fi
  say "receipt: git resolves no committer identity in $tree (no user.name/user.email, nothing to guess from), so the receipt is authored as $RECEIPT_IDENT_NAME <$RECEIPT_IDENT_EMAIL> rather than dropping a review that did happen"
  GIT_AUTHOR_NAME="$RECEIPT_IDENT_NAME" GIT_AUTHOR_EMAIL="$RECEIPT_IDENT_EMAIL" \
  GIT_COMMITTER_NAME="$RECEIPT_IDENT_NAME" GIT_COMMITTER_EMAIL="$RECEIPT_IDENT_EMAIL" \
    git -C "$tree" commit -q -m "$msg" -- .prd-os/receipts.jsonl 2>>"$LOG"
}

# close_commit <tree> <private-index> <message>
# Same identity rule as receipt_commit, for the commit that holds an order's close. It commits
# the prepared private index, never the shared one, so a worker's staged work cannot ride along
# and a pre-staged edit in a file the runner also writes cannot be attributed to this close
# (PR #1750 review, findings 1 and 2). The private index still runs pre-commit hooks.
close_commit() {
  local tree="$1" idx="$2" msg="$3"
  if git -C "$tree" var GIT_COMMITTER_IDENT >/dev/null 2>&1; then
    GIT_INDEX_FILE="$idx" git -C "$tree" commit -q -m "$msg" 2>>"$LOG"
    return $?
  fi
  say "order close: git resolves no committer identity in $tree, so the close is authored as $RECEIPT_IDENT_NAME <$RECEIPT_IDENT_EMAIL>"
  GIT_INDEX_FILE="$idx" \
  GIT_AUTHOR_NAME="$RECEIPT_IDENT_NAME" GIT_AUTHOR_EMAIL="$RECEIPT_IDENT_EMAIL" \
  GIT_COMMITTER_NAME="$RECEIPT_IDENT_NAME" GIT_COMMITTER_EMAIL="$RECEIPT_IDENT_EMAIL" \
    git -C "$tree" commit -q -m "$msg" 2>>"$LOG"
}

# order_close_merge3 <ours> <base> <theirs>
# A line-oriented three-way merge for one close output. `ours` is the reviewed HEAD version,
# `base` is the pre-close working tree (which may hold a worker's pre-staged edit) and `theirs`
# is the runner's output. Only changes the runner made relative to `base` are applied to `ours`.
# Unlike git merge-file, changes on adjacent lines from the two sides stay independent, so a
# pre-staged title next to the status line the runner rewrites is not a conflict. Overlapping
# edits that cannot be separated are a conflict: exit 1 and write nothing.
order_close_merge3() {
  python3 - "$1" "$2" "$3" <<'PY'
import sys
from difflib import SequenceMatcher

def read(path):
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8", "surrogateescape").splitlines(keepends=True)

ours, base, theirs = (read(p) for p in sys.argv[1:4])

def hunks(after):
    out = []
    sm = SequenceMatcher(a=base, b=after, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            out.append((i1, i2, after[j1:j2]))
    return out

events = ([(s, e, r, 0) for s, e, r in hunks(ours)]
          + [(s, e, r, 1) for s, e, r in hunks(theirs)])

def overlaps(a, b):
    if a[0] == a[1] and b[0] == b[1]:
        return a[0] == b[0]
    if a[0] == a[1]:
        return b[0] < a[0] < b[1]
    if b[0] == b[1]:
        return a[0] < b[0] < a[1]
    return max(a[0], b[0]) < min(a[1], b[1])

parent = list(range(len(events)))
def find(i):
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i

def union(i, j):
    ri, rj = find(i), find(j)
    if ri != rj:
        parent[rj] = ri

for i in range(len(events)):
    for j in range(i + 1, len(events)):
        if events[i][3] != events[j][3] and overlaps(events[i], events[j]):
            union(i, j)

groups = {}
for i, (s, e, repl, side) in enumerate(events):
    g = groups.setdefault(find(i), {"start": s, "end": e, "sides": {0: [], 1: []}})
    g["start"] = min(g["start"], s)
    g["end"] = max(g["end"], e)
    g["sides"][side].append((s, e, repl))

def region(side_hunks, start, end):
    out, cur = [], start
    for s, e, repl in sorted(side_hunks):
        out.extend(base[cur:s])
        out.extend(repl)
        cur = e
    out.extend(base[cur:end])
    return out

merged, pos = [], 0
for g in sorted(groups.values(), key=lambda g: (g["start"], 0 if g["start"] == g["end"] else 1)):
    start, end = g["start"], g["end"]
    merged.extend(base[pos:start])
    ours_part = region(g["sides"][0], start, end)
    theirs_part = region(g["sides"][1], start, end)
    if g["sides"][0] and g["sides"][1]:
        if ours_part != theirs_part:
            raise SystemExit(1)
        merged.extend(ours_part)
    elif g["sides"][0]:
        merged.extend(ours_part)
    else:
        merged.extend(theirs_part)
    pos = end
merged.extend(base[pos:])
sys.stdout.buffer.write("".join(merged).encode("utf-8", "surrogateescape"))
PY
}

# order_close_build_index <tree> <head> <pre-tree> <private-index>
# Builds the close commit's tree from HEAD, adding only what the runner changed. For a path the
# runner touched, a pre-staged change in the same file is separated with order_close_merge3;
# pre-staged content the close did not write is left out. Returns 2 when the two changes overlap
# and cannot be separated, which holds the close rather than shipping unreviewed content.
order_close_build_index() {
  local tree="$1" head="$2" pre_tree="$3" idx="$4"
  local path base ours theirs result o b t m
  GIT_INDEX_FILE="$idx" git -C "$tree" read-tree "$head" 2>>"$LOG" || return 1
  while IFS= read -r path; do
    [ -n "$path" ] || continue
    order_close_path_allowed "$path" || continue
    base="$(git -C "$tree" rev-parse --verify --quiet "$pre_tree:$path" 2>/dev/null)" || base=""
    ours="$(git -C "$tree" rev-parse --verify --quiet "$head:$path" 2>/dev/null)" || ours=""
    if [ -f "$tree/$path" ]; then
      theirs="$(git -C "$tree" hash-object -w -- "$path" 2>>"$LOG")" || return 1
    else
      theirs=""
    fi
    [ "$theirs" = "$base" ] && continue
    [ "$theirs" = "$ours" ] && continue
    if [ "$ours" = "$base" ]; then
      result="$theirs"
    elif [ -z "$ours" ] || [ -z "$base" ] || [ -z "$theirs" ]; then
      ORDER_CLOSE_ERR="the close's change to $path overlaps a pre-existing add or delete, so it cannot be separated"
      return 2
    else
      o="$(mktemp "${TMPDIR:-/tmp}/kipi-close-ours.XXXXXX")" || return 1
      b="$(mktemp "${TMPDIR:-/tmp}/kipi-close-base.XXXXXX")" || { rm -f -- "$o"; return 1; }
      t="$(mktemp "${TMPDIR:-/tmp}/kipi-close-theirs.XXXXXX")" || { rm -f -- "$o" "$b"; return 1; }
      m="$(mktemp "${TMPDIR:-/tmp}/kipi-close-merged.XXXXXX")" || { rm -f -- "$o" "$b" "$t"; return 1; }
      git -C "$tree" cat-file blob "$ours" > "$o" 2>>"$LOG" || { rm -f -- "$o" "$b" "$t" "$m"; return 1; }
      git -C "$tree" cat-file blob "$base" > "$b" 2>>"$LOG" || { rm -f -- "$o" "$b" "$t" "$m"; return 1; }
      git -C "$tree" cat-file blob "$theirs" > "$t" 2>>"$LOG" || { rm -f -- "$o" "$b" "$t" "$m"; return 1; }
      if ! order_close_merge3 "$o" "$b" "$t" > "$m"; then
        rm -f -- "$o" "$b" "$t" "$m"
        ORDER_CLOSE_ERR="the close's change to $path overlaps pre-staged content that this close did not write"
        return 2
      fi
      result="$(git -C "$tree" hash-object -w --stdin < "$m")" || { rm -f -- "$o" "$b" "$t" "$m"; return 1; }
      rm -f -- "$o" "$b" "$t" "$m"
    fi
    if [ -n "$result" ]; then
      GIT_INDEX_FILE="$idx" git -C "$tree" update-index --add --cacheinfo "100644,$result,$path" 2>>"$LOG" || return 1
    else
      GIT_INDEX_FILE="$idx" git -C "$tree" update-index --force-remove -- "$path" 2>>"$LOG" || return 1
    fi
  done < <({ git -C "$tree" ls-tree -r --name-only "$pre_tree" -- .prd-os 2>/dev/null
             git -C "$tree" ls-files --cached --others --exclude-standard -- .prd-os 2>/dev/null
           } | sort -u)
  return 0
}

# THE ORDER LEFT OPEN BY AN EARLIER PR (ASK-4947). The worker's PR is approved, but its ticket's
# order file still reads in-progress because no worker step closes one. converge is the first
# place that has both the approval and the branch, so it runs the same issue_runner steps a
# closeout runs, then pushes the close and carries the approval over that one commit.
#
# Only the order named after the branch's ticket is considered. A split PR's open order, another
# ticket's order and an order that is neither open nor closed are left alone. Any refusal is
# paged in issue_runner's own words and leaves the PR unarmed: guessing past a red check, a
# missing review or a runtime receipt is exactly what the close gates exist to prevent.
ORDER_CLOSE_HELD=0
ORDER_CLOSE_ERR=""
ORDER_CLOSE_BUSY=0
# The close can run a required check, so this lock waits longer than the receipt lock. It is
# still bounded: a run that cannot take it leaves the order and the arm to the run that can.
ORDER_CLOSE_LOCK_TRIES="${KIPI_ORDER_CLOSE_LOCK_TRIES:-600}"

order_close_path_allowed() {
  case "$1" in
    ".prd-os/issues/$ISSUE.md"|".prd-os/receipts.jsonl"|".prd-os/receipts.d/"*|".prd-os/gates.d/"*|".prd-os/reviews/$ISSUE-"*.md|".prd-os/findings/issue/$ISSUE-findings.jsonl")
      return 0 ;;
  esac
  return 1
}

# order_close_snapshot_tree <tree> <temp-index>
# The working tree as it stands BEFORE this close runs, including untracked files and tracked
# files the repo's .gitignore now ignores. Seeding the private index from HEAD is what keeps an
# ignored-but-tracked legacy receipt ledger in the snapshot: an empty index plus `git add` treats
# it as an ignored untracked file, drops it, and the runner's append then reads as a pre-existing
# add (PR #1750 review, codex). The close uses this tree as the base of a three-way merge, so a
# change a worker staged before the transaction is not attributed to this close.
order_close_snapshot_tree() {
  local tree="$1" idx="$2"
  GIT_INDEX_FILE="$idx" git -C "$tree" read-tree HEAD 2>>"$LOG" || return 1
  GIT_INDEX_FILE="$idx" git -C "$tree" add -A -- .prd-os 2>>"$LOG" || return 1
  GIT_INDEX_FILE="$idx" git -C "$tree" write-tree 2>>"$LOG"
}

# The whole close is ONE transaction under its own lock, including the runner. Without this,
# two converge runs both read in-progress, both run the runner, and both stage a close receipt
# into the same index; the commit then holds two close rows and order-close-delta.py rejects
# the approval carry (PR #1750 review, finding 2).
order_close_for_issue() {
  local pr="$1" tree="$2" lock saved_tries
  ORDER_CLOSE_HELD=0
  ORDER_CLOSE_ERR=""
  ORDER_CLOSE_BUSY=0
  [ -n "$tree" ] || return 0
  lock="$STATE_DIR/order-close-$(printf '%s' "$BRANCH" | tr '/' '-').lock"
  saved_tries="$RECEIPT_LOCK_TRIES"
  RECEIPT_LOCK_TRIES="$ORDER_CLOSE_LOCK_TRIES"
  if receipt_lock_take "$lock"; then
    RECEIPT_LOCK_TRIES="$saved_tries"
    _order_close_transaction "$pr" "$tree"
    receipt_lock_drop "$lock"
  else
    RECEIPT_LOCK_TRIES="$saved_tries"
    ORDER_CLOSE_BUSY=1
    ORDER_CLOSE_ERR="another converge run holds $lock, so this run left $ISSUE's order and auto-merge alone"
    say "order close: $ORDER_CLOSE_ERR"
  fi
  return 0
}

_order_close_transaction() {
  local pr="$1" tree="$2" spec status runner step out rc head base_sha close_msg ran=0
  local pre_tree="" pre_index="" close_index="" close_tree="" head_tree="" brc=0
  spec="$tree/.prd-os/issues/$ISSUE.md"
  [ -f "$spec" ] || return 0
  order_status() {
    python3 - "$1" <<'PY'
import re, sys
try:
    text = open(sys.argv[1], encoding="utf-8").read()
except OSError:
    print("")
    raise SystemExit(0)
m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
for line in (m.group(1).splitlines() if m else []):
    if line.startswith("status:"):
        print(line.split(":", 1)[1].strip().strip("'\"").lower())
        break
else:
    print("")
PY
  }
  order_status_at() {
    local tree="$1" rev="$2" path="$3" tmp
    tmp="$(mktemp "${TMPDIR:-/tmp}/kipi-order-status.XXXXXX" 2>/dev/null)" || tmp=""
    if [ -z "$tmp" ]; then
      printf '\n'
      return 0
    fi
    if git -C "$tree" show "$rev:$path" > "$tmp" 2>/dev/null; then
      order_status "$tmp"
    else
      printf '\n'
    fi
    rm -f -- "$tmp"
  }
  status="$(order_status "$spec")"
  case "$status" in
    in-progress) ran=1 ;;
    closed) ;;
    *) return 0 ;;
  esac

  # Snapshot before the runner touches anything: it is the base of the three-way merge below,
  # so a pre-staged edit in a file the runner also writes can be told from the runner's own
  # change (PR #1750 review, finding 2).
  pre_index="$(mktemp "${TMPDIR:-/tmp}/kipi-order-close-index.XXXXXX" 2>/dev/null)" || pre_index=""
  if [ -z "$pre_index" ] || ! pre_tree="$(order_close_snapshot_tree "$tree" "$pre_index")"; then
    [ -n "$pre_index" ] && rm -f -- "$pre_index"
    ORDER_CLOSE_HELD=1
    ORDER_CLOSE_ERR="could not snapshot $tree/.prd-os before closing $ISSUE, so the close cannot tell its own writes from pre-staged work"
    say "order close: $ORDER_CLOSE_ERR"
    return 0
  fi
  rm -f -- "$pre_index"

  if [ "$ran" = "1" ]; then
    if [ -n "${KIPI_CONVERGE_ORDER_RUNNER:-}" ]; then
      # Test seam, same posture as KIPI_CONVERGE_WORKER: the suite drives the close steps without
      # re-running a real issue's checks inside converge's own test.
      runner="$KIPI_CONVERGE_ORDER_RUNNER"
    else
      runner="$SKEL/plugins/kipi-dsse/scripts/issue_runner.py"
      [ -f "$runner" ] || runner="$tree/plugins/kipi-dsse/scripts/issue_runner.py"
    fi
    if [ ! -f "$runner" ]; then
      ORDER_CLOSE_HELD=1
      ORDER_CLOSE_ERR="issue_runner.py is missing from $SKEL and from $tree, so $ISSUE cannot be closed here"
      say "order close: $ORDER_CLOSE_ERR"
      return 0
    fi
    say "order close: $ISSUE reads in-progress on $BRANCH; running load, import-review, verify, triage, close"
    for step in load import-review verify triage close; do
      case "$step" in
        load)          out="$(cd "$tree" && python3 "$runner" --repo-root "$tree" load "$ISSUE" 2>&1)"; rc=$? ;;
        import-review) out="$(cd "$tree" && python3 "$runner" --repo-root "$tree" import-review --pr "$pr" --repo "$TARGET_SLUG" 2>&1)"; rc=$? ;;
        *)             out="$(cd "$tree" && python3 "$runner" --repo-root "$tree" "$step" 2>&1)"; rc=$? ;;
      esac
      printf '%s\n' "$out" >>"$LOG"
      if [ "$rc" -ne 0 ]; then
        ORDER_CLOSE_HELD=1
        ORDER_CLOSE_ERR="$step refused: $(printf '%s' "$out" | tail -c 1800)"
        say "order close: $ISSUE stays open and PR #$pr stays unarmed: $ORDER_CLOSE_ERR"
        return 0
      fi
    done
    if [ "$(order_status "$spec")" != "closed" ]; then
      ORDER_CLOSE_HELD=1
      ORDER_CLOSE_ERR="issue_runner.py close exited 0 but $spec does not read status: closed"
      say "order close: $ORDER_CLOSE_ERR"
      return 0
    fi
  fi

  close_msg="chore(close): $ISSUE is closed by its approved PR"
  head="$(git -C "$tree" rev-parse HEAD 2>/dev/null)" || head=""
  if [ -z "$head" ]; then
    ORDER_CLOSE_HELD=1
    ORDER_CLOSE_ERR="could not read the head the close stands on in $tree"
    say "order close: $ORDER_CLOSE_ERR"
    return 0
  fi

  if [ "$ran" = "0" ] && [ "$(git -C "$tree" log -1 --pretty=%s 2>/dev/null)" = "$close_msg" ]; then
    # A previous run closed the order and committed, but its push failed. The local status
    # alone is not delivery: finish that exact commit, and never push over a branch that moved
    # (PR #1750 review, finding 3).
    base_sha="$(git -C "$tree" rev-parse 'HEAD^' 2>/dev/null)" || base_sha=""
    if [ -z "$base_sha" ]; then
      ORDER_CLOSE_HELD=1
      ORDER_CLOSE_ERR="could not read the parent of $ISSUE's local close commit in $tree"
      say "order close: $ORDER_CLOSE_ERR"
      return 0
    fi
    local remote_head="" fetch_failed=0
    if git -C "$tree" fetch -q origin "$BRANCH" 2>>"$LOG"; then
      remote_head="$(git -C "$tree" rev-parse FETCH_HEAD 2>/dev/null)" || remote_head=""
    else
      # A cached remote-tracking ref is not the current remote. After a failed fetch the
      # close is unconfirmed; never let the cached ref certify delivery (PR #1750 review).
      fetch_failed=1
    fi
    if [ "$fetch_failed" = "1" ]; then
      ORDER_CLOSE_HELD=1
      ORDER_CLOSE_ERR="$ISSUE's close is committed locally but origin/$BRANCH could not be fetched, so the close is not confirmed on origin and the PR stays unarmed"
      say "order close: $ORDER_CLOSE_ERR"
      return 0
    fi
    if [ -n "$remote_head" ] && git -C "$tree" merge-base --is-ancestor "$head" "$remote_head" 2>/dev/null; then
      say "order close: $ISSUE's close is already on origin/$BRANCH; nothing to push"
      return 0
    fi
    if [ "$remote_head" != "$base_sha" ]; then
      ORDER_CLOSE_HELD=1
      ORDER_CLOSE_ERR="the local close for $ISSUE stands on $(printf '%.12s' "$base_sha") but origin/$BRANCH is at ${remote_head:-nothing}; refusing to push over a branch that moved"
      say "order close: $ORDER_CLOSE_ERR"
      return 0
    fi
    say "order close: $ISSUE is closed locally but its close was not on origin/$BRANCH; delivering it"
  else
    base_sha="$head"
    # A pre-staged path outside the close's allowlist is not part of this close and must not
    # ride along in the next ordinary commit. The close itself is built in a private index
    # below, so the shared index is never consulted for authorship (PR #1750 review, finding 1).
    while IFS= read -r path; do
      if ! order_close_path_allowed "$path"; then
        git -C "$tree" reset -q -- "$path" 2>>"$LOG"
      fi
    done < <(git -C "$tree" diff --cached --name-only 2>/dev/null)

    close_index="$(mktemp "${TMPDIR:-/tmp}/kipi-order-close-commit-index.XXXXXX" 2>/dev/null)" || close_index=""
    if [ -z "$close_index" ]; then
      ORDER_CLOSE_HELD=1
      ORDER_CLOSE_ERR="could not create a private index for $ISSUE's close in $tree"
      say "order close: $ORDER_CLOSE_ERR"
      return 0
    fi
    order_close_build_index "$tree" "$head" "$pre_tree" "$close_index"; brc=$?
    if [ "$brc" -ne 0 ]; then
      rm -f -- "$close_index"
      ORDER_CLOSE_HELD=1
      [ -n "$ORDER_CLOSE_ERR" ] || ORDER_CLOSE_ERR="could not prepare $ISSUE's close commit in $tree; see $LOG"
      say "order close: $ORDER_CLOSE_ERR"
      git -C "$tree" reset -q HEAD -- .prd-os 2>>"$LOG" || :
      return 0
    fi
    close_tree="$(GIT_INDEX_FILE="$close_index" git -C "$tree" write-tree 2>>"$LOG")" || close_tree=""
    head_tree="$(git -C "$tree" rev-parse "$head^{tree}" 2>/dev/null)" || head_tree=""
    if [ -z "$close_tree" ] || [ -z "$head_tree" ]; then
      rm -f -- "$close_index"
      ORDER_CLOSE_HELD=1
      ORDER_CLOSE_ERR="could not write the private close tree for $ISSUE in $tree"
      say "order close: $ORDER_CLOSE_ERR"
      return 0
    fi
    if [ "$close_tree" = "$head_tree" ]; then
      rm -f -- "$close_index"
      if [ "$ran" = "0" ] && [ "$(order_status_at "$tree" "$head" ".prd-os/issues/$ISSUE.md")" = "closed" ]; then
        # The ordinary worker flow already committed this order closed. The runner did not run,
        # so there are no pending close outputs: this is not the refused-close retry below
        # (PR #1750 review, finding 1). A local close is still not delivery: an earlier worker
        # may have committed it and failed to push, and an arm recorded before this run would
        # otherwise survive over an origin that still reads in-progress (PR #1750 review,
        # finding 1, latest round).
        git -C "$tree" reset -q HEAD -- .prd-os 2>>"$LOG" || :
        local remote_head="" remote_status="" fetch_failed=0
        if git -C "$tree" fetch -q origin "$BRANCH" 2>>"$LOG"; then
          remote_head="$(git -C "$tree" rev-parse FETCH_HEAD 2>/dev/null)" || remote_head=""
        else
          # A cached remote-tracking ref is not the current remote. After a failed fetch the
          # close is unconfirmed; never let the cached ref certify delivery (PR #1750 review).
          fetch_failed=1
        fi
        if [ "$fetch_failed" = "1" ]; then
          ORDER_CLOSE_HELD=1
          ORDER_CLOSE_ERR="$ISSUE is closed at local $(printf '%.12s' "$head") but origin/$BRANCH could not be fetched, so the close is not confirmed on origin and the PR stays unarmed"
          say "order close: $ORDER_CLOSE_ERR"
          return 0
        fi
        if [ -n "$remote_head" ]; then
          remote_status="$(order_status_at "$tree" "$remote_head" ".prd-os/issues/$ISSUE.md")"
        fi
        if [ "$remote_status" = "closed" ]; then
          say "order close: $ISSUE is already closed on origin/$BRANCH at $(printf '%.12s' "$remote_head"); nothing to push"
          return 0
        fi
        ORDER_CLOSE_HELD=1
        if [ -z "$remote_head" ]; then
          ORDER_CLOSE_ERR="$ISSUE is closed at local $(printf '%.12s' "$head") but origin/$BRANCH could not be read, so the close is not confirmed on origin and the PR stays unarmed"
        else
          ORDER_CLOSE_ERR="$ISSUE is closed at local $(printf '%.12s' "$head") but origin/$BRANCH at $(printf '%.12s' "$remote_head") still reads ${remote_status:-missing}; the local close was never pushed, so the PR stays unarmed until the branch is pushed"
        fi
        say "order close: $ORDER_CLOSE_ERR"
        return 0
      fi
      # A retry after a refused close commit. The runner's closed outputs were already in the
      # pre-close snapshot, so there is nothing this run can prove it authored. Arming here
      # would publish success while origin still reads in-progress (PR #1750 review, finding 1).
      ORDER_CLOSE_HELD=1
      if [ "$ran" = "1" ]; then
        ORDER_CLOSE_ERR="issue_runner.py closed $ISSUE but wrote no committable order or receipt"
      else
        ORDER_CLOSE_ERR="$ISSUE is closed in $tree but its close commit was not made; a previous close commit was refused, so the close is held instead of arming over an undelivered order"
      fi
      say "order close: $ORDER_CLOSE_ERR"
      git -C "$tree" reset -q HEAD -- .prd-os 2>>"$LOG" || :
      return 0
    fi
    if ! close_commit "$tree" "$close_index" "$close_msg"; then
      rm -f -- "$close_index"
      ORDER_CLOSE_HELD=1
      ORDER_CLOSE_ERR="the close commit was refused in $tree; see $LOG"
      say "order close: $ORDER_CLOSE_ERR"
      git -C "$tree" reset -q HEAD -- .prd-os 2>>"$LOG" || :
      return 0
    fi
    rm -f -- "$close_index"
    # Keep the shared index aligned for the close paths: a pre-staged file this close did not
    # author must not remain staged for the next ordinary commit.
    git -C "$tree" reset -q HEAD -- .prd-os 2>>"$LOG" || :
  fi

  # The approval sits on the head the close stands on. Carry it over the close alone; the
  # order-close delta is what proves to the status API that no unreviewed code is in it.
  approval_carry "$tree" "$base_sha" order-close
  if git -C "$tree" push -q origin "HEAD:refs/heads/$BRANCH" 2>>"$LOG"; then
    if [ -z "$TARGET_SLUG" ]; then
      say "order close: pushed $ISSUE's close onto $BRANCH; there is no status API to carry its approval"
    elif [ -n "$CARRY_MISS" ]; then
      say "order close: pushed $ISSUE's close onto $BRANCH; its approval was NOT carried: $CARRY_MISS"
    else
      say "order close: pushed $ISSUE's close onto $BRANCH; its approval is carried over the close"
    fi
  else
    ORDER_CLOSE_HELD=1
    ORDER_CLOSE_ERR="the close was committed in $tree but the push to $BRANCH failed; see $LOG"
    say "order close: $ORDER_CLOSE_ERR"
  fi
  return 0
}

# --- the guard, and the only thing that counts as delivery -------------------
#
# TWO RUNS MUST NOT INTERLEAVE INSIDE THE TRANSACTION (round 2, finding 2 --
# major). Reading the ledger, deciding it needs a line, appending, committing and
# pushing was a bare read-decide-write. Two convergence runs on one issue (a hand
# `kipi converge` next to the scheduled one) both read "no receipt", both append,
# and then contend on the same git index -- both commits can fail, both roll back,
# and origin ends with no receipt after TWO terminal approvals. sp-53b02cc4
# already records this exact shape across five sites in this fleet.
#
# mkdir IS the lock: atomic on POSIX and needing no flock, which macOS does not
# ship -- the same primitive and the same reasoning as the attempts ledger
# (attempts-ledger.py `_mutate`, wired at linear-worker.sh:464). It is NOT a new
# fourth mechanism; page_once, apply_claude_changes and the checkout self-heal
# all closed this shape the same way.
#
# It lives under STATE_DIR, not in the tree: a lock directory inside .prd-os/
# would show up as untracked next to the file being committed, and the first
# `git clean` or stray `add .` would either sweep it or commit it.
#
# NOT TAKEN BY FORCE ON TIMEOUT (round 3, finding 1 -- major). The first version
# copied attempts-ledger.py `_mutate` wholesale, including two defects that file
# is ALREADY RECORDED as having: sp-626e9452, "the lock proceeds on timeout and
# the release removes a directory it may not own". Copied here that produced a
# lock strictly WORSE than no lock: a run that timed out returned success without
# holding anything, entered the transaction anyway, and its release then deleted
# the live lock belonging to the run that did hold it -- with both believing they
# were serialized.
#
# Reusing an in-repo pattern is right; inheriting one without checking whether it
# is sound is how a known defect gets a second home. The exemplar was not
# verified before it was copied. That is what this block exists to correct.
#
# TWO INVARIANTS, both absent from the exemplar:
#   1. A timeout returns FAILURE and the caller must not enter the transaction.
#      Writing no receipt this run is recoverable -- the dispatcher re-runs and
#      receipt_confirm_origin reports the miss honestly. Two runs inside one
#      read-decide-write is not.
#   2. A release removes ONLY a lock this process owns, proven by a token it
#      wrote, never by the path alone.
#
# The lock is a FILE created under `noclobber`, not a directory: `set -C` makes
# the create O_EXCL, so the create and the ownership stamp are ONE atomic step.
# mkdir leaves a window where the directory exists carrying no owner yet, and a
# run killed inside that window leaves a lock nothing can ever attribute.
#
# Stale locks are broken on OWNER LIVENESS, not on a timer: a lock whose creating
# pid is gone is a corpse, and honouring it would block every future receipt
# forever. The token is re-read immediately before the break, so a lock that
# changed hands in between is left alone.
#
# RESIDUAL, named rather than papered over: that re-read is a narrow TOCTOU
# window, and a start time that cannot be read leaves a corpse standing. Both degrade in the SAFE
# direction -- either a second run enters (which is where this PR started, and
# receipt_append's dedup plus origin confirmation make that idempotent), or this
# run writes no receipt and says so. Neither can delete a live run's lock, which
# is the property that was actually broken.
#
# Overridable ONLY so the suite can assert the contended path without a 10s
# sleep per case. Production never sets it, same posture as KIPI_SKEL.
RECEIPT_LOCK_TRIES="${KIPI_RECEIPT_LOCK_TRIES:-100}"
RECEIPT_LOCK_HELD=""
RECEIPT_LOCK_TOKEN=""

# A number given out again is no owner either: it started after the lock was written
# (ASK-7562). Asked once per take, on the first try; without an answer the lock stands.
receipt_owner_gone() {  # receipt_owner_gone <pid> <lock> <try>
  kill -0 "$1" 2>/dev/null || return 0
  [ "$3" = 0 ] && python3 "$SCRIPT_DIR/linear-claim.py" started-after "$1" "$2" 2>/dev/null
}

receipt_lock_take() {
  local lock="$1" i=0 seen owner
  RECEIPT_LOCK_HELD=""
  RECEIPT_LOCK_TOKEN="$$:$(date +%s):${RANDOM:-0}"
  mkdir -p "$(dirname "$lock")" 2>/dev/null || true
  while [ "$i" -lt "$RECEIPT_LOCK_TRIES" ]; do
    if ( set -C; printf '%s\n' "$RECEIPT_LOCK_TOKEN" > "$lock" ) 2>/dev/null; then
      RECEIPT_LOCK_HELD="$lock"
      return 0
    fi
    seen="$(cat "$lock" 2>/dev/null)"
    owner="${seen%%:*}"
    if [ -n "$owner" ] && receipt_owner_gone "$owner" "$lock" "$i" \
       && [ -n "$seen" ] && [ "$seen" = "$(cat "$lock" 2>/dev/null)" ]; then
      say "receipt: breaking the receipt lock at $lock -- it was left by pid $owner, which no longer runs or is another process now"
      rm -f "$lock" 2>/dev/null || true
    fi
    sleep 0.1
    i=$((i + 1))
  done
  say "receipt: another run still holds the receipt lock at $lock. NOT entering the transaction -- a run that cannot take the lock writes no receipt rather than racing the run that can."
  return 1
}

# Only ever removes a lock whose token this process wrote. A release that trusts
# the path deletes whichever run happens to hold it.
receipt_lock_drop() {
  local lock="$1"
  [ -n "$RECEIPT_LOCK_HELD" ] && [ "$RECEIPT_LOCK_HELD" = "$lock" ] || return 0
  if [ "$(cat "$lock" 2>/dev/null)" = "$RECEIPT_LOCK_TOKEN" ]; then
    rm -f "$lock" 2>/dev/null || true
  else
    say "receipt: NOT releasing $lock -- it no longer carries this run's token, so it belongs to another run now"
  fi
  RECEIPT_LOCK_HELD=""
}

# approval_carry <tree> <reviewed-sha>   (called BEFORE the branch moves)
#
# THE RECEIPT COMMIT CANCELLED THE APPROVAL IT RECORDS (ASK-1888). A commit status
# is per-sha, and the receipt is a commit, so every approved PR ended its run
# with `kipi/reviewer-approved=success` on the reviewed sha and nothing on the
# head GitHub merges. Measured 2026-09-19: 31 approved PRs red on their current
# head, 25 of them behind this file's own receipt commit, while the terminal page
# told the founder "GitHub lands it, no human merge needed" every time.
#
# THE ORDER IS THE SAFETY (codex, PR #376 rounds 1 and 2). GitHub's status API has
# no compare-and-swap, so copying a green onto a commit that is already a PR head
# can bury a REQUEST CHANGES that lands in the gap. Two rounds of patching that
# gap each found another way to lose, so the gap is removed instead:
#
#   1. push the receipt commit to a STAGING ref named after its own sha. It
#      exists on GitHub, no branch points at it, no PR shows it, and nobody can
#      be reviewing it. A ref per sha is always new, so the push never rewrites
#      anything and needs no force.
#   2. carry the approval onto that sha.
#   3. only then does the caller move the branch to it.
#
# Every reviewer verdict on that sha is therefore NEWER than the copy, and GitHub
# shows the newest status per context. The copy always comes first, so it cannot
# bury anything. Whatever happens here the caller still moves the branch: the
# receipt has to land either way, and a head with no carried approval is exactly
# where this PR was before this function existed.
#
# CARRY_MISS is this function's channel to the terminal page, same reason
# RECEIPT_MISS exists: `say` reaches the log, the page reaches a human, and a page
# that says "no human merge needed" over a red head is the lie this issue is about.
CARRY_MISS=""; CARRY_FIX=""
CARRY_STAGING_PREFIX="refs/kipi/receipt-staging"
approval_carry() {
  local tree="$1" reviewed="$2" mode="${3:-receipt-only}" head staging out rc
  CARRY_MISS=""
  if [ -z "$TARGET_SLUG" ]; then
    # `gh api` takes no -R and resolves {owner}/{repo} from cwd, which is the
    # dispatcher's home checkout (the ASK-738 scar). No slug, no post.
    #
    # NOT A MISS. No slug means converge has no GitHub repo it can name, so there
    # is no status context it could read or write and nothing it can claim either
    # way. The page says what it said before this function existed. A miss is for
    # a carry that was POSSIBLE and did not happen.
    say "carry: no owner/repo slug for $TARGET_REPO, so there is no status API to carry an approval through"
    return 0
  fi
  head="$(git -C "$tree" rev-parse HEAD 2>/dev/null)" || head=""
  if [ -z "$head" ]; then
    CARRY_MISS="could not read the receipt commit in $tree, so the approval was not carried"
    say "carry: $CARRY_MISS"
    return 0
  fi
  staging="$CARRY_STAGING_PREFIX/$head"
  if ! git -C "$tree" push -q origin "HEAD:$staging" 2>>"$LOG"; then
    CARRY_MISS="could not push the receipt commit to $staging (see $LOG), so the approval was not carried"
    say "carry: $CARRY_MISS"
    return 0
  fi
  if [ "$mode" = "order-close" ]; then
    out="$(bash "$SCRIPT_DIR/receipt-carry-approval.sh" --order-close "$tree" "$reviewed" "$head" "$TARGET_SLUG" 2>&1)"; rc=$?
  else
    out="$(bash "$SCRIPT_DIR/receipt-carry-approval.sh" "$tree" "$reviewed" "$head" "$TARGET_SLUG" 2>&1)"; rc=$?
  fi
  say "$(printf '%s' "$out" | tail -1)"
  if [ "$rc" != "0" ]; then
    CARRY_MISS="the approval was NOT carried onto the new head (rc=$rc: $(printf '%s' "$out" | tail -1))"
  fi
  # Best-effort tidy. A leftover staging ref is clutter, never a gate input.
  git -C "$tree" push -q origin ":$staging" 2>>"$LOG" || true
  return 0
}

# approval_confirm <tree> <reviewed-sha> <pr>   (origin has the last word)
#
# A RETRY MUST NOT LAUNDER A RED HEAD (codex, PR #376 round 3). approval_carry runs
# only on the path that pushes a receipt. On a retry the receipt is already on
# origin, that path returns early, CARRY_MISS was reset to empty, and the page
# went back to "no human merge needed" over a head the carry never reached. Same
# mistake the receipt itself made once: success decided from what THIS run did,
# instead of from what origin has (see receipt_confirm_origin below).
#
# So this asks GitHub, every run, after the receipt is confirmed: does the head
# origin actually has carry a live reviewer approval? It never posts. Carrying
# onto a head that is already live is the racy case approval_carry exists to
# avoid, so the remedy it names is a real review of that head.
approval_confirm() {
  local tree="$1" reviewed="$2" pr="${3:-}" head state
  [ -n "$TARGET_SLUG" ] || return 0          # no status API to ask; see approval_carry
  head="$(git -C "$tree" rev-parse FETCH_HEAD 2>/dev/null)" || head=""
  if [ -z "$head" ] || [ "$head" = "$reviewed" ]; then
    return 0                                  # the reviewed sha IS the head: the reviewer's own status is on it
  fi
  state="$(bash "$SCRIPT_DIR/receipt-carry-approval.sh" --head-state "$TARGET_SLUG" "$head" 2>>"$LOG")" || state="unreadable"
  if [ "$state" = "success" ]; then
    CARRY_MISS=""
    say "carry: CONFIRMED -- origin's head $(printf '%.12s' "$head") carries a live reviewer approval"
    return 0
  fi
  # "COULD NOT ASK" IS NOT "THE ANSWER WAS NO" (ASK-1905 nit 2). head_state exits
  # 1 rather than printing `none` precisely so the two stay distinguishable, and
  # then this function collapsed them back into one sentence prescribing a full
  # re-review. Re-reviewing a PR fixes nothing about an expired token or a dead
  # network, so an unreadable GitHub gets its own claim and its own remedy.
  if [ "$state" = "unreadable" ]; then
    CARRY_MISS="converge could not read GitHub's verdict for origin's head $(printf '%.12s' "$head") (state: unreadable), so nothing here says whether it is approved or not"
    CARRY_FIX="gh auth status, then check the network, then re-run: kipi converge --issue $ISSUE"
    say "carry: $CARRY_MISS"
    return 0
  fi
  CARRY_MISS="origin's head $(printf '%.12s' "$head") carries no live reviewer approval (state: $state), and converge will not copy one onto a head that is already live"
  # THE REMEDY IS PASTEABLE OR IT IS NOT A REMEDY (ASK-1905 nit 1). This line
  # carried a literal `<pr>` while the PR number was in scope two frames up, so
  # the operator had to go find it before running the command the page handed
  # them. The number is threaded down from receipt_ensure rather than read off
  # the $PR global: a page that is right only because a caller happened to leave
  # a global set is right by accident.
  CARRY_FIX="bash $SCRIPT_DIR/pr-review-agent.sh ${pr:-<pr>} --issue $ISSUE --post"
  say "carry: $CARRY_MISS"
  return 0
}

# receipt_confirm_origin <tree> <sha> <record> <pr>
#
# A LOCAL COMMIT IS NOT DELIVERY (round 2, finding 1 -- major). Success used to
# be decided from the working tree: a line in the ledger FILE set receipted=1,
# and a tree that was not ahead returned success without ever asking the remote.
# So a run that died between the append and the commit left an uncommitted line,
# the next run dedup'd against that line, reported success, and told the founder
# no human was needed -- while origin carried zero receipts and `validate` would
# refuse the PR forever. The receipt exists for exactly one reader, CI, and CI
# reads the PUSHED head. Nothing in a worktree is evidence about that.
#
# So the last word belongs to origin, always, whatever happened locally.
#
# It reuses receipt_append as the PREDICATE rather than re-deriving "is this head
# receipted" out here: exit 3 is that function's own "already receipted" answer,
# so origin is judged by the identical rule that decided the append. Two readers
# of one input with different semantics is the defect this file keeps paying for.
# The probe is a throwaway copy of ORIGIN's ledger, so an append lands in a
# tempfile and changes nothing.
receipt_confirm_origin() {
  local tree="$1" sha="$2" record="$3" pr="${4:-}" probe rc
  if ! git -C "$tree" fetch -q origin "$BRANCH" 2>>"$LOG"; then
    say "receipt: could not reach origin/$BRANCH to confirm the receipt landed (see $LOG), so this run claims nothing about it"
    RECEIPT_MISS="${RECEIPT_MISS:-converge could not reach origin/$BRANCH to confirm a receipt landed, so nothing here proves one did}"
    RECEIPT_FIX="${RECEIPT_FIX:-git -C $tree fetch origin $BRANCH to see why, then re-run: kipi converge --issue $ISSUE}"
    return 0
  fi
  probe="$(mktemp)"
  git -C "$tree" show "FETCH_HEAD:.prd-os/receipts.jsonl" > "$probe" 2>/dev/null || : > "$probe"
  receipt_append "$probe" "$ISSUE" "$sha" "$record" "$sha" >/dev/null 2>&1; rc=$?
  rm "$probe" 2>/dev/null || true
  if [ "$rc" = "3" ]; then
    RECEIPT_MISS=""; RECEIPT_FIX=""
    say "receipt: CONFIRMED on origin/$BRANCH -- validate reads a receipt for $ISSUE at $(printf '%.12s' "$sha")"
    approval_confirm "$tree" "$sha" "$pr"
    return 0
  fi
  say "receipt: origin/$BRANCH carries NO receipt for $ISSUE at $(printf '%.12s' "$sha"). Whatever happened in the worktree, the head CI reads has nothing on it."
  RECEIPT_MISS="${RECEIPT_MISS:-origin/$BRANCH carries no receipt for this head, so nothing CI reads proves it was reviewed}"
  RECEIPT_FIX="${RECEIPT_FIX:-re-run: kipi converge --issue $ISSUE}"
  return 0
}

# receipt_not_repo_content <tree>
# True when this repo's own ignore rules cover .prd-os/receipts.jsonl and no
# workflow in it runs pr-receipt-gate.py. Then no check reads a receipt there,
# and `git add` refuses one anyway. Measured 2026-12-21 (ASK-7806): 42 approved,
# armed PRs in 7 days ended "DONE exit-1 ... BUT no prd-os receipt covers the
# head", 34 of them in an instance whose .gitignore carries a blanket `*.jsonl`
# for session transcripts. All of those that GitHub could merge did merge; the
# page only taught its reader to skim. A repo that ignores receipts AND gates on
# them still gets the attempt and the page, because there the miss is real.
receipt_not_repo_content() {
  git -C "$1" check-ignore -q -- .prd-os/receipts.jsonl 2>/dev/null || return 1
  ! git -C "$1" grep -q -e 'pr-receipt-gate' -- .github/workflows 2>/dev/null
}

# receipt_ensure <sha> <verdict-record> <reviewed-sha> <pr>
# Best-effort by design and NEVER touches this run's exit code, exactly like the
# worker's auto-merge arm: a ledger that cannot be written is a PR a human has to
# push a receipt onto, not a converge run that should report a different outcome.
# It DOES change what the report says, which is a different thing: the exit code
# is a contract other code reads, the page is what a human reads.
receipt_ensure() {
  local sha="$1" record="$2" reviewed="$3" pr="$4" tree lock
  RECEIPT_MISS=""; RECEIPT_FIX=""
  if [ -z "$sha" ]; then
    say "receipt: no head sha to pin one to, so no receipt was written"
    RECEIPT_MISS="converge never read a head sha, so nothing could be pinned"
    RECEIPT_FIX="read the head with 'gh pr view <pr> --json headRefOid', then write a receipt for $ISSUE at it"
    return 0
  fi
  # THE REVIEW HAS TO NAME A HEAD, OR THERE IS NOTHING TO PIN A CLAIM TO (PR #42
  # review round 3, finding 1 -- major). The comment at the call site claimed
  # gate 10 is "the one state where a terminal approving verdict is pinned to the
  # sha that IS the head." rework_gate reaches 10 from three states and only one
  # of them is that: a record with no `head_sha` -- the shape of EVERY record
  # written before ASK-216, 13 of them approving on the live board including PR
  # #23's -- prints an explicit "falling back to verdict-only" NOTE and lands on
  # 10 anyway. converge printed that sentence and minted a receipt at the current
  # head regardless, so the one door the whole change is staked on shutting (a
  # receipt telling `validate` that unreviewed code was reviewed) stood open next
  # to it. Gate 40 shuts the case where the shas DISAGREE; this shuts the case
  # where there is nothing to disagree with.
  #
  # It is deliberately NOT a second sha comparison. rework_gate owns drift and is
  # the only thing that may decide it; two readers of the same input with
  # different semantics is the defect this repo keeps paying for. This asks the
  # one question that gate structurally cannot answer for the writer: did anyone
  # record WHICH commit they read.
  #
  # The fix is a re-review, not a git command, so it must not share a fix line
  # with the tree/commit/push failures below -- sending the operator to
  # `git status` for a missing field in a JSON record is a page that wastes the
  # 3am it just bought.
  if [ -z "$reviewed" ]; then
    say "receipt: the verdict record names no head_sha, so nothing compared the review to $sha -- no receipt written"
    RECEIPT_MISS="the verdict record names no head_sha (written before ASK-216), so nothing proves the review covered this head"
    RECEIPT_FIX="kipi review ${pr:-<pr>} --issue $ISSUE --post to record a verdict pinned to this head, then re-run: kipi converge --issue $ISSUE"
    return 0
  fi
  tree="$(receipt_tree "$BRANCH")"
  if [ -z "$tree" ]; then
    say "receipt: no worktree under $TARGET_REPO is on $BRANCH, so there is no tree to commit a receipt into. Write one by hand or PR #23's gate will refuse this PR."
    RECEIPT_MISS="no worktree under $TARGET_REPO is on $BRANCH, so there was no tree to commit into"
    RECEIPT_FIX="git -C $TARGET_REPO worktree add <path> $BRANCH, then write a receipt for $ISSUE at $sha and push it"
    return 0
  fi
  if receipt_not_repo_content "$tree"; then
    say "receipt: not written. This repo ignores .prd-os/receipts.jsonl ($(git -C "$tree" check-ignore -v -- .prd-os/receipts.jsonl 2>/dev/null | cut -f1)) and no workflow here runs pr-receipt-gate.py, so no check reads one. The review is on the PR and in kipi/reviewer-approved."
    return 0
  fi
  # Everything from the ledger read through the push is ONE transaction under one
  # lock, and origin -- not the tree it just wrote -- decides whether it worked.
  lock="$STATE_DIR/receipt-$(echo "$BRANCH" | tr '/' '-').lock"
  if receipt_lock_take "$lock"; then
    receipt_transaction "$sha" "$record" "$tree"
    receipt_lock_drop "$lock"
  else
    # A run that could not take the lock does NOT write. It still asks origin,
    # because the run that DID hold the lock has most likely just delivered the
    # receipt -- in which case there is nothing to report and confirm_origin
    # clears this miss.
    RECEIPT_MISS="another converge run held the receipt lock for $BRANCH, so this run wrote none"
    RECEIPT_FIX="let the other run finish, then re-run: kipi converge --issue $ISSUE"
  fi
  receipt_confirm_origin "$tree" "$sha" "$record" "$pr"
  return 0
}

# receipt_transaction <sha> <verdict-record> <tree>
# The guarded body: read the ledger, decide, append, commit, push. Runs under the
# receipt lock and never decides its own success -- receipt_confirm_origin does
# that, from the remote. Its RECEIPT_MISS/RECEIPT_FIX lines are the local REASON
# a receipt may be missing, kept because they are more specific than "origin has
# none"; the confirm step clears them when origin proves them wrong.
receipt_transaction() {
  local sha="$1" record="$2" tree="$3" ledger head note rc backup had=0 ahead gained receipted=0
  ledger="$tree/.prd-os/receipts.jsonl"
  head="$(git -C "$tree" rev-parse HEAD 2>/dev/null)"

  backup="$(mktemp)"
  [ -f "$ledger" ] && { had=1; cp "$ledger" "$backup" 2>/dev/null || true; }
  note="$(receipt_append "$ledger" "$ISSUE" "$sha" "$record" "$head")"; rc=$?
  [ -n "$note" ] && say "receipt: $note"

  # 3 is "already receipted" -- a receipt EXISTS, so it is not a miss; the push
  # guard below still owns whether origin carries it. 4 and 5 wrote nothing, and
  # they are not the same miss: 4 is a filesystem the tree cannot write, 5 is a
  # tree parked on the wrong commit. Handing both the same fix sends the operator
  # to `git status` on a tree whose problem is where it is standing.
  # A LINE IN THE FILE IS NOT A DELIVERED RECEIPT (round 2, finding 1 -- major).
  # 3 means the ledger FILE already carries this receipt. That used to be read as
  # "done", which is true only when the line is also COMMITTED. A run killed
  # between the append and the commit leaves it uncommitted, and every retry then
  # dedup'd against it, skipped the commit, found nothing to push, and reported
  # success -- a permanent dead end that got louder the more it was retried.
  #
  # An uncommitted line is not a reason to stop, it is the work this run should
  # finish: hand it to the commit path below by treating it as a fresh append.
  # The rollback there restores the same content it started from, so a failing
  # commit is no worse off than before.
  if [ "$rc" = "3" ]; then
    if ! git -C "$tree" diff --quiet -- .prd-os/receipts.jsonl 2>/dev/null \
       || ! git -C "$tree" diff --cached --quiet -- .prd-os/receipts.jsonl 2>/dev/null; then
      say "receipt: the ledger already carries this receipt but it was never committed (a run that died mid-transaction). Finishing it now rather than dedup'ing against a line origin has never seen."
      rc=0
    else
      receipted=1
    fi
  fi
  if [ "$rc" = "4" ]; then
    RECEIPT_MISS="the ledger write was refused ($note)"
    RECEIPT_FIX="git -C $tree status, then write a receipt for $ISSUE at $sha into .prd-os/receipts.jsonl and push it"
  fi
  if [ "$rc" = "5" ]; then
    RECEIPT_MISS="$note, and converge pushed nothing from that tree"
    RECEIPT_FIX="git -C $tree log --oneline -3 to see what it is standing on, put it back on $sha, then re-run: kipi converge --issue $ISSUE"
  fi

  if [ "$rc" = "0" ]; then
    # $ISSUE in the message is what clears the commit-msg linear-issue-ref-check.
    # The commit itself goes through receipt_commit, which owns the identity
    # question -- see the scar above it.
    if git -C "$tree" add -- .prd-os/receipts.jsonl 2>>"$LOG" \
       && receipt_commit "$tree" \
            "chore(receipt): prd-os receipt for $ISSUE at $(printf '%.12s' "$sha")"; then
      say "receipt: committed onto $BRANCH in $tree"
      receipted=1
    else
      # Roll the line back. Leaving an uncommitted receipt in the tree would make
      # every later run dedup against it and skip, so the PR would carry nothing
      # while the ledger claimed it did.
      git -C "$tree" reset -q -- .prd-os/receipts.jsonl 2>/dev/null || true
      if [ "$had" = "1" ]; then cp "$backup" "$ledger" 2>/dev/null || true
      else rm -f "$ledger" 2>/dev/null || true; fi
      say "receipt: the commit was REFUSED in $tree (see $LOG) -- rolled the ledger line back rather than leave an uncommitted receipt. PR #23's gate will refuse this PR until one lands."
      RECEIPT_MISS="the receipt commit was REFUSED in $tree (see $LOG); the ledger line was rolled back"
      # A REMEDY THAT CANNOT WORK BURNS THE ONE HUMAN WHO READS IT (round 2,
      # finding 3 -- minor). This said `git commit -- .prd-os/receipts.jsonl`,
      # but the rollback two lines up already removed that line, so the operator's
      # copy-paste died with `nothing to commit` and told them the page was wrong
      # rather than the commit. There is nothing staged to rescue by hand: the
      # only thing that re-creates the line is another converge run, so send them
      # to the cause first and then to that.
      RECEIPT_FIX="read $LOG for why the commit was refused and fix that (the rolled-back line is gone, so there is nothing to commit by hand), then re-run: kipi converge --issue $ISSUE"
    fi
  fi
  rm -f "$backup" 2>/dev/null || true

  # CI reads the PUSHED head. A receipt sitting in a worktree clears nothing, so
  # the push is part of the write, not a follow-up. Guarded on being ahead so a
  # re-run on an already-pushed head makes no network call at all -- and so a
  # push that failed on an earlier run is retried on the next one.
  #
  # AN ERROR IS NOT A ZERO (PR #42 review, finding 3). This read was
  # `rev-list --count ... 2>/dev/null || echo 0`, which answered "nothing to
  # push" for a clone with no refs/remotes/origin/<branch> -- a worktree cut
  # before its first fetch of that branch. The committed receipt then never left
  # the machine, silently, and every re-run repeated the same skip, so the retry
  # the comment above promises could never happen on that tree. Unknown is not
  # zero: when rev-list cannot answer, PUSH and let git decide. `Everything
  # up-to-date` is a cheap no-op; a receipt that never reaches origin is a PR
  # `validate` refuses forever.
  # THE PUSH IS GATED ON WHAT THE WRITER DECIDED (PR #42 review round 2, finding
  # 1 -- major). It was conditioned only on `ahead`, so the writer's own refusal
  # -- exit 5, "the tree is not at the reviewed sha, no receipt written" -- fell
  # straight THROUGH into the push and delivered whatever that worktree was
  # carrying to origin/$BRANCH, with auto-merge armed on the PR. Source no
  # reviewer read, pushed by the guard that exists to stop exactly that. And the
  # line below it announced "origin now carries it" two lines after the writer
  # said it had written nothing (finding 2, same repro).
  #
  # converge's push has ONE job: put a receipt on the head CI reads. No receipt,
  # no push -- and the line that reports a push can then only ever run on a run
  # that has one, so it cannot lie.
  #
  # This buys no silence. Every path that leaves receipted=0 has already set
  # RECEIPT_MISS above, so the page still wakes a human; what stops is the WRITE,
  # not the report.
  if [ "$receipted" != "1" ]; then
    say "receipt: not pushing $BRANCH -- no receipt was written this run (see above), and converge pushes only receipts."
    return 0
  fi

  ahead="$(git -C "$tree" rev-list --count "origin/$BRANCH..HEAD" 2>>"$LOG")" || ahead=""
  if [ -z "$ahead" ]; then
    say "receipt: git could not tell whether origin/$BRANCH is behind this tree (no tracking ref for it in $tree). Pushing anyway rather than reading that as nothing to push."
  fi
  [ "$ahead" = "0" ] && return 0

  # ...AND ON WHAT THE PUSH WOULD ADD. See receipt_only_ahead: holding a receipt
  # licenses pushing THE RECEIPT, never whatever else is parked in the tree.
  if ! receipt_only_ahead "$tree" "$sha"; then
    gained="$(git -C "$tree" diff --name-only "$sha" HEAD 2>/dev/null | tr '\n' ' ')"
    say "receipt: NOT pushing $BRANCH. Beyond the reviewed head $sha this tree carries ${gained:-commits off that line of history}, which no review has read, and this PR can auto-merge. The receipt stays local."
    RECEIPT_MISS="a receipt for the head sits in $tree, but beyond the reviewed head that tree also carries ${gained:-a different line of history}, so converge would not push it"
    RECEIPT_FIX="git -C $tree log --stat $sha..HEAD to see what is in there, then push the receipt commit alone: git -C $tree push origin <receipt-sha>:refs/heads/$BRANCH"
    return 0
  fi

  # BEFORE the branch moves, never after. See approval_carry.
  approval_carry "$tree" "$sha"

  if git -C "$tree" push -q origin "HEAD:refs/heads/$BRANCH" 2>>"$LOG"; then
    say "receipt: pushed -- origin/$BRANCH now carries it, so validate reads it"
  else
    say "receipt: the push to origin/$BRANCH FAILED (see $LOG). CI reads the pushed head, so the receipt reaches nothing. By hand: git -C $tree push origin $BRANCH"
    RECEIPT_MISS="the receipt is committed in $tree but the push to origin/$BRANCH FAILED (see $LOG), and CI reads the pushed head"
    RECEIPT_FIX="git -C $tree push origin $BRANCH"
  fi
  return 0
}

# IS THE TEST THAT REFUSED THIS COMMIT RED ON CLEAN MAIN (ASK-7908)? A finished build is
# refused by a test its change could not touch, charged, and built again. base_red.py runs
# that test on a clean tree and holds the ticket until it is green. The refusal file is this
# round's: it is removed before the worker runs. Sets BASE_RED to the line of a yes, ""
# otherwise. One page per red test, not one per ticket it refuses. Its words "red on main"
# are alert-to-linear.py's budget exemption: over the queue line any other wording is
# digested and nobody reads it.
base_red_check() {
  BASE_RED=""
  [ -s "$STATE_DIR/refusals/$ISSUE.out" ] || return 0
  local rc=0 line
  line="$(python3 "$SCRIPT_DIR/base_red.py" refusal --issue "$ISSUE" --repo "$TARGET_REPO" \
    --refusal "$STATE_DIR/refusals/$ISSUE.out" 2>>"$LOG")" || rc=$?
  say "${line:-$ISSUE: base check: base_red.py exited $rc with no line; charged as before}"
  case "$rc" in 0|10) BASE_RED="$line" ;; esac
  [ "$rc" != "10" ] || bash "$NOTIFY" "red on main, every commit that runs it is refused: ${line#base-red: }" 2>/dev/null || true
}

# A KEPT TREE WITH NO COMMIT OF ITS OWN STARTS FROM TODAY'S MAIN (ASK-7814). The worker cuts
# a tree once and reuses it. 2026-12-22: a refused chief ticket was built again in a tree 6
# commits behind, after main got the fix for the very test that had refused it. Only when
# the branch was never pushed and HEAD is already in main, so nothing can be lost. --ff-only
# refuses, and the tree stays as it was, when an uncommitted file is in the way.
catch_up_tree() {
  local tree def before
  tree="$STATE_DIR/worktrees/$(printf '%s' "$ISSUE" | tr 'A-Z' 'a-z')"
  [ -f "$tree/.git" ] || return 0
  git -C "$tree" rev-parse -q --verify "refs/remotes/origin/$BRANCH" >/dev/null 2>&1 && return 0
  def="$(git -C "$tree" symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null)" || def="origin/main"
  git -C "$tree" fetch -q origin "${def#origin/}" 2>>"$LOG" || { say "tree not caught up: fetch failed in $tree"; return 0; }
  before="$(git -C "$tree" rev-parse --short HEAD 2>/dev/null)"
  git -C "$tree" merge-base --is-ancestor HEAD "$def" 2>/dev/null || return 0
  if ! git -C "$tree" -c core.hooksPath=/dev/null merge -q --ff-only "$def" >>"$LOG" 2>&1; then
    say "tree not caught up: $tree stays at $before, an uncommitted file is in the way of $def"; return 0
  fi
  [ "$before" = "$(git -C "$tree" rev-parse --short HEAD)" ] \
    || say "tree caught up: $tree had no commit of its own, moved $before to $def"
}
catch_up_tree

# Stamped once, before round 1, so "a PR this run opened" has one meaning in
# every round (ASK-4112, merged_pr_for_branch_since).
RUN_START="$(TS)"
LAST_VERDICT=""; LAST_SHA=""; ROUND=0
while [ "$ROUND" -lt "$MAX_ROUNDS" ]; do
  ROUND=$((ROUND + 1))
  say "round $ROUND/$MAX_ROUNDS dispatching Sana"

  # One full round: work phase, then the adversarial review, both bounded inside
  # the worker. A nonzero rc is the worker's own failure handling (it already
  # bumped attempts and pinged); the verdict check below decides what to do.
  # READ THE COUNTER FIRST so the exit-7 branch below can tell "the worker
  # recorded this failure" from "nobody did" (ASK-833).
  ATT_BEFORE="$(attempt_count "$ISSUE")"
  # CLEAR THE REFUSAL MARKER FIRST so only THIS round's worker can set it. A
  # marker left behind by an earlier round (converge killed between the worker
  # setting it and the exit-7 branch reading it) would otherwise suppress a real
  # failure's attempt forever, which is the bug this file is fixing, inverted.
  # Best-effort on purpose: the safety-critical write is the bump below, and an
  # unwritable ledger is caught there with exit 8 rather than twice.
  python3 "$LEDGER" "$ATTEMPTS" clear-flag "$ISSUE" refused_no_pr >>"$LOG" 2>&1 \
    || say "note: could not clear the stale refusal marker for $ISSUE; see $LOG"
  rm -f "$STATE_DIR/refusals/$ISSUE.out" 2>/dev/null || true
  # SAME CLEAR FOR THE ENVIRONMENTAL HALT (ASK-873), and for the same reason: a
  # marker left by an earlier round would suppress a REAL failure's attempt
  # forever, which is the retry-forever bug this file closes, inverted.
  python3 "$LEDGER" "$ATTEMPTS" clear-flag "$ISSUE" env_halt >>"$LOG" 2>&1 \
    || say "note: could not clear the stale env-halt marker for $ISSUE; see $LOG"
  # SAME CLEAR FOR THE VERIFIED NO-OP (ASK-7448): a stale mark would exit 0 on a
  # later round that really failed.
  python3 "$LEDGER" "$ATTEMPTS" clear-flag "$ISSUE" already_done_no_pr >>"$LOG" 2>&1 \
    || say "note: could not clear the stale already-done marker for $ISSUE; see $LOG"
  $WORKER_CMD --apply --limit 1 --issue "$ISSUE" >>"$LOG" 2>&1
  WRC=$?

  # A BRAKED ROUND IS NOT A FAILED ONE (ASK-2010; claude review of PR #472,
  # major 1). rc=3 is the usage breaker holding this bot: the worker exited
  # before the fetch, the claim and the worktree, so the round did NO work and
  # that is deliberate. WRC was read here and spent on two message strings, so a
  # braked round fell through to the no-PR branch below -- it charged the issue
  # an attempt and paged "Sana could not open a PR", blaming the agent for work
  # the fleet's own budget refused. Three of those mark a healthy issue STUCK.
  #
  # Same reasoning as the env_halt branch just below, and deliberately a
  # different code: an exhausted account is the machine being unavailable (9),
  # an over-share is a budget the fleet chose to enforce (3). The worker,
  # control.py and this driver all answer 3 for a pause, so no caller has to
  # parse a message to tell a brake from a break.
  #
  # NO PAGE: the breaker files its own single Linear ticket on the way into the
  # pause and stays quiet while it holds. A second page from here would be one
  # ticket per round for a condition that is already on the board.
  if [ "$WRC" -eq 3 ]; then
    say "$ISSUE was NOT ATTEMPTED: the usage breaker is holding this bot, so the round did no work by design. No attempt is charged and nobody is paged (the breaker files its own ticket); the issue stays retryable and the brake grants a trial run 24h in."
    exit 3
  fi

  # AN UNATTEMPTED ISSUE IS NOT A FAILED ONE (ASK-873). The worker halts and
  # charges nothing when the RUNNER is unavailable -- an exhausted account is
  # a property of the machine, identical for every issue. Without this read,
  # the driver charges the attempt the worker deliberately withheld, and the
  # fix that stopped 11 healthy issues going TERMINAL holds in the worker
  # while leaking straight back in from here.
  # READ BEFORE ANYTHING LOOKS AT THE PR (PR #421 round 15, major). It used to
  # sit inside the no-PR branch only, so a halt on an issue that already had an
  # open PR (a rework round) went on to the verdict logic and paged exit 7 or 5
  # every tick, blaming the review or the agent. The mark is this round's alone:
  # it was cleared just above, before the worker ran.
  ENV_HALT_MARK="$(python3 "$LEDGER" "$ATTEMPTS" get "$ISSUE" env_halt "" 2>/dev/null || echo "")"
  if [ -n "$ENV_HALT_MARK" ] && [ "$ENV_HALT_MARK" != "None" ]; then
    # The third ticket one refusal hits inside an hour lands here (ASK-7806). If main is
    # what is red, the ticket is held too, or it is the next pick once the halt ends.
    base_red_check
    say "$ISSUE was NOT ATTEMPTED: the runner itself was unavailable (none answered, or another review holds the review tree), which is a condition of the machine and not of this issue. No attempt is charged; it stays retryable and will be picked up once the runner is back."
    # NO PAGE FOR A MACHINE OUTAGE (PR #421 round 1, major). The worker already
    # paged once for the outage, under its shared claim; the exit-7 below filed
    # one "Sana could not open a PR" ticket per issue per tick for the same dead
    # account, blaming the agent. Exit 9, the worker's own infra code, with no
    # notify: nothing is charged or ticketed.
    exit 9
  fi

  PR="$(pr_for_branch)" || { say_unread_pr; exit 9; }
  if [ -z "$PR" ]; then
    # A MERGED PR IS THE WORK LANDING, NOT A MISSING PR (ASK-4112). Read before
    # the attempt logic below, because that logic charges the ledger and pages.
    # Charging here is what turned 7 landed runs into failures in one week.
    # No page: nothing is left for anyone to do, and GitHub's merge already
    # closed the ticket through Linear's integration.
    MERGED_ROW="$(merged_pr_for_branch_since "$RUN_START")" || { say_unread_pr; exit 9; }
    if [ -n "$MERGED_ROW" ]; then
      MERGED_PR="$(printf '%s' "$MERGED_ROW" | cut -f1)"
      MERGED_AT="$(printf '%s' "$MERGED_ROW" | cut -f2)"
      say "DONE exit-0: PR #$MERGED_PR on $BRANCH already MERGED at $MERGED_AT, opened by this run (started $RUN_START). Round $ROUND, worker rc=$WRC. No attempt charged and no page: the work landed."
      exit 0
    fi
    # CHARGE THE ATTEMPT ONLY IF THE WORKER DID NOT (ASK-833). Comparing the
    # counter across the run is what makes this idempotent: the worker's own
    # "exited 0 but opened no PR" bump already moved it, and charging a second
    # one for the same round would mark a retryable issue stuck after two
    # failures instead of three -- the same starvation bug pointed the other way.
    # A refusal is NOT counted here for the same reason the worker does not count
    # it: a correctly-refused issue is labelled and left, never marked stuck.
    ATT_AFTER="$(attempt_count "$ISSUE")"
    # A VERIFIED NO-OP IS DONE, NOT AN ERROR (ASK-7448). ASK-7377 hit this branch
    # 3 times on 2026-12-19 for a correct "nothing to change" and was charged and
    # paged each time. The worker already moved the issue to Done with evidence.
    DONE_MARK="$(python3 "$LEDGER" "$ATTEMPTS" get "$ISSUE" already_done_no_pr "" 2>/dev/null || echo "")"
    if [ -n "$DONE_MARK" ] && [ "$DONE_MARK" != "None" ]; then
      say "DONE exit-0: $ISSUE verified already done by the worker (no diff, no PR); it moved the issue to Done with the evidence. No attempt charged and no page."
      exit 0
    fi
    # A BASE-RED HOLD IS NOT A FAILED ATTEMPT, EVEN ON A LATER DISPATCH (ASK-7908).
    # Step 0 skips a held ticket before the worker can write this round's refusal file,
    # so the no-PR branch below would see no reason and charge the hold as a worker
    # defect. base_red.py's ledger is the one place that still names the hold. Read it
    # only when this round left no refusal: a fresh refusal is judged by base_red_check.
    HELD_MARK=""
    if [ ! -s "$STATE_DIR/refusals/$ISSUE.out" ]; then
      HELD_MARK="$(python3 "$SCRIPT_DIR/base_red.py" held --issue "$ISSUE" 2>>"$LOG")" || HELD_MARK=""
    fi
    # A REFUSAL IS A CORRECT TERMINAL OUTCOME, NOT A FAILED ATTEMPT (PR #192
    # review round 2, major). An unchanged counter cannot on its own tell "the
    # worker refused this spec" from "the worker was interrupted": both leave no
    # PR and touch nothing. Charging the first would let three CORRECT refusals
    # reach the 3-attempt cap and falsely mark the issue stuck -- the founder-queue
    # routing ASK-275 removed, re-entering from the driver instead of the worker.
    # The worker now records the refusal in the shared ledger; this reads it.
    REFUSED_MARK="$(python3 "$LEDGER" "$ATTEMPTS" get "$ISSUE" refused_no_pr "" 2>/dev/null || echo "")"
    if [ -n "$HELD_MARK" ]; then
      say "$ISSUE is HELD by base_red.py from an earlier refusal, so step 0 skipped the worker this round: no attempt is charged and nobody is paged. The ticket stays held until its red test is green."
    elif [ -n "$REFUSED_MARK" ] && [ "$REFUSED_MARK" != "None" ]; then
      say "$ISSUE was REFUSED by the worker and left no PR. A refusal is a correct terminal outcome, so it costs no attempt; the issue is held at its refusal label, not marked stuck."
    elif [ "$ATT_AFTER" = "$ATT_BEFORE" ]; then
      # A FAILED BUMP IS NOT A DETAIL TO SWALLOW (PR #192 review, major).
      # The first cut ended this call in `|| true`. That converts an unwritable
      # ledger into a silent success, the counter stays put, and the retry-forever
      # bug this whole change closes comes straight back -- now with a fix in
      # place that reads as working. Reproduced by the reviewer against a ledger
      # path that cannot be written: before=0 after=0 final=0, branch reported
      # success. An attempt that was not PERSISTED did not happen, so the run
      # says so and stops on its own exit code rather than blending into the
      # ordinary no-PR case that the dispatcher expects to see repeatedly.
      BUMP_RC=0
      python3 "$LEDGER" "$ATTEMPTS" bump-attempt "$ISSUE" \
           "converge stopped at exit-7: no PR on $BRANCH after round $ROUND (worker rc=$WRC, recorded nothing itself)" \
           >>"$LOG" 2>&1 || BUMP_RC=$?
      if [ "$BUMP_RC" -ne 0 ]; then
        # Exit 5 is a test aiming at the live ledger (ASK-4052), not an unwritable
        # file, so the page names that cause (PR #669 review round 2, same class).
        if [ "$BUMP_RC" -eq 5 ]; then _why="refused: this run is under a test and $ATTEMPTS is the live ledger; set KIPI_STATE_DIR in the test"
        else _why="attempts ledger unwritable"; fi
        say "STOP exit-8: could not record the attempt in $ATTEMPTS ($_why). The 3-attempt cap keys on that file, so it cannot trip while the write fails and this issue would retry forever. Fix the ledger before re-dispatching; see $LOG"
        bash "$NOTIFY" "converge $ISSUE: $_why -- the retry cap is not enforceable until it is fixed" 2>/dev/null || true
        exit 8
      fi
    fi
    # A STOP NAMES ITS REASON AND WHAT ACTS ON IT (ASK-7748). This line used to
    # end "Sana could not open one" for every cause, so 15 of 50 runs on
    # 2026-12-21 stopped here with nothing to act on and the same tickets stopped
    # again. The worker's bump writes the ledger `why`; it is this round's only
    # when the counter moved, otherwise converge's own bump above wrote it.
    NO_PR_WHY="$(python3 "$LEDGER" "$ATTEMPTS" get "$ISSUE" why "" 2>/dev/null || echo "")"
    [ "$NO_PR_WHY" = "None" ] && NO_PR_WHY=""
    if [ -n "$HELD_MARK" ]; then
      NO_PR_WHY="$HELD_MARK"
    elif [ -n "$REFUSED_MARK" ] && [ "$REFUSED_MARK" != "None" ]; then
      # A refusal charges nothing, so the ledger why is an older round's.
      NO_PR_WHY="refused by the worker: the spec is not executable as written"
    else
      # converge's own bump above says the worker recorded nothing this round.
      case "$NO_PR_WHY" in *"recorded nothing itself"*) NO_PR_WHY="" ;; esac
    fi
    base_red_check
    if [ -n "$BASE_RED" ] || [ -n "$HELD_MARK" ]; then
      NO_PR_WHY="${BASE_RED:-$HELD_MARK}"
      python3 "$LEDGER" "$ATTEMPTS" refund-attempt "$ISSUE" "$ATT_BEFORE" >>"$LOG" 2>&1 \
        || say "WARN: $ISSUE: could not give the attempt back; see $LOG"
    fi
    NO_PR_ROUTE="$(no_pr_route "$NO_PR_WHY")"
    NO_PR_CLASS="${NO_PR_ROUTE%%$'\t'*}"
    say "STOP exit-7: no PR on $BRANCH after round $ROUND (worker rc=$WRC). Reason [$NO_PR_CLASS]: ${NO_PR_WHY:-none recorded}. Next: ${NO_PR_ROUTE#*$'\t'}; see $LOG"
    # The old prefix stays: linear-alert-triage.py closes this page by its shape
    # once the subject ends, and terminal-states.json keys this exit on it
    # (PR #1340 CI). The class and reason ride after it. Not for base-red:
    # base_red_check paged once, naming the test; the ticket is not stuck.
    [ "$NO_PR_CLASS" = "base-red" ] || bash "$NOTIFY" "converge $ISSUE: stopped, no PR after round $ROUND [$NO_PR_CLASS] ${NO_PR_WHY:-none recorded}" 2>/dev/null || true
    exit 7
  fi

  VERDICT="$(verdict_from_record "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$PR")")"
  SHA="$(pr_head_sha "$PR")"
  REVIEWED_SHA="$(head_sha_from_record "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$PR")")"

  # ARGUMENT 2 IS THE MERGE STATE, and this driver still does not read it: ASK-212
  # scoped mergeability to the worker, which runs first inside every round here.
  # "" is byte-identical to the one-argument form this call used before, so the
  # merge half of the gate behaves exactly as it did.
  #
  # ARGUMENTS 3 AND 4 ARM ASK-216 (ASK-219, sp-a27722e7). That drift exit shipped
  # with NO caller passing them -- this call site was the one-argument form named
  # in its own comment -- so exit 40 could never fire. Observed live 2026-07-28:
  # an approval recorded at bf641ad and a head of c063c3d converged in three
  # seconds as "waiting on founder merge only". The reviewed sha comes from the
  # record the reviewer wrote; the current head is the ONE `gh pr view` read on
  # the line above, reused rather than read a second time.
  #
  # The gate's NOTE goes through `say` so it lands in the run log with everything
  # else. Swallowing it would silently grandfather the blind spot it announces.
  GATE_NOTE="$(rework_gate "$VERDICT" "" "$REVIEWED_SHA" "$SHA")"; GATE=$?
  [ -n "$GATE_NOTE" ] && say "$GATE_NOTE"
  if [ "$GATE" = "10" ]; then
    # NOBODY IS WAITING (ASK-222; PR #33 review, finding 2, one layer out from
    # where it was filed). This line and the page under it are the SECOND reporter
    # of the same state the worker's closing line reports -- and this is the half
    # that Slacks, so it is the one an operator actually reads at 3am. Both said
    # "waiting on founder merge only" / "ready to merge", true only while nothing
    # armed auto-merge. The worker runs first inside every round here and arms
    # every PR it touches, so the merge is the platform's job now.
    #
    # It still does NOT re-probe `gh pr view --json autoMergeRequest`: that would
    # be a second reader of the arm state with its own semantics, drifting from
    # the worker's. But the alternative to a second reader is NOT an assertion,
    # which is what this was -- the comment here used to justify the claim with
    # "the worker arms every PR it touches", and the worker's gate skipped this
    # exact population 400 lines above its arm, so the sentence was false for
    # every PR that reached this line (PR #33 review round 3, finding 1 -- major).
    # It reads the record the ONE reader publishes. Three states, three sentences.
    #
    # An empty record means nothing recorded an arm for this PR -- the worker
    # declined the issue this round, or never got that far -- so this claims
    # nothing and hands over the command instead.
    # THE RECEIPT, before the terminal report (ASK-218). Gate 10 is the only
    # place it may be written, but gate 10 is NOT by itself the proof: it is
    # reached from three states and only one of them has a terminal approving
    # verdict pinned to the sha that IS the head. This comment used to assert the
    # one and the code trusted it (PR #42 review round 3, finding 1 -- major), so
    # the reviewed sha is now PASSED and the writer refuses without it. The other
    # two states -- an unreadable current head, and no head recorded at all --
    # both reach the writer and both must leave without a receipt.
    #
    # It runs before the auto-merge report because auto-merge lands the PR the
    # moment `validate` goes green, and `validate` is the job that reads this
    # receipt.
    receipt_ensure "$SHA" "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$PR")" "$REVIEWED_SHA" "$PR"

    # ASK-4947: an approved PR can carry an order that an earlier PR left in-progress. Close it
    # here, between the review receipt and the arm, because this is the one caller that has both
    # the approval and the branch. A refusal leaves the order open and the PR unarmed.
    ORDER_CLOSE_HELD=0
    ORDER_CLOSE_ERR=""
    ORDER_CLOSE_BUSY=0
    ORDER_TREE="$(receipt_tree "$BRANCH")"
    order_close_for_issue "$PR" "$ORDER_TREE"

    AMREC="$REVIEWS_DIR/$(artifact_key "$TARGET_SLUG" "$PR").automerge"
    AUTOMERGE="$(automerge_from_record "$AMREC")"
    # APPROVED AND NOT RECORDED ARMED: ARM IT, DO NOT PAGE THE COMMAND (ASK-310).
    # This branch used to page "Needs a human: gh pr merge --auto --squash N" --
    # live on ASK-143 PR #2, 2026-08-15 -- while holding every fact that command
    # needs. The loop is the actor on a merge, never the founder. Arming is safe
    # because GitHub, not this script, merges: branch protection holds the PR
    # until `validate` and `kipi/reviewer-approved` are both green, and
    # enforce_admins=true means the arming token cannot skip them.
    #
    # Same call as the worker (automerge_arm in pr-verdict-lib.sh), so there is
    # one arm with one semantics. An ARMED record is still trusted without a
    # probe: re-reading a state the one reader published is the second-reader
    # defect the record exists to close. Only a record that is NOT armed, or
    # absent, reaches gh, and the result is written back through the same
    # record_automerge so the next reader sees what this run did.
    ARM_ERR=""
    if [ "$ORDER_CLOSE_BUSY" = "1" ]; then
      # Another converge run owns the close and the arm that follows it. Touching either here
      # would let this run disarm the arm the holder is about to set.
      AUTOMERGE="order-close-busy"
    elif [ "$AUTOMERGE" != "armed" ] || [ "$ORDER_CLOSE_HELD" = "1" ]; then
      automerge_arm "$PR" "$TARGET_REPO" "$LOG"
      AUTOMERGE="$AUTOMERGE_ARM_STATE"; ARM_ERR="$AUTOMERGE_ARM_ERR"
      record_automerge "$AMREC" "$AUTOMERGE"
      [ "$AUTOMERGE_ARM_NEW" = "1" ] && say "auto-merge armed on PR #$PR by converge (the worker's record did not say armed)"
    fi
    # A CLOSE THAT DID NOT LAND MUST NOT LEAVE AN ARM BEHIND. The gate may have seen the
    # closed file in the local tree even when the push failed, so take the arm off explicitly.
    # THE DISARM RESULT IS THE REPORT (PR #1750 review, finding 4). The old code overwrote the
    # state with held-order-close and the error with the close error, so GitHub kept the arm
    # while the page said it had none. Write the actual arm state back to the record too.
    if [ "$ORDER_CLOSE_BUSY" != "1" ] && [ "$ORDER_CLOSE_HELD" = "1" ]; then
      automerge_disarm "$PR" "$TARGET_REPO" "$LOG"
      if [ "$AUTOMERGE_DISARM_STATE" = "disarmed" ]; then
        AUTOMERGE="held-order-close"
        ARM_ERR="$ORDER_CLOSE_ERR"
        record_automerge "$AMREC" "unarmed"
      elif [ "$AUTOMERGE_DISARM_STATE" = "armed" ]; then
        AUTOMERGE="held-order-close-armed"
        ARM_ERR="$ORDER_CLOSE_ERR; auto-merge is STILL ARMED because the disarm failed: ${AUTOMERGE_DISARM_ERR:-gh printed no reason}"
        record_automerge "$AMREC" "armed"
      else
        AUTOMERGE="held-order-close-unconfirmed"
        ARM_ERR="$ORDER_CLOSE_ERR; auto-merge could not be confirmed off: ${AUTOMERGE_DISARM_ERR:-gh printed no reason}"
        record_automerge "$AMREC" "unknown"
      fi
    fi
    # A SPEC HOLD IS NOT A gh REFUSAL (PR #816 review, finding 5): gh never ran,
    # spec-merge-gate.py did. Saying "refused by gh" sends a reader to gh.
    if [ "$AUTOMERGE" = "unarmed" ] && [ "${AUTOMERGE_ARM_HELD:-}" = "1" ]; then
      AUTOMERGE="held"
      # A DRAFT HOLD IS NOT THE SPEC HOLD (ASK-7137). Both leave the PR unarmed with
      # HELD=1, and the held branch below names the spec gate and pr-owner.py's spec
      # re-ask. On PR #544 that wording would send a reader to a gate that never ran.
      [ "${AUTOMERGE_ARM_DRAFT:-}" = "1" ] && AUTOMERGE="held-draft"
    fi
    case "$AUTOMERGE" in
      order-close-busy)
        MERGE_LOG="Another converge run holds this order's close lock; this run did not touch auto-merge: $ORDER_CLOSE_ERR"
        MERGE_PAGE="PR #$PR approved, but another converge run holds the order close: $ORDER_CLOSE_ERR" ;;
      held-order-close-armed)
        MERGE_LOG="The order close did not land and auto-merge is STILL ARMED: $ARM_ERR"
        MERGE_PAGE="PR #$PR approved but its ticket's order close did not land, and auto-merge is STILL ARMED: $ARM_ERR" ;;
      held-order-close-unconfirmed)
        MERGE_LOG="The order close did not land and auto-merge could not be confirmed off: $ARM_ERR"
        MERGE_PAGE="PR #$PR approved but its ticket's order close did not land, and auto-merge could not be confirmed off: $ARM_ERR" ;;
      held-order-close)
        MERGE_LOG="The order close did not land, so the PR is not armed: $ARM_ERR"
        MERGE_PAGE="PR #$PR approved but its ticket's order is still open, so auto-merge was not armed: $ARM_ERR" ;;
      held-draft)
        MERGE_LOG="Not armed because the PR is a draft: $ARM_ERR GitHub does not auto-merge a draft; marking it ready for review arms it, and pr-owner.py's hourly pass does that arming once it is ready."
        MERGE_PAGE="PR #$PR approved but it is still a draft, so auto-merge was not armed. Mark it ready for review and pr-owner.py's hourly pass arms it" ;;
      held)
        MERGE_LOG="Held by the spec gate, not armed: $ARM_ERR pr-owner.py's hourly pass re-asks the gate once the PR is past its own young/wait windows, and arms it when the spec reads closed."
        MERGE_PAGE="PR #$PR approved but held by the spec gate: $ARM_ERR pr-owner.py's hourly pass arms it once the spec reads closed and the PR is past its wait windows" ;;
      armed)
        MERGE_LOG="Auto-merge is armed -- GitHub merges it once every required check is green."
        MERGE_PAGE="PR #$PR approved and auto-merge armed -- GitHub lands it, no human merge needed" ;;
      unarmed)
        # A REFUSAL is the page, in gh's own words. Never a human and a command:
        # the command is what was just refused.
        MERGE_LOG="converge tried to arm auto-merge and gh refused: ${ARM_ERR:-gh printed no reason}. It sits green until that refusal is cleared."
        MERGE_PAGE="PR #$PR approved but arming auto-merge was refused by gh: ${ARM_ERR:-gh printed no reason}" ;;
      *)
        MERGE_LOG="converge tried to arm auto-merge and gh answered neither the arm nor the state: ${ARM_ERR:-gh printed no reason}"
        MERGE_PAGE="PR #$PR approved but gh could neither arm auto-merge nor read its state: ${ARM_ERR:-gh printed no reason}" ;;
    esac
    # ARMED OR NOT, A HEAD NO RECEIPT COVERS DOES NOT LAND. pr-receipt-gate.py is
    # a blocking step in `validate`, the single required context on main, so it
    # fails the very check auto-merge waits on. The armed sentence is REPLACED
    # rather than extended: "no human merge needed" followed by "needs a human"
    # is a page an operator learns to skim. The other two carry gh's own refusal
    # (ASK-310: never a merge command, since that is what was refused), so those
    # are extended -- both facts are true at once there and dropping either
    # loses an action.
    #
    # AND IT REPORTS THE STATE, NOT A VERDICT IT NEVER READ (PR #42 review round
    # 2, finding 1, second half). This said "validate refuses it, so GitHub will
    # NOT land it". converge cannot know that: pr-receipt-gate.py rides on PR #23
    # and THIS change merges first, so on the day it ships the opposite happens --
    # armed plus green means GitHub lands a head no receipt covers. A page that
    # names the wrong failure is how an operator learns to skim the right ones.
    # The fact converge does own is the receipt, and it is the same call to
    # action either way.
    if [ -n "$RECEIPT_MISS" ]; then
      MERGE_LOG="$MERGE_LOG -- BUT no prd-os receipt covers the head: $RECEIPT_MISS. Nothing proves it was reviewed. By hand: $RECEIPT_FIX"
      case "$AUTOMERGE" in
        armed) MERGE_PAGE="PR #$PR approved and auto-merge armed, but NO prd-os receipt covers the head ($RECEIPT_MISS). Nothing proves it was reviewed: if the receipt gate in validate is live this sits red, and if it is not GitHub lands it anyway. Fix: $RECEIPT_FIX (the page files an alert ticket that linear-alert-triage.py (com.kipi.linear-alert-triage, 02:30) promotes or holds)" ;;
        *)     MERGE_PAGE="$MERGE_PAGE. AND no prd-os receipt covers the head ($RECEIPT_MISS), so nothing proves it was reviewed: $RECEIPT_FIX" ;;
      esac
    fi
    # A RECEIPT WITH NO CARRIED APPROVAL IS A RED HEAD (codex, PR #376 round 2,
    # finding 3). approval_carry never fails the run, so without this the armed
    # sentence above still said "no human merge needed" over a head whose
    # required context is absent. Only when the receipt itself landed: a receipt
    # miss already replaced the sentence and names the bigger problem.
    if [ -z "$RECEIPT_MISS" ] && [ -n "$CARRY_MISS" ]; then
      MERGE_LOG="$MERGE_LOG -- BUT $CARRY_MISS. The head is red until the reviewer reads it."
      MERGE_PAGE="PR #$PR approved and its receipt landed, but $CARRY_MISS. kipi/reviewer-approved is not green on the head, so it will NOT merge by itself. Needs a review of that head: ${CARRY_FIX:-bash $SCRIPT_DIR/pr-review-agent.sh $PR --issue $ISSUE --post}"
    fi
    say "DONE exit-1: PR #$PR verdict '$VERDICT' after $ROUND round(s). $MERGE_LOG"
    bash "$NOTIFY" "converge $ISSUE: $VERDICT after $ROUND round(s), $MERGE_PAGE" 2>/dev/null || true
    exit 1
  fi
  if [ "$GATE" = "20" ]; then
    # A RED BUILD IS NOT A DEAD REVIEW (ASK-7321, chief #604). The reviewer refuses a
    # red head and records why in ci_red.py's record; page the check and its first
    # error line for the PR's owner, not "no verdict", which sent ASK-7314 to the
    # review lane while one CI line said what to fix.
    # One exit site either way: the terminal-states registry counts exits per row.
    if REFUSAL_LINE="$(python3 "$SCRIPT_DIR/review-rounds.py" refused --dir "$REVIEWS_DIR" --slug "$TARGET_SLUG" --pr "$PR" --head "$SHA" 2>>"$LOG")"; then
      printf '%s\n' "$REFUSAL_LINE"
      say "STOP exit-7: PR #$PR has no verdict after round $ROUND -- $REFUSAL_LINE"
      bash "$NOTIFY" "converge $ISSUE: $REFUSAL_LINE" 2>/dev/null || true
    elif CI_RED="$(python3 "$SCRIPT_DIR/ci_red.py" read --records "$REVIEWS_DIR" --slug "$TARGET_SLUG" --pr "$PR" --head "$SHA" --repo "$TARGET_SLUG" 2>/dev/null)"; then
      say "STOP exit-7: PR #$PR was not reviewed because CI is red on ${SHA:0:12}: $CI_RED. Fix CI; the next push gets a review."
      bash "$NOTIFY" "converge $ISSUE: CI red: $CI_RED. The head was never reviewed; fix CI, then re-run." 2>/dev/null || true
    else
      say "STOP exit-7: PR #$PR has no verdict after round $ROUND -- the review died or timed out. Re-run: kipi review $PR --issue $ISSUE --post"
      bash "$NOTIFY" "converge $ISSUE: review produced no verdict on round $ROUND" 2>/dev/null || true
    fi
    exit 7
  fi

  # 40 = STALE. The verdict approves a commit that is no longer the head, so the
  # code sitting at the head has never been read. NOT terminal and never a merge:
  # another round runs, and the review at the end of it writes a record pinned to
  # the current head, which is the only thing that clears this.
  #
  # Deliberately falls THROUGH to the no-progress guard below rather than
  # `continue`-ing past it. If the head and the verdict both stop moving, that
  # guard stops the loop at exit 5; skipping it would re-review the same PR every
  # round to the cap, which is the cry-wolf failure this exit has to avoid.
  if [ "$GATE" = "40" ]; then
    say "round $ROUND: PR #$PR reads '$VERDICT', but that verdict was recorded at $REVIEWED_SHA and the head is now $SHA -- the code at the head was never reviewed. NOT done; re-reviewing."
  fi

  # NO PROGRESS (exit 5). Same verdict AND the branch head never moved means the
  # rework pass changed nothing -- running it again re-reads the same review and
  # produces the same nothing. Requiring BOTH avoids a false stop: a real fix
  # that happens to draw the same verdict again still moves the sha, and that is
  # convergence in progress, not a stall.
  if [ "$VERDICT" = "$LAST_VERDICT" ] && [ -n "$LAST_SHA" ] && [ "$SHA" = "$LAST_SHA" ]; then
    # THE PAGE HAS TO CARRY THE DRIFT, because it is the only thing that reaches
    # the founder's phone (PR #30 review round 2, minor 4). Gate 40 falls through
    # to this guard on purpose, so a stuck drift -- a held claim, a tree that
    # needs a human, a reviewer that is down -- exits here. The generic text read
    # "stalled at 'APPROVE WITH NITS', no code change in round N", which is a
    # benign stall on an approved PR. The gate-40 line above is in the run log;
    # the log is not what wakes anyone.
    STALL_LOG="STOP exit-5: round $ROUND changed no code and drew the same verdict '$VERDICT'. Not burning another round."
    STALL_PAGE="converge $ISSUE: stalled at '$VERDICT', no code change in round $ROUND"
    if [ "$GATE" = "40" ]; then
      STALL_LOG="STOP exit-5: round $ROUND changed no code, and PR #$PR is STILL approved at $REVIEWED_SHA with an unreviewed head of $SHA. Re-reviewing it is not working; not burning another round."
      STALL_PAGE="converge $ISSUE: PR #$PR is '$VERDICT' at $REVIEWED_SHA but its head $SHA was never reviewed, and round $ROUND changed nothing - unreviewed code is sitting at the head. The PR stays open: cap-ladder.py (com.kipi.cap-ladder, every 2h) takes the next step at the cap, and pr-owner.py takes it by age"
    fi
    say "$STALL_LOG"
    bash "$NOTIFY" "$STALL_PAGE" 2>/dev/null || true
    exit 5
  fi
  LAST_VERDICT="$VERDICT"; LAST_SHA="$SHA"
  say "round $ROUND -> $VERDICT (head $SHA); reworking"
done

CAPOUT_WHY="hit the $MAX_ROUNDS-round cap still at '$LAST_VERDICT'${PR:+ on PR #$PR}"
say "STOP exit-2: $CAPOUT_WHY. A cap-out means the reviewer and Sana disagree persistently; read the last review before raising the cap."
# THE MACHINE-READABLE HALF, AND IT IS THE POINT OF ASK-871. Until this line the
# cap-out announced itself to a human twice -- the `say` above and the page below
# -- and to a machine not at all. So ci-redrive.py and review-redrive.py, whose
# whole job is to re-enter a PR nobody else will, correctly-by-their-own-rules
# re-entered this one: 2026-08-16, ASK-830 capped out at 15:59:53Z and was handed
# back at 16:14:01Z, six rounds and five Opus reviews in one morning. Their caps
# key per PR per head sha and every round moved the head, so nothing they read
# was stale. Nothing bounded dispatches PER ISSUE. This record is that bound.
#
# WRITTEN BEFORE THE PAGE. The page names the command that clears the park, and a
# page telling the founder to clear a record that was never written is worse than
# no page. If the ledger refuses (a lock timeout, a read-only disk) the run says
# so and still pages, because a cap-out the founder never hears about is the
# 29-hour park with the alarm removed.
#
# THE RECORD IS NOW A HAND-OFF, NOT A PARK (ASK-3824). cap-ladder.py reads this
# capout, writes a fresh RCA, closes the PR (branch kept), opens a new PR on the
# same branch and clears the record, so the redrives re-enter it on purpose and
# under the ladder's own count. The page that used to follow went into a
# 1054-deep alert lane and asked a person to clear the record; nothing else read
# it. Only a FAILED record still pages, because then the ladder cannot see this
# cap and the alert lane is the one consumer left.
if python3 "$LEDGER" "$ATTEMPTS" record-capout "$ISSUE" "$CAPOUT_WHY" 2>>"$LOG"; then
  say "cap-out recorded for $ISSUE; cap-ladder.py (com.kipi.cap-ladder, every 2h) takes it next: a fresh RCA, then the work continues on a new PR from $BRANCH."
else
  say "WARNING: record-capout failed for $ISSUE; cap-ladder.py cannot see this cap-out."
  bash "$NOTIFY" "converge $ISSUE: hit $MAX_ROUNDS-round cap, still $LAST_VERDICT, and the cap-out could NOT be recorded in $ATTEMPTS, so cap-ladder.py cannot see it. linear-alert-triage.py takes this ticket; the fix is the ledger write." 2>/dev/null || true
fi
# The `exit 2` on the line BELOW this comment -- not the record-capout block above it --
# is the last statement INSIDE the ASK-351 brace, and it has to stay last and stay
# unconditional: it is what stops bash from ever reading this file again. See the
# header. Nothing may be added between it and the closing brace, and nothing may be
# added below the closing brace.
exit 2
}
