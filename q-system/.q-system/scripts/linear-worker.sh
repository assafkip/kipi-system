#!/usr/bin/env bash
# The autonomous worker: pick a ready Linear issue, do it, leave a trail, open a PR.
#
# WHAT IT IS
# ----------
# The engine is not new. open-loops-heartbeat.sh already runs `claude -p` headless
# under launchd with a timeout, Slack-on-failure and a step audit. This gives that
# same shape a better queue: Linear instead of a local JSON file.
#
# THE FOUR THINGS IT WILL NOT DO
# ------------------------------
# 1. It will not MERGE itself. It opens a PR and calls arm_automerge, which makes
#    GitHub own the merge once the required kipi/reviewer-approved verdict lands.
#    Merging is Sana's call, made through that verdict (RULE-2026-10-23-A).
# 2. It will not CLOSE an issue. Closing runs through /issue-verify and
#    /issue-closeout, which refuse without receipts. A worker that could close its
#    own work would route around the only gates that make the board trustworthy.
# 3. It will not touch an issue labelled `owner:assaf` -- that label exists to mark
#    a founder decision, and an agent resolving one is the failure it guards.
# 4. It will not touch an issue with no Definition of Ready. Without a DoR the
#    agent is guessing, and "agents produce plausible garbage in the background" is
#    the outcome this whole design exists to avoid. linear-dor-drafter.py fills
#    those in nightly; this worker consumes them.
#
# EXITS (audited against .claude/rules/loop-exits.md)
#   turn cap / no progress / budget  -> token-guard.py inside the claude run
#   wall clock                       -> TIMEOUT per issue, below
#   error threshold                  -> MAX_ATTEMPTS per issue with backoff, and
#                                       infra failures do NOT burn an issue's budget
#   human interrupt                  -> destructive-op-deny.sh; and it cannot merge
#   goal met                         -> the PR + the closeout gates, not this script
#
# EXIT CODES
#   0  ran (or had nothing to run). A caller may treat this as healthy.
#   1  usage error
#   3  PAUSED by the usage breaker (ASK-2010). The run did NO work and that is
#      deliberate, not a failure: this bot is over its share of the rolling
#      7-day usage ledger, or the fleet floor is down on it. Same code
#      `usage_breaker.py check` returns, and the same one control.py uses for
#      paused, so a caller never has to parse a message to tell a brake from a
#      break. One Linear ticket is filed on the way into the pause and never
#      again while it holds; one trial run is granted 24h in.
#   9  INFRA: the environment is down (git fetch failed) and the run did NO
#      work. Paged on the way out. Distinct from 1 so a caller can tell a dead
#      environment from a bad invocation.
#
# WHY INFRA FAILURE IS COUNTED SEPARATELY
# ---------------------------------------
# An expired auth token or a Linear outage is not the issue's fault. Counting it
# against the issue would burn a real task's retry budget on an environment
# problem and mark good work STUCK. Same distinction self-healing-retry.md rule 5
# draws, and the same one OpenSwarm's scheduler makes.
#
# Usage:  linear-worker.sh [--apply] [--limit N] [--issue ASK-123] [--release-only]
# Dry by default: prints what it would pick and stops.
# --release-only: count, pick and run the WIP release, then stop before the
# issue loop. kipi-dispatch.sh applies a release its dry pick named this way.
#
# THE BRACE AROUND EVERYTHING BELOW IS LOAD-BEARING (ASK-351). Do not remove it,
# and do not "clean up" the bare `}` on the last line.
#
# bash does not load a script into memory. It reads a chunk, executes ONE command,
# then lseeks back to the byte offset just past that command for the next one. A
# round here runs up to 1800s inside a repo that agents edit the whole time, so an
# edit shifts every later byte offset and bash resumes parsing mid-string.
# ~/.config/kipi/linear-worker.log carries the signature: `ial: command not found`,
# and `ial` is not a word in this file -- it is the tail of one, read from a
# slipped offset. converge.sh died the same way on 2026-08-03 and threw away four
# completed review rounds.
#
# bash must parse a compound command to completion before executing any of it, so
# the brace makes the whole body arrive at startup. The `exit 0` on the last line
# INSIDE the brace is the other half and is not redundant: measured, a brace wrap
# alone still dies rc=2, because bash seeks past the closing brace looking for one
# more command and re-executes leftovers from a file that has grown.
#
# Reproducer for both halves: q-system/.q-system/scripts/test/test-script-stable-under-self-edit.sh
{
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# git grep without gigabytes of memory (ASK-7562). A missing wrapper leaves the plain git.
[ ! -x "${HOME:-}/.local/state/kipi/shims/git" ] || export PATH="$HOME/.local/state/kipi/shims:$PATH"
# KIPI_SKEL / KIPI_STATE_DIR are TEST-ISOLATION SEAMS, same discipline as
# KIPI_LINEAR_CLAIMS / KIPI_LINEAR_LEDGER / KIPI_LINEAR_QUEUE. Without them a
# suite that drives this script end-to-end would create real worktrees and real
# sana/* branches in the founder's checkout and stomp the live attempts ledger --
# so the ordering this script's whole correctness rests on could only ever be
# asserted by grepping its source. Unset in production; the defaults are the
# real skeleton and the real state dir.
# Sana Linear identity under launchd, which never sources ~/.zshenv (ASK-7533).
# shellcheck source=linear-identity-env.sh
. "$SCRIPT_DIR/linear-identity-env.sh"
SKEL="${KIPI_SKEL:-$(cd "$SCRIPT_DIR/../../.." && pwd)}"
# SIZE CLASSIFIER FROM THE PINNED SKELETON (ASK-4612). Each issue tree is cut from the
# target's ORIGIN, and the fleet sync commits the skeleton only in the running checkout,
# never pushed: on 2026-11-12, 9 of 14 instance remotes had no change-size.py, so kipi-dsse
# sized every worker issue there L (2 reviews, 1 adversarial, 5 to 10 repeats). The agent's
# Bash inherits this; check_budget.py loads the classifier code from here and still reads
# the diff and the fragments from the tree.
if [ -f "$SKEL/q-system/.q-system/scripts/change-size.py" ]; then
  export KIPI_SIZE_CLASSIFIER="$SKEL/q-system/.q-system/scripts/change-size.py"
fi
CLAIM="$SCRIPT_DIR/linear-claim.py"
SYNC="$SCRIPT_DIR/linear-sync.py"
# Overridable so the suite can read back WHAT was paged without paging the
# founder, and so "did anyone get told?" is answered by a file instead of by a
# grep of this source. Same seam and same name converge.sh already uses -- one
# convention, not two. Default is always the real Slack sink.
NOTIFY="${KIPI_NOTIFY:-$SCRIPT_DIR/slack-notify.sh}"
# The reviewer is injectable for the SAME reason converge.sh injects its worker:
# "what does this script do when the REVIEWER is down" is a real 3am state, and
# it is the state PR #30's review round 2 found two defects in (an unbounded
# drift loop, and a run reporting CONVERGED off the stale record the same run had
# just refused to trust). Asserting it against the real reviewer would cost an
# adversarial review's model spend per case, so the branch would stay untested --
# which is how it shipped wrong. Default is always the real reviewer.
REVIEWER_CMD="${KIPI_PR_REVIEWER:-bash $SCRIPT_DIR/pr-review-agent.sh}"
# THE SECOND RUNNER (ASK-281). `blocked:capability` used to be terminal: its
# Linear comment named exactly one actor who could clear it, whoever owns the
# config, and the founder declined -- "Blocked is not a state that makes sense
# because it has no continuation. I'm not going to unblock it, Sana or Codex need
# to do that." Ten issues parked while the loop logged `nothing ready` every 15
# minutes. The unstated assumption was that "not Sana" means "the founder"; it
# skipped the third runner. Sana runs inside Claude Code, whose sensitive-path
# guard refuses Edit/Write under `.claude/**` and is NOT liftable by
# `permissions.allow`. Codex is a different binary and does not inherit it
# (probed live 2026-08-01: `codex exec -s workspace-write` created
# `.claude/rules/probe.md` from nothing). A capability SANA lacks is not
# automatically a capability the FLEET lacks -- so ask the other runner before
# parking. Injectable for the same reason REVIEWER_CMD is: otherwise every test
# case of "what if the second runner is also refused" bills a real model run, so
# the branch stays untested, which is how the single-runner assumption shipped.
# Through fleet-run.sh (RULE-2026-12-19-ROUTE, ASK-7393): a build site launches no
# model binary itself, so the coverage test can hold every path. Same codex argv.
# @LINK@ is the chain link (codex:primary, codex:secondary), so the login is chosen by
# second_seat_run and not by whatever ~/.codex holds (ASK-3817).
CODEX_CMD="${KIPI_CODEX_RUNNER:-bash $SCRIPT_DIR/fleet-run.sh codex-exec --model @LINK@ -- --skip-git-repo-check -s workspace-write}"
# THE WORKER NOW BILLS THE API CREDIT, NOT THE PLAN (ASK-4311). This file used
# `env -u ANTHROPIC_API_KEY` at every call, deliberately, so the run went to the
# founder's subscription and never to a billed API key (ASK-2176). The founder's
# 2026-11-09 ruling inverts that for FLEET work only: each of his two accounts
# carries a monthly Console API credit (amounts and cycle ends live in
# ~/.config/kipi/fleet-api.json, never here), and he would rather the fleet spend
# Anthropic's money than his own plan allowance. "Im okay spending the moeny I
# get from anthropic on the api. but I dont want to pay more myself".
#
# fleet-claude.sh is the one door: it reads the key from the Keychain (never from
# a command line), records what the run cost, fails over key 1 to key 2 on an
# exhausted credit, and refuses rather than silently falling back to the plan.
# KIPI_FLEET_API_KEYS=0 restores the old subscription-only behaviour, loudly.
# test-subscription-only.sh pins that no API key is ever hardcoded here; the key
# still never appears in this file, only inside the helper's own process.
#
# THE OFF SWITCH IS RESOLVED HERE, not only inside fleet-claude.sh. With it set,
# the call is the pre-ASK-4311 `env -u ANTHROPIC_API_KEY claude` byte for byte,
# so it works in a checkout or a test skeleton that has no shim at all. Without
# this, 22 suites that copy this script into a fixture without the shim died at
# rc=127 (PR #717 CI, validate at c7650286).
#
# A HAND RUN BILLS THE PLAN UNLESS TOLD OTHERWISE (ASK-5847). The dispatcher
# decides billing per tick (kipi-dispatch.sh's API-key gate and the dated
# plan-billing file) and marks its runs KIPI_WORKER_INVOKER=dispatcher. A manual
# `--issue` run had no such decision and fell to the API key, so plan billing
# depended on someone remembering KIPI_FLEET_API_KEYS=0 (memory note
# reviews-bill-the-plan, ASK-4857). Exported so the reviewer it calls agrees.
manual_issue_run_bills_plan() {  # manual_issue_run_bills_plan <args...>
  [ -z "${KIPI_FLEET_API_KEYS+x}" ] || return 1
  [ "${KIPI_WORKER_INVOKER:-}" = "dispatcher" ] && return 1
  local a; for a in "$@"; do [ "$a" = "--issue" ] && return 0; done
  return 1
}
if manual_issue_run_bills_plan "$@"; then export KIPI_FLEET_API_KEYS=0; fi
# ASK-6059: the worker's plan path below runs `env -u ANTHROPIC_API_KEY claude`, past
# fleet-claude.sh, so the claude.ai connectors switch is applied here too, from the
# same owner (fleet_door.py). 57 of 57 worker runs (7d to 2026-11-30) loaded all 11
# claude.ai connectors and none called one.
_hx="$(python3 -I -S "$SCRIPT_DIR/fleet_door.py" headless-exports)" || echo "linear-worker: connectors policy NOT applied (fleet_door.py failed)" >&2; eval "$_hx"
fleet_keyed() { [ "${KIPI_FLEET_API_KEYS:-1}" != "0" ]; }
if fleet_keyed; then
  FLEET_CLAUDE="${KIPI_FLEET_CLAUDE:-$SCRIPT_DIR/fleet-claude.sh}"
  [ -x "$FLEET_CLAUDE" ] || FLEET_CLAUDE="bash $SCRIPT_DIR/fleet-claude.sh"
else
  echo "linear-worker: KIPI_FLEET_API_KEYS=0 -- claude runs bill the PLAN, not the API credit" >&2
  # The plan is a LOGIN: a limit on one is answered by the other (RULE-2026-11-30-S,
  # ASK-6053). Raw only when the helper is not beside this file, which is a test
  # skeleton that copied this script alone; said on stderr so it is never silent.
  if [ -f "$SCRIPT_DIR/claude_failover.py" ]; then
    FLEET_CLAUDE="bash $SCRIPT_DIR/claude-failover.sh --caller linear-worker -- claude"
  else
    echo "linear-worker: claude_failover.py missing beside this script -- no login failover" >&2
    FLEET_CLAUDE="env -u ANTHROPIC_API_KEY claude"
  fi
fi
# THE SECOND RUNNER IS A CHAIN, READ FROM THE ROUTING TABLE (RULE-2026-11-06-C, ASK-3817).
# Founder, 2026-12-24: "every single ticket should work with kimi and ergo and we are not waiting".
# Both Codex logins get the first look, then Ergo, then Kimi, then Opus. It was one
# Codex login, then a stand-in that ASK-7393 had pointed at Ergo, the runner that had
# already stopped on the ticket. second_seat_run walks these links in order.
# An unreadable table still gives the rule's own chain: a broken read never holds a ticket.
SECOND_RUNNER_CHAIN="$(python3 "$SCRIPT_DIR/model_route.py" pick --job second-runner --seat route 2>/dev/null | grep -E '^(codex|claude|bedrock):' | tr '\n' ' ')"
[ -n "$SECOND_RUNNER_CHAIN" ] || SECOND_RUNNER_CHAIN="codex:primary codex:secondary bedrock:us.amazon.ergo-1.0 bedrock:us.moonshotai.kimi-k3.1 claude:seat"
SECOND_RUNNER_MODEL="$(python3 "$SCRIPT_DIR/model_route.py" pick --job second-runner --seat claude 2>/dev/null)"
SECOND_RUNNER_FALLBACK="${KIPI_SECOND_RUNNER_FALLBACK-$FLEET_CLAUDE -p${SECOND_RUNNER_MODEL:+ --model $SECOND_RUNNER_MODEL}}"
# Test seams: an injected Codex is one runner, not two logins, and an EMPTY fallback
# takes the Claude link off the chain. Either one also takes both bedrock links off,
# so a test never starts a real Bedrock build. Production sets neither.
[ -z "${KIPI_CODEX_RUNNER:-}" ] || SECOND_RUNNER_CHAIN="$(printf '%s\n' $SECOND_RUNNER_CHAIN | grep -Ev '^(codex:secondary|bedrock:)' | tr '\n' ' ')"
[ -n "$SECOND_RUNNER_FALLBACK" ] || SECOND_RUNNER_CHAIN="$(printf '%s\n' $SECOND_RUNNER_CHAIN | grep -Ev '^(claude:seat|bedrock:)' | tr '\n' ' ')"
# And the main outage claim (PR #421 round 12). Since round 5 it is released only
# by a run that hears the runner answer, and a queue that stays empty after an
# outage never reaches the runner: the claim outlived its outage and the next
# outage paged nobody. Past a day it may be taken over, so a continuing outage
# is re-announced at most once a day.
ENV_OUTAGE_MAX_AGE=86400
STATE_DIR="${KIPI_STATE_DIR:-$HOME/.config/kipi}"
ATTEMPTS="$STATE_DIR/linear-worker-attempts.json"
# ASK-3829: PR 1839 used three review rounds because every new charge had to know the older ones.
ATTEMPT_RUN="$$-$(date +%s)"
# THE one writer of that ledger. Six functions here used to each do their own
# unsynchronised read-modify-write on it (sp-53b02cc4); codex round 5 caught that
# my round-4 lock covered only one of the six.
LEDGER="$SCRIPT_DIR/attempts-ledger.py"
ROAD_ASKS_AGAIN="The next worker run asks again: kipi-dispatch.sh starts it and it offers a PR whose order is open. In a paused project only a run by hand does"
PRD_ROAD="${KIPI_PRD_ROAD:-$SKEL/plugins/kipi-dsse/scripts/prd_road.py}"
ROAD_SECONDS="${KIPI_ROAD_SECONDS:-1500}"
LOG="$STATE_DIR/linear-worker.log"
# The worker's own run-result rows (ASK-7920 review). linear-worker.log is tee'd
# console output, so a build can print text that looks like a worker result.
# stall-check reads this file, and a hand run with another KIPI_STATE_DIR writes
# another file, so its console never enters the live 4-hour window.
RUN_RESULTS="$STATE_DIR/linear-worker-results.log"
REVIEWS_DIR="$STATE_DIR/pr-reviews"
# Verdict semantics shared with pr-review-agent.sh -- one extractor, one gate.
. "$SCRIPT_DIR/pr-verdict-lib.sh"
# THE ONE SLUG DERIVATION (ASK-738). gh binds to cwd and ignores every path
# variable here, so every gh call below is scoped with -R from this lib.
. "$SCRIPT_DIR/repo-slug-lib.sh"
# WHOSE FAILURE IS IT (ASK-873). One detector for "the machine refused", shared
# with the heartbeat rather than re-typed here -- see env-failure-lib.sh for why
# a second pattern is the same defect it fixes.
. "$SCRIPT_DIR/env-failure-lib.sh"
# The closed vocabulary for "why no PR" that converge.sh reads back (ASK-7748).
# shellcheck source=no-pr-reason-lib.sh
. "$SCRIPT_DIR/no-pr-reason-lib.sh"
# The halt is discovered INSIDE the `while read` loop, which is the right-hand
# side of a pipe and therefore a subshell: nothing it assigns survives `done`.
# The one alert has to name how many issues went unattempted, and that number is
# only knowable after the loop, so the halt crosses the subshell boundary as a
# FILE. Under $STATE_DIR so the suite's KIPI_STATE_DIR seam covers it too.
#
# PER-PROCESS, NOT ONE SHARED PATH (Codex round 3 on PR #200, major). Concurrent
# workers are supported -- that is what the per-worktree claim lock and
# test-linear-worker-parallel.sh are for -- and they all share $STATE_DIR. At one
# shared path the marker stops meaning "THIS run halted":
#   * the file is not removed after it is read, so a run still working when
#     another run halts reads that other run's marker at the end of its own loop
#     and reports a halt it never had -- a second page for one machine condition
#     and a healthy run handing launchd an exit 9;
#   * and the clear-before-the-loop below would, at a shared path, erase a
#     marker a concurrent run had just written and was about to read.
# `$$` is this script's pid and is unique among LIVE processes, which is exactly
# the scope of the collision. A recycled pid can only ever meet a file left by a
# DEAD run, and the clear below runs before the loop for that case.
ENV_HALT_FILE="${KIPI_STATE_DIR:-$HOME/.config/kipi}/linear-worker-env-halt.$$"
# THIS RUN'S OWN COPY OF THE AGENT'S OUTPUT, for the same reason. The classifier
# used to read a byte slice of the shared $LOG, so one line another worker
# appended inside the window landed in the slice -- and is_environmental requires
# EVERY non-blank line to be the machine's, so a foreign "ok ASK-999" turns a
# real outage into ordinary output and the issue is charged for it. Same defect
# as the marker, pointed at the ledger instead of the alert.
RUN_OUT_FILE="${KIPI_STATE_DIR:-$HOME/.config/kipi}/linear-worker-runout.$$"
# PROOF THIS RUN HEARD THE RUNNER ANSWER, the only thing that may re-arm the
# once-per-outage page (PR #421 round 5, major). The release after the loop used
# to be unconditional, so a tick that SKIPPED every ready issue (attempt cap,
# --issue onto a capped issue, a tree claimed elsewhere) never ran `claude` and
# still released the claim: the same outage then paged again and wrote a second
# permanent Linear comment. A file and not a variable because the loop runs in a
# pipe subshell, the same reason as the two files above.
RUNNER_OK_FILE="${KIPI_STATE_DIR:-$HOME/.config/kipi}/linear-worker-runner-ok.$$"

# Asked, never typed here (ASK-3829). No answer stops the run: a guessed cap builds what the ladder holds.
read -r MAX_ATTEMPTS REVIEW_MAX_ROUNDS < <(python3 "$SCRIPT_DIR/cap_states.py" limits) \
  || { echo "linear-worker: cap_states.py gives no limits; nothing starts" >&2; exit 1; }
# Conflict rounds are capped SEPARATELY from failed attempts (ASK-212).
# MAX_ATTEMPTS counts two things, and it used to count only the first:
#   1. runs where `claude` exits non-zero
#   2. runs that exit 0 and open NO PR (added 2026-07-30, ASK-221)
# Case 2 was the gap. An agent exiting 0 with nothing written was invisible to
# the counter, so the issue stayed at `attempt 1/3` forever and was immediately
# re-dispatchable -- it could never become stuck, so it never stopped costing
# budget. Budget day 2026-07-30 was spent entirely on that: ASK-149 twice and
# ASK-148 once, all `ok`, all zero commits, all converge STOP exit-7.
# The cited rebase failure mode (an agent that exits 0 having done the WRONG
# thing, as opposed to nothing) is still not counted here, which is why conflict
# rounds keep their own separate counter below.
# 2: a rebase either works on the first honest attempt or the conflict needs a
# human. Round 3 has never been the one that lands it here.
#
# WHAT THIS CAP DOES *NOT* DO (PR #25 review, finding 4): it does not buy a
# converged PR an exemption from review. A rebase REWRITES the diff, so the
# stored APPROVE no longer describes what is on the branch, and the round below
# re-reviews it like any other push. Skipping that would ship a force-pushed
# diff nobody ever read under an approval earned by a different diff. What the
# separate counter buys is that a rebase cannot spend MAX_ATTEMPTS and cannot
# loop forever -- two budgets, two questions, neither one a licence to skip the
# reviewer. `rounds` therefore counts every review this worker triggered,
# rebases included, and `conflict_rounds` says how many of the current streak
# were rebases.
MAX_CONFLICT_ROUNDS=2
# Drift rounds (gate 40) are capped SEPARATELY again, for the reason
# pr-verdict-lib.sh already states about gate 30: "Making APPROVE non-terminal
# opens an unbounded rework path ... every round writes a permanent Linear
# comment on an object that cannot be deleted ... The caller caps conflict rounds
# on its own budget." Gate 40 ALSO makes APPROVE non-terminal, and when ASK-219
# first wired it this caller gave it no budget at all. Measured on that build:
# 5 scheduled runs against one persistently-failing reviewer spent 5 model
# rounds, wrote 10 permanent Linear comments, paged nobody, and left
# conflict_rounds -- the only budget in the file -- at 0.
#
# 2, matching the conflict cap: a drift clears the moment ANY review writes a
# record pinned to the current head, so two rounds that both failed to produce
# one means the reviewer is down or the head keeps moving under it. Neither is
# fixed by a third round; both need a human.
MAX_DRIFT_ROUNDS=2
# THE BUILD WALL CLOCK, OVERRIDABLE, DEFAULT UNCHANGED (ASK-5847, option 3).
# Measured 2026-11-27: 14 of about 20 runs died at rc=143, 12 of them ASK-4431,
# whose DoR estimates half a day. The default stays 1800 until the per-run
# "run-duration" line below says whether 30 or 90 minutes is right;
# KIPI_WORKER_TIMEOUT sets it per run. A non-number falls back to 1800, loudly,
# because a typo here would hand run_bounded a sleep it cannot parse.
TIMEOUT_SECONDS=1800
case "${KIPI_WORKER_TIMEOUT:-}" in
  "") ;;
  *[!0-9]*|0) echo "linear-worker: KIPI_WORKER_TIMEOUT='${KIPI_WORKER_TIMEOUT}' is not a positive whole number of seconds; using 1800" >&2 ;;
  *) TIMEOUT_SECONDS="$KIPI_WORKER_TIMEOUT" ;;
esac
export KIPI_BUILD_SECONDS="$TIMEOUT_SECONDS"   # fleet-run.sh build ends before it (ASK-7844)
LIMIT=1
APPLY=0
ONLY_ISSUE=""
TARGET_REPO_ARG=""
RELEASE_ONLY=0
ICEBOX_ONLY=0
MOVER_OF=""

while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1 ;;
    --limit) shift; LIMIT="${1:-1}" ;;
    --issue) shift; ONLY_ISSUE="${1:-}" ;;
    --repo) shift; TARGET_REPO_ARG="${1:-}" ;;
    --release-only) RELEASE_ONLY=1 ;;
    # Move the ready-cap labels and stop before any issue loop (ASK-3950). The
    # dispatcher picks with a dry run and works through converge --issue, and
    # neither writes the labels; this is the pass that does, spending no model call.
    --icebox-only) ICEBOX_ONLY=1 ;;
    # Print the pick list and exit, before anything with a side effect. The
    # daily API-credit report's only source for "tickets left" (ASK-4311).
    --ready-json) READY_JSON=1 ;;
    # Print who goes next for one ticket's open PR, "<actor>|<why>", and exit: pr-owner.py's question.
    # "held|<why>" is a ticket this worker leaves alone; no line is no answer. Its alerts FAIL, not
    # succeed: a page that did not go out gives its once-only flag back to the next real run.
    --next-actor) shift; MOVER_OF="${1:-}"; READY_JSON=1; NOTIFY=/usr/bin/false ;;
    *) echo "unknown arg: $1" >&2; exit 1 ;;
  esac
  shift || true
done

# --- WHAT "READ-ONLY BY CONSTRUCTION" HAS TO MEAN ---------------------------
# `--ready-json` answers one question for the daily API-credit report: how many
# tickets are left. The early exit that serves it sits just below the picker, and
# its comment claimed everything with a side effect happened after it. It did
# not (PR #717 review round 1, finding 2 -- major). Three steps ran BEFORE it:
# the usage brake (exits 3 and prints nothing when it holds), `git fetch` (pages
# through $NOTIFY and exits 9 on failure), and the default-branch resolution
# (same). So a daily report could file a Linear ticket in Sana's triage at 03:00
# for an expired credential, and its own "tickets left" line could read COULD NOT
# READ for a reason that has nothing to do with the board.
#
# None of the three is needed to answer it. The picker reads Linear plus the
# registry; the fetch, the base and the brake exist for the worktree and the
# model call, and in this mode neither happens. So each is guarded by this one
# predicate rather than by three copies of the test.
#
# IT DOES NOT WEAKEN THEM FOR A REAL ROUND, and that is the half worth testing:
# test-worker-ready-json.sh cases 5 and 6 drive --apply through the same two
# broken environments and demand exit 3 and exit 9 with the page.
ready_only() { [ "${READY_JSON:-0}" = "1" ]; }

# IN THIS MODE STDOUT IS THE ANSWER, AND THE READER IS A PARSER. The report runs
# `json.loads` on it (fleet-api-report.py:98), so ONE stray log line makes the
# whole read fail -- and the pre-pick stretch does log to stdout: `say()` tees
# there, and the WIP block says "has no GitHub slug" on any repo without one.
# Observed by test-worker-ready-json.sh case 1: valid JSON preceded by that line,
# parsed as nothing, reported as COULD NOT READ.
#
# Auditing every echo above the pick would fix today and rot tomorrow, so stdout
# is pointed at stderr for the whole stretch instead and the pick list is printed
# on fd 9, which nothing else in this script uses. The log keeps every line.
if ready_only; then exec 9>&1 1>&2; fi

# --- THE BRAKE (ASK-2010, Step 4) -------------------------------------------
# FIRST thing after the arguments parse, and deliberately BEFORE the git fetch,
# the claim and the worktree. A brake that fires after the expensive setup has
# already paid for the run it was meant to stop.
#
# $STATE_DIR is created HERE and not at its old spot further down, because the
# brake redirects into $LOG, which lives in it (claude review of PR #472,
# minor). On a first run, or any run with a fresh KIPI_STATE_DIR, the redirect
# failed, bash answered 1, and `breaker_rc` held the redirect's failure instead
# of the breaker's verdict -- so a brake ordering a pause (3) was read as "run"
# and the pause never happened. Measured 2026-10-22: line 283 printed "No such
# file or directory" and the run continued.
mkdir -p "$STATE_DIR"
#
# usage_breaker.py reads the Step 2 usage ledger (ASK-2008) and answers in exit
# codes, the contract the DoR pinned: 0 run, 3 paused. It files ONE Linear ticket
# for Sana on the way into a pause and stays quiet while the pause holds -- this
# worker ticks every 15 minutes, so a page per check would be 96 tickets a day.
# It grants one trial run 24h in, so a bot that stopped spending is not held for
# a week by a share it no longer exceeds.
#
# It fails OPEN by design: an unreadable ledger exits 0 with a line on stderr.
# The failure this brake exists to prevent is an unnoticed spend; the failure a
# fail-CLOSED brake would cause is every bot dark at once on a bug in one file.
# Bypass for one run: KIPI_USAGE_BREAKER=0.
# Injectable as a COMMAND, the same seam and the same reason as REVIEWER_CMD and
# CODEX_CMD above: "what does the worker do when the brake says stop" is a real
# state, and asserting it against the live ledger would make the test read a
# machine-local data path. Default is always the real breaker.
BREAKER_DEFAULT="$SKEL/plugins/kipi-core/voiceloop/usage_breaker.py"
BREAKER_CMD="${KIPI_USAGE_BREAKER_CMD:-python3 $BREAKER_DEFAULT}"
BREAKER_BOT="${KIPI_USAGE_BREAKER_BOT:-worker}"
if ready_only; then
  # A pick list costs no model call, so there is nothing here for the brake to
  # brake -- and its exit 3 would replace the report's answer with silence.
  :
elif fleet_keyed; then
  # A RUN BILLED TO A KEY IS NOT BRAKED BY A PLAN READING (ASK-4311). This
  # breaker measures the worker's share of the founder's PLAN usage. With the
  # fleet door on, every claude run here bills a Console API key and spends
  # nothing of the plan, so a plan reading could only stop work the plan is
  # not paying for. The brakes on key spend are kipi-dispatch.sh's daily
  # budget gate and fleet_api_key.py's per-run ceiling. KIPI_FLEET_API_KEYS=0
  # puts the run back on the plan, and this brake back in front of it.
  echo "usage breaker skipped: this run bills the fleet API key, not the plan (KIPI_FLEET_API_KEYS=0 restores both)" >>"$LOG"
elif [ -n "${KIPI_USAGE_BREAKER_CMD:-}" ] || [ -f "$BREAKER_DEFAULT" ]; then
  # A DRY RUN ASKS WITHOUT SPENDING (ASK-2010; claude review of PR #472, minor).
  # kipi-dispatch.sh runs this script with no --apply to pick the next issue and
  # launches the real --apply round minutes later. Both pass through here, so the
  # pick was consuming the breaker's one 24h trial run and the round that was
  # actually going to spend arrived to find it already gone. --dry answers the
  # same question and records nothing.
  BREAKER_DRY=""
  [ "$APPLY" = "1" ] || BREAKER_DRY="--dry"
  # A release-only pass runs no model, so it spends nothing and must not take
  # the breaker trial the real round minutes later is owed (ASK-3866).
  [ "$RELEASE_ONLY" = "1" ] && BREAKER_DRY="--dry"
  $BREAKER_CMD check --bot "$BREAKER_BOT" $BREAKER_DRY >>"$LOG" 2>&1
  breaker_rc=$?
  if [ "$breaker_rc" -eq 3 ]; then
    echo "PAUSED: usage breaker holds '$BREAKER_BOT' (see $LOG). No work this run." | tee -a "$LOG" >&2
    exit 3
  fi
else
  # Never silent: a brake whose engine is missing is a brake that is not there,
  # and the whole point of ASK-2010 is that nobody notices the spend until the bill.
  echo "usage breaker missing at $BREAKER_DEFAULT; running unbraked" | tee -a "$LOG" >&2
fi

# --- WHICH REPO THIS RUN WORKS IN ----------------------------------------
# $SKEL used to mean two things at once, and separating them is the whole point
# of this argument:
#
#   TARGET_REPO  the repo the work happens in -- fetch, worktree, auto-merge, and
#                the project-identity lookup that decides which issues are ours.
#   SKEL         where the CONTROL CODE lives: $SKEL/kipi and $SKEL/plugins/prd-os,
#                which the agent prompt tells the agent to run.
#
# THEY ARE NOT INTERCHANGEABLE, and assuming they were is the trap here. Measured
# 2026-08-01: every registered instance carries a synced copy of this worker but
# NO ./kipi entrypoint and no plugins/prd-os. Repointing $SKEL at an instance would
# hand the agent `bash <instance>/kipi linear progress ...` and
# `python3 <instance>/plugins/prd-os/...`, neither of which exists there -- so the
# agent could do the work and then be unable to report or capture any of it.
#
# Defaults to $SKEL, so every existing caller behaves exactly as before.
#
# KIPI_TARGET_REPO is the env form, and it exists for one concrete reason:
# converge.sh drives this script through $WORKER_CMD and forwards only its own
# arguments. The env crosses that boundary by inheritance, so a dispatched
# converge run reaches the right repo without converge.sh needing to change.
TARGET_REPO="${TARGET_REPO_ARG:-${KIPI_TARGET_REPO:-$SKEL}}"
if [ ! -d "$TARGET_REPO" ]; then
  echo "--repo: no such directory: $TARGET_REPO" >&2; exit 1
fi
TARGET_REPO="$(cd "$TARGET_REPO" && pwd)"
export TARGET_REPO
# NO PICK ON THE OLD SETUP (ASK-6893). A repo failing new-setup-check.py is skipped,
# before any pick, and one line goes to Sana naming it. Exit 0: a skip is not a crash.
if [ -f "$SCRIPT_DIR/new-setup-gate.sh" ] && ! _nsg_err="$(bash "$SCRIPT_DIR/new-setup-gate.sh" worker "$TARGET_REPO" 2>&1)"; then
  echo "$_nsg_err" >&2
  echo "linear-worker: SKIP $TARGET_REPO, not on the new setup" >&2
  bash "$NOTIFY" "worker skipped $TARGET_REPO: not on the new setup (ASK-6893). Run new-setup-check.py --repo $TARGET_REPO for the FAILing pieces." 2>/dev/null || true
  exit 0
fi
# The target's slug, resolved ONCE. Every gh scope and every artifact path in
# this script reads it from here (ASK-738).
TARGET_SLUG="$(slug_for_repo "$TARGET_REPO" "${KIPI_SLUG_REGISTRY:-$SKEL/instance-registry.json}")"

# --- WHICH REPO EVERY `gh` CALL ASKS ABOUT (ASK-738) ----------------------
# `git -C "$TARGET_REPO"` redirects the git half of this script. It does NOT
# redirect `gh`, which resolves its repo from the PROCESS CWD -- and
# kipi-dispatch.sh:205 leaves that cwd in the HOME checkout. Measured: the
# existing-PR lookup below answered about kipi-system while the work happened
# in the target. Derived ONCE, here, and spliced into every gh call as -R.
# Empty for a repo with no pinned remote and no origin: the calls then behave
# exactly as they did before, which is correct only because that case is the
# dispatcher's own checkout.
KIPI_GH_REPO_ARGS="$(gh_repo_args "$TARGET_SLUG")"
export KIPI_GH_REPO_ARGS
RUN_TARGET_SLUG="$TARGET_SLUG"
RUN_KIPI_GH_REPO_ARGS="$KIPI_GH_REPO_ARGS"

export SCRIPT_DIR
mkdir -p "$STATE_DIR"
TS() { date -u +%Y-%m-%dT%H:%M:%SZ; }
say() { echo "$(TS) $*" | tee -a "$LOG"; }

# A distinct session token per run. The claim lock keys collisions on (agent,
# session), so without a unique token two overlapping runs would look like the
# same session and BOTH be granted -- the exact scar the lock exists to stop.
SESSION="worker-$(date +%s)-$$"
AGENT="sana"

# Wall clock, exit 4 of loop-exits.md. macOS ships NEITHER `timeout` nor `gtimeout`
# unless coreutils is installed, and the old fallback here was an empty string --
# i.e. silently no wall clock at all, which is the runaway-agent case this exit
# exists for. Never degrade a safety exit to a warning: implement it in bash.
#
# THE JOB GETS ITS OWN PROCESS GROUP, and nothing it started outlives it (Codex
# round 3 on PR #141, major). `kill -TERM "$job"` signals ONE pid -- the
# `bash -c` wrapper -- and the agent runs as its GRANDchild, so the wrapper died
# on time and `claude` kept running. Worse, `wait "$job"` returns the instant
# that wrapper dies, and the next line cancels the watchdog, so the TERM ->
# sleep 5 -> KILL escalation never reached the process that was actually stuck.
#
# What that costs is not a stray process, it is a WRONG LINEAR COMMENT. The
# leaked agent still holds the worktree, and worktrees are reused across issues
# by design: it writes `.sana-blocked-capability` minutes later, after the next
# dispatch has cleared the sentinels and while its own agent is running. The
# worker reads a refusal the current issue's agent never wrote, labels the wrong
# issue blocked:capability, and copies the previous issue's reason into Linear.
# The clear one round earlier cannot help -- a clear cannot outrun a writer that
# is still running.
#
# `set -m` is load-bearing, not decoration. Without job control a background job
# INHERITS the worker's own process group, so `kill -- -$job` would either fail
# (no such group) or signal the worker itself. With it, the job is the leader of
# a group of its own and the whole tree under it can be signalled by pgid.
# record_run_tokens <session> <issue> <repo> <pr>: one row of tokens for the run just
# finished, in ~/.local/state/kipi/run-tokens.jsonl. Observability only: it logs one
# line on failure and returns 0, so a failed read never fails or delays a run.
# The pr is an argument, never read from $PR_NUM here (ASK-6415): this used to read
# $PR_NUM straight after the run, before step 5 ever assigned it, so all 217 rows
# had pr="" and cost per merged PR could not be computed.
record_run_tokens() {
  [ -n "${1:-}" ] || return 0
  python3 "$SCRIPT_DIR/run_tokens.py" --record "${KIPI_RUN_TOKENS_FILE:-$HOME/.local/state/kipi/run-tokens.jsonl}" \
    --session "$1" --ticket "$2" --repo "$3" --pr "${4:-}" >/dev/null 2>>"$LOG" \
    || echo "$(TS) $2: run tokens not recorded (see line above)" >>"$LOG"
  return 0
}

# emit_run_result <issue> <session> <result>: one worker result row on the
# console (for the human log) and in the private file stall-check reads
# (ASK-7920 review). The console copy is for people; it is not the count.
emit_run_result() {
  local issue="$1" sid="$2" result="$3"
  say "run-result $issue session=$sid pr=$result"
  printf '%s run-result %s session=%s pr=%s\n' "$(TS)" "$issue" "$sid" "$result" \
    >>"$RUN_RESULTS"
}

emit_private_refusal() {
  local line="$1"
  printf '%s\n' "${COMMIT_REFUSED_OUT:-}" \
    | sed -n '/^🥊 [A-Za-z0-9_.-]\{1,40\}[: (]/p' >>"$RUN_RESULTS"
  printf '%s\n' "$line" >>"$RUN_RESULTS"
}

emit_edit_left_result() {
  local issue="$1" reason="$2" tree="$3" line
  line="$(printf '%s WARN: %s: %s: %s; edits left in %s' \
    "$(TS)" "$issue" "${REFUSED_FINAL_MARK:-}" "$reason" "$tree")"
  emit_private_refusal "$line"
}

# The no-eligible-ticket result (ASK-7920). A dispatch that finds nothing to
# work is a legitimate idle run, not a picked ticket that failed to ship.
emit_idle_result() {
  emit_run_result "${ONLY_ISSUE:-none}" none idle
}

# flush_run_tokens <pr>: write the pending run's token row with the PR it ended
# with, and log one `run-result` line keyed by session (ASK-6415). primary_run
# only marks the row pending; the PR is known at step 5, after the worker may
# have opened it itself (12 of 52 runs to 2026-12-04 had the worker open it, most
# after a timeout). The final flush in the loop body passes the current $PR_NUM;
# a no-PR run passes the outcome in $RUN_RESULT (ASK-7920), so an idle or verified
# no-op is not reported as a failed pr=none. Never move the flush after `done`:
# the loop is the right side of a pipe, so its variables die with it (PR #993
# review round 1).
flush_run_tokens() {
  [ -n "${RUN_TOKENS_ISSUE:-}" ] || return 0
  local pr="${1:-}" shown
  if [ -n "$pr" ]; then shown="$pr"; else shown="${RUN_RESULT:-none}"; fi
  emit_run_result "$RUN_TOKENS_ISSUE" "${RUN_TOKENS_SID:-none}" "$shown"
  record_run_tokens "${RUN_TOKENS_SID:-}" "$RUN_TOKENS_ISSUE" "${RUN_TOKENS_REPO:-}" "$pr"
  RUN_TOKENS_SID=""; RUN_TOKENS_ISSUE=""; RUN_TOKENS_REPO=""; RUN_RESULT=""
  return 0
}

# RUN_ELAPSED and RUN_TIMED_OUT are set on every return (ASK-5847): the caller
# has to know a run hit the wall clock to save its partial tree, and the exit
# code cannot say so (a TERM'd run and a run that failed with 143 look the same).
run_bounded() {  # run_bounded <seconds> <cmd...>
  local secs="$1"; shift
  local started="$SECONDS"
  set -m
  "$@" &
  local job=$!
  set +m
  ( sleep "$secs"; kill -0 "$job" 2>/dev/null && {
      echo "$(TS) TIMEOUT after ${secs}s; killing process group $job" >>"$LOG"
      kill -TERM -"$job" 2>/dev/null
      sleep 5
      kill -KILL -"$job" 2>/dev/null
    } ) &
  local watchdog=$!
  wait "$job"; local rc=$?
  kill "$watchdog" 2>/dev/null   # cancel the watchdog if the job finished first
  wait "$watchdog" 2>/dev/null
  # SYNCHRONOUS, and on the success path too: a job that exited 0 can still have
  # left a child behind, and the caller's next act is to dispatch another agent
  # into the same tree. run_bounded returning is the promise that the previous
  # run is over.
  reap_group "$job"
  RUN_ELAPSED=$((SECONDS - started))
  RUN_TIMED_OUT=0
  [ "$RUN_ELAPSED" -ge "$secs" ] && RUN_TIMED_OUT=1
  return "$rc"
}

# commit_runner_edits <tree> <issue> <subject>: the WORKER commits what a runner
# left uncommitted. Returns 0 only when it made a commit.
#
# TWO CALLERS, ONE REASON EACH (ASK-5847):
#   - Codex's workspace-write sandbox keeps .git read-only. Measured 2026-11-27 in
#     a probe worktree: "sandbox denied creation of Git's index.lock", and on
#     ASK-4431 the runner parked itself blocked:capability for 14 days over it.
#     The worker runs outside that sandbox, so Codex only edits and this commits.
#   - A run killed at the wall clock threw its tree away and the retry started
#     from scratch; a WIP commit lets the next attempt in this reused tree resume.
# THE SENTINELS NEVER RIDE ALONG, and .gitignore alone does not keep them out
# (PR #912 review round 1): it lists the three sentinels but not their .probe
# files. A committed probe reaches a public branch, and when the worker later
# consumes it the deleted tracked file reads dirty, so position_tree_on_pr_head
# refuses every later round. Every runner-to-worker file is excluded by pathspec.
# The commit hooks run (no --no-verify): a gate that refuses it is said, not dodged.
# ONE LIST (ASK-7806). The dispatch clear deletes RUNNER_DISPATCH_CLEARED, and
# every reader that asks "did the run leave a diff" filters through the excludes
# built from it. They were two hand-typed lists: chief tracked
# .sana-blocked-capability on main, the clear deleted it before every dispatch,
# already_done_exit did not filter it, and every no-change Chief answer read
# "the diff wins" and was charged (ASK-7669 escaped only by assume-unchanged).
RUNNER_DISPATCH_CLEARED=(.sana-needs-scope .sana-blocked-capability .sana-already-done .sana-dispute.json)
RUNNER_SENTINEL_EXCLUDES=()
for _s in "${RUNNER_DISPATCH_CLEARED[@]}" .codex-blocked-capability .linear-claims.json .sana-conflict-open; do
  RUNNER_SENTINEL_EXCLUDES+=(":(exclude)$_s*")
done
unset _s
# stage_runner_edits <tree>: the index holds every edit of the run and no sentinel.
stage_runner_edits() {
  local tree="$1"
  # Stage everything, then unstage the sentinels (ASK-7425). An exclude pathspec
  # that names a gitignored file (.linear-claims.json) makes `git add` exit 1, so
  # on ASK-7417 Ergo's tested edits were left uncommitted. A plain add never
  # stages an ignored file, and the reset takes back any unignored sentinel.
  # --sparse (ASK-7414, PR #1280): a sparse tree holding a file outside the cone
  # also makes a bare add exit 1; the real index keeps its skip-worktree bits.
  git -C "$tree" add -A --sparse -- . >>"$LOG" 2>&1 || return 1
  local staged_sentinels
  staged_sentinels="$(git -C "$tree" diff --cached --name-only -- "${RUNNER_SENTINEL_EXCLUDES[@]/#:(exclude)/}" 2>/dev/null)"
  [ -z "$staged_sentinels" ] || printf '%s\n' "$staged_sentinels" | while IFS= read -r f; do git -C "$tree" reset -q -- "$f" >>"$LOG" 2>&1; done
  return 0
}
commit_runner_edits() {
  local tree="$1" issue="$2" subject="$3"
  # One gate covers rework and the wall clock; both committed an open conflict (PR #1931).
  if conflict_open "$tree" >/dev/null && [ -z "${CONFLICT_SETTLE:-}" ]; then return 1; fi
  [ -n "${CONFLICT_SETTLE:-}" ] || [ -n "$(git -C "$tree" status --porcelain -- . "${RUNNER_SENTINEL_EXCLUDES[@]}" 2>/dev/null)" ] || return 1
  stage_runner_edits "$tree" || { say "WARN: $issue: git add failed in $tree; edits left uncommitted"; return 1; }
  [ -n "${CONFLICT_SETTLE:-}" ] || [ -n "$(git -C "$tree" diff --cached --name-only 2>/dev/null)" ] || return 1
  # Captured, then logged: the refusing check's name is the reason converge
  # reports and routes (ASK-7748). Ten refusals on 2026-12-21 reached the ledger
  # as "run exited 0 but opened no PR (no output)", which names no check.
  local commit_out commit_rc=0
  commit_out="$(git -C "$tree" commit -q -m "$subject ($issue)" 2>&1)" || commit_rc=$?
  [ -z "$commit_out" ] || printf '%s\n' "$commit_out" >>"$LOG"
  if [ "$commit_rc" -eq 0 ]; then
    say "$issue: the worker committed the runner's edits: $subject"
    return 0
  fi
  COMMIT_REFUSED_WHY="$(commit_refused_why "$commit_out")"
  # Kept whole for the one rework pass the Ergo seat gets (ASK-7806).
  COMMIT_REFUSED_OUT="$commit_out"
  # Unstage, so the reused tree's index does not carry a half-made commit into
  # the next run (PR #912 review round 2). The edits stay in the working tree.
  git -C "$tree" reset -q -- . >>"$LOG" 2>&1 || true
  say "WARN: $issue: the commit of the runner's edits was refused ($COMMIT_REFUSED_WHY; see $LOG); uncommitted edits await closeout in $tree"
  return 2
}

# Three pushes of the worker swallowed what a hook said, so no builder heard it (ASK-3829). They all go through here.
push_branch() {
  local rc=0
  PUSH_OUT="$(git -C "$TREE" push "$@" -u origin "HEAD:refs/heads/$BRANCH" </dev/null 2>&1)" || rc=$?
  if [ "$rc" -eq 0 ]; then PUSH_WHY=""; PUSH_KIND=""
  else
    PUSH_WHY="$(push_refused_why "$PUSH_OUT")"; PUSH_KIND="$(push_refused_kind "$PUSH_OUT")"
    [ -z "$PUSH_OUT" ] || printf '%s\n' "$PUSH_OUT" >>"$LOG"
  fi
  return "$rc"
}
# A waiting refusal must reach the next first build, not the build after it (ASK-3829).
hook_refuses_waiting_commit() {
  [ "$(git -C "$TREE" rev-list --count "origin/$DEFAULT_BRANCH..HEAD" 2>/dev/null || echo 0)" -gt 0 ] || return 1
  [ "$(git -C "$TREE" rev-parse HEAD 2>/dev/null)" != "$(git -C "$TREE" rev-parse -q --verify "origin/$BRANCH" 2>/dev/null)" ] || return 1
  ! push_branch --dry-run && [ "$PUSH_KIND" = "build" ]
}
# clear_refused_edits <tree> <issue> <reason>: after the final refusal, the
# runner's uncommitted edits must not be left in the reusable worktree. The
# rework pass has already had its one chance, so the edits are kept on a ref and
# the tree ends clean. The ticket carries the reason through COMMIT_REFUSED_WHY.
#
# NOT git stash (ASK-7872): refs/stash is one list for every worktree of a repo,
# so a "git stash pop" in the main checkout applied whatever this pushed last.
# A ref under refs/kipi/ is in no list that a plain git command reads. The kept
# commit has NO parent: with HEAD as parent, disk_janitor's "is this HEAD on any
# ref" question would answer yes for the wrong reason (PR #1069).
# The tree is emptied only of what that commit already holds: read-tree --reset -u
# removes the files that were staged, and leaves an ignored file or a sentinel.
#
# REFUSED_EDITS_REF tells already_done_exit that this run did leave a diff.
clear_refused_edits() {
  local tree="$1" issue="$2" reason="$3" msg ref snap
  [ -n "$(git -C "$tree" status --porcelain -- . "${RUNNER_SENTINEL_EXCLUDES[@]}" 2>/dev/null)" ] || return 0
  ref="refs/kipi/refused/$issue/$(date -u +%Y%m%dT%H%M%SZ)"
  msg="$issue: edits of a refused commit ($reason), built on $(git -C "$tree" rev-parse HEAD 2>/dev/null)"
  if stage_runner_edits "$tree" \
     && snap="$(git -C "$tree" write-tree 2>>"$LOG")" \
     && snap="$(git -C "$tree" commit-tree "$snap" -m "$msg" 2>>"$LOG")" \
     && git -C "$tree" update-ref "$ref" "$snap" >>"$LOG" 2>&1; then
    REFUSED_EDITS_REF="$ref"
    if git -C "$tree" read-tree --reset -u HEAD >>"$LOG" 2>&1; then
      say "$issue: $REFUSED_FINAL_MARK: $reason; uncommitted edits kept on $ref, tree is clean"
      emit_private_refusal "$(printf '%s %s: %s: %s; uncommitted edits kept on %s, tree is clean' "$(TS)" "$issue" "$REFUSED_FINAL_MARK" "$reason" "$ref")"
      return 0
    fi
  fi
  git -C "$tree" reset -q -- . >>"$LOG" 2>&1 || true
  say "WARN: $issue: $REFUSED_FINAL_MARK: $reason; could not keep the uncommitted edits on a ref, edits left in $tree"
  emit_edit_left_result "$issue" "$reason" "$tree"
  return 1
}

tgit() { git -C "$TREE" "$@"; }
conflict_open() { git -C "$1" rev-parse -q --verify refs/worktree/kipi-conflict 2>/dev/null; }  # MERGE_HEAD died; PR #1931 lost the round.
conflict_left() { local f marks main re='^(<{7}|\|{7}|={7}|>{7})( |$)'  # Renames kept marks untracked, so grep called them solved.
  main="$(conflict_open "$TREE")" || return 0
  while IFS= read -r -d '' f; do
    marks="$(tgit --literal-pathspecs grep --untracked --no-exclude-standard -hE "$re" -- "$f" 2>/dev/null)"
    marks="$(grep -vxFf <(tgit show "origin/$BRANCH:$f" 2>/dev/null | grep -E "$re" || true) <<<"$marks")"
    marks="$(grep -vxFf <(tgit show "$main:$f" 2>/dev/null | grep -E "$re" || true) <<<"$marks")"
    [ -z "$marks" ] || printf '%s\n' "$f"; done < <({ tgit grep -lzE "$re"; tgit grep --untracked -lzE "$re"; } 2>/dev/null | sort -zu)  # one search misses tracked files under an ignore rule
  grep . "$TREE/.sana-conflict-open" 2>/dev/null || true; }
conflict_print() { tree_fingerprint "$TREE"  # HEAD and open paths were missing; half files looked fresh.
  tgit rev-parse HEAD
  cat "$TREE/.sana-conflict-open" 2>/dev/null || true; }
conflict_start() { local main marked open="$TREE/.sana-conflict-open" ref=refs/worktree/kipi-conflict
  rm -f "$open" && main="$(tgit rev-parse "origin/$DEFAULT_BRANCH")" && tgit update-ref "$ref" "$main" >>"$LOG" 2>&1 || return 1
  tgit merge -q --no-edit "origin/$DEFAULT_BRANCH" >>"$LOG" 2>&1 && tgit update-ref -d "$ref" >>"$LOG" 2>&1 && return
  # No merge started: said here, or the closing line blames the push.
  tgit rev-parse -q --verify MERGE_HEAD >/dev/null 2>&1 || { tgit update-ref -d "$ref" >>"$LOG" 2>&1; return 1; }
  marked="$(conflict_left)"
  tgit -c core.quotePath=false diff --name-only --diff-filter=U|sort -u|grep -vxFf <(printf %s "${marked:+$marked$'\n'}") >"$open" || rm -f "$open"
  CONFLICT_PRINT="$(conflict_print)"; }
conflict_put_back() { local why="$1" head base="origin/$BRANCH"  # Early ref deletion stranded failed restores.
  local keep="refs/kipi/refused/$ISSUE/$(date -u +%Y%m%dT%H%M%SZ)-head" ref=refs/worktree/kipi-conflict g="$(tgit rev-parse --git-path rebase-merge)"
  clear_refused_edits "$TREE" "$ISSUE" "$why" && head="$(tgit rev-parse HEAD 2>/dev/null)" || return 1
  tgit merge-base --is-ancestor "$head" "$base" 2>/dev/null || tgit update-ref "$keep" "$head" >>"$LOG" 2>&1 || return 1
  [ ! -d "$g" ] && [ ! -d "${g%/*}/rebase-apply" ] || tgit rebase --quit >>"$LOG" 2>&1 || return 1
  tgit merge --quit >>"$LOG" 2>&1 || return 1
  tgit rev-parse -q --verify "$base" >/dev/null 2>&1 || base="origin/$DEFAULT_BRANCH"
  tgit checkout -q -B "$BRANCH" "$base" >>"$LOG" 2>&1 && rm -f "$TREE/.sana-conflict-open" && tgit update-ref -d "$ref" >>"$LOG" 2>&1 || return 1; }
conflict_fresh() { conflict_open "$TREE" >/dev/null || return 0  # The old head comparison rejected solved commits; open paths were missed.
  [ "$(conflict_print)" = "$CONFLICT_PRINT" ] && return 0
  conflict_put_back "the previous runner left this conflict round unfinished" && conflict_start; }
settle_conflict() { local rc="$1" main left head commit_rc=0 t="$TREE" m=.sana-conflict-open x=("${RUNNER_SENTINEL_EXCLUDES[@]}")
  main="$(conflict_open "$TREE")" || return 0
  [ -z "$CONFLICT_HELD" ] || return 1  # Re-asking after a failed put-back accepted the half file.
  if [ "$rc" != "0" ]; then CONFLICT_HELD="the builder exited $rc"
  elif [ "${RUN_TIMED_OUT:-0}" = "1" ]; then CONFLICT_HELD="the wall clock ended the round"
  elif [[ ${REFUSED:-}${SEAT_DOWN:-} || -f $t/.sana-needs-scope || -f $t/.sana-blocked-capability || -f $t/.codex-blocked-capability ]]; then
    CONFLICT_HELD="the builder refused or no runner answered"
  elif left="$(conflict_left)" && [ -n "$left" ]; then CONFLICT_HELD="conflict marks or undecided paths remain: $left"
  else
    if [ -n "$(tgit status --porcelain -- . "${x[@]}" 2>/dev/null)" ] || tgit rev-parse -q --verify MERGE_HEAD >/dev/null 2>&1; then
      CONFLICT_SETTLE=1 commit_runner_edits "$t" "$ISSUE" "conflict resolution, committed by the worker" || commit_rc=$?; fi
    head="$(tgit rev-parse HEAD 2>/dev/null)"
    if [ "$commit_rc" != "0" ]; then CONFLICT_HELD="the resolution commit was refused: ${COMMIT_REFUSED_WHY:-git add failed}"
    elif [ -z "$head" ] || ! tgit merge-base --is-ancestor "$main" "$head" \
         || ! tgit merge-base --is-ancestor "origin/$BRANCH" "$head" || tgit ls-files --error-unmatch "$m" >/dev/null 2>&1; then
      CONFLICT_HELD="the head does not contain both parents, or it tracks .sana-conflict-open"
    else rm -f "$t/$m"
      tgit update-ref -d refs/worktree/kipi-conflict >>"$LOG" 2>&1 && say "$ISSUE: the conflict with $DEFAULT_BRANCH is solved" && return 0
      CONFLICT_HELD="the conflict state ref could not be deleted"; fi
  fi; conflict_put_back "$CONFLICT_HELD"
  return 1; }
# tree_fingerprint <tree>: one line that changes when any edit a runner could
# make changes (tracked diff, status, untracked file bytes), sentinels excluded.
# The second runner's commit is taken only when this moved across its run, so
# leftovers it did not touch never score as a continuation (PR #912 rounds 1-2).
tree_fingerprint() {
  {
    git -C "$1" status --porcelain -- . "${RUNNER_SENTINEL_EXCLUDES[@]}"
    git -C "$1" diff HEAD -- . "${RUNNER_SENTINEL_EXCLUDES[@]}"
    git -C "$1" ls-files -o --exclude-standard -- . "${RUNNER_SENTINEL_EXCLUDES[@]}" \
      | while IFS= read -r f; do cksum "$1/$f"; done
  } 2>/dev/null | cksum
}

# edits_in_last_10m <tree>: how many tracked-or-new files changed in the last 10
# minutes, for the run-duration line. Empty when it cannot tell.
edits_in_last_10m() {
  [ -d "$1" ] || return 0
  find "$1" -path "$1/.git" -prune -o -type f -mmin -10 -print 2>/dev/null | grep -c . || true
}

# codex_runner_note <issue>: what every second-seat prompt carries (ASK-5847). Codex
# cannot commit (read-only .git, see commit_runner_edits) and its Linear connector
# needed reauth on 2026-11-27, so the issue's DoR and comments travel in the
# prompt and the prompt says not to call Linear or git commit.
door_build_note() {  # appended to the prompt of a fleet-run.sh build (ASK-7393)
  printf '\n\n%s\n' "RUNNER NOTE (the worker, not the ticket): you are the build runner. Edit files and run tests only. Do NOT git commit, git push, open a PR or merge: the worker commits your edits and opens the PR after you exit, and the OpenCode safety bridge refuses push, merge and writes under the dot-claude directory. If a step needs one of those, say which in your last message."
}

codex_runner_note() {
  local brief
  brief="$(python3 "$SYNC" comments "$1" --with-description 2>/dev/null | head -c 16000)"
  [ -n "$brief" ] || brief="(the worker could not read $1 from Linear this run; work from the branch and its PR)"
  printf '%s' "
RUNNER RULES FOR THE SECOND RUNNER (they override any step above that says otherwise):
- Do NOT call Linear (no MCP, no linear-sync.py, no kipi linear). The issue is below.
- Do NOT run git add or git commit (a Codex sandbox keeps .git read-only). Edit files
  only. The worker commits what you leave in the tree when you exit.

=== $1, read by the worker from Linear ===
$brief"
}

# second_seat_run <prompt> <commit label> [wip]: the prompt on the first link of
# SECOND_RUNNER_CHAIN that ANSWERS, in this pass (RULE-2026-11-06-C, ASK-3817).
#
# THE ONE WALKER. Both places that hand a ticket to another runner call it: the hand-over
# after a capability refusal, and cap-ladder rung 2. Each used to launch Codex itself, so
# each had its own idea of "Codex is down": one held every noted ticket for a day (959
# skips on 22 tickets, 2026-12-19 to 23), the other charged the ticket (52 of 88 runs).
#
# DOWN MEANS THE LINK DID NOT ANSWER: no login here (exit 76), a machine refusal
# codex_env_reason knows, or a failed exit that left no edit, no commit and no refusal
# file, the last link included (PR #1550 round 1: a crashed Opus parked the ticket).
# Everything else is an ANSWER, a refusal included, and
# belongs to the runner that gave it. The stand-in's answers used to be filed as a Codex
# outage: 33 of 33 in those four days, and that is what kept the hold alive.
#
# A timeout is not "down": a run that worked for the whole wall clock is not repeated on
# the next link. `wip` leaves a timed-out tree to the caller's own WIP commit.
#
# Sets SEAT_NAME (who answered), SEAT_DOWN ("" or every link's reason). Returns that
# link's exit code; its output is in RUN_OUT_FILE.
bedrock_answer_link() {  # <run output> -> the link fleet-run.sh reports it built on
  sed -n 's/^fleet-run: built on \([^ ]*\).*/\1/p' "$1" 2>/dev/null | head -1
}
mark_runner_asked() {  # <link>: one ask per runner per pass (ASK-3817)
  case " ${SECOND_RUNNER_ASKED:-} " in
    *" $1 "*) ;;
    *) SECOND_RUNNER_ASKED="${SECOND_RUNNER_ASKED:+$SECOND_RUNNER_ASKED }$1" ;;
  esac
}
record_bedrock_run() {  # <requested link> <run output> <rc> -> sets BUILT_NAME
  local requested="$1" out="$2" rc="$3" actual
  actual="$(bedrock_answer_link "$out")"
  [ -n "$actual" ] || actual="$requested"
  # fleet-run.sh can answer with the other Bedrock link. A fall asked both links,
  # while an answer on the asked link leaves the other one for the second runner.
  mark_runner_asked "$requested"
  mark_runner_asked "$actual"
  case "$actual" in *kimi*) BUILT_NAME="Kimi" ;; *) BUILT_NAME="Ergo" ;; esac
  if [ "$rc" = "75" ] || [ "${BEDROCK_ASKED:-}" = "all" ]; then
    BEDROCK_ASKED="all"
  else
    if [ "$actual" != "$requested" ]; then BEDROCK_ASKED="all"; else BEDROCK_ASKED="$requested"; fi
  fi
}
second_seat_run() {
  local prompt="$1" label="$2" wip="${3:-}" link cmd settings run_prompt tree_was head moved why rc=1 commit_rc=0 falls="" BUILT_NAME="" attempted=""
  SEAT_NAME=""; SEAT_DOWN=""
  for link in $SECOND_RUNNER_CHAIN; do
    # ONE PASS ASKS EACH RUNNER ONCE (ASK-3817). Rung 2 and the capability
    # hand-over can both walk this chain in one pass; a link already asked is
    # not asked again, whether it answered or was down.
    case " ${SECOND_RUNNER_ASKED:-} " in *" $link "*) continue ;; esac
    attempted=1
    mark_runner_asked "$link"
    # A Bedrock link this pass already asked is not asked again. The door already
    # walked the rest when it exited 75, so that also skips every later one.
    if [ "${link#bedrock:}" != "$link" ]; then
      if [ "${BEDROCK_ASKED:-}" = "all" ] || [ "${BEDROCK_ASKED:-}" = "$link" ]; then
        continue
      fi
      # The door falls to the row's other links by itself: it is told which ones this pass asked.
      cmd="KIPI_LINKS_ASKED='$SECOND_RUNNER_ASKED' KIPI_AGENT='$AGENT' KIPI_DISPATCHED_ISSUE='$ISSUE' bash '$SCRIPT_DIR/fleet-run.sh' build --model '$link' --dir '$TREE' --"
      settings=""; run_prompt="$prompt$(door_build_note)"
    elif [ "${link#codex:}" != "$link" ]; then
      # Only a Claude seat takes --settings: the guard set of Sana's own run, read again for
      # this moment (ASK-3529). A Codex argv has no such flag.
      cmd="${CODEX_CMD//@LINK@/$link}"; settings=""; SEAT_NAME="Codex"; run_prompt="$prompt"
    else
      cmd="$SECOND_RUNNER_FALLBACK"; settings="$(guard_settings_now)"
      SEAT_NAME="Opus, standing in for Codex (unavailable)"; run_prompt="$prompt"
    fi
    conflict_fresh || return 1
    tree_was="$(tree_fingerprint "$TREE")"; head="$(git -C "$TREE" rev-parse HEAD 2>/dev/null || true)"; moved=""
    : > "$RUN_OUT_FILE" 2>/dev/null || true
    run_bounded "$TIMEOUT_SECONDS" bash -c "set -o pipefail; cd '$TREE' && $cmd \"\$1\" \${2:+--settings \"\$2\"} </dev/null 2>&1 | tee -a '$LOG' > '$RUN_OUT_FILE'" _ "$run_prompt" "$settings"
    rc=$?
    if [ "${link#bedrock:}" != "$link" ]; then
      # fleet-run.sh names the link that actually ran, so a Kimi answer is not
      # booked as Ergo and the hand-over does not ask Kimi a second time.
      record_bedrock_run "$link" "$RUN_OUT_FILE" "$rc"
      SEAT_NAME="$BUILT_NAME, standing in for Codex (unavailable)"
    elif [ "${link#codex:}" != "$link" ]; then
      # A dead login is remembered through the one writer, or each ticket asks it again. This run
      # uses the login's own model; its refusal says nothing about the model the reviewer names.
      # rmcp is the Canva sign-in, on every run: it is no reason to close a login.
      python3 "$SCRIPT_DIR/model_route.py" seat result --link "$link" --model default --rc "$rc" \
        --why "$(grep -aE '^([0-9TZ:.-]+ )?ERROR' "$RUN_OUT_FILE" 2>/dev/null | grep -v rmcp | tail -1)" >/dev/null 2>&1 || true
    fi
    # The runner edits, the worker commits, before anything is scored on HEAD moving.
    # Only on a tree THIS link changed: leftovers are nobody's continuation (PR #912).
    if [ "$(tree_fingerprint "$TREE")" != "$tree_was" ]; then
      moved=1
      commit_rc=0
      { [ "${RUN_TIMED_OUT:-0}" = "1" ] && [ -n "$wip" ]; } \
        || commit_runner_edits "$TREE" "$ISSUE" "$SEAT_NAME $label edits, committed by the worker" || commit_rc=$?
      # rc 2 is a commit the hooks refused: what is left of it after the chain is cleared
      # like a build's refused edits (ASK-7777). Not when the wall clock ended the runner:
      # that half-done tree is where the next attempt starts, and nothing reopens a stash.
      [ "$commit_rc" != "2" ] || [ "${RUN_TIMED_OUT:-0}" = "1" ] || COMMIT_REFUSED_FINAL=1
    fi
    [ "$(git -C "$TREE" rev-parse HEAD 2>/dev/null || true)" = "$head" ] || moved=1
    [ "${RUN_TIMED_OUT:-0}" != "1" ] || return "$rc"
    if [ "${link#bedrock:}" != "$link" ] && [ "$rc" = "75" ]; then
      why="bedrock is unreachable"
    elif [ "$rc" = "76" ]; then
      why="no login on this machine"
    elif why="$(codex_env_reason "$(cat "$RUN_OUT_FILE" 2>/dev/null)" "$rc")"; then
      why="${why:-a machine refusal}"
    elif [ "$rc" != "0" ] && [ -z "$moved" ] && [ ! -f "$TREE/.codex-blocked-capability" ] \
         && [ ! -f "$TREE/.sana-blocked-capability" ] \
         && [ ! -f "$TREE/.sana-needs-scope" ]; then
      why="exited $rc with no answer"
    else
      # An ANSWER, including a refusal. The later hand-over finds every link
      # already asked; it must read this answer, not an empty walk as an outage.
      # A scope refusal is an answer, not a failed run: on rung 2 the caller charges any rc but 0.
      [ ! -f "$TREE/.sana-needs-scope" ] || rc=0
      SECOND_RUNNER_LAST_ANSWER="$SEAT_NAME"
      SECOND_RUNNER_LAST_RC="$rc"
      return "$rc"
    fi
    falls="${falls:+$falls; }$link: $why"
    second_runner_outage_log "$link" "$why"
    say "$ISSUE $link is unavailable ($why)"
  done
  if [ -z "$attempted" ] && [ -n "${SECOND_RUNNER_LAST_ANSWER:-}" ]; then
    # Rung 2 already asked the whole chain and its last link answered. This
    # hand-over has nothing left to launch; it is still that runner's answer.
    SEAT_NAME="$SECOND_RUNNER_LAST_ANSWER"
    SEAT_DOWN=""
    return "${SECOND_RUNNER_LAST_RC:-0}"
  fi
  SEAT_DOWN="${falls:-no runner on the chain}"
  return "$rc"
}

# One line per link per day in fleet-run.log, and nothing else: the outage opens no
# ticket, pages nobody and writes no state another ticket reads (RULE-2026-11-06-C).
second_runner_outage_log() {  # <link> <why>
  local log="$STATE_DIR/fleet-run.log" day; day="$(date -u +%F)"
  grep "^$day" "$log" 2>/dev/null | grep -qF "second runner outage: $1:" && return 0
  printf '%s second runner outage: %s: %s\n' "$(TS)" "$1" "$2" >> "$log" 2>/dev/null || true
}

# EVERY LINK IS DOWN, OPUS INCLUDED: say it once, charge nothing, go on to the next
# ticket. env_halt is what converge.sh reads to charge and page nothing for a run no
# runner answered; halted_pickup_noted keeps one pickup note per outage. The touched
# file only ORDERS the pick (pick_order_key): for an hour every other ticket goes first,
# then this one is ordinary again. It is offered the whole time, so it is not a hold.
second_seats_down() {  # <issue>
  say "$1 the second runner is unavailable: every second runner is down ($SEAT_DOWN) -- a condition of the machine, not of this issue. NOT parking it, no attempt charged, other tickets go first for an hour."
  python3 "$LEDGER" "$ATTEMPTS" claim-flag "$1" halted_pickup_noted >/dev/null 2>&1 || true
  python3 "$LEDGER" "$ATTEMPTS" claim-flag "$1" env_halt >/dev/null 2>&1 || true
  mkdir -p "$STATE_DIR/second-runner-down" 2>/dev/null && touch "$STATE_DIR/second-runner-down/$1" 2>/dev/null || true
}

# reap_group <pgid>: return only when that process group is empty.
#
# `kill -0 -- -<pgid>` is the read, not `ps`: it answers "does any process in
# this group still exist" with the same permission check the kills use. The
# common case is an already-empty group, which costs one syscall and no wait.
#
# TERM first with the same 5s grace the watchdog uses -- a child mid-write gets
# the same chance to flush it had before -- then KILL, which cannot be ignored.
# Both loops are bounded: this runs on the worker's critical path, and a reaper
# that can hang is a worse failure than the leak it fixes.
reap_group() {
  local pgid="$1" i=0
  kill -0 -- -"$pgid" 2>/dev/null || return 0
  echo "$(TS) reaping leftover process group $pgid" >>"$LOG"
  kill -TERM -- -"$pgid" 2>/dev/null
  while [ "$i" -lt 20 ] && kill -0 -- -"$pgid" 2>/dev/null; do sleep 0.25; i=$((i+1)); done
  kill -0 -- -"$pgid" 2>/dev/null || return 0
  kill -KILL -- -"$pgid" 2>/dev/null
  i=0
  while [ "$i" -lt 20 ] && kill -0 -- -"$pgid" 2>/dev/null; do sleep 0.1; i=$((i+1)); done
  if kill -0 -- -"$pgid" 2>/dev/null; then
    echo "$(TS) WARNING: process group $pgid survived SIGKILL" >>"$LOG"
  fi
}

# --- FETCH ONCE, BEFORE ANY WORKTREE EXISTS ---------------------------------
# ASK-211 (sp-28ced3d6). This script used to contain no `git fetch` at all: it
# cut every worktree from whatever local origin/main ref happened to be lying
# around, so the agent was dispatched against a base that could be arbitrarily
# old. Observed 2026-07-27 -- ASK-150 was sent to resolve a conflict against
# main, merged 3b60af0, and the conflict survived because main was already
# 72c782d. The agent did the right thing to the wrong target and two rounds
# were burned.
#
# ONCE PER RUN, not per issue: origin does not move meaningfully inside one run,
# and a 50-issue board would otherwise pay 50 network round-trips to learn the
# same thing. Placed above the picker so no code path can create a worktree
# before it.
#
# A fetch failure is environmental (self-healing-retry.md rule 5), so it stops
# on attempt 1 and is NOT counted against any issue. Continuing would be worse
# than stopping: the whole point is that a stale base silently produces
# plausible work aimed at the wrong target, and the run could not push or open
# a PR against an unreachable origin anyway.
#
# IT PAGES AND EXITS 9, it does not stop quietly (PR #22 review round 3,
# finding 1 -- major). The first version of this guard was `say` + `exit 0`,
# which made an expired credential at 3am byte-for-byte indistinguishable from a
# healthy run with nothing ready: same rc, no Slack, one line in a log nobody
# reads. The issue never became stuck either, because MAX_ATTEMPTS only counts
# DISPATCHED runs. Rule 5 says surface it IMMEDIATELY, and a log line is not
# surfacing.
#
# 9, not 1: 1 is the usage error above, and a caller has to be able to tell an
# environment that is down from a worker that was invoked wrong.
if ready_only; then
  # No worktree is cut in this mode, so there is no base that could go stale --
  # and a failed fetch here would page Sana from a run that only counted.
  :
elif ! git -C "$TARGET_REPO" fetch --quiet origin 2>>"$LOG"; then
  say "INFRA: git fetch failed in $TARGET_REPO. Stopping before any worktree is cut from a stale base."
  bash "$NOTIFY" "worker: git fetch failed in $TARGET_REPO -- the run did NO work. Check credentials/network." 2>/dev/null || true
  exit 9
fi

# --- THE TARGET'S DEFAULT BRANCH, DERIVED ONCE (ASK-3550) ---------------------
# This worker said "origin/main" in seven places. Two client repos opted in under
# RULE-2026-10-30-A default to `master` and have no origin/main at all, so every
# issue there died at `git worktree add` with "INFRA: could not create worktree"
# (measured 2026-10-31, test-worker-default-branch.sh case A). Every base, PR
# target and freshness check below reads $DEFAULT_BRANCH instead.
#
# Three sources, cheapest first, all read-only (test-repo-preflight case 2h
# allowlists the git verbs aimed at the target): origin/HEAD, which a clone
# records but a fetch never creates; the remote's own HEAD via ls-remote, which
# the fetch above just proved reachable; then GitHub's answer, scoped by the
# pinned slug like every other gh call here.
#
# FAIL CLOSED. Guessing "main" is the defect being removed; with no answer the
# run stops before any tree is cut, says why and pages, same as a failed fetch.
if ready_only && [ -z "$MOVER_OF" ]; then
  # Nothing below the pick runs in this mode, so no base is ever used. The three
  # lookups below, two of them network calls, buy nothing here, and the
  # fail-closed exit would page Sana from a run that only counted.
  DEFAULT_BRANCH=""
else
  DEFAULT_BRANCH="$(git -C "$TARGET_REPO" rev-parse --abbrev-ref origin/HEAD 2>/dev/null)"
  DEFAULT_BRANCH="${DEFAULT_BRANCH#origin/}"
  [ "$DEFAULT_BRANCH" = "HEAD" ] && DEFAULT_BRANCH=""
  if [ -z "$DEFAULT_BRANCH" ] \
     || ! git -C "$TARGET_REPO" rev-parse --verify -q "origin/$DEFAULT_BRANCH" >/dev/null 2>&1; then
    DEFAULT_BRANCH="$(git -C "$TARGET_REPO" ls-remote --symref origin HEAD 2>/dev/null \
      | awk '/^ref:/ { sub("refs/heads/", "", $2); print $2; exit }')"
  fi
  if { [ -z "$DEFAULT_BRANCH" ] \
       || ! git -C "$TARGET_REPO" rev-parse --verify -q "origin/$DEFAULT_BRANCH" >/dev/null 2>&1; } \
     && [ -n "${TARGET_SLUG:-}" ]; then
    DEFAULT_BRANCH="$(gh api "repos/$TARGET_SLUG" --jq .default_branch 2>/dev/null | tr -d '[:space:]')"
  fi
  if [ -z "$DEFAULT_BRANCH" ] \
     || ! git -C "$TARGET_REPO" rev-parse --verify -q "origin/$DEFAULT_BRANCH" >/dev/null 2>&1; then
    say "INFRA: cannot determine the default branch of $TARGET_REPO (no existing branch named by origin/HEAD, the remote's HEAD, or GitHub for '${TARGET_SLUG:-no slug}'; last answer '${DEFAULT_BRANCH:-none}'). Stopping before any worktree is cut from a guessed base."
    bash "$NOTIFY" "worker: cannot determine the default branch of $TARGET_REPO -- the run did NO work. Do: check the default branch on GitHub for ${TARGET_SLUG:-this repo} exists, then in that repo run git remote set-head origin --auto" 2>/dev/null || true
    exit 9
  fi
fi
export DEFAULT_BRANCH

# --- repo identity, for the project-scope filter -----------------------------
# The worker cuts EVERY worktree from $TARGET_REPO (which defaults to $SKEL). An issue filed against
# another repo can therefore never reach a terminal state here: the agent lands
# in kipi-system, cannot find the files the DoR names, and exits 0 with no diff.
# Measured against the live board 2026-07-30: of 29 ready issues, 11 were the
# kipi-system project and 18 were for repos this checkout cannot check out --
# under two thirds of the worker's own queue was undispatchable by construction.
# The GraphQL query below has selected project{name} the whole time; nothing read it.
#
# DERIVED, never hardcoded: this same script runs from other skeletons, and a
# literal "kipi-system" would empty every other instance's queue while silently
# disabling the filter here. basename of the checkout is the convention the
# fleet already uses (instance dir name == Linear project name).
#
# KIPI_LINEAR_PROJECT is the override for the instance where those two names
# legitimately differ. It is also the test seam.
# basename is the LAST resort, not the first. instance-registry.json maps every
# instance path to its name, and that name IS the Linear project name -- while the
# directory very often is not:
#   <Persona>_strategy   -> .../<persona>/projects/strategy (basename: strategy)
#   <Persona>_product    -> .../<persona>/projects/product  (basename: product)
#   <Persona>_consultant -> .../consulting                  (basename: consulting)
# Three of the first three checked. Shipping basename alone would have made this
# filter reject every issue on those instances -- caught loud by the MISCONFIG
# guard below rather than as a silently empty queue, but still wrong.
#
# Order: explicit env override, then the registry, then basename.
# ONE REGISTRY READ, TWO FACTS (ASK-729). sp-421fa27d already records that the
# project-name derivation is duplicated between this script and
# spillover-promote.py. Reachability needs the SAME registry, so the fix was
# either a second reader here or one read that answers both questions. This is
# the second: it returns this repo identity AND the set of project names whose
# checkout exists on this machine, from a single parse.
#
# The path being looked UP is the target; the registry doing the looking up is
# always the skeleton. An instance carries no instance-registry.json, so
# reading it from the target would fall through to basename for every repo and
# quietly re-break the filter for exactly the three instances named below.
#
# registry_ok is carried explicitly and is NOT the same as an empty list. An
# unreadable registry means reachability is UNKNOWN, and reporting unknown as
# unreachable would fire a loud false alarm on every project at once -- the
# failure mode this issue exists to remove, pointed the other way.
#
# THE ALIAS IS A FIELD, NOT A GUESS (ASK-840). The row's `name` was read as if it
# WERE the Linear project name. Nothing ever required those two namespaces to
# agree, and measured against the live board on 2026-08-15 they do not: two rows
# whose checkouts were on disk that minute carried registry names spelled
# differently from their board projects, and 17 of the 44 issues reported
# UNREACHABLE were on them. The log told the operator to clone repos he already
# had. `linear_project` states the mapping instead of deriving it, because a
# name-derivation guess is what produced the bug and a smarter guess would only
# move the day it breaks.
#
# ONE DERIVATION, BOTH QUESTIONS. linear_project() below answers "what is this
# row called on the board" for the repo-identity lookup AND for the reachability
# set. Deriving the same logical value two ways is how the two sides drifted in
# the first place, so there is exactly one function and both callers use it.
# ONE MODULE, THREE CONSUMERS (ASK-1951). This block used to carry the derivation
# inline. ASK-1951 needed a THIRD reader -- linear-route-reachability-check.py,
# the meter for issues sitting on a project no checkout backs -- and a retyped
# copy of a derivation agrees on the day it is written and then diverges in
# silence, which is the defect ASK-729 and ASK-840 each already paid for. So the
# derivation moved to linear_registry.py and both sides import it.
#
# THE SKELETON ROW IS A CHECKOUT (ASK-1951). The inline version iterated
# reg["instances"] only. `skeleton` is a SIBLING key, so this repo's own board
# project -- kipi-system, the busiest on the board -- resolved to no checkout at
# all, and every instance worker reported its 124 dispatchable issues UNREACHABLE
# while the checkout sat on disk. Measured 2026-09-26: 124 of the 137 issues this
# derivation called unreachable were that one project. linear_registry._rows()
# yields the skeleton row, which is the whole fix.
#
# WHO OWNS THE UNSET POPULATION (codex PR #215 round 6, major). A founder-routed
# issue with no project is claimed by no repo, so an earlier round widened
# founder_scope to include unset -- in EVERY instance at once. All 23 workers
# then paged about the same issue into one Linear queue, each with its own
# ledger, so the dedup could not collapse them and the operator got N tickets to
# close by hand. Exactly one worker has to own it, and the registry already
# DECLARES which one: `skeleton.linear_project`, returned as skeleton_project.
# THE PRIVATE OVERLAY IS DEFAULTED HERE, AS IT IS IN kipi-dispatch.sh (ASK-5408).
# Only the dispatcher exported KIPI_DISPATCH_TARGETS, so a hand-run worker (and
# `kipi work --dry`) saw no pinned remote for any client repo and printed "290
# issues REFUSED (remote,credentials,branch-protection)" for repos the dispatcher
# enters. That false alarm happened twice (ASK-3636 was canceled as operator
# error on 2026-11-01), which makes the instrument the defect. Same default path
# and explicit-value-wins rule as the dispatcher, plus ONE extra clause: this
# script's own fixture seam is KIPI_SKEL, which the dispatcher never uses. A test
# that sets KIPI_SKEL or KIPI_DISPATCH_REGISTRY must never read the live overlay.
dispatch_targets_default() {
  if [ -n "${KIPI_DISPATCH_TARGETS+x}" ]; then
    printf '%s' "$KIPI_DISPATCH_TARGETS"
  elif [ -z "${KIPI_DISPATCH_REGISTRY:-}" ] && [ -z "${KIPI_SKEL:-}" ]; then
    printf '%s' "$HOME/.config/kipi/dispatch-targets.json"
  fi
}
KIPI_DISPATCH_TARGETS="$(dispatch_targets_default)"
export KIPI_DISPATCH_TARGETS
REGISTRY_FACTS="$(SKEL_PATH="$TARGET_REPO" REG="$SKEL/instance-registry.json" \
  OVERLAY="$KIPI_DISPATCH_TARGETS" MOD_DIR="$SCRIPT_DIR" python3 - <<'PY' 2>/dev/null
import json, os, sys
sys.path.insert(0, os.environ["MOD_DIR"])
import linear_registry
print(json.dumps(linear_registry.registry_facts(
    os.environ["REG"], os.environ["SKEL_PATH"], os.environ.get("OVERLAY") or None)))
PY
)"
_facts_get() { printf '%s' "$REGISTRY_FACTS" | python3 -c "import json,sys;d=json.load(sys.stdin);v=d.get('$1');print('\n'.join(v) if isinstance(v,list) else v)" 2>/dev/null; }
# Structured facts travel as JSON. _facts_get flattens a list to newlines, which
# silently mangles a list of objects into the string "[object]"-shaped nonsense.
_facts_json() { printf '%s' "$REGISTRY_FACTS" | python3 -c "import json,sys;print(json.dumps(json.load(sys.stdin).get('$1')))" 2>/dev/null; }

REPO_PROJECT="${KIPI_LINEAR_PROJECT:-}"
[ -n "$REPO_PROJECT" ] || REPO_PROJECT="$(_facts_get name)"
[ -n "$REPO_PROJECT" ] || REPO_PROJECT="$(basename "$TARGET_REPO")"
export REPO_PROJECT

LOCAL_REPOS="$(_facts_json local_repos)"
REGISTRY_OK="$(_facts_get ok)"
# Empty when the registry is unreadable, or on an instance that carries none.
# The picker treats empty as "nobody declared an owner", which narrows the scope
# rather than widening it -- see founder_scope.
SKELETON_PROJECT="$(_facts_get skeleton_project)"
REPO_ROUTES="$(_facts_json repo_routes)"
export LOCAL_REPOS REGISTRY_OK SKELETON_PROJECT REPO_ROUTES

# --- the open PRs, for the rework offer and the release (ASK-3826) ---------------------------
# Counted BEFORE the pick because the picker below holds the board, and the
# ceiling needs the board to judge each PR's ticket. One gh call, -q so an
# empty answer means no open PRs (real gh prints nothing for an empty list
# under -q, and so does every fixture stub that models no PRs). A non-zero
# exit means the pile was NOT counted, and the block before the issue loop
# then starts nothing. Not asked under --issue: an explicit issue is a driver
# override (converge, the redrives), the same rule the picker keeps.
# NOT ASKED WITHOUT A SLUG EITHER. An empty $KIPI_GH_REPO_ARGS binds gh to the
# process cwd, so the list would describe whatever checkout the caller stood
# in, not the target: the first run of test-worker-project-scope.sh (a fixture
# with a local-path origin, run from a kipi-system checkout) counted the REAL
# 8 open kipi-system PRs as the fixture repo pile and started nothing. A target
# with no GitHub slug has no PRs gh can name; every dispatch target carries a
# pinned remote (kipi-dispatch.sh fleet_candidates).
WIP_OWN_RC=""; WIP_OWN_PRS=""; WIP_GH_ERRLINE=""
if [ -z "$ONLY_ISSUE" ] && [ -z "$TARGET_SLUG" ]; then
  say "WIP: $TARGET_REPO has no GitHub slug, so its open PRs are not read: no rework is offered and none is closed"
elif [ -z "$ONLY_ISSUE" ]; then
  # gh's own words are kept for the page (PR #613 review round 1, major 1:
  # 2>/dev/null left the operator "exited 1" and nothing else).
  WIP_GH_ERRF="$(mktemp "${TMPDIR:-/tmp}/kipi-wip-gh.XXXXXX" 2>/dev/null)" || WIP_GH_ERRF="/dev/null"
  # shellcheck disable=SC2086  # unquoted on purpose: empty must expand to nothing
  WIP_OWN_PRS="$(gh pr list $KIPI_GH_REPO_ARGS --state open --limit 200 \
    --json number,headRefName,createdAt,url \
    -q '.[] | [.number, .headRefName, .createdAt, .url] | @tsv' 2>"$WIP_GH_ERRF")"
  WIP_OWN_RC=$?
  WIP_GH_ERRLINE="$(head -1 "$WIP_GH_ERRF" 2>/dev/null | tr -d '\r' | cut -c1-200)"
  [ "$WIP_GH_ERRF" = "/dev/null" ] || rm -f "$WIP_GH_ERRF"
fi
export WIP_OWN_RC WIP_OWN_PRS
export PICK_SLUG="$TARGET_SLUG"   # its own name: a child script must not inherit TARGET_SLUG

# --- pick ready issues ------------------------------------------------------
_ICEBOX_WRITES=0; { [ "$APPLY" = "1" ] || [ "$ICEBOX_ONLY" = "1" ]; } && _ICEBOX_WRITES=1
PICKED="$(KIPI_ICEBOX_APPLY="$_ICEBOX_WRITES" KIPI_MAX_ATTEMPTS="$MAX_ATTEMPTS" KIPI_ICEBOX_READ_ONLY="${READY_JSON:-0}" python3 - "$ONLY_ISSUE" "$STATE_DIR" <<'PY'
import importlib.util, json, os, sys, pathlib
from datetime import datetime, timezone
here = pathlib.Path(os.environ["SCRIPT_DIR"])
spec = importlib.util.spec_from_file_location("ls", here / "linear-sync.py")
ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)
sys.path.insert(0, str(here)); import exec_ticket_gate as gate
only = (sys.argv[1] or "").strip()
state_dir = sys.argv[2] if len(sys.argv) > 2 else ""
now = datetime.now(timezone.utc)

# ASK-4617: keep a landed part inside the 4000 characters step 0 reads.
def step0_text(issue):
    description = issue.get("description") or ""
    landed = [label for done, label in gate.ticket_parts(description) if done]
    lead = f"- [x] {landed[0]}\n\n" if landed else ""
    return f"{issue.get('title') or ''}\n\n{lead}{description}"[:4000]

Q = """query($t:ID!,$a:String){issues(filter:{team:{id:{eq:$t}}},first:250,after:$a){
 nodes{id identifier title description state{name type} startedAt project{name}
       priority createdAt dueDate
       labels{nodes{name}}} pageInfo{hasNextPage endCursor}}}"""
try:
    tid = ls.graphql('query{teams(filter:{key:{eq:"ASK"}}){nodes{id}}}',{})["teams"]["nodes"][0]["id"]
except Exception as exc:
    print(json.dumps({"infra_error": str(exc)[:200]})); raise SystemExit(0)

issues, after = [], None
while True:
    p = ls.graphql(Q, {"t": tid, "a": after})["issues"]
    issues += p["nodes"]
    if not p["pageInfo"]["hasNextPage"]: break
    after = p["pageInfo"]["endCursor"]

# The finish line of each project (ASK-8352), asked once and not with each ticket: the board
# holds thousands. An unread list starts nothing. Only a test server may leave it out.
try:
    _projects = ls.graphql("query{projects(first:250){nodes{name content} pageInfo{hasNextPage}}}", {}).get("projects")
    if _projects is None and not os.environ.get("KIPI_LINEAR_API_URL"):
        raise ValueError("the answer has no projects")
    if _projects and _projects["pageInfo"]["hasNextPage"]:
        raise ValueError("more than 250 projects, so some were not read")
except Exception as exc:
    print(json.dumps({"infra_error": "project finish lines unread: " + str(exc)[:160]})); raise SystemExit(0)
project_end = {n["name"]: gate.project_end_problem(n.get("content")) for n in (_projects or {}).get("nodes", [])}

repo_project = os.environ["REPO_PROJECT"]
# Reachability, from the SAME registry read that produced repo_project (ASK-729),
# now carrying the board name, the path and the pinned remote per row (ASK-840).
try:
    local_repos = json.loads(os.environ.get("LOCAL_REPOS") or "[]") or []
except Exception:
    local_repos = []
local_by_project = {r["project"]: r for r in local_repos if r.get("project")}
registry_ok = os.environ.get("REGISTRY_OK", "") == "True"

def project_of(i):
    return (i.get("project") or {}).get("name")

# ROUTE, NOT BOARD PROJECT (ASK-5296). ASK-4943, ASK-5041 and ASK-5085 each sat on
# a project mapped to one repo while their DoR named another, and each spent a
# dispatch in the wrong worktree before the agent noticed. route_of reads the DoR
# Repo: line through the shared registry reader (no fourth inline reader, see
# ASK-1951 above): absent means the board project as before, a known repo means
# its board project, an unknown one means that name, which lands in the EXISTING
# unreachable bucket naming the repo needed. project_of stays the board fact.
lr_spec = importlib.util.spec_from_file_location("linear_registry", here / "linear_registry.py")
lr = importlib.util.module_from_spec(lr_spec); lr_spec.loader.exec_module(lr)
try:
    REPO_ROUTES = json.loads(os.environ.get("REPO_ROUTES") or "{}") or {}
except Exception:
    REPO_ROUTES = {}

def route_of(i):
    return lr.route_project(i.get("description"), project_of(i), REPO_ROUTES)

# A FLEET ALERT IS A NOTIFICATION, NOT DISPATCH WORK (ASK-839).
#
# alert-to-linear.py files these and stamps this marker into every one. Their
# body is a raw alert line -- "auto-commit left 3 file(s) uncommitted" -- and
# nobody scoped it. The DoR drafter was writing a Definition of Ready onto them
# anyway, which does not make one executable; it makes it READY-SHAPED, and that
# is the only thing this queue checks.
#
# Measured against the live board 2026-08-15: 19 issues were ready-shaped AND
# project-unset, and ALL 19 were alert tickets -- 43 percent of the whole
# UNREACHABLE bucket, growing by one drafter batch a night out of the remaining
# 62. THE FORK THIS ANSWERS: backfill a project onto the 81, or declare them not
# dispatch work. Backfill was refused on the measurement -- only 33 of the 81
# carry a label that names a real project, 22 were raised from a cwd of / and 16
# from a worktree directory, so a backfill invents routing for the majority and
# then hands a worker an alert line as if it were a spec. They stay on the board,
# labelled and now project-attributed, for a human or a triage pass to convert
# into a real issue; they do not enter the automatic queue.
#
# Keyed on the MARKER THE WRITER ITSELF STAMPS, not the title prefix (prose a
# human edits) and not owner:sana (shared with every real Sana issue).
# NO APOSTROPHE IN THIS HEREDOC. It sits inside a $( ) and bash tracks quote
# state straight through a quoted heredoc there, so one apostrophe in a PYTHON
# COMMENT takes the whole script to "unexpected EOF" 800 lines away. This comment
# is the third time that scar has been earned in this file; the first draft of it
# wrote WRITER-apostrophe-S and the suite went from 24 green to 11 failures.
ALERT_MARKER = "kipi-alert-fingerprint"


def is_fleet_alert(i):
    # MATCHED IN THE WRITERS OWN STRUCTURAL FORM (ASK-839, PR #191 round 4):
    # alert-to-linear.py:515 emits <!-- kipi-alert-fingerprint: <fp> -->. The
    # bare-name test matched any issue whose body merely DISCUSSES the alert
    # mechanism and silently dropped it from this queue -- ASK-839 itself is one,
    # since its description says the tickets carry that marker. Fixed at all three
    # readers together (here, and both call sites in linear-dor-drafter.py):
    # leaving one behind splits the predicate, so the drafter would write a DoR
    # onto an issue this side still refuses to pick.
    #
    # Parsed rather than regexed because there is no re import in this heredoc and
    # adding one is a wider edit than the fix. A comment key must be the WHOLE key,
    # so prose inside some other HTML comment cannot match either.
    for chunk in (i.get("description") or "").split("<!--")[1:]:
        head = chunk.split("-->", 1)[0]
        name, sep, _rest = head.partition(":")
        if sep and name.strip() == ALERT_MARKER:
            # K9 (ASK-4410, RULE-2026-11-09-B part 3): a SPILLOVER ticket with a
            # Definition of Ready heading and owner:sana is dispatch work. Spillover
            # tickets are filed through the alert path, so they carry the marker and
            # every reader skipped them; only the nightly triage promoted about 60 a
            # night against about 1094 queued. NARROW: an ordinary alert with a DoR
            # stays an alert (ASK-839). LOCALS, NOT MODULE NAMES: wait-has-consumer.py
            # cuts this function out by AST and carries a fixed list of worker
            # globals, so a new module constant raised NameError on every alert there
            # (PR #734 review, major 1). The form is what message_for() in
            # spillover-linear-check.py writes; linear-dor-drafter.py drafts onto
            # exactly this form, and a test pins the three together. The heading
            # must be a line of its own: message_for squashes the finding onto one
            # line, so a finding that only names the phrase cannot fake a section.
            d = i.get("description") or ""
            owned = "owner:sana" in {l["name"] for l in i["labels"]["nodes"]}
            if (owned and " | resolve with prd_runner spillover resolve " in d
                    and chr(10) + "## Definition of Ready" in d):
                return False
            return True
    return False

def in_this_repo(i):
    # Unset project is NOT this repo. "Target unknown" and "target is here" are
    # different claims, and treating the first as the second is how 18 foreign
    # issues got into this queue in the first place.
    # An open PR is repaired where its branch lives, whatever project its ticket is on
    # (ASK-7974): rework_hold names the ticket here for the length of its one question.
    if i["identifier"] in globals().get("_PR_LIVES_HERE", ()):
        return True
    return route_of(i) == repo_project

# A STARTED TICKET NOBODY IS WORKING IS WORK AGAIN (ASK-3825, RULE-2026-11-06-B).
# This picker read backlog and unstarted only, so a ticket that went In Progress
# and then failed, capped or parked was invisible here for good: 15 owner:sana
# tickets on 2026-11-06, the oldest 43 days. ls.started_hold_reason is the ONE
# rule (the DoR drafter and linear-triage-health.py ask it too): started over 24
# hours ago, a row in this worker attempts ledger (the fleet ran it, so a lane
# ticket moved by hand is never released by a clock), no live claim on its
# worker tree, no open PR on any branch. It runs LAST in ready(), because it may
# read Linear once per candidate. Memoised: ready() and ready_ignoring_project()
# both ask about the same ticket.
QUEUE_STATES = ("backlog", "unstarted")
STARTED_WHY = "started, no live claim"
_started_memo = {}

def started_hold(i):
    key = i["identifier"]
    if key not in _started_memo:
        _started_memo[key] = ls.started_hold_reason(i, now, state_dir)
    return _started_memo[key]

def started_open(i, d):
    return i["state"]["type"] == "started" and "Definition of Ready" in d and started_hold(i) == ""

# AN EXPIRED PARK IS WORKED LAST (ASK-3995 D24, changed by the D32 audit).
# A park is the triage bot countdown to a close: Backlog idle 30 days gets a
# review date 30 days out, and at that date chief E2 closes it, reversibly. On
# 2026-11-08 2 of the day 3 dispatches went to expired parks while an Urgent
# ticket waited, so D24 refused them. Then E2 was measured closing 0, starved
# behind the 200 write cap, so a refused park went nowhere at all, and the daily
# cap that made a dispatch scarce was lifted (D28). So the pool sort puts an
# expired park after every live ticket: it never takes a slot from live work, and
# it is still worked when nothing else is ready. The predicate below says which
# tickets are expired parks; it no longer decides whether one is pickable.
#
# THE SET IS E2 OWN (chief bots/triage/skills/__init__.py, park_expired: the
# parked label, a due date strictly before the LOCAL date, Backlog only, none of
# NEVER_AUTO_CLOSE, and no open PR). test-worker-expired-park.sh pins every arm.
PARK_LABEL = "parked"
PARK_NEVER_CLOSED = frozenset({"frozen", "security", "data-loss", "ready"})
TODAY_LOCAL = now.astimezone().date().isoformat()
_OPEN_HEADS = [ln.split("\t")[1] for ln in (os.environ.get("WIP_OWN_PRS") or "").splitlines()
               if len(ln.split("\t")) > 1]

def has_open_own_pr(ident):
    head = "sana/" + ident.lower()
    return any(h == head or h.startswith(head + "-") for h in _OPEN_HEADS)

def expired_park(i):
    labels = {l["name"] for l in i["labels"]["nodes"]}
    due = (i.get("dueDate") or "")[:10]
    return (PARK_LABEL in labels and bool(due) and due < TODAY_LOCAL
            and i["state"]["type"] == "backlog"
            and not (labels & PARK_NEVER_CLOSED)
            and not has_open_own_pr(i["identifier"]))

def ready(i):
    labels = {l["name"] for l in i["labels"]["nodes"]}
    if "owner:assaf" in labels:      return False   # founder decision, hands off
    if "owner:sana" not in labels:   return False
    # A REJECTION BY SANA, MADE MACHINE-READABLE (ASK-275).
    # NOTE: no apostrophes anywhere in this heredoc. It sits inside a $( )
    # command substitution, and bash tracks quote state through a quoted
    # heredoc there -- one apostrophe in a PYTHON COMMENT swallowed the rest of
    # the substitution and the whole script died at "unexpected EOF".
    # Before this label the only way to get a correctly-refused issue out of the
    # queue was to relabel it `owner:assaf` -- the FOUNDER queue -- which is how
    # ASK-149 got there on 2026-07-30. Routing an engineering re-scope to the
    # founder is the thing this loop exists to avoid, so the refusal needed a
    # label of its own that means "re-scope this", not "the founder decides".
    if "needs-scope" in labels:      return False
    # blocked:capability is the OTHER terminal refusal: the spec is fine, the
    # runner lacks something it cannot grant itself (a harness permission, a
    # missing tool). Excluded for the same reason, routed somewhere different.
    if "blocked:capability" in labels: return False
    # step0:already-built is the step-0 stop (ticket_step0.py, ASK-5802): a
    # label, never a cancel, so removing it is the whole undo.
    if "step0:already-built" in labels: return False
    # needs-live-check (ASK-7455): the code merged and Linear closed it, but the
    # live check in its acceptance has no PASS receipt, so chief livegate moved it
    # back from Done. Rebuilding merged code cannot produce a live receipt; the
    # label comes off when the receipt lands. Without this the reopen would hand
    # 29 merged tickets back to this worker as new builds.
    if "needs-live-check" in labels: return False
    if is_fleet_alert(i):            return False   # ASK-839, see ALERT_MARKER
    if not in_this_repo(i):          return False
    d = i.get("description") or ""
    # ONE state exit, carrying its own marker, because terminal-states.json row
    # state-not-open counts exactly one site here. A started ticket passes only
    # when started_open releases it, asked after the free checks above. The
    # tuple is written out, not QUEUE_STATES: test_linear_alert_triage.py runs
    # this function verbatim with only the names it used before ASK-3825, and a
    # module name here broke it (validate on PR #611, NameError). started_open
    # is reached only for a ticket outside the two queue states.
    if i["state"]["type"] not in ("backlog", "unstarted") and not started_open(i, d): return False
    return "## Definition of Ready" in d or "Definition of Ready" in d

# Everything the project filter is ABOUT to drop, counted before it drops it, so
# the run can report the shrink. A queue that silently falls from 29 to 11 is
# indistinguishable from a broken query, and "it got quiet" is the failure mode
# this filter could most easily cause.
def ready_ignoring_project(i):
    labels = {l["name"] for l in i["labels"]["nodes"]}
    return ("owner:assaf" not in labels and "owner:sana" in labels
            and "needs-scope" not in labels and "blocked:capability" not in labels
            and "step0:already-built" not in labels
            and "needs-live-check" not in labels
            and not is_fleet_alert(i)
            and "Definition of Ready" in (i.get("description") or "")
            and (i["state"]["type"] in QUEUE_STATES
                 or started_open(i, i.get("description") or "")))

# BOTH SELECTORS, OR THE FIX IS HALF DONE. ready() alone would stop an alert
# ticket being WORKED while leaving it in `dropped`, so it would keep being
# reported UNREACHABLE forever -- the same 19-issue line, now describing work the
# loop has already decided it will never take. A bucket nobody can act on and
# nobody intends to act on is not a backlog, it is noise on the one line an
# operator reads at 3am.

dropped = [i for i in issues if ready_ignoring_project(i) and not in_this_repo(i)]

# TWO POPULATIONS, NOT ONE (ASK-729). Every out-of-repo issue used to be reported
# on a single "skipped as out-of-repo" line. On 2026-08-13 that line read 45 and
# it hid the distinction that decides whether anyone can do anything:
#
#   SKIPPED     the project has a checkout on this machine, just not the one this
#               run is in. The dispatcher rotation reaches it on a later turn.
#   UNREACHABLE no checkout exists for it anywhere here. No rotation, no cursor
#               and no amount of waiting reaches it. Someone must clone the repo
#               or register it before any machine can pick that work up.
#
# Reporting the second as the first is why 45 issues read as a filter doing its
# job for 13 days. An unset project is UNREACHABLE, not skipped: "target unknown"
# is not "target is elsewhere", and it needs a human to set the project.
#
# A THIRD BUCKET, BECAUSE TWO OF THEM WERE BOTH WRONG FOR THE SAME REPOS
# (ASK-840). Resolving the alias moves 17 issues out of UNREACHABLE, and the
# tempting next step -- drop them in with the routine skips -- swaps one false
# sentence for another. "The rotation reaches it on a later turn" is false for a
# repo preflight refuses, and no waiting changes that until its failure is cured.
# (Client repos were refused forever here until RULE-2026-10-30-A reversed the
# 2026-08-13 ruling; they now face the same checks as any repo.) So reachability answers
# only "is there a checkout", and the preflight verdict (taken from the REAL
# script, in the shell, never re-implemented here) splits what is left.
def has_local_checkout(i):
    name = route_of(i)
    return bool(name) and name in local_by_project

# An unreadable registry means reachability is UNKNOWN. Calling every project
# unreachable there would be a false alarm on the whole board at once, so the
# classification collapses back to the old single bucket and the shell says why.
if registry_ok:
    reachable = [i for i in dropped if has_local_checkout(i)]
    unreachable = [i for i in dropped if not has_local_checkout(i)]
else:
    reachable, unreachable = dropped, []

# One row per reachable project, carrying what the shell needs to run preflight
# against it: the path, the pinned remote, and how many issues ride on the answer.
# An empty path means "no registry row backs this" -- the unreadable-registry
# collapse above -- and the shell treats that as the routine skip it reports
# today, rather than calling a gate it has no target for. NO APOSTROPHE IN THIS
# HEREDOC: it sits inside a $( ) and bash tracks quote state straight through a
# quoted heredoc there, so one in a PYTHON COMMENT takes the whole script to
# "unexpected EOF" 800 lines away. The file carries this scar twice already.
def reachable_rows():
    rows = {}
    for i in reachable:
        proj = route_of(i) or "(unset)"
        row = local_by_project.get(proj) or {}
        r = rows.setdefault(proj, {"project": proj, "path": row.get("path", ""),
                                   "remote": row.get("remote", ""), "count": 0})
        r["count"] += 1
    return [rows[k] for k in sorted(rows)]
# HELD IS A STATEMENT ABOUT OPEN WORK (ASK-841). The team fetch above is the whole
# board, closed rows included, and this helper used to select on label + project
# alone. A refusal label is never removed when the issue finishes -- grep confirms
# nothing in this file calls issueRemoveLabel -- so every issue that was ever
# refused stayed in these counts after it was Done, and the counts could only rise.
# Measured 2026-08-15: the run said "2 issue(s) held at blocked:capability
# (ASK-284 ASK-281)" while ASK-281 was Done. The true number was 1.
#
# That matters because the blocked:capability count is the ONLY signal that this
# loop is starving on a capability nobody granted (see its reporting site below).
# A number that never falls reports the same alarm whether or not anything is
# blocked, which is the same as reporting nothing.
#
# TERMINAL types are excluded rather than open types allowlisted, deliberately.
# An allowlist of (backlog, unstarted, started) would silently drop an issue
# parked in `triage` -- still open, still refused, still needing someone -- and a
# held issue missing from the count is invisible in a way an extra one is not.
# ASK-288 owns re-testing whether a block still applies; this is only the count.
TERMINAL_STATES = ("completed", "canceled")

def held_with(label, scope=in_this_repo):
    return [i for i in issues
            if label in {l["name"] for l in i["labels"]["nodes"]} and scope(i)
            and i["state"]["type"] not in TERMINAL_STATES]

# THE FOUNDER POPULATION IS SCOPED WIDER THAN THE WORK POPULATION (codex PR #215,
# minor). `in_this_repo` treats an unset project as NOT this repo, which is right
# for deciding what to WORK -- "target unknown" and "target is here" are different
# claims and conflating them is how 18 foreign issues got into this queue. It is
# wrong for deciding what to REPORT: an owner:assaf issue with no project set is
# founder-routed work that no worker of any repo claims, so under the narrow scope
# every worker in the fleet stays silent about it and it is invisible everywhere.
# That is the precise failure the directive closes -- a refilling founder queue
# that looks identical to an empty board.
#
# Unset is included; the project of ANOTHER repo is still excluded. A worker paging
# about issues routed at a different checkout would put the same line on every
# run in the fleet, which is the cry-wolf shape founder-notifications.md names.
#
# AND THE UNSET HALF IS OWNED BY ONE WORKER, NOT ALL OF THEM (codex PR #215
# round 6, major). `or project_of(i) is None` alone put the same unset issue in
# the founder population of every instance. Each one keeps its own attempts
# ledger, so the per-id dedup cannot collapse pages across them, and the
# alert-to-linear fingerprint cannot either: measured here, two workers whose
# founder populations differ by one id hash differently (d5547a63 vs ff6479df),
# so the fleet opens one Linear ticket per instance for one mislabelled issue.
# That is the cry-wolf shape again, arrived at through the fix for invisibility.
#
# NOTE: no apostrophes anywhere in this heredoc. It sits inside a $( ) command
# substitution and bash tracks quote state through a quoted heredoc there.
#
# The owner is DECLARED, never derived: the skeleton.linear_project field in
# instance-registry.json. An empty value -- unreadable registry, or an instance
# that carries none -- means nobody claims the unset population here, so the
# scope NARROWS to this repo. Failing narrow is right for a widening: a fleet
# that under-reports one unset issue is recoverable, a fleet where all 23
# workers page about it is the flood this rule exists to stop.
unset_owner = os.environ.get("SKELETON_PROJECT", "").strip()
owns_unset = bool(unset_owner) and unset_owner == repo_project


def founder_scope(i):
    return in_this_repo(i) or (owns_unset and route_of(i) is None)

deferred = held_with("needs-scope")
# owner:assaf IS AN ERROR PATH NOW, NOT A QUEUE (ASK-353, founder directive
# 2026-08-03: nothing should be on me). The archived PRD
# prd-terminal-state-redrive-2026-08-01 called this label the one place routing
# to a person is by design. The founder closed that queue and emptied it (85
# issues), so a non-empty count is a DEFECT and the run has to say so out loud
# rather than filter it in silence. ready() still excludes these -- working an
# issue the founder marked hands-off would be worse than reporting it -- but the
# population is now counted and reported, so a refilling queue is loud.
founder_routed = held_with("owner:assaf", founder_scope)
# Counted SEPARATELY from needs-scope. A rising blocked:capability count is a
# claim about the ENVIRONMENT, and averaging it into "held" would hide the one
# number that says the loop is starving for a capability nobody has granted.
blocked_cap = held_with("blocked:capability")
# The step-0 hold, counted like the others (PR #903 round 5, minor 1): after
# the labelling tick ready() never sees the ticket again, so this line is
# the only place the held count is restated.
step0_held = held_with("step0:already-built")
# Expired parks are counted too (ASK-3995), after the pool is built, below: they
# sort last rather than wait for E2 (ASK-4031, PR #663 round 1).

pool = [i for i in issues if ready(i)]
# A CRITICAL TICKET GOES FIRST, AHEAD OF EVERY TIER (ASK-7452). Founder, 2026-12-19:
# critical tickets stay out of the fleet, "and if they are in the fleet, that they
# must go first." ASK-7444 sat on the kipi-system critical list 5.5 hours, Todo with no
# run, behind 25 ready tickets, because this key never read the list. The list is the
# flat one of the focus gate, asked through fleet_door.critical_ticket, never copied here.
# It only REORDERS the pool: a held, capped or set-aside critical ticket is skipped by
# the same rules as any other. A FIXTURE BOARD NEVER READS THE LIVE GATE: with a
# KIPI_LINEAR_API_URL set (a loopback fixture) and no KIPI_FOCUS_GATE, no gate is
# read, the way slack-notify.sh refuses a loopback run, so a suite whose fixture ids
# happen to sit on the live list keeps its order (the PR #874 live-gate scar).
# ABOVE THE PRIORITY_RANK..pool.sort SPAN ON PURPOSE: test_cap_ladder.py execs that
# span in a bare namespace and hands is_critical in itself (PR #1296 CI).
# Loaded by path, like linear-sync.py above: `python3 -` puts the CWD on sys.path,
# not this directory, so a plain import only worked when run from scripts/.
_fd_spec = importlib.util.spec_from_file_location("fleet_door", here / "fleet_door.py")
_fleet_door = importlib.util.module_from_spec(_fd_spec); _fd_spec.loader.exec_module(_fleet_door)
FOCUS_GATE = os.environ.get("KIPI_FOCUS_GATE") or (
    "" if os.environ.get("KIPI_LINEAR_API_URL")
    else os.path.expanduser("~/.config/kipi/focus-gate/focus.json"))
_CRITICAL = {}


def is_critical(i):
    ident = i["identifier"]
    if ident not in _CRITICAL:
        _CRITICAL[ident] = bool(_fleet_door.critical_ticket(ident, FOCUS_GATE))
    return _CRITICAL[ident]


# PRIORITY, THEN OLDEST FIRST (ASK-248, NEW-6). The query has no orderBy, and
# Linear answers newest created first (measured 2026-11-08), so the pool was a
# stack: 39 tickets under a week old were worked ahead of 119 over 60 days old,
# and the 3 Urgent and 62 High ones waited behind fresh Low filings. ASK-248, the
# ticket asking for this order, was parked unpicked after 30 days. Oldest first
# bounds a wait WITHIN a band by the band ahead of it. Across bands it does not:
# there is no aging, by decision (ASK-248 Not doing), so a lower band waits while
# higher ones refill, and spillover-promote.py files at Medium by default. The
# lower bands leave by age through the park and its close (chief, E2), not by
# this order. Linear priority 0 means No priority and sorts after Low (4).
PRIORITY_RANK = {1: 0, 2: 1, 3: 2, 4: 3}
# AN EXPIRED PARK SORTS LAST, IT IS NOT REFUSED (D32 audit, 2026-11-08). D24
# (ASK-3995) refused it on the grounds that E2 closes it, but E2 was measured
# closing 0 on Monday, starved behind the 200 write cap, so refused and not
# closed was a hang: work that goes nowhere, against the founder direction. And
# its budget argument went with the daily cap (D28). So it stays in the pool,
# after every live ticket, and is worked when nothing else is ready: the queue
# drains it instead of holding it. expired_park() still mirrors E2 own set, but
# only to say which tickets sort last; it refuses nothing (PR #663 round 1).
# A TICKET THAT BLOCKS CAPPED WORK GOES FIRST IN ITS BAND (ASK-3824). cap-ladder.py
# writes how many held tickets name each ticket as their BLOCKED-ON target; working
# that ticket is what releases them. Inside a priority band only, so it reorders
# peers and never jumps a band, and an expired park still sorts after every live
# ticket. An unreadable file means no blockers. One key, both rules (#663, #662).
try:
    CAP_BLOCKERS = json.load(open(os.path.join(state_dir, "cap-ladder-blockers.json")))
except Exception:
    CAP_BLOCKERS = {}

# FRESH WORK RIDES WITH URGENT AND HIGH (ASK-4311). Founder ruling 2026-11-09,
# on how a bounded API-credit budget should be spent: "the worker spends on
# Urgent and High, plus tickets created in the last 2 days, before anything
# else", his steady-state goal being to close what came in today or yesterday.
# Before this, a ticket filed this morning at Medium sorted behind every High AND
# behind every older Medium, so one day of inflow could never be one day of outflow.
#
# ONE TIER, NOT A NEW SORT. Urgent, High and anything newer than the window share
# tier 0; every other live ticket is tier 1; an expired park still sorts last of
# all. PRIORITY_RANK is still the next key, so inside tier 0 an Urgent still
# beats a fresh Medium, and the ASK-248 oldest-first rule still bounds the wait
# inside each band. What changes is only that an old low-band ticket now also
# waits behind fresh ones, which is the trade the founder chose, stated as such.
#
# OFF SWITCH: KIPI_WORKER_FRESH_FIRST=0 restores the pre-ASK-4311 order, because
# this reorders the whole queue and a measured rollback should not need a commit.
FRESH_FIRST = os.environ.get("KIPI_WORKER_FRESH_FIRST", "1") != "0"
try:
    FRESH_DAYS = float(os.environ.get("KIPI_WORKER_FRESH_DAYS", "2"))
except ValueError:
    FRESH_DAYS = 2.0


def _fresh_cutoff():
    """ISO timestamp FRESH_DAYS ago. KIPI_WORKER_NOW (epoch seconds) is the test clock."""
    import datetime as _d
    raw = os.environ.get("KIPI_WORKER_NOW", "")
    try:
        base = _d.datetime.utcfromtimestamp(float(raw)) if raw else _d.datetime.utcnow()
    except (ValueError, OSError):
        base = _d.datetime.utcnow()
    return (base - _d.timedelta(days=FRESH_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")


FRESH_CUTOFF = _fresh_cutoff()


def is_fresh(i):
    """Created inside the window. A missing createdAt is NOT fresh: unknown age
    must not jump the queue, which is the safe direction for an absent field."""
    created = i.get("createdAt") or ""
    return bool(created) and created >= FRESH_CUTOFF


def pick_tier(i):
    if expired_park(i):
        return 2
    if not FRESH_FIRST:
        return 0
    if PRIORITY_RANK.get(i.get("priority"), 4) <= 1:   # Urgent (1) or High (2)
        return 0
    return 0 if is_fresh(i) else 1


# A ticket every second runner was down for goes behind the others for an hour, critical
# ones included (ASK-3817). Without it the next dispatcher tick picks the same ticket and
# meets the same dead runners. Order only: it stays in the pool and is offered.
def _all_seats_down(i):
    import time
    try:
        return time.time() - os.path.getmtime(os.path.join(state_dir, "second-runner-down", i["identifier"])) < 3600
    except OSError:
        return False


def pick_order_key(i):
    return (1 if _all_seats_down(i) else 0, 0 if is_critical(i) else 1, pick_tier(i),
            PRIORITY_RANK.get(i.get("priority"), 4),
            -int(CAP_BLOCKERS.get(i["identifier"], 0) or 0),
            i.get("createdAt") or "9999", i["identifier"])

pool.sort(key=pick_order_key)
# THE READY CAP (ASK-3950, NEW-6). The picker sees at most READY_CAP tickets, so a
# queue of 215 is two weeks of work and not months. linear-sync.py owns the plan
# and the label writes; this side only hands it the pick order and takes the view
# back. The view is cut whether or not the labels land, and a dry run or the
# read-only report never writes (--apply is what writes). An explicit --issue is
# a driver override and bypasses the cap entirely, like the set-aside filter.
icebox = {"park": [], "refill": [], "expire": [], "stamp": [], "waiting": 0, "applied": {}}
# THE READ-ONLY REPORT SEES THE WHOLE QUEUE (PR #1018 round 2, major). The daily
# tickets-left count reads this list through --ready-json, and a capped view would
# report 35 where 215 are still to be done.
if not only and os.environ.get("KIPI_ICEBOX_READ_ONLY") != "1" and not hasattr(ls, "icebox_plan"):
    # A linear-sync.py without the plan is a stale copy or a test stub. The pick
    # goes on uncapped and SAYS so (PR #1018 CI: two dispatch-reachability suites
    # stub this module); a missing cap is never a silent success.
    icebox["error"] = "linear-sync.py has no icebox_plan: the ready cap is not applied"
elif not only and os.environ.get("KIPI_ICEBOX_READ_ONLY") != "1":
    try:
        _cap = int(os.environ.get("KIPI_READY_CAP") or ls.READY_CAP)
    except ValueError:
        _cap = ls.READY_CAP
    # TICKETS THE LOOP WILL SKIP DO NOT TAKE A SLOT (PR #1018 codex P2). Capped at
    # MAX_ATTEMPTS, held by cap-ladder.py, or set aside by the dispatcher: the issue
    # loop passes over each, so counting them would leave a view of 35 that the run
    # cannot work while ticket 36 waits outside it. They stay in view, uncounted.
    try:
        _led = json.load(open(os.path.join(state_dir, "linear-worker-attempts.json")))
    except Exception:
        _led = {}
    try:
        _max = int(os.environ.get("KIPI_MAX_ATTEMPTS") or 3)
    except ValueError:
        _max = 3
    _held = set((os.environ.get("KIPI_PICK_EXCLUDE") or "").split())
    for _k, _v in (_led.items() if isinstance(_led, dict) else []):
        if isinstance(_v, dict) and (int(_v.get("count") or 0) >= _max or _v.get("ladder_hold") is True):
            _held.add(_k)
    _plan = ls.icebox_plan(pool, _cap, TODAY_LOCAL, pick_order_key, _held)
    _cold = len([1 for i in pool if "icebox" in {l["name"] for l in i["labels"]["nodes"]}])
    pool = _plan["view"]
    icebox = {k: [i["identifier"] for i in _plan[k]] for k in ("park", "refill", "expire", "stamp")}
    icebox["waiting"] = _cold
    icebox["applied"] = {}
    if (os.environ.get("KIPI_ICEBOX_APPLY") == "1" and os.environ.get("KIPI_ICEBOX_READ_ONLY") != "1"
            and any(_plan[k] for k in ("park", "refill", "expire", "stamp"))):
        try:
            icebox["applied"] = ls.icebox_apply(_plan, TODAY_LOCAL, tid)
        except Exception as exc:
            icebox["applied"] = {"error": str(exc)[:200]}
# SET ASIDE BY THE DISPATCHER FOR A DAY AFTER A BRANCH REFUSAL (ASK-3993). Its
# branch_guard refused these because an open PR sits on a branch converge would
# not commit into, and picking one again only repeats the refusal: on 2026-11-08
# that repeated every tick until a person closed the PR. The dispatcher owns the
# list and its expiry; this side only leaves them out of the fresh pick. Not
# applied to an explicit --issue, which is a driver override (below).
_set_aside = set((os.environ.get("KIPI_PICK_EXCLUDE") or "").split())
if _set_aside:
    pool = [i for i in pool if i["identifier"] not in _set_aside]
# Counted from the POOL, so the run line names only parks that will be worked
# (PR #663 round 1, minor: a needs-scope or no-DoR park is refused by ready()),
# and after the set-aside filter, since a park the dispatcher set aside for the
# day is not worked this run either (ASK-4043).
expired_parks = [i for i in pool if expired_park(i)]
# An explicit --issue is a DRIVER OVERRIDE and deliberately skips the filter:
# converge.sh and an explicit kipi-work invocation both name an issue the picker
# already chose, and a rework round must be able to return to it. The job of the
# filter is choosing, not vetoing a choice already made.
# NOTE: no backticks either. Inside a $( ) a backtick opens a nested command
# substitution even here, which is the second way this heredoc has been broken.
if only:
    pool = [i for i in issues if i["identifier"] == only]

# NOTHING STARTS IN A PROJECT WITHOUT A FINISH LINE (ASK-8352), a ticket named with --issue
# included. A ticket whose own PR is open was started before: its PR is still finished.
def no_end(i):
    if _projects is None or has_open_own_pr(i["identifier"]):
        return ""
    name = project_of(i)
    return project_end.get(name, "its project was not in the list") if name else "the ticket has no project"

# Under --issue the open PRs were not read above, but converge names its ticket on every round and
# its work was started before. So they are asked for here, and only when the rule would hold it.
if only and os.environ.get("PICK_SLUG") and any(no_end(i) for i in pool):
    import subprocess
    _heads = subprocess.run(["gh", "pr", "list", "-R", os.environ["PICK_SLUG"], "--state", "open", "--limit", "200",
                             "--json", "headRefName", "-q", ".[].headRefName"], capture_output=True, text=True)
    if _heads.returncode != 0:
        print(json.dumps({"infra_error": "GitHub did not say if " + only + " has an open PR"})); raise SystemExit(0)
    _OPEN_HEADS += _heads.stdout.split()
endless = {}
for i in pool:
    if no_end(i):
        endless.setdefault((project_of(i) or "(none)", no_end(i)), []).append(i["identifier"])
pool = [i for i in pool if not no_end(i)]

# The started tickets this repo would take but for the hold rule, with the
# reason, so a held lane ticket reads as held and not as a missing one. Only
# tickets ready() already asked about: everything else is still in the memo.
started_held = [{"id": i["identifier"], "why": _started_memo[i["identifier"]]}
                for i in issues
                if i["state"]["type"] == "started" and i["identifier"] in _started_memo
                and _started_memo[i["identifier"]] and in_this_repo(i)]

# Why a started ticket is in the pool. An explicit --issue skips the filter, so
# a started ticket named that way is said to be named, never called abandoned.
def pick_why(i):
    if i["state"]["type"] != "started":
        return ""
    if _started_memo.get(i["identifier"]) == "":
        return STARTED_WHY
    return "started, named by --issue"

# NO COUNT OF OPEN PRs HOLDS A TICKET OR CLOSES A PR (ASK-7444, founder 2026-12-23,
# RULE-2026-12-23-NOPRCOUNT). A limit of 5 stood here from 2026-11-06: an agent set
# the number. At 5 the worker started nothing new and closed one PR a tick, 26 closes
# on 2026-12-22 and 12-23, 22 of them for "cap" or "lane", with the work unfinished.
# What stays is the reason it was built (82 PRs nobody went back to): every pass
# offers a PR that a round can move, beside the new tickets.
# This half judges each PR by its TICKET, because only the picker holds the
# board; the shell block before the issue loop judges the PR itself.
#
# FLEET-OWN IS THE sana/ HEAD BRANCH. Every PR is authored by the same GitHub
# account, so the author cannot tell fleet from human. The worker and converge
# open sana/<id> (linear-worker.sh BRANCH, converge.sh:123) and the lanes open
# sana/<id>-<slug>; lessons/weekly-* and human branches are not fleet WIP.
OWN_PREFIX = "sana/"
by_ident = {i["identifier"]: i for i in issues}


def worker_branch_issue(branch):
    # sana/ask-901 -> ASK-901. A lane branch (sana/ask-901-slug) gives "": the
    # worker and converge commit only onto sana/<id>, so work for a lane PR
    # would land on a branch no open PR is on (the kipi-dispatch.sh
    # branch_guard refusal, ASK-358).
    tail = branch[len(OWN_PREFIX):] if branch.startswith(OWN_PREFIX) else ""
    head, _sep, num = tail.partition("-")
    return (head.upper() + "-" + num) if head.isalpha() and num.isdigit() else ""


def held_only_by(i, url):
    # True when the ONE thing the ASK-3825 rule holds this started ticket for
    # is this PR. started_hold_reason checks age, worker history and the live
    # claim before it reads PRs, and returns the first open PR line, so a hold
    # equal to that line means every earlier check passed. Every rework
    # candidate has an open PR by definition, so the no-open-PR check is the
    # one clause excused, and only when no OTHER open PR (a lane beside it)
    # holds the ticket too. Any read failure keeps the hold (fail closed).
    why = started_hold(i)
    if not why:
        return False
    try:
        prs = ls.open_prs(i.get("id") or i["identifier"])
    except Exception:
        return False
    return bool(prs) and why == prs[0] and all(p.startswith("open PR " + url + " ") for p in prs)


def hold(kind, why):
    # A HOLD IS A MACHINE KEY PLUS ITS PROSE (ASK-3866, RULE-2026-11-07-A). The
    # first release draft keyed on the prose (case "lane branch"*), so a reworded
    # reason would have moved a PR into the wrong exit with no test noticing.
    # wip_release keys on the kind through the exit table in terminal-states.json
    # (wip_release.kinds); the prose is for the run log only. Every kind passed
    # here needs a row there: test-worker-wip-liveness.sh L11 reads this call
    # shape and goes red on a kind with no row.
    return kind, why


def ticket_is_live(i):
    # True when someone may be ON this started ticket right now: it started
    # inside the lane window, or a worker claim on its tree is live. The same two
    # predicates ls.started_hold_reason asks, called directly so the kind never
    # rests on that function prose. A PR in this state is never released, not even
    # when its ticket is done: converge reworking it holds a live claim, and closing
    # it mid-run would throw away that round.
    # An unreadable start stamp reads live here: a PR is never closed on a guess.
    if ls._parse_stamp(i.get("startedAt")) is None:
        return True
    return live_evidence(i)


def live_evidence(i, stamp_counts=True):
    # The evidence, as prose, only when it is POSITIVE that someone is on the
    # ticket now: a start stamp that parses and is inside the lane window, a
    # lane-mark.py marker, or a live worker claim. Else "". The WIP walk asks
    # this, not ticket_is_live (PR #671 round 1, major): an unreadable stamp reads
    # live forever, so a PR on it would sit outside every exit for good. The prose is what the run log names for a left-out PR.
    # stamp_counts False skips the stamp: live_ticket passes it for a ticket the
    # fleet itself ran, whose fresh stamp is the worker own start.
    began = ls._parse_stamp(i.get("startedAt"))
    # An ended lane mark ends the window here too, the same rule started_hold_reason
    # applies (ls.lane_ended): #1409 and #1447 sat outside the WIP count after
    # their marks ended at 1:33 and 2:32 AM PT on 2026-12-22.
    if (stamp_counts and began is not None and (now - began).total_seconds() < ls.STARTED_STALE_HOURS * 3600
            and not ls.lane_ended(i["identifier"], began, now)):
        return "started %.1fh ago, inside the %dh lane window" % (
            (now - began).total_seconds() / 3600.0, ls.STARTED_STALE_HOURS)
    # A lane-mark.py marker is positive evidence too, and it outlives the 24h
    # window for a long lane (ASK-4095).
    marker = ls.lane_marker(i["identifier"])
    if marker:
        return marker
    return ls.live_claim(os.path.join(state_dir, "worktrees"), i["identifier"])


def live_ticket(ident, worker_issue):
    # live_evidence for the ticket a PR branch names. A ticket missing from the
    # board has no start stamp to read, and its lane marker or worker claim still
    # counts, so it is asked with the identifier alone. No ticket, no evidence.
    #
    # THE WORKER OWN START IS NOT A LANE (PR #692 round 1, major). Linear moves a
    # ticket to In Progress when the worker branch or PR appears (BACK TO BACKLOG
    # below), so every PR the worker pushed in the last day has a fresh stamp.
    # Read as lane evidence, the worker would never offer its own PRs for a day.
    # On a worker branch (sana/<id>) whose
    # ticket has a row in the attempts ledger, the fleet ran it, so the stamp is
    # the worker own and only a lane marker or a live claim leaves the PR out.
    # ls.worker_history is the proof started_hold_reason uses to tell a fleet-run
    # ticket from a lane. A lane branch is never the worker pile, so any evidence
    # counts there. Limit: a lane on a sana/<id> ticket the fleet also ran (PR
    # #666, a redrive at 23:25Z) is seen only through its lane-mark.py marker.
    #
    # ONLY A READ THAT FOUND NO ROW MEANS A LANE (PR #692 round 2, major). The
    # first form asked for "" (a row), so an absent, unreadable or non-object
    # ledger read as "never ran" and the worker own PRs were never offered again.
    # worker_history says "no worker history" only after it read the ledger and
    # found no row; its other answers are read failures and prove nothing, so
    # they leave the PR in the walk.
    if not ident:
        return ""
    fleet_ran = bool(worker_issue) and not ls.worker_history(state_dir, ident).startswith("no worker history")
    return live_evidence(by_ident.get(ident) or {"identifier": ident}, stamp_counts=not fleet_ran)


def refusal(i):
    # (kind, why) for the run log and the release. It never decides: ready() does.
    # LIVE FIRST LIVES IN THE WIP WALK NOW (ASK-4111). ASK-4057 (D34) put it here,
    # first in this function, after PR #664 was closed as no-dor at 2026-11-08
    # 21:58:58Z while a lane was on ASK-4013. That still let PR #666 go at
    # 2026-11-09T00:36:40Z: ASK-4011 was in Backlog after a failed run, so ready()
    # said yes, this function never ran, and wip_move_why judged it cap. The walk
    # leaves out every PR whose ticket has live evidence before any kind is asked,
    # so no ticket that reaches this function has any.
    labels = {l["name"] for l in i["labels"]["nodes"]}
    for held in ("owner:assaf", "needs-scope", "blocked:capability", "step0:already-built"):
        if held in labels:
            return hold("refused-label", "ticket labelled " + held)
    if "owner:sana" not in labels:
        return hold("refused-label", "ticket is not owner:sana")
    if is_fleet_alert(i):
        return hold("alert", "ticket is a fleet alert, not dispatch work (ASK-839)")
    if not in_this_repo(i):
        return hold("off-repo", "ticket routes to " + str(route_of(i)) + " (board project " + str(project_of(i)) + "), not this repo")
    if "Definition of Ready" not in (i.get("description") or ""):
        return hold("no-dor", "ticket has no Definition of Ready")
    if i["state"]["type"] == "started":
        # NOT LIVE HERE, WHATEVER THE STAMP SAYS (ASK-4068, PR #671 delta major). The
        # WIP walk already left out every ticket with positive evidence (ASK-4111).
        # What is left is a stale start, or a stamp that cannot be read. The second used to
        # read as ticket-live, which nothing ends. It is ticket-held now: it waits, and
        # pr-owner.py moves the PR by its age. Lanes keep their own rule (lane_hold).
        if ls._parse_stamp(i.get("startedAt")) is None:
            return hold("ticket-held", "ticket held: its start stamp cannot be read, so nothing shows anyone is on it; pr-owner.py moves the PR by its age")
        return hold("ticket-held", "ticket held: " + (started_hold(i) or "not released"))
    name = "ticket is " + (i["state"].get("name") or i["state"]["type"])
    if i["state"]["type"] in ("completed", "canceled"):
        return hold("ticket-closed", name)
    return hold("ticket-state", name)


_PR_LIVES_HERE = set()


def rework_hold(ident, url):
    # THE PR IS IN THIS REPO, SO ITS REPAIR IS TOO (ASK-7974). Lesson tickets sit on
    # the kipi-system project and are built in the repo they are about. Read by
    # project, such a PR was offered in neither repo: two sat 72 h red on 2026-12-24
    # while pr-owner.py asked for a rework no worker could take. Fresh picks still
    # go by project: only this question lifts it.
    _PR_LIVES_HERE.add(ident)
    try:
        return rework_hold_here(ident, url)
    finally:
        _PR_LIVES_HERE.discard(ident)


def rework_hold_here(ident, url):
    # "" when the worker may rework this PR for its ticket, else why not.
    # ONE ELIGIBILITY RULE, NOT TWO: the ticket must pass ready(), the same
    # predicate that picks fresh work, with the ASK-3825 started rule inside
    # it. For a started ticket held only by this PR, ready() is asked again
    # with that one hold lifted in the memo, then the memo is put back so the
    # started_held report above is untouched. Trap 1 of the ticket: a lane
    # ticket moved by hand an hour ago, with no ledger row, stays held.
    i = by_ident.get(ident)
    if i is None:
        return hold("not-on-board", "ticket " + ident + " is not on the board")
    if ready(i):
        return "", ""
    if i["state"]["type"] == "started" and held_only_by(i, url):
        saved = _started_memo[ident]
        _started_memo[ident] = ""
        try:
            if ready(i):
                return "", ""
        finally:
            _started_memo[ident] = saved
    return refusal(i)


def lane_branch_issue(branch):
    # sana/ask-3823-promoter -> ASK-3823: the ticket a lane PR belongs to. Read
    # only to RELEASE the PR (ASK-3866); a lane is never reworked (see above).
    parts = (branch[len(OWN_PREFIX):] if branch.startswith(OWN_PREFIX) else "").split("-")
    if len(parts) >= 3 and parts[0].isalpha() and parts[1].isdigit():
        return parts[0].upper() + "-" + parts[1]
    return ""


LANE_WHY = "lane branch, the worker commits only onto sana/<id>, so it cannot rework this one"


def lane_hold(ident):
    # A LIVE LANE IS NEVER CLOSED. The orchestrator moves a lane ticket to In
    # Progress by hand when the lane starts (linear-sync.py STARTED_STALE_HOURS), so
    # a lane ticket started inside that window is held. A lane on a closed ticket
    # takes that exit.
    # Since ASK-4111 the WIP walk leaves out a lane with live evidence before
    # this runs, so the lane-live kind here is a started ticket whose start stamp
    # cannot be read: ticket_is_live reads that as live, never a close on a guess.
    i = by_ident.get(ident)
    if i is None:
        return hold("not-on-board", LANE_WHY + "; its ticket " + (ident or "(none in the branch name)") + " is not on the board")
    st = i["state"]["type"]
    if st in ("completed", "canceled"):
        return hold("ticket-closed", LANE_WHY + "; its ticket is " + (i["state"].get("name") or st))
    if st == "started" and ticket_is_live(i):
        return hold("lane-live", LANE_WHY + "; its started ticket has no readable start stamp, so a lane may be on it and nothing shows otherwise")
    return hold("lane", LANE_WHY)


wip = {"asked": False}
if os.environ.get("WIP_OWN_RC", "") != "":
    wip = {"asked": True, "known": True, "error": ""}
    rows = []
    if os.environ.get("WIP_OWN_RC") != "0":
        wip["error"] = "gh pr list exited " + os.environ.get("WIP_OWN_RC", "?")
    for line in (os.environ.get("WIP_OWN_PRS") or "").splitlines():
        if wip["error"] or not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) != 4 or not parts[0].isdigit():
            wip["error"] = "gh pr list gave a line that is not number, branch, created, url: " + line[:80]
            continue
        rows.append({"pr": int(parts[0]), "branch": parts[1], "created_at": parts[2], "url": parts[3]})
    own = sorted([r for r in rows if r["branch"].startswith(OWN_PREFIX)],
                 key=lambda r: (r["created_at"], r["pr"]))
    for r in own:
        r["issue"] = worker_branch_issue(r["branch"])
        # The ticket a release comments on: the worker issue, or the lane ticket.
        r["ticket"] = r["issue"] or lane_branch_issue(r["branch"])
        r["live"] = live_ticket(r["ticket"], r["issue"])
    # A PR WHOSE TICKET HAS LIVE EVIDENCE IS LEFT ALONE (ASK-4111): never judged,
    # never offered, never closed. Every other one is judged on every pass, all of
    # them: a walk bound of 10 stood here and hid the 11th PR for good.
    wip["known"] = not wip["error"]
    wip["count"] = sum(1 for r in own if not r["live"])
    wip["lane_live"] = len(own) - wip["count"]
    # A rework round of this repo running now: the shell then puts new tickets first.
    # A run whose claim is OLDER than its PR is a new build that opened it, not a
    # rework: counted as one, a busy repo would never offer its old PRs again.
    def reworking(r):
        if not (r["issue"] and ls.live_claim(os.path.join(state_dir, "worktrees"), r["issue"])):
            return False
        try:
            with open(os.path.join(state_dir, "worktrees", r["issue"].lower(), ".linear-claims.json"), encoding="utf-8") as fh:
                return str(json.load(fh).get("acquired_at") or "") > r["created_at"]
        except (OSError, ValueError, AttributeError):
            return False
    wip["rework_live"] = any(reworking(r) for r in own)
    for r in own:
        if r["live"] or not wip["known"]:
            r["kind"], r["hold"] = "", ""
        elif not r["issue"]:
            r["kind"], r["hold"] = lane_hold(r["ticket"])
            # The shell cuts a too big lane PR, but only for a ticket the worker may take.
            r["cut"] = r["kind"] == "lane" and not rework_hold(r["ticket"], r["url"])[1]
        else:
            r["kind"], r["hold"] = rework_hold(r["issue"], r["url"])
        r["state"] = ((by_ident.get(r["ticket"]) or {}).get("state") or {}).get("type") or "-"
    wip["own"] = own

print(json.dumps({
    "ready": [{"id": i["identifier"], "title": i["title"], "project": project_of(i),
               "state": i["state"]["type"], "priority": i.get("priority"),
               "expired_park": expired_park(i),
               "why": pick_why(i),
               # Step 0 reads what the ticket asks for (ticket_step0.py, ASK-5802).
               "text": step0_text(i),
               "finish_list": bool(gate.served_lines(i.get("description") or "")),
               "part_note": gate.part_note(i.get("description") or "")}
              for i in pool],
    "endless": [{"project": k[0], "why": k[1], "count": len(v)} for k, v in sorted(endless.items())],
    "started_held": started_held,
    "total_open": len(issues),
    "dropped_out_of_repo": len(dropped),
    "dropped_projects": sorted({route_of(i) or "(unset)" for i in dropped}),
    # ASK-729: the same population, split by whether anyone here can act on it.
    # ASK-840: the reachable half is emitted as rows, not a count, because the
    # shell has to ask repo-preflight about each one before it can say which of
    # them a later rotation turn actually reaches.
    "reachable_rows": reachable_rows(),
    "unreachable": len(unreachable),
    "unreachable_projects": sorted({route_of(i) or "(unset)" for i in unreachable}),
    "unreachable_ids": [i["identifier"] for i in unreachable],
    "registry_ok": registry_ok,
    "deferred_needs_scope": len(deferred),
    # ASK-353. Reported as a DEFECT count, not a queue depth.
    "founder_routed": len(founder_routed),
    "founder_routed_ids": [i["identifier"] for i in founder_routed],
    "blocked_capability": len(blocked_cap),
    "blocked_capability_ids": [i["identifier"] for i in blocked_cap],
    "step0_already_built": len(step0_held),
    "step0_already_built_ids": [i["identifier"] for i in step0_held],
    "icebox": icebox,
    "expired_parks": len(expired_parks),
    "expired_park_ids": [i["identifier"] for i in expired_parks][:10],
    # Does the derived repo identity name a project that EXISTS on the board?
    # If not, every issue fails in_this_repo() and the queue reads a healthy
    # empty -- a permanently silent loop reporting success. That is strictly
    # worse than the bug being fixed here, so it is called out as MISCONFIG
    # rather than allowed to look like a finished board.
    "project_known": any(project_of(i) == repo_project for i in issues),
    "repo_project": repo_project,
    # ASK-3826: the open fleet-own PRs, oldest first, each with its ticket hold.
    "wip": wip,
}))
PY
)"

# ONE READER OF THE PICK RULES (ASK-4311). The daily API-credit report has to
# say how many tickets are left to be done, and the only honest answer is the
# number ready() itself produces: a second reader of these rules in the report
# would drift from this one and report a queue nobody is actually working. So the
# report asks the worker, and this flag is the whole interface -- print the pick
# list and stop, before any claim, branch, worktree or agent run.
#
# READ-ONLY BY CONSTRUCTION, and `ready_only()` above is what makes that true
# rather than merely claimed: the brake, the fetch and the default-branch
# resolution all sit above this line and all three page or exit non-zero, so each
# is guarded there. Everything else above this line reads Linear, the registry
# and `gh pr list`. Nothing above it writes, claims, pauses or pages.
if ready_only && [ -z "$MOVER_OF" ]; then
  printf '%s\n' "$PICKED" >&9
  exit 0
fi

INFRA="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("infra_error",""))' 2>/dev/null)"
if [ -n "$INFRA" ]; then
  say "INFRA: linear unreachable ($INFRA). Not counted against any issue."
  exit 0
fi

READY_COUNT="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)["ready"]))')"

# MISCONFIG BEFORE ANY COUNT IS BELIEVED (ASK-275). Checked ahead of the ready
# line because if the derived project matches nothing on the board, that count
# is 0 for a reason that has nothing to do with the board being empty. Reporting
# "nothing ready" there would be a loop that stopped working while claiming to
# be finished -- the one outcome worse than the queue it replaced. It PAGES and
# exits non-zero for the same reason the git-fetch guard at line 203 does: a log
# line is not surfacing, and this is environmental, not an issue's fault.
PROJECT_KNOWN="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("project_known"))' 2>/dev/null)"
if [ "$PROJECT_KNOWN" = "False" ]; then
  say "MISCONFIG: repo identity '$REPO_PROJECT' (from $TARGET_REPO) matches NO Linear project on team ASK."
  say "MISCONFIG: every issue would be filtered out, so this run picked nothing for a config reason, not an empty board."
  say "MISCONFIG: fix by renaming the Linear project to match the checkout, or set KIPI_LINEAR_PROJECT."
  bash "$NOTIFY" "kipi worker: repo identity '$REPO_PROJECT' matches no Linear project, so the queue reads empty and NO work can ever be picked. Do: set KIPI_LINEAR_PROJECT in the worker's environment, or rename the project to match the checkout." 2>/dev/null || true
  exit 9
fi

# THE REACHABLE HALF IS SPLIT BY THE REAL GATE, NOT BY A COPY OF ITS RULES
# (ASK-840). A project with a checkout is not therefore dispatchable, and the
# difference is exactly what repo-preflight.sh already decides. Re-implementing
# any of its checks here would be a second copy, and the copy is what goes stale
# (the client-repo refusal was reversed by RULE-2026-10-30-A in preflight alone,
# which is the proof). So preflight is executed, once per distinct project, and
# its own words become the reason.
#
# A few gh calls per distinct project, once per run, not per issue.
PREFLIGHT="$SCRIPT_DIR/repo-preflight.sh"
# UNIT SEPARATOR, NOT TAB. Tab is an IFS WHITESPACE character, so bash collapses
# runs of it however IFS is set -- and an unpinned row has an EMPTY remote, which
# is the common case here (only two registry rows pin one). Measured with a probe
# on a 4-field row whose third field was empty: read landed the COUNT in $_remote
# and left $_cnt unset, so every reachable project scored 0 issues and both report
# lines below vanished entirely. \037 is not IFS whitespace, so an empty field
# stays an empty field. kipi-dispatch.sh:640 reads its rotation rows the same way
# and carries the same latent hole (captured as spillover, not fixed here).
REACH_ROWS="$(printf '%s' "$PICKED" | python3 -c 'import json,sys
for r in json.load(sys.stdin).get("reachable_rows", []):
    print("\037".join([r.get("project",""), r.get("path",""), r.get("remote",""), str(r.get("count",0))]))' 2>/dev/null)"

DROPPED=0; DROPPED_IN=""; REFUSED_N=0; REFUSED_IN=""
while IFS=$'\037' read -r _proj _path _remote _cnt; do
  [ -n "${_proj:-}" ] || continue
  _cnt="${_cnt:-0}"
  # No path means no registry row backs this project (the unreadable-registry
  # collapse). Reporting it as today's routine skip is the honest answer: we
  # cannot ask the gate anything without a target.
  if [ -z "${_path:-}" ] || _pf_out="$(bash "$PREFLIGHT" "$_path" "${_remote:-}" 2>&1)"; then
    DROPPED=$((DROPPED + _cnt))
    DROPPED_IN="${DROPPED_IN:+$DROPPED_IN, }$_proj"
  else
    REFUSED_N=$((REFUSED_N + _cnt))
    # THE CHECK NAMES, NOT THE FULL MESSAGES. One failed check carries a fix
    # command long enough to bury the line it is on, and this is read in a daily
    # digest. The class of refusal is what tells a curable one (hooks)
    # from one that needs a person's decision (kill-switch), which is the
    # decision being supported.
    _why="$(printf '%s' "$_pf_out" | grep '^FAIL' | sed 's/^FAIL \([^:]*\):.*/\1/' | tr '\n' ',' | sed 's/,$//')"
    REFUSED_IN="${REFUSED_IN:+$REFUSED_IN; }$_proj (${_why:-refused})"
  fi
done <<REACHEOF
$REACH_ROWS
REACHEOF

UNREACH="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("unreachable",0))' 2>/dev/null)"
UNREACH_IN="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(", ".join(json.load(sys.stdin).get("unreachable_projects",[])))' 2>/dev/null)"
REG_OK="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("registry_ok",True))' 2>/dev/null)"
DEFERRED="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("deferred_needs_scope",0))' 2>/dev/null)"

say "worker: $READY_COUNT ready issue(s) (owner:sana, has a DoR, not owner:assaf, project=$REPO_PROJECT)"
printf '%s' "$PICKED" | python3 -c 'import json,sys
for e in json.load(sys.stdin).get("endless", []):
    print("worker: project %s: %s, so its %d ready ticket(s) are not started; it starts again once its text has lines under The work is finished when" % (e["project"], e["why"], e["count"]))' 2>/dev/null |
  while IFS= read -r line; do say "$line"; done
# The dispatcher's shared-files gate asks about the whole list at once (ASK-7444), so it gets the
# ids this pick already read instead of reading the board again.
if [ -n "${KIPI_READY_IDS_FILE:-}" ]; then
  printf '%s' "$PICKED" | python3 -c 'import json,sys; print(" ".join(i["id"] for i in json.load(sys.stdin)["ready"]))' \
    > "$KIPI_READY_IDS_FILE" 2>/dev/null || true
fi
# THE STARTED HALF OF THE POOL, SAID OUT LOUD (ASK-3825). Two lines, because the
# two answers need different readers: re-picked tickets are work this loop now
# owns again, held ones are someone live (a lane, a claim, a PR on another
# branch) and must read as held, not as missing.
STARTED_PICKED="$(printf '%s' "$PICKED" | python3 -c 'import json,sys
print(" ".join(i["id"] for i in json.load(sys.stdin)["ready"] if i.get("why") == "started, no live claim"))' 2>/dev/null)"
[ -n "$STARTED_PICKED" ] && say "worker: $(printf '%s\n' $STARTED_PICKED | grep -c .) of them started, no live claim (In Progress with nobody on it, back in the pool): $STARTED_PICKED"
STARTED_HELD="$(printf '%s' "$PICKED" | python3 -c 'import json,sys
print("; ".join(h["id"] + " (" + h["why"] + ")" for h in json.load(sys.stdin).get("started_held", [])))' 2>/dev/null)"
[ -n "$STARTED_HELD" ] && say "worker: started ticket(s) held, not re-picked: $STARTED_HELD"
# Accounted for, never silently dropped. These two lines are what let an operator
# tell a working filter from a broken query without re-querying Linear by hand.
[ "${DROPPED:-0}" != "0" ] && say "worker: $DROPPED ready-shaped issue(s) skipped as out-of-repo (other project: $DROPPED_IN) -- this checkout is $REPO_PROJECT and cannot check those out"
# THE THIRD BUCKET (ASK-840). Reachable, and refused anyway. Stated on its own
# line for the same reason UNREACHABLE was: the response differs. A routine skip
# resolves itself on a later rotation turn, an unreachable repo needs a clone, and
# this one needs a cure (hooks drift), a decision (the kill
# switch), or a change outside the repo (branch protection on a GitHub plan that
# has no protection toggle, which no script can cure). Collapsing it into the
# skip line promises the operator a turn that is not coming until someone acts.
[ "${REFUSED_N:-0}" != "0" ] && say "worker: $REFUSED_N ready-shaped issue(s) REFUSED by preflight: the checkout exists but the gate will not let a dispatcher in -- $REFUSED_IN"
# UNREACHABLE IS NOT A ROUTINE SKIP, AND NEVER SHARES ITS LINE (ASK-729). A skip
# resolves itself on a later rotation turn; this does not resolve at all until a
# human clones or registers the repo. It is stated separately, with the project
# names and the count, on every run -- because the failure being fixed here is
# 13 days of a real backlog reading as normal filter output.
[ "${UNREACH:-0}" != "0" ] && say "worker: $UNREACH ready-shaped issue(s) UNREACHABLE: no local checkout for $UNREACH_IN -- no dispatcher on this machine can reach them until those repos are cloned and registered"
# Fail loud rather than classify on a guess (see registry_ok in the picker).
[ "$REG_OK" = "False" ] && say "worker: WARNING instance-registry.json could not be read, so reachability is UNKNOWN this run and every out-of-repo issue is reported as a routine skip"
[ "${DEFERRED:-0}" != "0" ] && say "worker: $DEFERRED issue(s) held at needs-scope (refused as unexecutable; the DoR drafter re-scopes them)"
STEP0_HELD="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d.get("step0_already_built",0), " ".join(d.get("step0_already_built_ids",[])))' 2>/dev/null)"
[ "${STEP0_HELD%% *}" != "0" ] && [ -n "$STEP0_HELD" ] && say "worker: ${STEP0_HELD%% *} issue(s) held at step0:already-built (the file exists; cap-ladder.py's 2h sweep drops the label once step 0 no longer stops it:${STEP0_HELD#* })"

# THE FOUNDER QUEUE IS AN ERROR PATH (ASK-353). Directive 2026-08-03: "nothing
# should be on me". The archived PRD called owner:assaf the designed destination
# for founder-routed work; that decision is reversed, the queue was emptied (85
# issues) and it must never refill. So a non-zero count is stated as a DEFECT on
# its own line, and paged -- because the failure mode being closed here is
# exactly the silent one: ready() filtered these out without a word, so a
# refilling founder queue looked identical to an empty board.
#
# NOT a hard exit. Refusing to run would let one mislabelled issue stop the whole
# loop, which routes MORE work to the founder, not less. Loud and still working
# is the behaviour the directive asks for.
FOUNDER_ROUTED="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("founder_routed",0))' 2>/dev/null)"
if [ "${FOUNDER_ROUTED:-0}" != "0" ]; then
  FOUNDER_IDS="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(" ".join(json.load(sys.stdin).get("founder_routed_ids",[])))' 2>/dev/null)"
  say "worker: DEFECT: owner:assaf is an ERROR PATH, not a queue (founder directive 2026-08-03), and $FOUNDER_ROUTED open issue(s) carry it: ${FOUNDER_IDS:-unknown}"
  say "worker: DEFECT: whatever routed those to the founder is the bug. Re-label them owner:sana with a DoR, or needs-scope if the spec is not executable."

  # THE LOG LINES ABOVE FIRE EVERY RUN. THE PAGE DOES NOT (codex PR #215, major).
  # The worker ticks every 15 minutes, so an unguarded page here meant the same
  # sentence on the founder phone ~96 times a day for as long as one mislabelled
  # issue sat there -- and this alert asks for a HUMAN relabel, so it necessarily
  # keeps firing until he acts. That is cry-wolf by construction: the louder it
  # gets the faster it is muted, and a muted channel is how the silent board this
  # whole reversal exists to kill comes back wearing a different coat.
  #
  # DEDUPED PER ISSUE ID, NOT PER RUN AND NOT PER POPULATION. Per run pages every
  # tick (the bug). Per population re-pages on every DEPARTURE too -- relabel one
  # of four and the remaining three look like a new episode -- so the fix would
  # page most on a queue being correctly drained. Per id is the honest unit: each
  # newly founder-routed issue is one new instance of the routing bug, and it is
  # announced once.
  #
  # ONE CONSOLIDATED LINE, never one per id (founder-notifications.md). The claim
  # is about the routing, not about each issue; N pages for N issues is the same
  # cry-wolf failure in a smaller font. New ids decide WHETHER to page, the full
  # population is what the line REPORTS.
  #
  # Uses the ledger's claim-flag verb directly rather than page_once(), which is
  # defined ~200 lines below this block. This site cannot move down to reach it:
  # the `READY_COUNT = 0` early exit sits between them, and an empty board with a
  # refilling founder queue is exactly the case that must still page.
  # THE CLAIM IS PROVISIONAL, AND THE RECOVERY IS NOT ON THIS LINE. Read this
  # before concluding that a kill here mutes the issue forever (codex PR #215
  # round 7 raised exactly that, having probed only for a `trap` between the
  # claim and the send; there is none, and none is needed):
  #
  #   claim-flag <id> founder-routed         <- here. provisional.
  #   claim-flag <id> founder-routed-filed   <- only after the notifier exits 0
  #   the sweep below the FOUNDER_ROUTED block releases any founder-routed flag
  #   whose -filed marker is absent, on the NEXT tick
  #
  # So a SIGKILL, a reboot or launchd stopping the job between these two leaves
  # a claimed-but-unfiled flag, and the next run releases it and pages. That is
  # the reclaim-after-the-fact shape; it needs no in-process handler, because a
  # kill runs no handler. Proven end to end by test-worker-project-scope.sh case
  # 6h, whose fixture is the exact ledger state a kill leaves, written by the
  # ledger CLI -- and mutation-killed: treat an unfiled claim as filed and 6h
  # goes red.
  FOUNDER_NEW=""
  for fid in $FOUNDER_IDS; do
    rc=0
    python3 "$LEDGER" "$ATTEMPTS" claim-flag "$fid" founder-routed >/dev/null 2>&1 || rc=$?
    case "$rc" in
      0) FOUNDER_NEW="$FOUNDER_NEW $fid" ;;
      1) : ;;   # already announced on an earlier run -- stay quiet
      # 2 = nothing written, 3 = lock contended. Same routing as ledger_fault():
      # the caller writes NOTHING, because a page whose dedup did not record is a
      # page that repeats forever (exit 2) -- the failure being fixed here. Exit 3
      # defers by one cycle, it does not drop.
      # 5 = the ledger refused a live-path write under a test (ASK-4052): the cause is
      # the test, not the file, so it is named apart (PR #669 review round 2).
      5) say "WARN: the attempts ledger refused the founder-routed flag for $fid (exit 5): this worker runs under a test and $ATTEMPTS is the live ledger. Set KIPI_STATE_DIR in the test that started it." ;;
      *) say "WARN: the attempts ledger did not record the founder-routed flag for $fid (exit $rc) -- not paging, to avoid an undeduplicated repeat. Check $ATTEMPTS is writable." ;;
    esac
  done
  # THE CLAIM IS PROVISIONAL UNTIL THE ALERT IS FILED (codex PR #215 round 3,
  # major). The flag was claimed above and the send's status was thrown away by
  # `|| true`, so ONE failed send -- a 20s timeout, a Linear 500, an unset API key
  # on a fresh machine -- marked the issue announced forever. The next tick read
  # the flag, stayed quiet, and the founder queue refilled in silence: the exact
  # failure this whole block exists to end, now reached through the fix for it.
  #
  # CLAIM-THEN-CLEAR, not send-then-claim. The invariant that ordering protects is
  # the one the dedup was built for: a page must never go out without its dedup
  # already recorded, because a page whose flag did not land repeats every 15
  # minutes forever. Sending first inverts that. So the claim stays first and a
  # send that did not file gives it back.
  #
  # slack-notify.sh's exit contract (its own header) is what makes this decidable
  # rather than a guess: 0 filed, 1 attempted and failed, 3 no Linear API key
  # configured, 4 refused as a fixture run. Only 0 means a ticket exists, so only
  # 0 keeps the claim. 3 and 4 are not errors and still filed nothing -- holding a
  # claim for them would mean the first page after the key is configured never
  # goes out.
  if [ -n "$FOUNDER_NEW" ]; then
    NRC=0
    bash "$NOTIFY" "kipi worker: $FOUNDER_ROUTED issue(s) are labelled owner:assaf, which is an error path now, not a queue (${FOUNDER_IDS:-unknown}). New since the last page:${FOUNDER_NEW}. Do: find what routed them there and re-label to owner:sana or needs-scope." 2>/dev/null || NRC=$?
    if [ "$NRC" = "0" ]; then
      # THE SECOND HALF OF THE CLAIM (codex PR #215 round 5, major). The claim
      # above is PROVISIONAL: between it and this line the worker can be killed
      # -- launchd stopping the job, a reboot, an OOM -- and the release below
      # only runs when the notifier RETURNED non-zero. A kill returns nothing, so
      # the flag stood with no ticket behind it and that issue was muted forever.
      # The sweep further down cannot see it either: the issue is still IN the
      # founder population, so departure never releases it.
      #
      # So "claimed" and "filed" are two facts and they are recorded separately.
      # A flag that is claimed and not filed is an interrupted announcement, and
      # the sweep releases it on the next tick.
      #
      # A kill in the OTHER window -- after the ticket filed, before this line --
      # costs ONE duplicate page. That direction is chosen deliberately: a
      # repeated page is visible and self-correcting, a swallowed one is the
      # silent founder queue this whole block exists to end.
      for fid in $FOUNDER_NEW; do
        frc=0
        python3 "$LEDGER" "$ATTEMPTS" claim-flag "$fid" founder-routed-filed >/dev/null 2>&1 </dev/null || frc=$?
        # 0 = recorded here, 1 = already recorded (a duplicate page after a kill
        # in the narrow window above). Anything else means nothing was written,
        # so the next run reads an unfiled claim and pages again -- the safe
        # direction, but say it out loud rather than let a duplicate look random.
        case "$frc" in
          0|1) : ;;
          *) say "WARN: filed the owner:assaf alert for $fid but could not record that (exit $frc) -- it will page once more on the next run." ;;
        esac
      done
    fi
    if [ "$NRC" != "0" ]; then
      say "WARN: the owner:assaf alert did NOT file (notifier exit $NRC). Releasing the announce flag for${FOUNDER_NEW} so the next run tries again."
      for fid in $FOUNDER_NEW; do
        crc=0
        python3 "$LEDGER" "$ATTEMPTS" clear-flag "$fid" founder-routed >/dev/null 2>&1 || crc=$?
        # THE ONE CASE THAT STAYS BROKEN, SAID OUT LOUD. If the release also fails
        # the flag is set with nothing filed behind it, which is the bug above. It
        # cannot be fixed from here -- the ledger is the single writer and going
        # around it is how two runs corrupt it -- so it is named, with the command
        # that clears it by hand, instead of leaving one id silently muted.
        [ "$crc" = "0" ] || say "WARN: could not release the founder-routed flag for $fid (exit $crc) -- that issue will NOT page again until: python3 $LEDGER $ATTEMPTS clear-flag $fid founder-routed"
      done
    fi
  fi
fi

# --- RECOVERY RE-ARMS THE ANNOUNCEMENT (codex PR #215 round 4, major) --------
#
# `claim-flag` was set on the first page and cleared on exactly one event: a send
# that failed. Nothing cleared it when the issue RECOVERED. So: ASK-x is
# mislabelled owner:assaf, the page fires, the flag sticks; someone re-labels it
# owner:sana and the issue leaves this population with its flag still held; the
# same issue is mis-routed again next week and `claim-flag` answers 1 -- already
# announced -- and the second occurrence is swallowed. Permanently, until someone
# hand-clears the ledger, which nobody knows to do because there is no page
# telling them to. A detector that stops detecting is worse than no detector: the
# board reads quiet for the same reason it read quiet before this whole block
# existed. Same defect class as clear-automerge in attempts-ledger.py, where a PR
# armed, unarmed and armed again went permanently silent.
#
# THE FLAG MEANS "announced WHILE routed", so departure from the population is
# what releases it. Clearing on departure never pages -- it only re-arms that id
# for a future recurrence -- so it does NOT reintroduce the per-population
# re-paging the block above rejects (relabel one of four and the other three
# stay claimed, because they are still in the population).
#
# RUNS ON EVERY TICK INCLUDING AN EMPTY QUEUE, which is why it sits outside the
# `FOUNDER_ROUTED != 0` guard: the case being fixed is precisely the one where
# the population is now empty and the flags from the last episode are still set.
# It is above the `READY_COUNT = 0` early exit for the same reason the page site
# is: a board with nothing ready still has to re-arm.
#
# SKIPPED, NOT EMPTIED, WHEN THE PICKER OUTPUT IS UNREADABLE. An unparseable
# $PICKED would make the current population read as empty and this sweep would
# release every flag it holds, so the next tick re-pages the entire founder queue
# -- a page storm caused by a broken picker, announcing nothing new. The sentinel
# says the JSON parsed; without it the sweep does nothing and the flags stand.
FOUNDER_POP="$(printf '%s' "$PICKED" | python3 -c '
import json, sys
d = json.load(sys.stdin)
print("PARSED")
print(" ".join(d.get("founder_routed_ids", [])))
' 2>/dev/null)"
if [ "$(printf '%s\n' "$FOUNDER_POP" | head -1)" = "PARSED" ]; then
  FOUNDER_STILL=" $(printf '%s\n' "$FOUNDER_POP" | sed -n '2p') "
  while IFS= read -r flagged; do
    [ -n "$flagged" ] || continue
    # TWO WAYS A CLAIM STOPS STANDING FOR A SENT PAGE.
    #
    # (1) The issue LEFT the population: recovered, so the flag must come off or
    #     the next recurrence of that id is swallowed.
    # (2) The claim was never FILED: the worker was killed between claim-flag and
    #     the notifier returning (codex PR #215 round 5, major). Departure alone
    #     cannot see this one -- the issue is still founder-routed, so it stays
    #     in FOUNDER_STILL forever while its flag suppresses every later tick.
    #     The failed-send release below only runs when the notifier RETURNED.
    #
    # Checked in that order because a departed id needs no filed-lookup.
    WHY_RELEASE="is no longer founder-routed"
    case "$FOUNDER_STILL" in
      *" $flagged "*)
        FILED="$(python3 "$LEDGER" "$ATTEMPTS" get "$flagged" founder-routed-filed "" 2>/dev/null </dev/null)"
        # A read that FAILED returns empty too, and empty means "release it" --
        # so an unreadable ledger costs a duplicate page, never a swallowed one.
        [ -n "${FILED:-}" ] && continue
        WHY_RELEASE="was announced but the alert never filed (worker killed mid-announce)"
        ;;
    esac
    src=0
    # </dev/null: this loop reads the flagged list from a heredoc on stdin, and a
    # child inheriting it would eat the remaining ids.
    python3 "$LEDGER" "$ATTEMPTS" clear-flag "$flagged" founder-routed >/dev/null 2>&1 </dev/null || src=$?
    python3 "$LEDGER" "$ATTEMPTS" clear-flag "$flagged" founder-routed-filed >/dev/null 2>&1 </dev/null || true
    if [ "$src" = "0" ]; then
      say "worker: $flagged $WHY_RELEASE -- released its announce flag, so it can page again"
    else
      # Named, not swallowed. A release that did not land leaves that id muted
      # for its next recurrence, which is the defect this sweep exists to close,
      # so it gets the hand command exactly like the failed-send release above.
      say "WARN: could not release the founder-routed flag for $flagged (exit $src) -- that issue will NOT page again if it recurs, until: python3 $LEDGER $ATTEMPTS clear-flag $flagged founder-routed"
    fi
  done <<FRECOVEOF
$(python3 "$LEDGER" "$ATTEMPTS" list-flagged founder-routed 2>/dev/null)
FRECOVEOF
fi

BLOCKED_CAP="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("blocked_capability",0))' 2>/dev/null)"
BLOCKED_IDS="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(" ".join(json.load(sys.stdin).get("blocked_capability_ids",[])))' 2>/dev/null)"
# ONE consolidated line per run, never one per issue. Six issues blocked on the
# same missing permission is ONE fact about the environment, and six pages of it
# is the cry-wolf failure founder-notifications.md names. The count is the signal:
# a queue starving on a capability nobody has granted looks identical to a quiet
# queue unless someone says the number out loud.
if [ "${BLOCKED_CAP:-0}" != "0" ]; then
  say "worker: $BLOCKED_CAP issue(s) held at blocked:capability -- the specs are sound, the runner is missing something it cannot grant itself ($BLOCKED_IDS)"
fi
EXPIRED_PARKS="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("expired_parks",0))' 2>/dev/null)"
EXPIRED_IDS="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print(" ".join(json.load(sys.stdin).get("expired_park_ids",[])))' 2>/dev/null)"
ICEBOX_LINE="$(printf '%s' "$PICKED" | python3 -c 'import json,sys
b = json.load(sys.stdin).get("icebox") or {}
n = {k: len(b.get(k) or []) for k in ("park", "refill", "expire", "stamp")}
if any(n.values()):
    print("ready cap: %d to icebox, %d back from icebox, %d past 30 days handed to the park close, %d stamped (%d were already iceboxed and waiting); writes: %s" % (n["park"], n["refill"], n["expire"], n["stamp"], b.get("waiting", 0), b.get("applied") or "none (dry run)"))' 2>/dev/null)"
[ -n "$ICEBOX_LINE" ] && say "worker: $ICEBOX_LINE"
ICEBOX_ERR="$(printf '%s' "$PICKED" | python3 -c 'import json,sys;print((json.load(sys.stdin).get("icebox") or {}).get("error",""))' 2>/dev/null)"
[ -n "$ICEBOX_ERR" ] && say "worker: WARNING $ICEBOX_ERR"
# THE CAP LABELS ARE WRITTEN HERE AND NOWHERE IN THE ISSUE LOOP (ASK-3950). Stops
# before any claim, branch or agent run, like --release-only above.
if [ "$ICEBOX_ONLY" = "1" ]; then
  say "icebox-only: the labels are moved; no issue is started"
  exit 0
fi
# SAID ONLY WHEN THE OPEN-PR RAIL WAS ASKED (PR #649 round 1, minor). The heads
# come from the WIP list, which is empty under --issue, with no GitHub slug, and
# when gh failed. There the count would name tickets whose open PR keeps E2 off
# them, so the sentence would be false. Nothing is picked wrongly in those runs:
# --issue replaces the pool, and a failed list starts nothing this tick.
if [ "${EXPIRED_PARKS:-0}" != "0" ] && [ -z "$ONLY_ISSUE" ] && [ "${WIP_OWN_RC:-}" = "0" ]; then
  say "worker: $EXPIRED_PARKS issue(s) parked past the review date sort last: worked after every live ticket (D32; first ids: $EXPIRED_IDS)"
fi

# AN EMPTY QUEUE DOES NOT END THE RUN WHILE A PR MAY MOVE (PR #613 review round 1,
# major 2). The PR block sits below this line, so with nothing ready it never ran
# and the oldest movable own PR waited on new tickets. An unread list gets through
# for its page too.
read -r WIP_HOLDS WIP_COUNTED <<<"$(printf '%s' "$PICKED" | python3 -c 'import json,sys
w = json.load(sys.stdin).get("wip") or {}
holds = w.get("asked") and (w.get("count") or not w.get("known"))
print("1" if holds else "0", "1" if w.get("asked") and w.get("known") else "0")' 2>/dev/null)"
# A COUNTED PILE ENDS A COUNT OUTAGE. Released here, above the early exit, so
# a good count re-arms the page whether or not anything is ready; the page
# itself is in the WIP block below.
WIP_COUNT_CLAIM="$STATE_DIR/wip-count-outage"
[ "${WIP_COUNTED:-0}" = "1" ] && env_alert_release "$WIP_COUNT_CLAIM"
if [ "$READY_COUNT" = "0" ] && [ "${WIP_HOLDS:-0}" != "1" ]; then
  say "nothing ready. The DoR drafter feeds this queue; check kipi dor."
  emit_idle_result
  exit 0
fi

attempts_for() { python3 -c "
import json,sys
try: d=json.load(open('$ATTEMPTS'))
except Exception: d={}
print(d.get(sys.argv[1],{}).get('count',0))" "$1"; }

# SINGLE-WRITER CHOKEPOINT FOR THE ATTEMPTS LEDGER (codex round 4, major 1).
#
# This was a bare read-modify-write. Two workers finishing together both read the
# same count, both wrote count+1, and one update vanished -- so an issue could
# exceed MAX_ATTEMPTS and keep being dispatched, which is exactly the runaway the
# cap exists to stop. sp-53b02cc4 already recorded FIVE bumpers with this shape;
# the no-PR bump added tonight would have been the sixth. Fixing the shared helper
# fixes all of them at once, which is why it belongs here and not at a call site.
#
# The lock is `fcntl.flock` on the ledger's own lock file. This paragraph used to
# describe an O_EXCL file carrying its owner's token, justified by "macOS ships no
# flock" -- and that justification was simply false (attempts-ledger.py:60 retracts
# it in this same PR; the claim is true of the flock(1) BINARY, which is why
# converge.sh, being bash, does have to hand-roll one). The hand-rolled version had
# to guess whether a leftover lock's owner was alive, and pids wrap, so a corpse
# lock eventually named a live process that never held it and froze the counter
# forever. The kernel drops an flock on close AND on process death, so there is no
# liveness to guess at. Write-temp-then-rename makes the replacement atomic too, so
# a crash mid-write cannot leave a truncated ledger.
#
# KEEP THIS PARAGRAPH TRUE. It is the one a future agent cites when it is told to
# reuse an in-repo lock rather than invent another -- which already happened once,
# on 2026-08-02, and propagated both defects of the version it cited.
#
# A LOCK IT CANNOT TAKE MEANS IT WRITES NOTHING AND EXITS 3 (ASK-286). This
# paragraph used to say the opposite -- that the timeout took the lock BY FORCE
# rather than drop a bump -- and that reasoning was wrong in a way that made the
# lock worse than none: the forced run entered the transaction holding nothing
# and its release then deleted the live holder's lock, so both runs sat inside
# one read-decide-write. A skipped bump is recoverable (the next scheduled run
# retries, and the run that DID hold the lock is counting); two writers in one
# transaction is not. None of the callers below run under `set -e`, so a 3 is a
# reported miss on stderr, not a dead worker -- and that sentence is only true
# because nothing in this script turns errexit on behind them. `page_once` did
# exactly that for one commit (codex round 2), which is why it now reads its exit
# code through a `||` list instead of bracketing the call in `set +e`/`set -e`.
bump_attempt() { python3 "$LEDGER" "$ATTEMPTS" bump-attempt "$1" "$2" "$ATTEMPT_RUN"; }
# THE LADDER'S RUNNER CHANGE (ASK-3824, rung 2). cap-ladder.py claims this flag
# when a ticket caps a second time, so its next attempt runs on a different
# model, not the same one again: a pattern that deadlocks one model deadlocks it
# on the very next attempt too. A flag the worker reads, never a sentence in a
# prompt, because the founder's ruling is that rules live in code. The ladder is
# the only writer; it clears the flag on the rungs that run the default runner.
ladder_runner_for() {  # ladder_runner_for <issue> -> "codex" when the ladder asked for it, else ""
  [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$1" ladder_runner_codex "" 2>/dev/null)" = "True" ] && printf 'codex'
  return 0
}
# THE FINISH LANE (ASK-7844). cap-ladder.py stores row["finish"]["branch"] when
# rung 4 gives this ticket back to the worker. cap_states.py is the one reader:
# it answers only while the ladder row and an OPEN PR on that branch agree.
run_outcome_for_records() {  # <rc> <timed-out> <env-fail> -> ran|failed
  local rc="${1:-1}" timed_out="${2:-0}" env_fail="${3:-}"
  if [ "$rc" = "0" ] && [ "$timed_out" != "1" ] && [ -z "$env_fail" ]; then
    printf 'ran'
  else
    printf 'failed'
  fi
}

write_run_records() {  # the one place a finish run and an open-PR run are recorded
  [ "${RUN_STARTED:-0}" = "1" ] || return 0
  local outcome
  outcome="$(run_outcome_for_records "${PRIMARY_RC:-1}" "${RUN_TIMED_OUT:-0}" "${RECORD_ENV_FAIL:-${ENV_FAIL:-}}")"
  if [ -n "${FINISH_BRANCH:-}" ] && [ -n "${FINISH_PR:-}" ]; then
    python3 "$SCRIPT_DIR/cap-ladder.py" finish-record --issue "$ISSUE" --slug "$TARGET_SLUG" \
      --pr "$FINISH_PR" --branch "$BRANCH" --run-id "${RUN_SID:-${RUN_RECORD_ID:-}}" \
      --outcome "$outcome" --head "${RUN_HEAD_AFTER:-}" >/dev/null 2>>"$LOG" \
      || say "WARN: could not write the finish record for PR #$FINISH_PR"
  fi
  if [ -n "${RUN_PR:-}" ]; then
    python3 "$SCRIPT_DIR/cap-ladder.py" run-record --issue "$ISSUE" --slug "$TARGET_SLUG" \
      --pr "$RUN_PR" --branch "$BRANCH" --run-id "${RUN_SID:-${RUN_RECORD_ID:-}}" \
      --kind "${RUN_KIND:-rework}" --outcome "$outcome" \
      --head-before "${RUN_HEAD_BEFORE:-}" --head-after "${RUN_HEAD_AFTER:-}" >/dev/null 2>>"$LOG" \
      || say "WARN: could not write the run record for PR #$RUN_PR"
  fi
  # cap-ladder.py climbs only past an ended run, so rounds without a `ran` row held the cap for ever.
  [ -z "${CONFLICT_ROUND:-}" ] || [ "$outcome" != ran ] || bump_conflict_round "$ISSUE"
}

# --- conflict-round ledger (ASK-212) ----------------------------------------
# Its own counter in the same file, deliberately NOT `count` (failed attempts)
# and NOT `rounds` (review rounds). Three different budgets answering three
# different questions; sharing one would let a rebase attempt spend a review
# round, which is the thing the separate cap exists to prevent.
conflict_rounds_for() { python3 "$LEDGER" "$ATTEMPTS" get "$1" conflict_rounds 0; }

bump_conflict_round() { python3 "$LEDGER" "$ATTEMPTS" bump-conflict "$1"; }

# CONSECUTIVE, NOT LIFETIME (PR #25 review, finding 3). Nothing used to clear
# these keys, so the cap counted every conflict the issue ever had -- including
# ones a rebase successfully fixed -- and the third conflict across an issue's
# life was permanently un-dispatchable AND silent, because `conflict_paged` was
# already true so it did not even page. A PR that merges cleanly again ended its
# streak, so the streak's counters go with it.
#
# Only on a STATED "CLEAN": empty means gh failed and UNKNOWN means GitHub is
# still computing, and refilling a budget from a state nobody actually read is
# how an unresolvable conflict gets infinite rounds. Clearing conflict_paged
# alongside is deliberate: a NEW conflict streak after the PR was healthy is new
# information, not a repeat of the page the founder already got.
clear_conflict_rounds() { python3 "$LEDGER" "$ATTEMPTS" clear-conflict "$1"; }

# --- drift-round ledger (ASK-219, PR #30 review round 2) ---------------------
# A FOURTH key, deliberately not `count`, not `rounds`, not `conflict_rounds`.
# Four budgets, four questions. A drift round that spent the conflict budget
# would leave a real conflict un-dispatchable later; one that spent `count`
# would mark good work STUCK after three rounds that all ran fine.
drift_rounds_for() { python3 "$LEDGER" "$ATTEMPTS" get "$1" drift_rounds 0; }

bump_drift_round() { python3 "$LEDGER" "$ATTEMPTS" bump-drift "$1"; }

# CONSECUTIVE, NOT LIFETIME -- the same scar clear_conflict_rounds carries (PR
# #25 finding 3). Without this the cap would count every drift in the issue's
# life, so the third genuine drift would be permanently un-dispatchable AND
# silent, because drift_paged was already true.
#
# Cleared on "the gate did not say 40", which is the ONE reader's own answer
# rather than a second sha comparison living out here. 40 is the only code that
# means drift, so anything else means there is none right now: a review has
# repinned the record to the head, or the verdict is no longer approving, or the
# record is gone. Re-deriving that comparison in this file is exactly the
# two-readers-of-one-input defect pr-verdict-lib.sh exists to close.
clear_drift_rounds() { python3 "$LEDGER" "$ATTEMPTS" clear-drift "$1"; }

# Returns 0 the FIRST time <flag> is claimed for this issue and 1 every time
# after, so a page fires exactly once instead of once per scheduled run. A
# repeated "still stuck" every cycle is noise, and noise trains the reader to
# skim the real pages (founder-notifications.md). The flag is claimed in the
# same write that reports it, so two runs cannot both read "not paged yet".
# Takes the flag NAME so every once-only page in this script shares one
# mechanism instead of each stuck-state inventing its own convention.
claim_page_once() { python3 "$LEDGER" "$ATTEMPTS" claim-flag "$1" "$2"; }

# page_once <issue> <flag>: TRUE when this caller should page. Every once-only
# page routes through here rather than through `if claim_page_once`, because
# bash `if` only asks "was the exit 0" and the ledger answers three things
# (ASK-286, codex round 1 on PR #67, finding 2):
#
#   0  claimed here, first time         -> page
#   1  already claimed on a prior run   -> quiet
#   2  nothing written (usage error, or any unexpected failure)  -> ledger fault
#   3  nothing written (lock contended)                          -> ledger fault
#
# The bare `if` collapsed 2 and 3 into the same branch as 1, so a page was
# dropped for a state NO FILE RECORDS -- which means no later run retires it
# either. It is simply gone. That is the silent stall this worker exists to kill,
# re-created inside the mechanism built to kill it.
#
# WHAT 2 AND 3 MUST NOT DO IS RUN THE CALLER'S PAGE (codex round 4, major). They
# used to `return 0`, and `return 0` here means the CALLER writes its artifact --
# which at the stuck site is a permanent Linear comment. The dedup for that
# comment is the ledger flag. So on exactly the two codes that mean THE LEDGER
# DID NOT ANSWER, the worker drove a non-idempotent permanent write with its
# dedup switched off:
#
#   exit 3, contention: run A pages, run B takes the lock and pages   = 2 comments
#   exit 2, unwritable: nothing is ever claimed, so EVERY run posts, forever
#
# Observed pre-fix at 5 comments over 5 cycles and 4 comments for a 4-issue queue
# in ONE run (cases 7-9). "Bounded by the retry budget" was true of contention and
# false of exit 2, and the old comment above generalised from the bounded one.
# Repeating "still stuck" every 15 minutes forever is the cry-wolf failure the
# stuck site's own comment (line 814) says the once-only flag exists to prevent.
#
# So the two codes route to `ledger_fault` instead: return 1 (caller writes
# nothing) and raise the alarm through the EPHEMERAL channel, ONCE PER RUN.
# Nothing is dropped silently -- what changes is which channel hears it and what
# it is about. The fault is the LEDGER, not the issue, so the alert names the
# ledger; a Slack line is idempotent by nature where a Linear comment is not.
#
# The two codes differ in whether a later run recovers, and that difference is in
# the message, not the routing:
#   exit 3  the flag is still UNCLAIMED, so the next cycle claims it and pages.
#           Contention defers a page by one heartbeat; it does not drop it.
#   exit 2  no later run will claim it either, so no later run pages. That is a
#           real drop, and it is why the fault alert has to exist at all.
#
# IT CAPTURES THE CODE WITHOUT TOUCHING THE SHELL'S FLAGS (codex round 2, major).
# This body used to read `set +e; claim_page_once ...; rc=$?; set -e`, and that
# trailing `set -e` does not RESTORE errexit -- it ENABLES it. This script runs
# `set -uo pipefail` (line 47) and has never had `-e`, so the first page in a run
# re-flagged everything after it: the queue drain is a pipeline into `while read`,
# and the next benign non-zero killed it mid-drain while the worker still printed
# "run complete" and exited 0 -- which this file's own header tells callers to
# treat as healthy. A partial drain reported healthy is the silent stall this
# worker exists to kill, which is the second time that class has been re-created
# inside the mechanism built to kill it (finding 2 was the first).
#
# `|| rc=$?` rather than a bare call: inside a `||` list errexit is suspended, so
# this reads the code correctly whether or not a future caller has `-e`, and it
# still leaves the caller's flags exactly as it found them. Case 5 of
# test-claim-page-once-routing.sh asserts `$-` is unchanged across the call, from
# a fork running THIS script's flags -- the suite itself runs `set -euo pipefail`,
# so in-process the leak is invisible.
# ONE ALERT PER RUN, not one per issue. A broken ledger is a property of the
# WORKER, so a 40-issue queue must not send 40 alerts -- that is the same
# cry-wolf failure in the channel we just moved the notice into. Every issue that
# hits it still lands in the run log via `say`; the Slack line fires on the first
# one and names it as an example. Run-scoped state, so the next worker run (a
# fresh process, 15 minutes later) alerts again while the fault is still real.
LEDGER_FAULT_ALERTED=0
ledger_fault() {
  local issue="$1" flag="$2" rc="$3" detail
  case "$rc" in
    3) detail="the lock was contended, so nothing was written. The flag is still UNCLAIMED and the next run will claim it and page -- this defers a page by one cycle, it does not drop it." ;;
    5) detail="the ledger refused a live-path write because this worker runs under a test (KIPI_TEST=1 or pytest, ASK-4052). The test that started it must set KIPI_STATE_DIR to a temp folder." ;;
    *) detail="the ledger wrote nothing (exit $rc). No later run will claim this flag either, so no later run will page: this state is dropped until the ledger is writable." ;;
  esac
  say "WARN: the attempts ledger did not record the $flag flag for $issue (exit $rc) -- $detail"
  [ "$LEDGER_FAULT_ALERTED" -eq 0 ] || return 0
  LEDGER_FAULT_ALERTED=1
  local fix="check the ledger file is writable"
  [ "$rc" = "5" ] && fix="set KIPI_STATE_DIR in the test that ran this worker; the live ledger is refused under a test (ASK-4052)"
  bash "$NOTIFY" "kipi worker: the attempts ledger at $ATTEMPTS is not answering (exit $rc, first seen on $issue/$flag). Once-only pages cannot be de-duplicated while this holds, so the worker is staying quiet on them rather than re-posting. Do: $fix." 2>/dev/null || true
}

page_once() {
  local rc=0
  claim_page_once "$1" "$2" || rc=$?
  case "$rc" in
    0) return 0 ;;
    1) return 1 ;;
    *) ledger_fault "$1" "$2" "$rc"
       return 1 ;;
  esac
}

# Pops the two auto-merge page flags the moment the PR is SEEN armed. Same scar
# clear_conflict_rounds and clear_drift_rounds both carry (PR #25 finding 3): a
# once-only page with no clear is a page that fires once in an issue's LIFE, so
# the second time the state is real it is silent -- and silent is the failure
# this whole issue exists to kill. Only ever called on a STATED "armed": clearing
# off a state nobody could read would refill the budget from a guess.
clear_automerge_pages() { python3 "$LEDGER" "$ATTEMPTS" clear-automerge "$1"; }

# --- arm auto-merge (ASK-222) ------------------------------------------------
# arm_automerge <pr-number> <dir>: make GitHub own the merge, and publish what
# that attempt actually reached. Sets $AUTOMERGE to armed | unarmed | unknown.
#
# ONE FUNCTION, TWO CALLERS, and that is the whole of PR #33 round 3's major.
# This logic lived inline at step 5, which only runs when a ROUND is dispatched.
# The gate above `continue`s on an approved, clean, non-drifted PR -- a PR with
# nothing left to do but merge, which is precisely the population this issue is
# named for -- four hundred lines before step 5 exists. So the done PRs were the
# ones nothing ever armed, and converge.sh Slacked "no human merge needed" over
# that state off a comment claiming otherwise. A second copy at the gate would
# have been two arms with drifting semantics; this is one.
#
# BEFORE the review at step 5, never after. `--auto` is not "merge now": GitHub
# holds the PR until every REQUIRED context is green, and `kipi/reviewer-approved`
# is ABSENT until the reviewer posts it (ASK-217). Arming afterwards would need
# something to come back once the review lands -- the same gap wearing a coat.
#
# BLAST RADIUS -- READ THIS BEFORE TOUCHING BRANCH PROTECTION. With this function
# in place, code reaches main with no human in the path, on a repo that fans out
# fleet-wide through `kipi update`. The only thing between a diff and main is the
# set of REQUIRED contexts on the branch. Remove `kipi/reviewer-approved` from
# that set and this becomes an unreviewed-merge machine. It was made required
# FIRST, and watched refusing on ABSENT and on FAILURE (PRs #27, #30), before
# this was allowed to exist. This worker still never merges anything: GitHub
# merges, and only once the required checks pass.
#
# THE PROBE'S rc IS PART OF ITS ANSWER (PR #33 review round 1, finding 3). `gh pr
# view` says true/false when it answers at all and an EMPTY STRING when it could
# not -- a rate limit, a dropped connection, an unattended schedule against a
# live API. Reading that empty string as "not armed" is how an ARMED PR earns a
# warning saying it will sit green forever plus a command already run. Three
# states are kept apart, never two: armed / unarmed / could not tell.
AUTOMERGE=""
arm_automerge() {
  local pr="$1" dir="$2"
  AUTOMERGE="unknown"
  # `gh pr merge --auto --squash ''` acts on whatever branch the cwd is on, so an
  # empty number is not "arm nothing", it is "arm something else".
  [ -n "$pr" ] || { AUTOMERGE=""; return 0; }
  # ASKED FOR, not armed-and-forgiven. This runs on the same PR every rework
  # round AND on every scheduled run for as long as the PR sits approved, so a
  # warning per pass would train the operator to skim the one that matters -- and
  # which exit code `gh pr merge` returns for an already-armed PR varies by
  # version. Asking makes the no-op a real no-op. The probe, the arm and the
  # re-probe live in pr-verdict-lib.sh's automerge_arm (ASK-310) so converge.sh
  # runs the SAME call instead of paging it to a human.
  automerge_arm "$pr" "$dir" "$LOG"
  AUTOMERGE="$AUTOMERGE_ARM_STATE"
  if [ "$AUTOMERGE_ARM_NEW" = "1" ]; then
    say "$ISSUE: auto-merge armed on PR #$pr (GitHub merges it once every required check is green)"
  elif [ "$AUTOMERGE" = "armed" ]; then
    # Already armed, or the refusal WAS the no-op and the re-probe said so.
    # Silent on purpose: this is the healthy state.
    :
  elif [ "$AUTOMERGE_ARM_HELD" = "1" ] && [ "$AUTOMERGE" = "unarmed" ]; then
    # A SPEC HOLD IS THE EXPECTED PATH, NOT A STALL (PR #816 review, finding 2).
    # This arm runs right after the PR opens, before closeout, so the spec still
    # reads in-progress here on nearly every run. The unarmed branch below paged
    # it as "sits there forever. Needs a human: gh pr merge --auto --squash N":
    # false, since pr-owner.py re-asks the gate hourly and arms once the spec
    # reads closed, and the command it named is the merge the gate refused.
    # Log only, with the gate's own line, and no command to run. A hold whose
    # disarm failed is NOT this branch: it stays "unknown" and pages below.
    # A DRAFT HOLD IS NOT THE SPEC HOLD (ASK-7137). Both land here with HELD=1 and
    # unarmed, and the spec sentence names a gate that never ran on a draft. Same
    # shape, different holder and different thing a person does about it.
    if [ "${AUTOMERGE_ARM_DRAFT:-}" = "1" ]; then
      say "$ISSUE: PR #$pr is a draft, so auto-merge was not armed (${AUTOMERGE_ARM_ERR:-GitHub does not auto-merge a draft}). Marking it ready for review arms it; pr-owner.py's hourly pass does that arming once it is ready."
    else
      say "$ISSUE: PR #$pr held by the spec gate, not armed (${AUTOMERGE_ARM_ERR:-spec-merge-gate.py refused}). pr-owner.py's hourly pass re-asks the gate once the PR is past its own young/wait windows, and arms it when the spec reads closed."
    fi
  else
    if [ "$AUTOMERGE" = "unknown" ]; then
      AUTOMERGE="unknown"
      # STILL AUDIBLE, but claiming only what can be backed. gh refused the arm
      # AND refused the state, so "it will sit green and unmerged" is a sentence
      # nothing here knows to be true -- and this may equally be a PR that is
      # fine. It pages anyway: this is the branch where the PR may really be
      # unarmed, and quieting it would re-create the stall one layer down.
      say "WARN: could not arm auto-merge on PR #$pr for $ISSUE and could not read its state either -- gh answered neither. If it sits green: gh pr merge --auto --squash $pr"
      if page_once "$ISSUE" automerge_unknown_paged; then
        bash "$NOTIFY" "worker: $ISSUE PR #$pr -- gh could neither arm auto-merge nor read its state, so whether this PR merges itself is unknown. Needs a human to check: gh pr merge --auto --squash $pr" 2>/dev/null || true
      fi
    else
      AUTOMERGE="unarmed"
      # LOUD MEANS $NOTIFY, NOT $LOG (PR #33 review round 1, finding 1 -- major).
      # This was `say` alone, and `say` is `tee -a "$LOG"`: under the launchd
      # heartbeat that is a file nobody opens at 3am. This worker's channel for
      # "a human must do something" is `bash "$NOTIFY"`, used at five other sites
      # in this file, and this state is exactly that -- the message ends in the
      # command a human has to run. An unarmed PR is invisible by construction
      # (everything green, nothing merges, no signal), so a log-only warning does
      # not kill the silent stall, it relocates it.
      say "WARN: could not arm auto-merge on PR #$pr for $ISSUE (${AUTOMERGE_ARM_ERR:-gh printed no reason}) -- it will sit green and unmerged until someone runs: gh pr merge --auto --squash $pr"
      if page_once "$ISSUE" automerge_unarmed_paged; then
        bash "$NOTIFY" "worker: $ISSUE PR #$pr is NOT armed -- it goes green and sits there forever. Needs a human: gh pr merge --auto --squash $pr" 2>/dev/null || true
      fi
    fi
  fi
  # ONCE PER ISSUE, NOT PER RUN -- and the comment that used to sit here claimed
  # the opposite while calling the approved-but-blocked pages above its precedent
  # (PR #33 review round 3, finding 3). All three of those go through
  # claim_page_once. So does this now, because the alternative is worse than an
  # inaccurate comment: the gate caller below re-reaches this state on EVERY
  # scheduled run for as long as the PR sits there, so per-run paging is a page
  # every cycle, forever, for one fact that has not changed.
  #
  # NOT fatal on any path: the PR still stands, the review still runs, the exit
  # code is unchanged. The `( ... ) >/dev/null 2>&1` around the arm inside an
  # `if` is what keeps a refusal out of `$?`.
  [ "$AUTOMERGE" = "armed" ] && clear_automerge_pages "$ISSUE"
  # PUBLISHED, so the second reporter reads instead of asserts. converge.sh has
  # to tell the operator who merges this PR and cannot re-probe without becoming
  # a second reader of one input; asserting instead is what put "no human merge
  # needed" on PRs nothing had armed.
  record_automerge "$REVIEWS_DIR/$(artifact_key "$TARGET_SLUG" "$pr").automerge" "$AUTOMERGE"
  return 0
}

# --- the skeleton's guard set for a tree that carries none (ASK-3529) --------
# guard_settings_now: the JSON to pass as `claude -p --settings` for $TREE at
# THIS moment, or nothing when the tree has its own .claude/settings.json.
# Read at each call site, not once per issue: the first agent session can add
# or remove the tree's settings before the stand-in session starts, and a stale
# answer either double-fires every guard or runs the stand-in unguarded.
# Measured 2026-10-31: --settings ADDS to project settings, so a tree with
# settings must get nothing (skeleton-guard-settings.py header has the table).
#
# A TREE WITH SETTINGS GETS THE GUARDS IT LACKS (ASK-3957). Its own settings can
# predate a skeleton guard: on 2026-11-08 every client tree cut from origin lacked
# agent-brief-one-job-guard.py (#612), so those sessions ran without it while
# preflight, judging the main checkout, said OK. The renderer returns only the hooks
# the tree does not already run, so nothing fires twice, and nothing at all for a
# tree at parity. A renderer failure here leaves the tree's own settings, which is
# what ran before; the tree with no settings still fails closed in 3b.
GUARD_JSON=""
guard_settings_now() {
  if [ ! -f "$TREE/.claude/settings.json" ]; then printf '%s' "$GUARD_JSON"; return 0; fi
  python3 "$SCRIPT_DIR/skeleton-guard-settings.py" --for-tree "$TREE" 2>>"$LOG" || true
}

# lean_settings_now / lean_mcp_config_now (ASK-4747, ASK-4756): what the claude launch
# in primary_run LOADS, read from fleet-load-allowlist.json's worker row by the one
# reader, fleet_load.py. The guard set rides inside the same --settings JSON, so the
# guards are never traded for the trim. Measured 2026-11-12 in a kipi-system tree:
# 117,872 first-request tokens with every installed plugin, MCP server and account
# connector; 76,036 with this launch (76,166 re-measured after the 2026-11-13 sync). A build that fails falls back to the guard set
# and no MCP flags, which is the launch before ASK-4747: it costs tokens and drops no
# gate. The log line says so; fleet_load.py startup is what notices the cost.
lean_settings_now() {
  local guard; guard="$(guard_settings_now)"
  python3 "$SCRIPT_DIR/fleet_load.py" settings --job worker --tree "$TREE" --guard-json "$guard" 2>>"$LOG" && return 0
  echo "$(TS) $ISSUE: lean launch settings not built (line above); this run loads every installed plugin" >>"$LOG"
  printf '%s' "$guard"
}
lean_mcp_config_now() {
  python3 "$SCRIPT_DIR/fleet_load.py" mcp-config --job worker 2>>"$LOG" && return 0
  echo "$(TS) $ISSUE: strict MCP config not built (line above); this run loads every MCP server and connector" >>"$LOG"
}

# record_startup <session> <issue>: what the run loaded at start-up, against the
# worker row's startup_ceiling (the ASK-4756 ratchet). One row per run in
# worker-startup.jsonl; ONE line to Sana's queue for each metric newly over the
# ceiling (or newly unread) against the previous run's row, so a breach that persists
# does not repeat. Never stops or delays a run (founder ruling R1: no caps).
record_startup() {
  [ -n "${1:-}" ] || return 0
  local alert
  alert="$(python3 "$SCRIPT_DIR/fleet_load.py" startup --session "$1" --ticket "$2" \
    --record "${KIPI_STARTUP_FILE:-$HOME/.local/state/kipi/worker-startup.jsonl}" 2>>"$LOG")" \
    || { echo "$(TS) $2: start-up not recorded (see line above)" >>"$LOG"; return 0; }
  [ -n "$alert" ] && { say "$alert"; bash "$NOTIFY" "$alert" 2>/dev/null || true; }
  return 0
}

# --- worktree positioning (ASK-212, PR #25 review finding 1) -----------------
# tree_holds_pr_head <tree> <branch>: true when everything on origin/<branch> is
# already reachable from the tree's HEAD -- i.e. a push from this tree destroys
# nothing. Compared against origin/<branch> rather than the API's headRefOid on
# purpose: origin/<branch> is exactly what a force-push overwrites, and reading
# it costs no network call that could fail open.
tree_holds_pr_head() {
  conflict_open "$1" >/dev/null && return 1   # a round that did not end left its merge here (ASK-3829)
  # A remote branch that does not exist has nothing to lose, so the invariant
  # ("hold everything origin/<branch> has") is vacuously satisfied. Same
  # reasoning as the start-point fallback below; without this the check would
  # refuse every round on a PR whose head branch was already pruned.
  git -C "$1" rev-parse --verify -q "origin/$2" >/dev/null 2>&1 || return 0
  git -C "$1" merge-base --is-ancestor "origin/$2" HEAD 2>/dev/null
}

# position_tree_on_pr_head <tree> <branch>: move a tree onto the PR's head
# without discarding anything that exists only there. Refuses (1) on a dirty
# working tree, or on any commit not reachable from origin/<branch> or
# origin/main -- the two places work can legitimately live. An unattended job
# does not get to throw away commits nobody has seen; when it cannot prove the
# move is lossless it declines the round and leaves the tree for a human.
# Sets POSITION_REFUSAL to the REASON when it declines, because "cannot be moved
# safely" covers four different states and the operator reading this at 3am has
# to know which one they are looking at.
POSITION_REFUSAL=""
position_tree_on_pr_head() {
  local tree="$1" branch="$2" dirty extra
  if conflict_open "$tree" >/dev/null; then
    conflict_put_back "a round that did not end" || { POSITION_REFUSAL="its unfinished conflict round could not be put back (see $LOG)"; return 1; }
    tree_holds_pr_head "$tree" "$branch" && return 0
  fi
  POSITION_REFUSAL=""
  # `.linear-claims.json` is EXCLUDED: the claim taken two lines above this call
  # writes that file into the very tree being judged, so counting it as local
  # work made every inherited tree unrepositionable -- turning a destructive
  # round into a permanently stalled issue plus a page. It is this worker's own
  # lock, never a human's work.
  # .sana-needs-scope joins the ignore list for the same reason .linear-claims.json
  # is on it: both are the loop talking to itself, never a human's work. It is
  # normally consumed in the same run that writes it, but a run killed between the
  # write and the read would otherwise leave a file that makes this tree
  # permanently unrepositionable -- a refusal that wedges the issue it refused.
  # Through the one sentinel list since ASK-7806: a tracked sentinel the
  # dispatch clear deleted is the loop too, never a human's work.
  dirty="$(git -C "$tree" status --porcelain -- . "${RUNNER_SENTINEL_EXCLUDES[@]}" 2>/dev/null)"
  if [ -n "$dirty" ]; then
    POSITION_REFUSAL="the tree has uncommitted changes"
    return 1
  fi
  extra="$(git -C "$tree" rev-list HEAD --not "origin/$branch" "origin/$DEFAULT_BRANCH" 2>/dev/null)"
  if [ -n "$extra" ]; then
    POSITION_REFUSAL="the tree holds $(printf '%s\n' "$extra" | grep -c .) commit(s) that exist nowhere else"
    return 1
  fi
  if ! git -C "$tree" checkout -q -B "$branch" "origin/$branch" 2>>"$LOG"; then
    POSITION_REFUSAL="git could not check out origin/$branch (see $LOG)"
    return 1
  fi
  if ! tree_holds_pr_head "$tree" "$branch"; then
    POSITION_REFUSAL="the tree still does not contain origin/$branch after the checkout"
    return 1
  fi
}

# recut_diverged_tree <tree> <branch>: after position_tree_on_pr_head refused
# because the tree's own commits exist nowhere else, save them and re-cut.
# A DIVERGENCE HAD NO EXIT (ASK-7759 wave 4). chief ASK-7576 (PR #778): the tree
# was re-cut from a newer main and held 2 runner commits, the PR head held 4
# others, neither contained the other, and the skip below fired on every tick with
# nothing to take the state. Commits that descend from the PR head never reach
# here (tree_holds_pr_head is true for them, and the round pushes them on the
# normal path). These go to a ref and a verified bundle through the reaper's own
# salvage(), the one the reaper trusts with a removal, and only then is the tree
# checked out at origin/<branch>. No verified bundle, no re-cut.
RECUT_NOTE=""
recut_diverged_tree() {
  local tree="$1" branch="$2" out bundle ref
  RECUT_NOTE=""
  case "$POSITION_REFUSAL" in *"exist nowhere else"*) ;; *) return 1 ;; esac
  out="$(python3 "$SCRIPT_DIR/worktree-reaper.py" --salvage-only "$tree" 2>>"$LOG")"
  if [ $? -ne 0 ]; then
    POSITION_REFUSAL="$POSITION_REFUSAL; no verified bundle ($(printf '%s\n' "$out" | tail -1)), so the tree is kept as it is"
    return 1
  fi
  bundle="$(printf '%s\n' "$out" | tail -1 | python3 -c 'import json,sys; print(json.load(sys.stdin).get("bundle") or "")' 2>/dev/null)"
  ref="$(printf '%s\n' "$out" | tail -1 | python3 -c 'import json,sys; print(json.load(sys.stdin).get("ref") or "")' 2>/dev/null)"
  # No bundle with a ref is salvage()'s "every commit is on a remote already": safe.
  if [ -z "$ref" ]; then
    POSITION_REFUSAL="$POSITION_REFUSAL; the salvage named no ref, so the tree is kept as it is"
    return 1
  fi
  if ! git -C "$tree" checkout -q -B "$branch" "origin/$branch" 2>>"$LOG" || ! tree_holds_pr_head "$tree" "$branch"; then
    POSITION_REFUSAL="$POSITION_REFUSAL; saved to $bundle, but the re-cut onto origin/$branch failed (see $LOG)"
    return 1
  fi
  if [ -n "$bundle" ]; then
    RECUT_NOTE="the tree's commits diverged from origin/$branch; saved to $bundle (ref $ref; restore: git fetch '$bundle' 'refs/kipi-salvage/*:refs/kipi-salvage/*') and the tree re-cut from origin/$branch"
  else
    RECUT_NOTE="the tree's commits diverged from origin/$branch; they are on another remote branch already (ref $ref), and the tree re-cut from origin/$branch"
  fi
}

# Start the next part on a clean tree. The tree is read FIRST: "already complete" once
# answered before that read, and leftovers reached the next part's commit (PR #1773).
# Uncommitted work is kept on a ref and never refused: every run touches the tree, so the
# reaper's idle clock would not end. Not clear_refused_edits: its lines count as refusals.
# HEAD moves only in the last step, so a failed step leaves it where it was.
# Saved next-part work already contains $landed and wins; otherwise join the old branch without its tree.
start_next_part() {
  local tree="$1" branch="$2" issue="$3" landed dirty rc old="" base target="" out head_landed=0
  local snap keep now op part_head complete=1
  PART_WHY="git status could not read $tree (see $LOG)"; dirty="$(git -C "$tree" status --porcelain -- . "${RUNNER_SENTINEL_EXCLUDES[@]}" 2>>"$LOG")" || return 1
  PART_WHY="gh could not read the newest merged PR of $branch (see $LOG)"
  landed="$(gh pr list $KIPI_GH_REPO_ARGS --head "$branch" --state merged --base "$DEFAULT_BRANCH" \
    --limit 1 --json mergeCommit,headRefOid -q '.[0]|select(.mergeCommit)|.mergeCommit.oid+" "+.headRefOid' 2>>"$LOG")" || return 1
  [ -n "$landed" ] || return 0
  part_head="${landed#* }"; landed="${landed%% *}"
  if [ -n "$dirty" ]; then
    keep="refs/kipi/next-part/$issue/$(date -u +%Y%m%dT%H%M%SZ)"
    PART_WHY="could not stage uncommitted work in $tree (see $LOG)"; stage_runner_edits "$tree" || return 1
    PART_WHY="git write-tree could not save uncommitted work in $tree (see $LOG)"; snap="$(git -C "$tree" write-tree 2>>"$LOG")" || return 1
    PART_WHY="git commit-tree could not keep uncommitted work in $tree (see $LOG)"; snap="$(git -C "$tree" commit-tree "$snap" -m "$issue: uncommitted work before the next part" 2>>"$LOG")" || return 1
    PART_WHY="git update-ref could not keep uncommitted work on $keep (see $LOG)"; git -C "$tree" update-ref "$keep" "$snap" >>"$LOG" 2>&1 || return 1
    PART_WHY="git read-tree could not empty $tree (see $LOG)"; git -C "$tree" read-tree --reset -u HEAD >>"$LOG" 2>&1 || return 1
    PART_WHY="git status could not verify that $tree is clean (see $LOG)"; dirty="$(git -C "$tree" status --porcelain -- . "${RUNNER_SENTINEL_EXCLUDES[@]}" 2>>"$LOG")" || return 1
    PART_WHY="uncommitted work remains in $tree after it was kept on $keep"; [ -z "$dirty" ] || return 1
    say "$issue: uncommitted work in $tree kept on $keep; the next part starts clean"
  fi
  for op in merge rebase cherry-pick revert; do git -C "$tree" "$op" --quit >>"$LOG" 2>&1 || true; done
  PART_WHY="git symbolic-ref could not inspect HEAD in $tree (see $LOG)"
  rc=0; now="$(git -C "$tree" symbolic-ref --short -q HEAD 2>>"$LOG")" || rc=$?
  [ "$rc" -le 1 ] || return 1
  if [ "$rc" = 1 ] || [ "$now" != "$branch" ]; then
    complete=0
    PART_WHY="git show-ref could not inspect refs/heads/$branch (see $LOG)"
    rc=0; git -C "$tree" show-ref --verify --quiet "refs/heads/$branch" 2>>"$LOG" || rc=$?
    [ "$rc" -le 1 ] || return 1
    if [ "$rc" = 0 ]; then
      keep="refs/kipi/next-part/$issue/$(date -u +%Y%m%dT%H%M%SZ)-branch"
      PART_WHY="git update-ref could not keep refs/heads/$branch on $keep (see $LOG)"; git -C "$tree" update-ref "$keep" "refs/heads/$branch" >>"$LOG" 2>&1 || return 1
    fi
  fi
  PART_WHY="git ls-remote failed for $branch (see $LOG)"
  rc=0; git -C "$tree" ls-remote --exit-code --heads origin "refs/heads/$branch" >/dev/null 2>>"$LOG" || rc=$?
  [ "$rc" = 0 ] || [ "$rc" = 2 ] || return 1
  if [ "$rc" = 0 ]; then
    PART_WHY="could not fetch origin/$branch (see $LOG)"; git -C "$tree" fetch -q origin "$branch" 2>>"$LOG" || return 1
    PART_WHY="git rev-parse could not resolve FETCH_HEAD for origin/$branch (see $LOG)"; old="$(git -C "$tree" rev-parse --verify -q FETCH_HEAD 2>>"$LOG")" || return 1
  fi
  PART_WHY="git rev-list could not compare $landed with origin/$DEFAULT_BRANCH (see $LOG)"; out="$(git -C "$tree" rev-list --max-count=1 "$landed" "^origin/$DEFAULT_BRANCH" 2>>"$LOG")" || return 1
  if [ -n "$out" ]; then PART_WHY="this checkout's origin/$DEFAULT_BRANCH does not hold the merge $landed yet (see $LOG)"; return 1; fi
  PART_WHY="git rev-list could not compare $landed with HEAD (see $LOG)"; out="$(git -C "$tree" rev-list --max-count=1 "$landed" ^HEAD 2>>"$LOG")" || return 1
  if [ -z "$out" ]; then
    head_landed=1
    if [ "$complete" = 1 ]; then
      [ -n "$old" ] || return 0
      PART_WHY="git rev-list could not compare origin/$branch with HEAD (see $LOG)"; out="$(git -C "$tree" rev-list --max-count=1 "$old" ^HEAD 2>>"$LOG")" || return 1
      [ -n "$out" ] || return 0
    fi
  fi
  if [ -n "$old" ]; then
    PART_WHY="git rev-list could not compare $landed with origin/$branch (see $LOG)"; out="$(git -C "$tree" rev-list --max-count=1 "$landed" ^"$old" 2>>"$LOG")" || return 1
    [ -n "$out" ] || target="$old"
  fi
  if [ -z "$target" ]; then
    base="origin/$DEFAULT_BRANCH"; [ "$head_landed" = 0 ] || base=HEAD; target="$base"
    if [ -n "$old" ]; then
      PART_WHY="git rev-list could not compare origin/$branch with $base (see $LOG)"; out="$(git -C "$tree" rev-list --max-count=1 "$old" ^"$base" 2>>"$LOG")" || return 1
      if [ -n "$out" ]; then
        # Pushed after the merge: the join leaves its content out, so it is kept and named (PR #1773).
        if [ "$old" != "$part_head" ]; then
          keep="refs/kipi/next-part/$issue/$(date -u +%Y%m%dT%H%M%SZ)-remote"
          PART_WHY="git update-ref could not keep origin/$branch on $keep (see $LOG)"; git -C "$tree" update-ref -- "$keep" "$old" >>"$LOG" 2>&1 || return 1
          say "WARN: $issue: origin/$branch moved after its PR merged; that work is not in the next part, it is kept on $keep"
        fi
        PART_WHY="could not join origin/$branch with $base using commit-tree (see $LOG)"; target="$(git -C "$tree" commit-tree "$base^{tree}" -p "$base" -p "$old" -m "Start the next part from $DEFAULT_BRANCH ($issue)" 2>>"$LOG")" || return 1
      fi
    fi
  fi
  PART_WHY="worktree-reaper.py --salvage-only failed (see $LOG)"; python3 "$SCRIPT_DIR/worktree-reaper.py" --salvage-only "$tree" >>"$LOG" 2>&1 || return 1
  PART_WHY="could not check out $branch from $target (see $LOG)"; git -C "$tree" checkout -q -B "$branch" "$target" 2>>"$LOG" || return 1
}
# --- BACK TO BACKLOG ON A NON-SUCCESS EXIT (ASK-3825, RULE-2026-11-06-B) -----
# A ticket that went In Progress (Linear moves it there when the branch or PR
# appears) stayed there after its run failed, capped or parked, and every drain
# reads Backlog only. So each such exit below hands it back, through the ONE
# state writer, linear-sync.py requeue, which moves only a started ticket and is
# a no-op on anything else. That no-op is what keeps a skip that fires every
# tick from writing a comment every tick.
#
# --apply only: a dry run changes nothing (the same rule the codex hold above
# keeps). </dev/null: this runs inside the `while read` loop, whose stdin is the
# list of issues still to visit.
requeue_issue() {  # requeue_issue <issue> <exit> <why>
  [ "$APPLY" = "1" ] || return 0
  local out rc=0
  out="$(python3 "$SYNC" requeue "$1" --exit "$2" --why "$3" --agent "$AGENT" 2>&1 </dev/null)" || rc=$?
  if [ "$rc" = "0" ]; then
    say "$1: ${out:-requeue printed nothing}"
  else
    say "WARN: $1 did not go back to Backlog after exit '$2' (rc=$rc): $(printf '%s\n' "$out" | tail -1)"
  fi
}

# A CHANGE BUILT OVER THE PR LIMIT GOES BACK TO BE CUT (ASK-4617). The review door reads
# no PR over 300 lines, so without this step such a change ends as a printed refusal.
CUT_SUBJECT="Start again from main, the change was too big for one PR"

# THE PUSHED JOIN IS THE CUT (PR #1781 round 1, major): a failed push closed the PR and told the
# drafter to go on while the branch still held the big change. So the label, the note and the
# drafter come after it, and of two workers only the one whose push went in does them.
# The process number keeps two joins of the same second from being one commit, which both could push.
cut_too_big() {  # <issue> <branch> <sha> <why> [pr]
  local issue="$1" branch="$2" sha="$3" why="$4" pr="${5:-}" files note join
  if ! git -C "$TARGET_REPO" rev-parse --verify -q "$sha^{commit}" >/dev/null 2>>"$LOG"; then
    git -C "$TARGET_REPO" fetch origin "$branch" >>"$LOG" 2>&1 </dev/null \
      && git -C "$TARGET_REPO" rev-parse --verify -q "$sha^{commit}" >/dev/null 2>>"$LOG" || {
        say "WARN: $issue could not fetch $branch to read $sha; the next worker run counts again"; return 1; }
  fi
  # The door's own list: a second count here named data files the limit leaves out (ASK-3829).
  files="$(python3 "$SCRIPT_DIR/change-size.py" --pr-door --base "origin/$DEFAULT_BRANCH" --head "$sha" --repo-root "$TARGET_REPO" 2>>"$LOG" </dev/null)"
  case "$files" in ''|unknown*) say "WARN: $issue could not measure $sha; the next worker run counts again"; return 1 ;; esac
  files="$(cut -f4 <<<"$files")"
  say "$issue: cutting too-big change $sha on $branch: $why; largest files: ${files:-none}"
  # The join keeps every old commit reachable but gives the next run main's tree without a force push.
  if ! join="$(git -C "$TARGET_REPO" commit-tree "origin/$DEFAULT_BRANCH^{tree}" -p "$sha" -p "origin/$DEFAULT_BRANCH" -m "$CUT_SUBJECT ($issue)" -m "Cut by worker process $$." 2>>"$LOG" </dev/null)"; then
    say "WARN: $issue could not make the cut join; nothing was cut and the next worker run counts again"
    return 1
  fi
  # Closed before the push: a closed PR that had the join as its head would refuse the next PR (closed_head_why).
  if [ -n "$pr" ] && ! gh pr close $KIPI_GH_REPO_ARGS "$pr" --comment "Head $sha was too big for one PR; the ticket is being cut into parts." >>"$LOG" 2>&1 </dev/null; then
    say "WARN: $issue could not close PR #$pr; nothing was cut and the next worker run counts again"
    return 1
  fi
  if ! git -C "$TARGET_REPO" push origin "$join:refs/heads/$branch" >>"$LOG" 2>&1 </dev/null; then
    git -C "$TARGET_REPO" fetch origin "+refs/heads/$branch:refs/remotes/origin/$branch" >>"$LOG" 2>&1 </dev/null || true
    case "$(git -C "$TARGET_REPO" log -1 --format=%s "origin/$branch" 2>>"$LOG")" in
      "$CUT_SUBJECT"*) say "$issue: another worker run cut $branch meanwhile"; return 0 ;;
    esac
    [ -z "$pr" ] || gh pr reopen $KIPI_GH_REPO_ARGS "$pr" >>"$LOG" 2>&1 </dev/null \
      || say "WARN: $issue could not open PR #$pr again; the next worker run builds on $branch and counts it"
    say "WARN: $issue could not push the cut join; nothing was cut and the next worker run counts again"
    return 1
  fi
  python3 "$LEDGER" "$ATTEMPTS" clear-flag "$issue" count >>"$LOG" 2>&1 </dev/null || true   # its parts are new work
  hand_to_drafter "$issue" "$why" "the built change is too big for one PR." "Sha: $sha. Branch: $branch. Why: $why. Largest files: ${files:-none}. The commits stay in the branch's history; a part may take files from them with \`git show <sha>:<path>\`. Next: linear-dor-drafter.py cuts the ticket into parts that each fit one PR, now or in its 03:00 run; no action from the founder."
  say "$issue: too-big cut finished for $sha on $branch; linear-dor-drafter.py writes the parts"
  return 0
}

hand_to_drafter() {  # hand_to_drafter <issue> <why> <headline> <the rest of the note>
  local issue="$1" why="$2" note
  LABEL_LOST=""   # a held state is reported only when its label is there (PR 1791)
  python3 "$SYNC" label "$issue" needs-scope >>"$LOG" 2>&1 </dev/null || {
    LABEL_LOST="needs-scope"; say "WARN: $issue could not be labelled needs-scope; the next worker run builds it again from main"; }
  note="**Refused as unexecutable by the autonomous worker: $3** Label: needs-scope${LABEL_LOST:+ (did not apply)}. $4"
  python3 "$SYNC" progress "$issue" "$note" --agent "$AGENT" >>"$LOG" 2>&1 </dev/null || true
  python3 "$LEDGER" "$ATTEMPTS" claim-flag "$issue" refused_no_pr >>"$LOG" 2>&1 </dev/null || true
  requeue_issue "$issue" park "$why"
  if ! ${KIPI_DOR_DRAFTER:-python3 $SCRIPT_DIR/linear-dor-drafter.py} --issue "$issue" --limit 1 --apply </dev/null >>"$LOG" 2>&1; then
    say "WARN: $issue immediate DoR drafting failed; its 03:00 run (com.kipi.linear-dor) takes the ticket"
  fi
  return 0
}

road_call() {  # road_call <open|verify|seal> [more]: only a matching JSON answer owns exits 0, 2 and 3
  local verb="$1" out answer parsed rc=0 kind result; shift
  local own_run="${RUN_ELAPSED:-}" own_cut="${RUN_TIMED_OUT:-0}"   # the build's own, read by write_run_records
  ROAD_RC=75; ROAD_WHY=""; ROAD_ANSWER=""; ROAD_SAID=""
  out="$(mktemp "${TMPDIR:-/tmp}/kipi-road.XXXXXX" 2>/dev/null)" || out=""
  if [ -n "$out" ]; then
    run_bounded "$ROAD_SECONDS" python3 "$PRD_ROAD" "$verb" "$ISSUE" --order "$ROAD_ORDER" \
      --repo-root "$TREE" --state-dir "$ROAD_BOX" "$@" </dev/null >"$out" 2>>"$LOG" || rc=$?
    answer="$(tail -n 1 "$out" 2>/dev/null)"; ROAD_SAID="$answer"; cat "$out" >>"$LOG"; rm -f "$out"
  else rc=75; answer=""; fi
  RUN_ELAPSED="$own_run"; RUN_TIMED_OUT="$own_cut"
  parsed="$(python3 -c 'import json,sys
d=json.loads(sys.argv[1]); r=d["result"]; w=d.get("why","")
if not isinstance(r,str) or not isinstance(w,str): raise ValueError("bad road answer")
print(r+"\t"+" ".join(w.split())[:300])' "$answer" 2>/dev/null)" || parsed=""
  result="${parsed%%$'\t'*}"; [ -z "$parsed" ] || ROAD_WHY="${parsed#*$'\t'}"
  case "$rc:$result" in 0:passed) ROAD_RC=0 ;; 2:usage) ROAD_RC=2 ;; 3:refused) ROAD_RC=3 ;; esac
  case "$ROAD_RC" in 0) kind=passed ;; 2) kind=usage ;; 3) kind=refused ;; *) kind=machine ;; esac
  ROAD_ANSWER="$kind${ROAD_WHY:+: $ROAD_WHY}"
  say "$ISSUE: road $verb $kind (mode $ROAD)${ROAD_WHY:+: $ROAD_WHY}"
}

road_order_out() {  # the tree as it was before the order came in
  local rel=".prd-os/issues/$ROAD_ORDER.md"
  if git -C "$TREE" ls-files --error-unmatch -- "$rel" >/dev/null 2>&1; then
    git -C "$TREE" checkout -q HEAD -- "$rel" >>"$LOG" 2>&1
  else rm -f "$TREE/$rel"; fi
}

road_use() { ROAD_ORDER="$1"; ROAD_BOX="$STATE_DIR/road/${TARGET_SLUG//\//-}/$ROAD_ORDER"; mkdir -p "$ROAD_BOX" >>"$LOG" 2>&1; }

# PRs 1683 and 1799: main moved after the close and the repair repeated without end.
# Continue the branch's own open order: a PR with two orders can close neither.
road_open() {  # keep the order outside the tree until a real change can carry it
  local next; ROAD_KEPT=""
  if [ "$ROAD" != on ] || next="$(road_open_order "$ISSUE" "$ROAD_HEAD")"; then
    [ "$ROAD" != on ] || [ -z "$next" ] || road_use "$next"
    road_call open
    if [ "$ROAD_RC" = 2 ] && next="$(python3 -c 'import json,sys; n=json.loads(sys.argv[1]).get("next_order"); print(n if isinstance(n,str) else "")' "$ROAD_SAID" 2>/dev/null)" && [ -n "$next" ]; then
      road_use "$next"; road_call open   # _next_order skips every closed order, so one retry is enough
    fi
  else
    ROAD_RC=75; ROAD_WHY="could not read the orders at $ROAD_HEAD"; ROAD_ANSWER="machine: $ROAD_WHY"
  fi
  if [ "$ROAD_RC" = 0 ]; then
    if cp "$TREE/.prd-os/issues/$ROAD_ORDER.md" "$ROAD_BOX/order.md" >>"$LOG" 2>&1; then ROAD_KEPT="$ROAD_BOX/order.md"
    else ROAD_RC=75; ROAD_WHY="could not copy the order to $ROAD_BOX/order.md"; fi
  fi
  # On every answer: an open killed after the split leaves the order behind, and the builder's commit takes it.
  road_order_out || { ROAD_KEPT=""; ROAD_RC=75; ROAD_WHY="could not take the order out of $TREE"; }
  [ "$ROAD" != report ] || return 0; case "$ROAD_RC" in
    0) return 0 ;;
    3)
      hand_to_drafter "$ISSUE" "$ROAD_WHY" "the order was refused before the build." "Why: $ROAD_WHY. No attempt was charged. Next: linear-dor-drafter.py re-scopes the ticket, now or in its 03:00 run; no action from the founder."
      return 1 ;;
    75|2)
      python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" env_halt >/dev/null 2>&1 || true
      requeue_issue "$ISSUE" park "road open: ${ROAD_WHY:-no valid answer}"; return 1 ;;
  esac
}

# Did this round leave something an order belongs to? Not when the head is where the round found it
# and a PR has it, open (the order would move a reviewed head) or closed (closed_head_why would then
# see a head no closed PR had, and the same code gets a second PR: the ASK-7323 shape).
road_round_built() {
  local head; head="$(git -C "$TREE" rev-parse HEAD 2>/dev/null)"
  [ "$head" = "$ROAD_HEAD" ] || return 0
  [ -z "$PR_NUM" ] || return 1
  [ "$(git -C "$TREE" rev-parse -q --verify "origin/$BRANCH" 2>/dev/null)" != "$head" ] || closed_head_why "$BRANCH" >/dev/null
}

# ONLY `on` COMMITS THE ORDER. spec-merge-gate.py refuses a PR whose order is not closed, so an order
# in the branch would hold every PR, and report mode refuses nothing. There it is in the tree for
# verify only and stays in $ROAD_BOX/order.md, for the step that seals it.
road_drop_order() {  # a refused order leaves the branch and its folder, or open keeps it and never reads the rewritten ticket
  local rel=".prd-os/issues/$ROAD_ORDER.md"
  if git -C "$TREE" cat-file -e "HEAD:$rel" 2>/dev/null; then
    { git -C "$TREE" rm -q -f -- "$rel" \
      && git -C "$TREE" commit -q -m "The refused order of $ISSUE leaves the branch ($ISSUE)" -- "$rel" \
      && git -C "$TREE" push -q origin "$BRANCH"; } >>"$LOG" 2>&1 || return 1
  fi
  mv "$ROAD_BOX" "$ROAD_BOX.refused-$(date -u +%Y%m%dT%H%M%SZ)" >>"$LOG" 2>&1
}

road_commit_order() {  # commit only the kept order; never sweep the builder's other paths along
  [ -n "$ROAD_KEPT" ] || return 0; local rel=".prd-os/issues/$ROAD_ORDER.md"
  if ! mkdir -p "$TREE/.prd-os/issues" >>"$LOG" 2>&1 || ! cp "$ROAD_KEPT" "$TREE/$rel" >>"$LOG" 2>&1 \
     || ! git -C "$TREE" add -- "$rel" >>"$LOG" 2>&1; then
    say "WARN: $ISSUE: could not stage the order $ROAD_ORDER"; git -C "$TREE" reset -q -- "$rel" >>"$LOG" 2>&1 || true; return 1
  fi
  if [ "$ROAD" = report ]; then git -C "$TREE" reset -q -- "$rel" >>"$LOG" 2>&1; return 0; fi
  if ! git -C "$TREE" diff --cached --quiet HEAD -- "$rel" 2>>"$LOG"; then
    git -C "$TREE" commit -q -m "The order of $ISSUE ($ISSUE)" -- "$rel" >>"$LOG" 2>&1 || {
      say "WARN: $ISSUE: could not commit the order $ROAD_ORDER"; git -C "$TREE" reset -q -- "$rel" >>"$LOG" 2>&1 || true; return 1; }
  fi
}

# A REFUSED REVIEW IS ANSWERED BY THE BUILDER (sp-4febc39a). The order does not close while a finding has no
# answer in the branch, and this road read none, so a PR refused once stayed open. Nothing here writes an answer.
road_findings_note() {  # after a road_call findings that refused
  local tool; tool="CLAUDE_PROJECT_DIR='$TREE' python3 '$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["tool"])' "$ROAD_SAID")'"
  printf '\n\n## ANSWER EACH FINDING IN THE ORDER, AFTER YOUR LAST EDIT\nNo review starts and the order %s does not close while one of these has no answer:\n' "$ROAD_ORDER"
  python3 -c 'import json,sys
for f in json.loads(sys.argv[1])["findings"]: print("- {id} ({severity}, {affected_path}): {body} [{why}]".format(**f))' "$ROAD_SAID"
  printf '%s\n' "You repaired it: $tool set-disposition $ROAD_ORDER <finding id> accepted --search '<pattern of the fault>' --rationale '<what you repaired>'" \
    "  The search names every other place with that pattern; each one gets its own --place, as the command says. It is taken only when the repair is committed. If you may not commit, leave it open: the worker commits your edits and asks you again." \
    "It is not a fault: $tool set-disposition $ROAD_ORDER <finding id> rejected --rationale '<the file:line or the output that shows it>'" \
    "What is still open: $tool unready $ROAD_ORDER. An answer that is only not committed is fine: the worker commits it. Nobody answers for you."
}

road_answers() {  # commit the builder's answers, then ask what is still open: ROAD_RC 3 names it
  local rel=".prd-os/reviews/$ROAD_ORDER-answers.json"
  if [ -f "$TREE/$rel" ] && git -C "$TREE" add -f -- "$rel" >>"$LOG" 2>&1 && ! git -C "$TREE" diff --cached --quiet HEAD -- "$rel" 2>>"$LOG"; then
    git -C "$TREE" commit -q -m "The answers to the review of $ISSUE ($ISSUE)" -- "$rel" >>"$LOG" 2>&1 \
      || say "WARN: $ISSUE: the answers of $ROAD_ORDER could not be committed"
  fi
  road_call findings
}

# THE ORDER OF AN APPROVED PR CLOSES BEFORE THE ARM (ASK-3829). PR 1839 lost four review rounds, each on a
# place with its own idea of the head, so nothing is remembered here: the PR's head says whether the order is
# closed, and approved_head_from_record where the approval stands. Only the mode `on` writes.
road_carry() {  # road_carry <pr>: the reviewer carries the approval to the live head; 0 when it stands there
  local pr="$1" issue="$ISSUE" rec gate=0
  KIPI_REVIEW_INVOKER=worker $REVIEWER_CMD "$pr" --issue "$issue" --post --engine claude --repo "$TARGET_REPO" >>"$LOG" 2>&1 </dev/null || true
  rec="$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$pr")"
  rework_gate "$(verdict_from_record "$rec")" "" "$(approved_head_from_record "$rec")" "$(pr_head_sha "$pr")" >/dev/null || gate=$?
  [ "$gate" = 10 ]
}

road_only_closed() {  # road_only_closed <approved sha> <head sha>: a run died between the push and the carry
  [ "$(road_mode "$TARGET_SLUG")" = on ] && [ -n "$1" ] && [ -n "$2" ] \
    && git -C "$TARGET_REPO" fetch -q origin >>"$LOG" 2>&1 \
    && git -C "$TARGET_REPO" diff --quiet "$1" "$2" -- . ':!.prd-os' 2>>"$LOG"
}

road_seal_push() {  # for road_close, in its tree: sets ROAD_RC and ROAD_WHY
  local pr="$1" head end
  road_call seal --pr "$pr" --repo "$TARGET_SLUG"
  if [ "$ROAD_RC" = 2 ]; then   # a full read is missing, or the state was lost with a push that failed
    case "$ROAD_SAID" in
      *KIPI_REVIEW_LIGHT=0*) KIPI_REVIEW_LIGHT=0 road_carry "$pr" || true ;;
      *) road_call open; [ "$ROAD_RC" != 0 ] || road_call verify
        # Asked again after a failed check, seal said "run verify first" (2) over the refusal (3): no build, no charge, for ever.
        [ "$ROAD_RC" = 0 ] || return 0 ;;
    esac
    road_call seal --pr "$pr" --repo "$TARGET_SLUG"
  fi
  [ "$ROAD_RC" = 0 ] || return 0
  ROAD_RC=75
  if ! push_branch; then
    ROAD_WHY="the push of the closed order to $BRANCH was refused: $PUSH_WHY"
    [ "$PUSH_KIND" != build ] || ROAD_RC=3; return 0   # 3: the code needs a repair, another run alone changes nothing
  fi
  # GitHub's floor posts a red status on every new head and would bury a carry posted before it.
  head="$(git -C "$TREE" rev-parse HEAD)"; end=$((SECONDS + ${KIPI_ROAD_FLOOR_SECONDS:-90}))
  until grep -Fxq kipi/reviewer-approved <<<"$(gh api "repos/$TARGET_SLUG/commits/$head/statuses" --jq '.[].context' 2>/dev/null)" \
        || [ "$SECONDS" -ge "$end" ]; do sleep 5; done
  if road_carry "$pr"; then ROAD_RC=0; else ROAD_WHY="the approval did not carry to the closed head $head"; fi
}

# THE CLOSE COMES AFTER THE LAST VERDICT (order r4m). A change graded high also needs a second reader, which
# pr-review-agent.sh starts as its own process. On PR 1915 the worker asked for the close 8 seconds after that
# start, was refused twice and ended; the verdict came a minute later and nobody was left to act on it.
# 449 second reads up to 2026-12-29: half took under 9 minutes, 99 of 100 under 40. The limit is 45.
wait_last_verdict() {  # wait_last_verdict <pr>: 0 = no reader is out any more. 1 = one still is, LAST_OPEN says why
  local pr="$1" issue="$ISSUE" head said starts=0 end=$((SECONDS + ${KIPI_LAST_VERDICT_SECONDS:-2700}))
  LAST_OPEN=""; [ "$(road_mode "$TARGET_SLUG")" = on ] || return 0
  head="$(pr_head_sha "$pr")"; [ -n "$head" ] || return 0
  while :; do
    said="$(gh api "repos/$TARGET_SLUG/commits/$head/statuses?per_page=100" --jq '[.[] | select(.context == "kipi/reviewer-approved")][0] | "\(.state) \(.description)"' 2>/dev/null)"
    case "$said" in
      *"cap-ladder.py takes"*) LAST_OPEN=""; return 0 ;;   # the hold's last word: the record approves no more
      "pending risk hold"*) ;;
      "") [ -n "$LAST_OPEN" ] || return 0 ;;               # GitHub gave no answer: ask again when one was open
      *) LAST_OPEN=""; return 0 ;;
    esac
    [ -n "$LAST_OPEN" ] || say "$ISSUE: PR #$pr is approved by its first reader; the worker waits for the second one before it closes"
    LAST_OPEN="the second reader of $head has given no verdict"
    [ "$SECONDS" -lt "$end" ] || return 1
    # A dead reader is started once more, or its end is written down, by the reviewer's own two-start rule. No model here.
    if ! (REVIEW_SLUG="$TARGET_SLUG" PR="$pr"; . "$SCRIPT_DIR/review-risk-lib.sh"; _risk_seat_reading "$head"); then
      starts=$((starts + 1)); [ "$starts" -le 3 ] || { LAST_OPEN="$LAST_OPEN and none is running"; return 1; }
      KIPI_REVIEW_INVOKER=worker $REVIEWER_CMD "$pr" --issue "$issue" --post --engine claude --repo "$TARGET_REPO" --gate-only >>"$LOG" 2>&1 </dev/null || true
    fi
    sleep "${KIPI_LAST_VERDICT_POLL:-10}"
  done
}

# Without the flag converge.sh reported this hold as "DONE, approved" (PR 1921 round 1). With it: exit 9, no charge, this reason.
last_verdict_held() {  # last_verdict_held <pr>
  local why="PR #$1 is held: $LAST_OPEN. $ROAD_ASKS_AGAIN"
  say "$ISSUE: $why"
  python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" env_halt >/dev/null 2>&1 || true
  mkdir -p "$STATE_DIR/next-part-why" && printf '%s' "$why" > "$STATE_DIR/next-part-why/$ISSUE" || true
}

road_open_order() {  # road_open_order <issue> <head>: the first order the change brings that is not closed. 1 = could not read
  local files rel spec
  git -C "$TARGET_REPO" fetch -q origin >>"$LOG" 2>&1 \
    && files="$(git -C "$TARGET_REPO" diff --name-only --diff-filter=AM "origin/${DEFAULT_BRANCH:-main}...$2" -- ".prd-os/issues/$1.md" ".prd-os/issues/$1-*.md" 2>>"$LOG")" || return 1
  while IFS= read -r rel; do
    [ -n "$rel" ] || continue
    # Not through a pipe: grep -q ends it early, and under pipefail a long closed order read as open.
    spec="$(git -C "$TARGET_REPO" cat-file blob "$2:$rel" 2>>"$LOG")"
    grep -q '^status:[[:space:]]*closed' <<<"$spec" || { basename "$rel" .md; return 0; }
  done <<<"$files"
}

# NOBODY ELSE CLOSES IT. A worker that was killed while it waited leaves an approved PR with an open order.
# pr-owner.py seals only orders of its own state, and the offer passed the PR over as "waits on GitHub". Once an
# hour, so an order that cannot close does not take every offer from the PRs behind it.
road_due() {  # road_due <pr> <issue>: 0 = offer this approved PR. 1 = not now, with the text when it does not wait on GitHub
  local pr="$1" head mark order="" red what n
  head="$(pr_head_sha "$pr")"; [ -n "$head" ] || return 1
  # ci-redrive.py hands a red back once. After that round nobody offered a started ticket again (ASK-3829).
  red="$(required_red "$pr")"
  if [ "$(road_mode "$TARGET_SLUG")" = on ] && { [ -n "$red" ] || [ "$(pr_armed "$pr")" != true ]; }; then
    order="$(road_open_order "$2" "$head")" || return 1
  fi
  [ -n "$order$red" ] || return 1
  what="$red is red there"; [ -z "$order" ] || what="its order $order is still open"
  n="$(attempts_for "$2")"
  # Not offered at the cap: the pick skips the ticket there, and its offer held up the PRs behind it.
  if [ "$n" -ge "$MAX_ATTEMPTS" ]; then what="$what and $n/$MAX_ATTEMPTS attempts are spent: cap-ladder.py takes it"
  elif [ -n "$order" ]; then
    mark="$STATE_DIR/road/${TARGET_SLUG//\//-}/offered-$pr"
    [ -z "$(find "$mark" -mmin -60 2>/dev/null)" ] && mkdir -p "${mark%/*}" && : > "$mark" && return 0
    what="$what: the worker closes it, offered once an hour"
  elif red_answered "$2" "$head"; then what="$what and the last round found nothing to change: offered again once main has moved"
  else return 0; fi
  printf 'approved|approved at its head, %s\n' "$what"; return 1
}

# A red the change did not cause (main is red, the test machine died) needs the checks run again, not a build.
# lean-tree.sh takes main in before each build and that push runs them, so the next round waits for main (ASK-3829).
red_answered() {  # red_answered <issue> <head>: 0 = a round changed nothing at this head and main has nothing new
  local new; [ "$(attempts_for "$1")" -gt 0 ] && [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$1" "red_still_${2:0:12}" "" 2>/dev/null)" = "True" ] \
    && new="$(git -C "$TARGET_REPO" log -1 --format=%h "$2..origin/${DEFAULT_BRANCH:-main}" 2>/dev/null)" && [ -z "$new" ]
}

road_close() {  # road_close <pr>: 0 = arm now. 1 = held: ROAD_RC 3 needs a repair of the code, 75 only another run
  local pr="$1" head tmp TREE ROAD_ORDER="" ROAD_BOX
  ROAD="$(road_mode "$TARGET_SLUG")"; ROAD_RC=75; ROAD_WHY="could not read the head or the orders of PR #$pr"
  case "$ROAD" in off) return 0 ;; report) say "$ISSUE: the order of PR #$pr is not closed here (mode report)"; return 0 ;; esac
  head="$(pr_head_sha "$pr")"
  if [ -n "$head" ] && ROAD_ORDER="$(road_open_order "$ISSUE" "$head")"; then
    [ -n "$ROAD_ORDER" ] || return 0   # it brings no order, or a closed one
    ROAD_BOX="$STATE_DIR/road/${TARGET_SLUG//\//-}/$ROAD_ORDER"; ROAD_WHY="could not check out $head to close $ROAD_ORDER"
    if tmp="$(mktemp -d "${TMPDIR:-/tmp}/kipi-road-close.XXXXXX")" && TREE="$tmp/tree" \
       && git -C "$TARGET_REPO" worktree add -q --detach "$TREE" "$head" >>"$LOG" 2>&1; then
      road_seal_push "$pr"
      git -C "$TARGET_REPO" worktree remove --force "$TREE" >>"$LOG" 2>&1 || true
    fi
    rmdir "$tmp" 2>/dev/null || true
  fi
  [ "$ROAD_RC" != 0 ] || return 0
  say "$ISSUE: PR #$pr is approved and not armed, its order did not close: $ROAD_WHY. The next worker run asks again"
  return 1
}

# THE VERIFIED NO-OP EXIT (ASK-7448). Returns 0 only when the issue is now Done
# with the evidence on it; 1 sends the caller down the ordinary no-PR bump.
# THE DIFF WINS: commits past the default branch or uncommitted edits mean the
# run changed something, and "already done" is no longer the whole truth. The
# claim is ignored and said, never acted on (ASK-7377 run 5 is why a diff and
# a done claim cannot both be trusted).
# linear-sync.py done is the one writer: evidence comment first, then the move.
already_done_exit() {  # already_done_exit <issue> <tree> <evidence>
  local issue="$1" tree="$2" why="$3" ahead dirty ef out held merged rc=0
  [ "$APPLY" = "1" ] || return 1
  # THE TREE IS CLEAN BECAUSE THIS WORKER EMPTIED IT (ASK-7872). A refused run's
  # edits were moved away before this question, so the diff below read as none and
  # the claim closed a ticket whose build no check had accepted.
  if [ -n "${REFUSED_EDITS_REF:-}" ]; then
    say "$issue: .sana-already-done ignored, the run's edits were refused and are kept on $REFUSED_EDITS_REF; the diff wins"
    return 1
  fi
  ahead="$(git -C "$tree" rev-list --count "origin/$DEFAULT_BRANCH..HEAD" 2>/dev/null || echo 0)"
  # ASK-4617: a -s ours join is ahead by commits, no diff. linear-sync.py cmd_done keeps open parts out of Done.
  if [ -n "${PART_NOTE:-}" ] && git -C "$tree" diff --quiet "origin/$DEFAULT_BRANCH...HEAD" 2>/dev/null; then
    ahead=0
  fi
  # Through the one sentinel list: a sentinel the dispatch clear deleted is the
  # worker talking to itself, even where a repo still tracks it (ASK-7806).
  dirty="$(git -C "$tree" status --porcelain -- . "${RUNNER_SENTINEL_EXCLUDES[@]}" 2>/dev/null)"
  # A RESUMED TREE STARTS AHEAD (ASK-7814). It is cut from a closed PR's head, so the
  # count above is the old PR's commits, not this run's. ASK-2551 (2026-12-22): the run
  # proved its work merged as #1231, and "the diff wins" charged it and asked for another
  # build. Those commits are set aside only when the run added none AND main has a later
  # merge of this ticket: without it the run read its own unmerged branch, and "already
  # done" is false on main. The newest SUBJECT that names the ticket decides, in the
  # squash shape "(ASK-n) (#pr)": a body only cites a ticket (PR #1477 second seat,
  # major), and a newer Revert means the work is off main again.
  merged="$(git -C "$tree" log "origin/$DEFAULT_BRANCH" --not "${RESUMED_HEAD:-HEAD}" --format=%s \
              --since "$(git -C "$tree" show -s --format=%cI "${RESUMED_HEAD:-HEAD}" 2>/dev/null)" 2>/dev/null \
            | grep -F "($issue) (#" | head -1)"
  case "$merged" in Revert*) merged="" ;; esac
  if [ -n "${RESUMED_HEAD:-}" ] && [ "$(git -C "$tree" rev-parse HEAD 2>/dev/null)" = "$RESUMED_HEAD" ] \
     && [ -n "$merged" ]; then
    say "$issue: the run added no commit to the resumed branch, and origin/$DEFAULT_BRANCH has a later merge for this ticket ($merged); its claim is read as a no-diff answer"
    ahead=0
  fi
  # An approved PR is always ahead of main. In its red round only a moved head is this run's diff (ASK-3829).
  if [ -n "${RED_ROUND:-}" ]; then [ "$(git -C "$tree" rev-parse HEAD 2>/dev/null)" = "$RUN_HEAD_BEFORE" ]; ahead=$?; fi
  if [ "${ahead:-0}" != "0" ] || [ -n "$dirty" ]; then
    say "$issue: .sana-already-done ignored, the run left a diff (${ahead:-0} commit(s) ahead, $(printf '%s' "$dirty" | grep -c .) uncommitted path(s)); the diff wins"
    return 1
  fi
  [ -z "${RED_ROUND:-}" ] || return 0   # accepted: it holds the next build, and never closes the ticket of an open PR
  ef="$(mktemp "$STATE_DIR/already-done.XXXXXX")" || return 1
  printf '%s' "$why" > "$ef"
  # A LEARNED-LESSON TICKET NEVER CLOSES HERE (ASK-7734). Whether a test holds a
  # lesson is a judgment of meaning, which the run that wants the ticket closed
  # cannot be trusted to make (two rounds of checks were broken by a verifier);
  # lesson_held_check.py refuses every lesson claim and names the reviewed PR to
  # open. Any other ticket prints nothing and exits 0, so its exit is unchanged.
  held="$(printf '%s' "$PICKED" | python3 "$SCRIPT_DIR/lesson_held_check.py" --issue "$issue" --tree "$tree" --evidence-file "$ef" 2>>"$LOG")" || {
    say "${held:-$issue: .sana-already-done refused, lesson_held_check.py failed with no line (ASK-7734)}; counted as a normal no-PR run"
    rm -f "$ef"; return 1; }
  [ -n "$held" ] && printf '\n\n%s' "$held" >> "$ef"
  # ASK-7747 was closed from its merged parts while another branch of it held the unmerged half.
  held="$(python3 "$SCRIPT_DIR/own_work_check.py" --issue "$issue" --tree "$tree" --base "origin/$DEFAULT_BRANCH" 2>>"$LOG" </dev/null)" || {
    say "${held:-$issue: .sana-already-done refused, own_work_check.py failed with no line}; counted as a normal no-PR run"
    rm -f "$ef"; return 1; }
  out="$(python3 "$SYNC" done "$issue" --evidence-file "$ef" --agent "$AGENT" 2>&1 </dev/null)" || rc=$?
  rm -f "$ef"
  if [ "$rc" != "0" ]; then
    say "WARN: $issue verified already done, but it did not reach Done (rc=$rc): $(printf '%s\n' "$out" | tail -1). Counted as a normal no-PR run."
    return 1
  fi
  python3 "$LEDGER" "$ATTEMPTS" claim-flag "$issue" already_done_no_pr >/dev/null 2>&1 </dev/null || true
  say "$issue: verified already done, no diff and no PR: ${out:-moved to Done}. No attempt charged."
  return 0
}

DONE=0
# CLEARED BEFORE THE LOOP, so presence after it means exactly one thing: THIS
# run halted. A marker left by a previous run would otherwise alert every 15
# minutes about an outage that ended days ago -- the cry-wolf failure that
# teaches the reader to mute the channel (founder-notifications.md).
# Now that the path carries `$$` this clears only OUR OWN file, which is what
# makes it safe to run while another worker is mid-loop. The unsuffixed name is
# swept too: it is what pre-upgrade runs wrote, and nothing reads it any more.
rm -f "$ENV_HALT_FILE" "$RUN_OUT_FILE" "$RUNNER_OK_FILE" "$STATE_DIR/linear-worker-env-halt" 2>/dev/null || true
# AND ANY PAIR WHOSE PID IS DEAD (PR #421 round 1, minor). A run killed
# mid-loop (launchd reap, SIGKILL, reboot) never reaches its own clear, and
# nothing else ever removed its files. A live worker's pair is left alone:
# `kill -0` answers for the pid, and a pid cannot be reused while its owner runs.
for _stale in "$STATE_DIR"/linear-worker-env-halt.* "$STATE_DIR"/linear-worker-runout.* "$STATE_DIR"/linear-worker-runner-ok.*; do
  [ -e "$_stale" ] || continue
  _pid="${_stale##*.}"
  case "$_pid" in ''|*[!0-9]*) continue ;; esac
  kill -0 "$_pid" 2>/dev/null || rm -f "$_stale" 2>/dev/null || true
done

# --- WHICH OPEN PR A ROUND CAN MOVE, PR HALF (ASK-3826) ----------------------
# The picker judged each open fleet-own PR by its TICKET (the ASK-3825 rule,
# inside ready()). This judges the PR: would one worker round on it change
# anything? Each check is a decision the issue loop below already makes about
# an existing PR, asked through the same functions, so the pick never lands on
# a PR the loop would then skip on every tick:
#   attempts    attempts_for >= MAX_ATTEMPTS, the loop's first skip
#   round cap   the reviewer's OWN count (pr-review-agent.sh, PRIOR_ROUNDS):
#               usable rounds at --engine claude, the engine this worker always
#               reviews with (its reviewer call passes it), against
#               KIPI_REVIEW_MAX_ROUNDS. A push to a capped PR gets no review,
#               so its gate never turns: reworking it moves nothing. ASK-3824
#               is the consumer that ends a cap; until it lands, a capped PR is
#               passed over and named, never reworked. Measured 2026-11-06:
#               #543, #559, #584, #606, #609 at 3 of 3.
#   the gate    rework_gate: 10 approved at its head and 20 never reviewed have
#               nothing to rework; 30 and 40 are rounds until their caps spend.
# REVIEW_MAX_ROUNDS is read once, with MAX_ATTEMPTS above.

refusal_line_for() {  # <pr> <head> -> "refused: <reason>" when the record is live
  python3 "$SCRIPT_DIR/review-rounds.py" refused --dir "$REVIEWS_DIR" --slug "$TARGET_SLUG" \
    --pr "$1" --head "$2" 2>/dev/null
}

too_big_refused() { case "$(refusal_line_for "$1" "$2")" in *"too big: "*) return 0 ;; esac; return 1; }  # <pr> <head>

# 1 means only "this PR was not refused as too big". A cut that failed answers 0 as well: read as
# "not too big", it sent the same run on to a review and a second cut, which closed and opened
# the PR twice (ASK-4617). cut_too_big has said why it failed; the next run tries again.
cut_refused_pr() {  # <issue> <branch> <pr>
  local issue="$1" branch="$2" pr="$3" head line why
  head="$(pr_head_sha "$pr")"
  line="$(refusal_line_for "$pr" "$head")" || true
  case "$line" in *"too big: "*) ;; *) return 1 ;; esac
  why="${line#refused: }"; why="${why%%; next step*}"
  cut_too_big "$issue" "$branch" "$head" "$why" "$pr" || true
}

# review_unreviewed_pr <pr> <issue>: start the review a PR with no verdict is
# waiting for, instead of printing the command for nobody (ASK-5846).
#
# Measured 2026-11-27: the gate-20 skip printed "run: kipi review N --issue
# ASK-n --post" and no script ran it. PR #903 sat 5h, #896 and #902 sat 7 to
# 11h, until the orchestrator ran the reviews by hand. The reviewer holds the
# round cap itself (its .round-cap marker), so a call from here cannot pass it.
# The record is read again first: a review that landed since the gate read it
# means there is nothing to start. Returns the reviewer's exit code, 0 on a skip.
review_unreviewed_pr() {
  local pr="$1" issue="$2" rec rc=0
  rec="$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$pr")"
  if [ -n "$(verdict_from_record "$rec")" ]; then
    say "$issue: PR #$pr has a verdict now; no review started"
    return 0
  fi
  # ONE START PER PR HEAD, CLAIMED IN THE LEDGER (PR #917 review round 1). The
  # reviewer's round cap counts only USABLE rounds, so a run that comes back
  # unusable or refused does not move it, and without a brake every tick would
  # pay for another run and post another PR and Linear comment. The claim is the
  # attempts ledger's locked claim-flag, so two overlapping ticks cannot both
  # start one. A push is new code and earns its own start. 1 = already started
  # for this head; 2 or 3 = the ledger could not answer, and no claim means no run.
  local head flag crc=0 table
  # A REVIEW ALREADY RUNNING FOR THIS PR (round 2, major): review-redrive.py may
  # have started one; a second would post twice. Same read as its reviewer_live,
  # and an unreadable process table reads as live, the side that starts nothing.
  # All of grep's output is read (ASK-7854): `grep -q` on this pipe loses a match in a
  # large table, and a here-string loses it when the disk has no room for its temp file.
  if ! table="$(ps -axo command 2>/dev/null)" || [ -z "$table" ] \
     || [ -n "$(printf '%s\n' "$table" | grep -E "pr-review-agent\.sh[[:space:]]+$pr([[:space:]]|\$)")" ]; then
    say "$issue: PR #$pr has no recorded review verdict; a review of it is already running (or the process table is unreadable), so none is started"
    return 0
  fi
  head="$(pr_head_sha "$pr")"
  if waits_on_second_reader "$rec" "$head"; then
    say "$issue: PR #$pr waits for its second reader at ${head:0:8}; no first read is started, cap-ladder.py takes it"; return 0
  fi
  flag="gate20_review_pr${pr}_$(printf '%s' "${head:-nohead}" | cut -c1-12)"
  python3 "$LEDGER" "$ATTEMPTS" claim-flag "$issue" "$flag" >/dev/null 2>&1 || crc=$?
  case "$crc" in
    0) ;;
    1) say "$issue: PR #$pr has no recorded review verdict; a review was already started for head ${head:0:8}, so none is started again (a push earns the next one)"; return 0 ;;
    *) say "$issue: PR #$pr has no recorded review verdict; the attempts ledger could not record the start (claim-flag rc=$crc), so no review is started this run"; return 0 ;;
  esac
  say "$issue: PR #$pr has no recorded review verdict; the worker starts the review now (the reviewer holds its own round cap)"
  local tree="${TREE:-}"
  if [ -n "$tree" ] && [ -d "$tree" ]; then
    KIPI_REVIEW_INVOKER=worker $REVIEWER_CMD "$pr" --issue "$issue" --post --engine claude --repo "$tree" >>"$LOG" 2>&1 || rc=$?
  else
    KIPI_REVIEW_INVOKER=worker $REVIEWER_CMD "$pr" --issue "$issue" --post --engine claude >>"$LOG" 2>&1 || rc=$?
  fi
  if [ "$rc" = "14" ]; then
    # A REFUSAL IS NOT A DEAD REVIEW (ASK-3829). It has its own record and its
    # own next actor, and it spends no round.
    local refusal=""
    refusal="$(refusal_line_for "$pr" "$head")" || true
    if [ -n "$refusal" ]; then
      printf '%s\n' "$refusal"
      say "$issue: PR #$pr: $refusal"
    else
      say "$issue: PR #$pr the reviewer refused (rc=14) but no refusal record could be read"
    fi
  elif [ "$rc" = "9" ]; then
    # The reviewer's machine-condition code, handled the way step 5 handles it:
    # env_halt makes converge exit 9 with no charge and no "no verdict" page.
    python3 "$LEDGER" "$ATTEMPTS" claim-flag "$issue" env_halt >/dev/null 2>&1 || true
    # A machine refusal did not spend this head's start: release it, or no
    # review would ever start for this head once the runner is back (round 2).
    python3 "$LEDGER" "$ATTEMPTS" clear-flag "$issue" "$flag" >/dev/null 2>&1 || true
    say "$issue: PR #$pr: the reviewer could not run (rc=9: no runner answered, or another review holds the review tree); this head's start is released, so the next run starts the review"
  elif [ -n "$(verdict_from_record "$rec")" ]; then
    say "$issue: PR #$pr review recorded '$(verdict_from_record "$rec")'; the next run acts on it"
  else
    say "$issue: PR #$pr review wrote no verdict (rc=$rc); this head's one start is spent, so the next start comes with a push or from review-redrive.py"
  fi
  return "$rc"
}

wip_set_aside() {  # wip_set_aside <issue>: is it on the dispatcher set-aside list (ASK-3993)
  case " ${KIPI_PICK_EXCLUDE:-} " in *" $1 "*) return 0 ;; esac
  return 1
}

held_on_decision() { [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$1" ladder_hold "" 2>/dev/null </dev/null)" = "True" ]; }

# ladder_owner_why <issue> <pr>: cap-ladder.py's own answer to "do you own this
# PR", or "" (ASK-5844). ASKED, NOT COPIED: ladder_owns() answers from cap_sigs(),
# the one definition of capped, keyed on THIS PR's .round-cap marker. A copy here
# would be the second writer pr-owner.py already refuses to be. A ladder that
# cannot answer reads "" so the old reason stands rather than a guess.
# closed_head_why <branch>: "" and rc 0 when no closed PR had the branch's remote
# head, else the reason and rc 1 (ASK-7814). ASKED, NOT COPIED: cap-ladder.py
# reviewed_head_pr is the one read (all of the ticket's lanes, PR #1430). Scar:
# ASK-7323 at 2026-12-22 03:59Z, a failed push left the remote at e9e6e3a8 and the
# worker opened #1415 there, the sixth PR number on that sha. A gh fault or a
# ladder that cannot load fails closed: no PR this run, the next run asks again.
closed_head_why() {
  python3 - "$SCRIPT_DIR/cap-ladder.py" "$TARGET_SLUG" "$1" 2>>"$LOG" <<'PY'
import importlib.util, sys
path, slug, branch = sys.argv[1:4]
try:
    spec = importlib.util.spec_from_file_location("cap_ladder", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # NO REMOTE BRANCH IS NOT A FAULT (PR #1440 second seat, major): a first push
    # that failed leaves none, gh answers 404, and reading that as a fault parked
    # the ticket under env_halt forever. No branch means no PR can open at any
    # head: gh pr create fails as it did before, and that run is charged.
    rc, out = mod.run(mod.GH + ["api", f"repos/{slug}/branches/{branch}", "--jq", ".name"])
    if rc != 0 and ("HTTP 404" in out or "Branch not found" in out or "Not Found" in out):
        sys.exit(0)
    got = mod.reviewed_head_pr(slug, branch)
except Exception as e:  # a broken read is not "no closed PR"
    print("the closed-head check could not run (%s)" % type(e).__name__)
    sys.exit(1)
if got is None:
    print("gh could not say whether a closed PR already had the head of %s" % branch)
    sys.exit(1)
if got:
    print("closed PR #%d already had head %s" % (got[0], got[1][:8]))
    sys.exit(1)
PY
}

ladder_owner_why() {
  python3 - "$SCRIPT_DIR/cap-ladder.py" "$TARGET_SLUG" "$2" "sana/$(echo "$1" | tr 'A-Z' 'a-z')" "$STATE_DIR" "${3:-}" 2>>"$LOG" <<'PY' || true
import importlib.util, sys
path, slug, pr, branch, state, head = sys.argv[1:7]
spec = importlib.util.spec_from_file_location("cap_ladder", path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
print(mod.ladder_owns(slug, int(pr), branch, state, head=head or None) or "")
PY
}

# unreviewed_reason <issue> <pr>: the gate-20 "<kind>|<why>". A claude-engine
# review cap is caught earlier in wip_move_why as kind cap; what reaches gate 20
# with a ladder owner is a codex-engine cap, an escalation, a cap-out or a held
# ticket, and it was named "the reviewer redrive owns it" while cap-ladder.py
# owned it (ASK-5844). The KIND stays unreviewed: only the owner named was wrong.
unreviewed_reason() {
  local owner
  owner="$(ladder_owner_why "$1" "$2")"
  if [ -n "$owner" ]; then
    printf 'unreviewed|no recorded review verdict; %s (cap-ladder.py)' "$owner"
  else
    printf 'unreviewed|no recorded review verdict, nothing to rework against (the worker starts its review at gate 20, review-redrive.py after that)'
  fi
}

# approved_head_why <pr>: prints "approved|<why>" and returns 0 when the PR waits on
# GitHub (an APPROVE recorded for the sha GitHub reports as its head now, and no
# conflict), else prints nothing and returns 1.
# APPROVED AT ITS HEAD IS ASKED FIRST (ASK-3866, 2026-12-21). PR #1304 was approved on its
# current head, auto-merge armed, CI running, and the release closed it as "cap" (4 of 3
# rounds) because the cap returned before the approval was read; PR #1346 went as
# not-on-board, a hold that never asked. Both waited only on CI. Kind approved keeps its
# exit: wait, then the backstop past the age bar (liveness L5), so nothing is kept forever.
# Both shas must be known: rework_gate reads an absent one as "approved", the fallback for
# old records, and that is not an approval of THIS head. Code 10 already excludes a moved
# head (40) and a conflict (30); those keep their own exits.
approved_head_why() {
  local pr="$1" rec verdict reviewed current merge g=0
  rec="$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$pr")"
  verdict="$(verdict_from_record "$rec")"
  reviewed="$(approved_head_from_record "$rec")"
  [ -n "$reviewed" ] || return 1
  current="$(pr_head_sha "$pr")"
  [ -n "$current" ] || return 1
  merge="$(pr_merge_state "$pr")"
  rework_gate "$verdict" "$merge" "$reviewed" "$current" >/dev/null || g=$?
  [ "$g" = "10" ] || return 1
  printf 'approved|approved at its head %s (%s), waits on GitHub: CI and auto-merge' "${current:0:7}" "$verdict"
}

# approved_conflict_why <pr>: "approved|<why>" and rc 0 when the PR is approved AT
# its head but no longer merges (DIRTY or BEHIND), else nothing and rc 1 (ASK-7814).
# AN APPROVED PR IS NEVER A WIP CLOSE. Asked before the review cap: approved_head_why
# needs gate 10, so an approved head that went DIRTY fell through to the cap test and
# was closed as kind cap. Real cases, 2026-12-22: #1428 (APPROVE at 2616012f, 4 of 3
# rounds) closed at 1:12 AM PT, then a paid rebuild whose PR #1452 the reviewer
# refused; consulting #1048 closed at 1:56 AM PT, then three paid builds refused at
# its head. A merge from main (pr-restack.py), a worker rebase round or cap-ladder.py
# at the conflict cap moves it; closing it throws the approval away. Both shas must
# be known, the same rule approved_head_why keeps.
approved_conflict_why() {
  local pr="$1" rec verdict reviewed current merge g=0
  rec="$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$pr")"
  verdict="$(verdict_from_record "$rec")"
  reviewed="$(approved_head_from_record "$rec")"
  test -n "$reviewed" || return 1   # spelled apart from approved_head_why: its mutant anchors on that line
  current="$(pr_head_sha "$pr")"
  [ -n "$current" ] || return 1
  merge="$(pr_merge_state "$pr")"
  # Code 30 already excludes a moved head (40), so no second sha compare here.
  rework_gate "$verdict" "$merge" "$reviewed" "$current" >/dev/null || g=$?
  [ "$g" = "30" ] || return 1
  printf 'approved|approved at its head %s (%s) but %s; pr-restack.py, a worker rebase round or cap-ladder.py at the conflict cap moves it' \
    "${current:0:7}" "$verdict" "$merge"
}

# restack_conflicted <pr>: rc 0 when pr-owner.py's free merge of main hit a text
# conflict at this PR's head. Its restack_next() then names the worker's rebase round
# as the next step, and until ASK-7444 no pick ever offered that round.
restack_conflicted() {
  python3 - "${KIPI_PR_OWNER_STATE:-$HOME/.local/state/kipi/pr-owner/state.json}" "$TARGET_SLUG#$1" "$(pr_head_sha "$1")" <<'RESTACK'
import json, sys
try:
    row = json.load(open(sys.argv[1], encoding="utf-8"))["restacks"][sys.argv[2]]
    sys.exit(0 if row["outcome"] == "conflicted" and row["head"] == sys.argv[3] else 1)
except (OSError, ValueError, KeyError, TypeError):
    sys.exit(1)
RESTACK
}

wip_move_why() {  # wip_move_why <issue> <pr> -> "" when a round would move it, else "<kind>|<why>"
  local issue="$1" pr="$2" n rounds=0 f rec verdict merge reviewed current gate ap approved base confirm due
  if ap="$(approved_head_why "$pr")"; then due="$(road_due "$pr" "$issue")" || printf '%s' "${due:-$ap}"; return 0; fi
  ap="$(approved_conflict_why "$pr")" && ! restack_conflicted "$pr" && { printf '%s' "$ap"; return 0; }
  n="$(attempts_for "$issue")"
  if too_big_refused "$pr" "$(pr_head_sha "$pr")"; then return 0; fi   # the cut needs no build and no review, so no cap holds it
  if [ "$n" -ge "$MAX_ATTEMPTS" ]; then
    printf 'attempts|%s/%s attempts spent, terminal' "$n" "$MAX_ATTEMPTS"; return 0
  fi
  # find -name, the quote-safe form review_round uses; the reviewer counts the
  # same <key>-*.md set with the same review_is_usable predicate. -H because the
  # reviewer counts with a glob, which follows a symlinked reviews dir, and plain
  # BSD find does not descend one: the first live dry run (state dir linking
  # pr-reviews) read #543 as 0 rounds instead of 3 and picked a capped PR.
  local _counts
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    review_is_usable "$f" || continue
    # The reviewer's per-PR loop asks the same verb, and the larger of the two
    # counts wins. Only a printed 0 drops the round; a failed python call counts.
    _counts="$(python3 "$SCRIPT_DIR/review-rounds.py" counts --dir "$REVIEWS_DIR" --slug "$TARGET_SLUG" --review "$f" 2>/dev/null)"
    [ "$_counts" = "0" ] || rounds=$((rounds + 1))
  done < <(find -H "$REVIEWS_DIR" -maxdepth 1 -type f -name "$(review_md_name_glob "$TARGET_SLUG" "$pr")" 2>/dev/null)
  # THE REVIEWER'S COUNT IS KEYED BY THE WORK (ASK-6627, PR #1225 round 1): a successor PR for the
  # same issue or branch inherits the rounds, so the per-PR count above read 0 for it, the PR
  # passed this ceiling, was reworked (a paid run) and its review was then refused. Ask the same
  # helper the reviewer asks, with the same issue, branch, head and checkout. An unreadable PR
  # leaves the per-PR count, the reviewer's own hands-off rule.
  # The base branch too, or the rounds of a merged PR count here and not at the reviewer (ASK-7844).
  _wb="$(gh pr view "$pr" $KIPI_GH_REPO_ARGS --json headRefName,headRefOid,baseRefName -q '.headRefName + "\t" + .headRefOid + "\t" + .baseRefName' 2>/dev/null || true)"
  if [ -n "$_wb" ]; then
    IFS=$'\t' read -r _wbr _whd _wbase <<<"$_wb"
    _wk="$(python3 "$SCRIPT_DIR/review-rounds.py" count --dir "$REVIEWS_DIR" --slug "$TARGET_SLUG" \
             --issue "$issue" --branch "$_wbr" --head "$_whd" --repo "$TARGET_REPO" \
             --base "${_wbase:+refs/remotes/origin/$_wbase}" 2>/dev/null || true)"
    case "$_wk" in ''|*[!0-9]*) _wk=0 ;; esac
    [ "$_wk" -le "$rounds" ] || rounds="$_wk"
  fi
  # THE LADDER'S RAISE IS PART OF THE ALLOWANCE (PR #1225 round 2): the successor the ladder opens
  # inherits the work's rounds and carries a one-shot raise for exactly one more. Without asking
  # the reviewer's own `allow`, this classed it `cap` before the round the ladder paid for ran. `allow` returns 3 unless a valid, unspent raise exists.
  # (Spelled with -gt: test-worker-wip-ceiling.sh mutant 9c anchors on the one `-ge` cap compare
  # below and asserts it occurs exactly once.)
  if [ "$rounds" -gt "$((REVIEW_MAX_ROUNDS - 1))" ]; then
    _al="$(python3 "$SCRIPT_DIR/review-rounds.py" allow --dir "$REVIEWS_DIR" --slug "$TARGET_SLUG" --pr "$pr" \
             --prior "$rounds" --ladder-log "$HOME/.local/state/kipi/cap-ladder/raises.jsonl" 2>/dev/null || true)"
    case "$_al" in ''|*[!0-9]*) _al=0 ;; esac
    [ "$_al" -gt "$rounds" ] && rounds=0
  fi
  if [ "$rounds" -ge "$REVIEW_MAX_ROUNDS" ]; then
    [ -n "$ap" ] && { printf '%s' "$ap"; return 0; }   # a rebase round would push a head nobody may review
    # An approved PR that then got a safe fix gets the reviewer's one more read,
    # not a cap. A non-confirm answer leaves the cap with cap-ladder.py, the only
    # door that may close it.
    rec="$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$pr")"
    verdict="$(verdict_from_record "$rec")"
    case "$verdict" in
      APPROVE|"APPROVE WITH NITS")
        # The reviewer's own confirm question starts at the head a model read.
        approved="$(head_sha_from_record "$rec")"
        current="$(pr_head_sha "$pr")"
        if [ -n "$approved" ] && [ -n "$current" ] && [ "$approved" != "$current" ]; then
          # shellcheck disable=SC2086  # KIPI_GH_REPO_ARGS is a word list by design
          base="$(gh pr view "$pr" $KIPI_GH_REPO_ARGS --json baseRefName -q .baseRefName 2>/dev/null)"
          [ -n "$base" ] || base="${DEFAULT_BRANCH:-main}"
          confirm="$(approval_confirm_paths "$TARGET_REPO" "$base" "$approved" "$current")"
          if [ "$confirm" = "confirm" ]; then
            printf 'unreviewed|approved, then a fix was pushed: one more read is due'; return 0
          fi
        fi
        ;;
    esac
    printf 'cap|at the review round cap (%s of %s usable rounds), so a push gets no new review' "$rounds" "$REVIEW_MAX_ROUNDS"; return 0
  fi
  # The gate's inputs, read the way the issue loop reads them for EXISTING_PR.
  rec="$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$pr")"
  verdict="$(verdict_or_old_text "$rec" "$pr")"
  merge="$(pr_merge_state "$pr")"
  reviewed="$(approved_head_from_record "$rec")"
  current="$(pr_head_sha "$pr")"
  rework_gate "$verdict" "$merge" "$reviewed" "$current" >/dev/null; gate=$?
  [ "$gate" != 20 ] || ! waits_on_second_reader "$rec" "$current" \
    || { printf 'unreviewed|its second reader gave no verdict and cap-ladder.py starts it again'; return 0; }
  case "$gate" in
    10) printf 'approved|approved at its head (%s), nothing to rework' "$verdict" ;;
    20) unreviewed_reason "$issue" "$pr" ;;
    30) [ "$(conflict_rounds_for "$issue")" -ge "$MAX_CONFLICT_ROUNDS" ] \
          && printf 'conflict|still %s after %s rebase rounds' "${merge:-unmergeable}" "$MAX_CONFLICT_ROUNDS" ;;
    40) [ "$(drift_rounds_for "$issue")" -ge "$MAX_DRIFT_ROUNDS" ] \
          && printf 'drift|head still unreviewed after %s drift rounds' "$MAX_DRIFT_ROUNDS" ;;
  esac
  return 0
}

# pr_armed <pr>: "true" when gh shows auto-merge armed, else anything.
pr_armed() {
  # shellcheck disable=SC2086  # unquoted on purpose: empty must expand to nothing
  gh pr view "$1" $KIPI_GH_REPO_ARGS --json autoMergeRequest -q '.autoMergeRequest != null' 2>/dev/null
}

# next_actor <issue>: "<actor>|<why>", the one answer to "who takes the next step
# on this ticket" (ASK-7814). The pick builds only when it says worker, or starts a
# review when it says reviewer (gate 20, a run that ends in a verdict, not a build).
# Every other actor is named and the ticket is skipped: lane, merge, review-redrive,
# cap-ladder, unknown. A red required check goes before the streak and the arm:
# neither can make it green (ASK-3829).
#
# WHY ONE FUNCTION. Six single-shape checks grew here, one per incident, and only
# one of them (the capped-rework check) ran before the `[dry] would work` line that
# kipi-dispatch.sh reads. The severity gate below knew gates 10, 20 and the spent
# budgets were not builds, but it runs on --apply only, so the dispatcher kept
# picking them: 5 of 7 runs after 2:11 AM PT 2026-12-22 ended with no code and no
# verdict (ASK-7589 approved and DIRTY at 2 of 2 conflict rounds, ASK-7590 with its
# one review start spent, ASK-7564 at the review cap, ASK-7587 at a closed head).
# RCA: q-system/output/rca/rca-worker-picks-what-cannot-move-2026-12-22.md.
# UNKNOWN IS NOT THE WORKER'S: an unreadable PR list or head skips the ticket this
# run, the side that spends nothing. It reads; it writes no ledger, PR or ticket.
next_actor() {
  # A helper, not a bare printf of the actor and a bar: the WIP exit lint
  # (test-worker-wip-liveness.sh L11) reads that shape as a WIP hold kind.
  _who() { local a="$1" f="$2"; shift 2; printf "%s|$f" "$a" "$@"; }
  # review-redrive.py makes one try per head and then hands over. Naming it after that made a circle: chief PR
  # 1023 waited on it, cap-ladder.py waited on this worker, and nobody moved the PR (ASK-3829).
  _unread() {  # _unread <state>
    local own; own="$(ladder_owner_why "$issue" "$pr" "$current")"
    if [ -n "$own" ]; then _who cap-ladder 'PR #%s %s; %s' "$pr" "$1" "$own"
    elif red="$(required_red "$pr")"; [ -n "$red" ]; then _red "$1"
    else _who review-redrive 'PR #%s %s -- review-redrive.py re-offers it for review' "$pr" "$1"; fi
  }
  _red() {  # _red <state>: a required check is red, and no review and no arm makes it green
    if red_answered "$issue" "$current"; then
      _who next-merge 'PR #%s %s, red on %s, and the last round found nothing to change: the worker takes main in once main has moved, and that push runs the checks again' "$pr" "$1" "$red"
    else _who worker-red 'PR #%s %s and a required check is red there: %s' "$pr" "$1" "$red"; fi
  }
  local issue="$1" branch pr out rc=0 rec verdict reviewed current merge gate cap n rounds head lane finish_branch finish_rc red order why
  branch="sana/$(echo "$issue" | tr 'A-Z' 'a-z')"
  # A refolded ticket keeps its PR on the finish branch, not sana/<id>. This is
  # the issue loop's own reader; a failed read is not "no finish".
  finish_rc=0
  finish_branch="$(python3 "$SCRIPT_DIR/cap_states.py" finish-branch --issue "$issue" --slug "$TARGET_SLUG" 2>>"$LOG")" || finish_rc=$?
  if [ "$finish_rc" != "0" ] && [ "$finish_rc" != "4" ]; then
    _who unknown "the ladder finish row could not be read (cap_states.py exit $finish_rc); no run on a finish branch this tick"
    return 0
  fi
  if [ "$finish_rc" = "0" ]; then branch="$finish_branch"; fi
  # A live lane mark holds the ticket in ANY state. started_hold_reason asks it for
  # started tickets only, so a Backlog ticket under a mark was picked anyway
  # (ASK-7589 at 11:00:53Z, 2 minutes into a session lane's mark).
  # -c, not a heredoc: the worker's suites stub `python3 -` as the picker.
  lane="$(python3 -c 'import importlib.util, sys
spec = importlib.util.spec_from_file_location("linear_sync", sys.argv[1])
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
print(mod.lane_marker(sys.argv[2]) or "")' "$SYNC" "$issue" 2>/dev/null)" || lane="its lane marker could not be read"
  if [ -n "$lane" ]; then _who lane '%s' "$lane"; return 0; fi
  # No branch on the remote means no open PR and no closed head: a first build, said
  # with no gh call. Most of the pool is this row, and a gh hiccup must not empty it.
  if ! git -C "$TARGET_REPO" rev-parse --verify -q "origin/$branch" >/dev/null 2>&1; then
    _who worker 'no %s on the remote: a first build' "$branch"; return 0
  fi
  # shellcheck disable=SC2086  # unquoted on purpose: empty must expand to nothing
  # The same call the issue loop makes for EXISTING_PR (gh lists open PRs by default).
  out="$(gh pr list $KIPI_GH_REPO_ARGS --head "$branch" --json number -q '.[0].number' 2>/dev/null)" || rc=$?
  if [ "$rc" != "0" ]; then _who unknown 'gh could not list the open PRs on %s (rc=%s)' "$branch" "$rc"; return 0; fi
  pr="$out"
  if [ -z "$pr" ]; then
    # NO OPEN PR, THE REMOTE BRANCH AT A CLOSED PR'S HEAD. ASK-7587 paid for three
    # builds after #1048 was closed at ac3959bc: each tree was cut from main, each
    # push was rejected (not a fast-forward), each PR refused at that head. The close
    # comment said "Resume from branch", so the build resumes ON the branch
    # (worker-resume: the tree starts from origin/<branch>, the push fast-forwards and
    # the new head is no closed PR's). At the review cap that new PR's review is
    # refused, which writes the cap marker cap-ladder.py takes; handing the ticket to
    # the ladder here instead stranded it below the ladder's own threshold (PR #1460
    # round 1, major).
    if ! out="$(closed_head_why "$branch")"; then
      case "$out" in
        *"could not"*) _who unknown '%s' "$out" ;;
        *) _who worker-resume '%s; the build resumes on %s, so its push fast-forwards to a new head' "$out" "$branch" ;;
      esac
      return 0
    fi
    _who worker 'no open PR on %s: a build' "$branch"; return 0
  fi
  rec="$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$pr")"
  verdict="$(verdict_or_old_text "$rec" "$pr")"
  reviewed="$(approved_head_from_record "$rec")"
  current="$(pr_head_sha "$pr")"
  merge="$(pr_merge_state "$pr")"
  if [ -z "$current$merge" ]; then _who unknown 'gh could not read the head or merge state of PR #%s' "$pr"; return 0; fi
  gate=0; rework_gate "$verdict" "$merge" "$reviewed" "$current" >/dev/null || gate=$?
  head="${current:0:8}"
  case "$gate" in
    10) # The apply gate does three things here a skip would lose: it arms auto-merge
        # (its backstop), it ends a drift or conflict streak (severity-floor P5), and it
        # clears the paged-once flag of an unarmed spell (R5). One run does them, no
        # build. The arm state is READ, not taken from the record: a PR recorded armed
        # and unarmed since would sit green forever.
        red="$(required_red "$pr")"
        # CI is also red while an armed PR holds an open order (ASK-4947): closing it is the cure, not a build.
        if [ -n "$red" ] && [ "$(road_mode "$TARGET_SLUG")" = on ] && { ! order="$(road_open_order "$issue" "$current")" || [ -n "$order" ]; }; then
          _who handoff 'PR #%s is approved at its head %s (%s), red on %s, and its order %s is open: this run closes the order first, no build' "$pr" "$head" "$verdict" "$red" "${order:-(unread)}"
        elif [ -n "$red" ]; then _red "is approved at its head $head ($verdict)"
        elif [ "$(drift_rounds_for "$issue")$(conflict_rounds_for "$issue")" != "00" ]; then
          _who handoff 'PR #%s is approved at its head %s (%s) with a drift or conflict streak still counted: this run ends the streak, no build' "$pr" "$head" "$verdict"
        elif [ "$(pr_armed "$pr")" != "true" ]; then
          _who handoff 'PR #%s is approved at its head %s (%s) and gh does not show its auto-merge armed: this run arms it, no build' "$pr" "$head" "$verdict"
        elif [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$issue" automerge_unarmed_paged "" 2>/dev/null)$(python3 "$LEDGER" "$ATTEMPTS" get "$issue" automerge_unknown_paged "" 2>/dev/null)" != "" ]; then
          _who handoff 'PR #%s is approved at its head %s and armed again: this run clears its unarmed page flag, no build' "$pr" "$head"
        else
          _who merge 'PR #%s is approved at its head %s (%s) and armed; GitHub merges it once CI is green' "$pr" "$head" "$verdict"
        fi
        return 0 ;;
    30) n="$(conflict_rounds_for "$issue")"
        if [ "${n:-0}" -ge "$MAX_CONFLICT_ROUNDS" ] && [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$issue" conflict_paged "" 2>/dev/null)" != "True" ]; then
          # cap-ladder.py reads conflict_paged, which only the apply gate sets.
          _who handoff 'PR #%s is approved at its head %s but %s after %s of %s rebase rounds: this run records the conflict cap for cap-ladder.py, no build' "$pr" "$head" "${merge:-unmergeable}" "$n" "$MAX_CONFLICT_ROUNDS"
        elif [ "${n:-0}" -ge "$MAX_CONFLICT_ROUNDS" ]; then
          _who cap-ladder 'PR #%s is approved at its head %s but %s after %s of %s rebase rounds; cap-ladder.py takes the conflict cap' "$pr" "$head" "${merge:-unmergeable}" "$n" "$MAX_CONFLICT_ROUNDS"
        else
          _who worker 'PR #%s is approved at its head %s but %s: a rebase round' "$pr" "$head" "${merge:-unmergeable}"
        fi
        return 0 ;;
  esac
  # An unread head on an approved PR falls back as rework_gate says (above). Past
  # here every answer names the head, so without one nobody can be named.
  if [ -z "$current" ]; then _who unknown 'the head of PR #%s could not be read' "$pr"; return 0; fi
  if too_big_refused "$pr" "$current"; then _who cut 'PR #%s at head %s is too big: this run cuts the ticket, no build' "$pr" "$head"; return 0; fi
  # The review cap is wip_move_why's own answer (work-keyed, ladder raises counted).
  cap="$(wip_move_why "$issue" "$pr")"
  case "$cap" in
    cap\|*)
      # A rework that answers a verdict AT the head still runs: cap-ladder.py's
      # one ladder round reviews the commit it pushes (test-worker-capped-pick.sh 2).
      if [ "$gate" = "0" ] && [ "$(_sha_norm "$reviewed")" = "$(_sha_norm "$current")" ]; then
        # A DISPUTED HEAD (ASK-7814): the last rework answered every finding at this
        # head with evidence and changed nothing. A rework here repeats that answer.
        if [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$issue" "$(dispute_flag "$(_sha_norm "$current")" "$rec")" "" 2>/dev/null)" = "True" ]; then
          _who cap-ladder "the last rework disputed the '%s' at PR #%s's head %s with evidence on the issue and changed nothing. cap-ladder.py settles the dispute (com.kipi.cap-ladder, every 2h)" "$verdict" "$pr" "$head"
        else
          _who worker 'PR #%s has %s at its head %s: a rework, and cap-ladder.py reviews the push' "$pr" "$verdict" "$head"
        fi
      else
        out=""; [ -n "$verdict" ] && out=" ('$verdict' was recorded at ${reviewed:0:8})"
        _who cap-ladder "PR #%s's head %s has no review%s and it is %s; a run here would be refused its review. cap-ladder.py reviews this head (com.kipi.cap-ladder, every 2h)" \
          "$pr" "$head" "$out" "${cap#cap|}"
      fi
      return 0 ;;
  esac
  case "$gate" in
    20) if waits_on_second_reader "$rec" "$current"; then
          _who cap-ladder 'the second reader gave no verdict on PR #%s at its head %s; cap-ladder.py starts it again (com.kipi.cap-ladder, every 2h)' "$pr" "$head"
        elif [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$issue" "gate20_review_pr${pr}_$(printf '%s' "$current" | cut -c1-12)" "" 2>/dev/null)" = "True" ]; then
          red="$(required_red "$pr")"; why="has no verdict and its one review start at head $head is spent"
          if [ -n "$red" ]; then _red "$why"; else _unread "$why"; fi
        else
          _who reviewer 'PR #%s has no verdict at its head %s: the worker starts its review (gate 20), no build' "$pr" "$head"
        fi ;;
    40) n="$(drift_rounds_for "$issue")"
        if [ "${n:-0}" -ge "$MAX_DRIFT_ROUNDS" ] && [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$issue" drift_paged "" 2>/dev/null)" != "True" ]; then
          _who handoff 'PR #%s is %s at %s, its head %s still unreviewed after %s of %s drift rounds: this run records the drift cap, no build' "$pr" "$verdict" "${reviewed:0:8}" "$head" "$n" "$MAX_DRIFT_ROUNDS"
        elif [ "${n:-0}" -ge "$MAX_DRIFT_ROUNDS" ]; then
          _unread "is $verdict at ${reviewed:0:8} but its head is $head after $n/$MAX_DRIFT_ROUNDS drift round(s)"
        else
          _who worker 'PR #%s is %s at %s, its head %s is unreviewed: a drift round' "$pr" "$verdict" "${reviewed:0:8}" "$head"
        fi ;;
    *)  _who worker 'PR #%s has %s: a rework' "$pr" "${verdict:-a verdict to answer}" ;;
  esac
  return 0
}

# dispute_why <issue> <pr> <tree> <evidence>: rc 0 and a line when a rework round's
# .sana-already-done is recorded as a dispute of the review at the PR's head, else
# rc 1 (ASK-7814). A rework that finds a finding false had no exit: no code, the
# round not counted, the next tick picked it again (PR #1429 round 3 named a
# fixture that is on main and in the tree at the head). Only at the cap: below it
# the worker's own review runs and reads the reply on the issue. The flag is
# keyed by the head, so a new push ends it; next_actor is its reader.
# dispute_flag <head> <verdict-record>: the ledger flag a dispute sets. KEYED BY THE
# REVIEW, NOT ONLY THE HEAD (PR #1447 round 2, second seat): the consumer reviews
# the same head with a different reviewer, and a head-only key held that new
# verdict too. A new review rewrites the record, so its checksum is a new key.
dispute_flag() {
  printf 'disputed_%s_%s' "${1:0:12}" "$(cksum < "$2" 2>/dev/null | cut -d' ' -f1)"
}

dispute_why() {
  local issue="$1" pr="$2" tree="$3" why="$4" head local_head dirty cap flag rec
  head="$(_sha_norm "$(pr_head_sha "$pr")")"
  local_head="$(_sha_norm "$(git -C "$tree" rev-parse HEAD 2>/dev/null)")"
  [ -n "$head" ] && [ "$head" = "$local_head" ] || return 1
  dirty="$(git -C "$tree" status --porcelain -- . "${RUNNER_SENTINEL_EXCLUDES[@]}" 2>/dev/null)"
  [ -z "$dirty" ] || return 1
  cap="$(wip_move_why "$issue" "$pr")"
  case "$cap" in cap\|*) ;; *) return 1 ;; esac
  rec="$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$pr")"
  # THE CLAIM FILE (ASK-7844). Copied only when it parses; the worker's evidence
  # path still works without it. The temp name and rename keep a reader from
  # seeing half a claim. The finding text stays in the claim and review files.
  if [ -f "$tree/.sana-dispute.json" ]; then
    python3 - "$tree/.sana-dispute.json" "$REVIEWS_DIR" "$TARGET_SLUG" "$pr" "$issue" "$head" "$rec" <<'PY' >/dev/null 2>&1 || true
import json, os, sys, tempfile
src, outdir, slug, pr, issue, head, rec = sys.argv[1:8]
try:
    with open(src, encoding="utf-8") as fh:
        claim = json.load(fh)
except (OSError, ValueError):
    sys.exit(1)
if not isinstance(claim, dict):
    sys.exit(1)
review = ""
try:
    with open(rec, encoding="utf-8") as fh:
        review = str((json.load(fh) or {}).get("review") or "")
except (OSError, ValueError, AttributeError):
    pass
claim.update({"head": head, "pr": int(pr) if str(pr).isdigit() else pr,
              "slug": slug, "issue": issue, "review": review})
os.makedirs(outdir, exist_ok=True)
fd, tmp = tempfile.mkstemp(dir=outdir, prefix=".dispute-", suffix=".tmp")
with os.fdopen(fd, "w") as fh:
    json.dump(claim, fh, sort_keys=True)
os.replace(tmp, os.path.join(outdir, f"{slug.replace('/', '_')}__pr-{pr}.dispute.json"))
PY
  fi
  # EVIDENCE FIRST, THEN THE FLAG, AND BOTH MUST LAND (PR #1447 round 1, major): a
  # hold with no evidence on the issue, or a skipped review with no flag, is the
  # silent stop this exists to end. Either failure falls back to the ordinary path.
  python3 "$SYNC" progress "$issue" "Disputed the review of PR #$pr at head ${head:0:8}: the rework changed nothing because the findings do not hold. Evidence:

$why

**Next:** cap-ladder.py runs the test in .sana-dispute.json when there is one, else Opus with tools judges the evidence once; no rung is spent. The flag holds the worker until the settlement clears it." \
    --agent sana >/dev/null 2>&1 </dev/null || return 1
  flag="$(dispute_flag "$head" "$rec")"
  python3 "$LEDGER" "$ATTEMPTS" claim-flag "$issue" "$flag" >/dev/null 2>&1 </dev/null
  [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$issue" "$flag" "" 2>/dev/null </dev/null)" = "True" ] || return 1
  printf "the rework disputed the review of PR #%s at head %s (evidence on the issue); cap-ladder.py runs the test in .sana-dispute.json when there is one, else Opus with tools judges the evidence once; no rung is spent" "$pr" "${head:0:8}"
}

# --- THE OPEN PRs OF THIS REPO (ASK-3866, RULE-2026-11-07-A, ASK-7444) -------
# Every pass does two things with them, whatever their number:
#   1. OFFER one PR a worker round can move, oldest first, beside the new tickets.
#   2. CLOSE one PR whose ticket is done or canceled. No other kind closes here.
# Every other kind waits on the mover its row names in ONE table
# (terminal-states.json, wip_release.kinds; this block is its one reader): cap-ladder,
# the redrives, the reviewer, auto-merge, and pr-owner.py, which takes every open PR
# by age, hourly. A kind with no row waits, and test-worker-wip-liveness.sh L11 fails.
# NEVER --delete-branch and never a review-record write: reopening the PR undoes it.
WIP_EXITS_FILE="$SCRIPT_DIR/../terminal-states.json"
wip_exit_rows() {  # kind<TAB>exit, one line per row of the table
  python3 - "$WIP_EXITS_FILE" <<'PY' 2>/dev/null
import json, sys
try:
    rows = json.load(open(sys.argv[1]))["wip_release"]["kinds"]
except Exception:
    raise SystemExit(0)
for kind, row in rows.items():
    print(kind + "\t" + str(row.get("exit") or ""))
PY
}

wip_release() {  # wip_release <pr> <ticket> <kind> <branch> <why>
  local pr="$1" ticket="$2" kind="$3" branch="$4" why="$5" sha line out
  # A DRY RUN STAYS DRY: kipi-dispatch.sh greps this line and applies it with
  # --release-only --apply (its WIP-RELEASE-APPLY block).
  if [ "$APPLY" != "1" ]; then
    say "[dry] would release PR #$pr ($kind): close it, keep branch $branch, comment on $ticket"
    return 0
  fi
  sha="$(pr_head_sha "$pr")"
  # shellcheck disable=SC2086  # unquoted on purpose: empty must expand to nothing
  if ! gh pr close "$pr" $KIPI_GH_REPO_ARGS --comment "Closed by the fleet worker (ASK-3866): its ticket is closed. $why

Branch $branch is kept at ${sha:-its last head}. Nothing was deleted. Reopen this PR to undo." >/dev/null 2>>"$LOG" </dev/null; then
    say "WARN: could not close PR #$pr ($kind); it stays open, and the next tick tries again (see $LOG)"
    return 1
  fi
  say "release PR #$pr ($kind): closed, branch $branch kept at ${sha:-an unknown head}"
  python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ticket" "wip_released_pr$pr" >/dev/null 2>&1 </dev/null || true
  line="PR #$pr was closed because this ticket is closed ($why). Branch $branch is kept at ${sha:-its last head}; reopen the PR to undo."
  out="$(python3 "$SYNC" progress "$ticket" "$line" --agent "$AGENT" 2>&1 </dev/null)" \
    || say "WARN: $ticket: the release comment did not post: $(printf '%s\n' "$out" | tail -1)"
  return 0
}

# Tabs and newlines folded so every field survives the tab split below.
WIP_ROWS="$(printf '%s' "$PICKED" | python3 -c '
import json, sys
w = json.load(sys.stdin).get("wip") or {}
if not w.get("asked"):
    raise SystemExit(0)
clean = lambda v: " ".join(str(v).split()) or "-"
print("\t".join(["meta", clean(w.get("known")), clean(w.get("count", 0)), clean(w.get("error") or "-"),
                 clean(w.get("lane_live", 0)), "1" if w.get("rework_live") else "0"]))
for r in w.get("own") or []:
    print("\t".join(["pr", clean(r["pr"]), clean(r.get("issue") or "-"), clean(r.get("state") or "-"),
                     clean(r["branch"]), clean(r.get("kind") or "-"), clean(r.get("ticket") or "-"),
                     clean(r.get("created_at") or "-"), clean(r.get("hold") or "-"),
                     clean(r.get("live") or "-"), "cut" if r.get("cut") else "-"]))
' 2>/dev/null)"
if [ -n "$MOVER_OF" ]; then
  # The walk below spends one offer a pass, so it cannot answer for one named PR. The hold is the picker's.
  w_says="$(awk -F'\t' -v b="sana/$(echo "$MOVER_OF" | tr 'A-Z' 'a-z')" '$1 == "pr" && $5 == b { print $9; exit }' <<<"$WIP_ROWS")"
  case "$w_says" in
    "") ;;
    -) next_actor "$MOVER_OF" >&9 ;;
    # linear-sync.py started_hold_reason: Linear did not answer, so nothing says the ticket is held.
    *"could not be read"*|*"is unknown"*) printf '%s|%s' unknown "$w_says" >&9 ;;
    # Its own window ends such a hold, and a run may be on the ticket now: a mover, never a close.
    *" ago, inside the "*) printf '%s|%s' lane "$w_says" >&9 ;;
    *) printf '%s|%s' held "$w_says" >&9 ;;
  esac
  exit 0
fi
WIP_REPLACE=0; WIP_FEED=""; WIP_FRONT=1
if [ -n "$WIP_ROWS" ]; then
  IFS=$'\t' read -r _wk WIP_KNOWN WIP_COUNT WIP_ERR WIP_LIVE WIP_REWORK_LIVE <<<"$(printf '%s\n' "$WIP_ROWS" | head -1)"
  WIP_WHERE="${TARGET_SLUG:-$REPO_PROJECT}"
  if [ "$WIP_KNOWN" != "True" ]; then
    # AN OUTAGE, NOT A COUNT. gh cannot answer, so a build could open no PR, and the
    # expired-park rule cannot see which tickets have one. It pages ONCE per outage
    # (PR #613 review round 1, major 1), taken over after a day, released above by
    # the first good read. gh's own line goes to the page and the log, never to
    # stdout: kipi-dispatch.sh greps this run's stdout for "authentication".
    say "open PRs: could not list the open own PRs in $WIP_WHERE ($WIP_ERR). GitHub does not answer, so nothing starts this run."
    [ -n "$WIP_GH_ERRLINE" ] && echo "$(TS) open PRs: gh said: $WIP_GH_ERRLINE" >> "$LOG"
    if env_alert_claim "$WIP_COUNT_CLAIM" "$ENV_OUTAGE_MAX_AGE"; then
      bash "$NOTIFY" "kipi worker: could not list the open PRs in $WIP_WHERE ($WIP_ERR${WIP_GH_ERRLINE:+; gh said: $WIP_GH_ERRLINE}), so the worker starts nothing there until GitHub answers. Do: run gh pr list -R $WIP_WHERE --state open by hand and fix the gh login or wait out the GitHub outage. One page per outage." 2>/dev/null || true
    fi
    WIP_REPLACE=1
  else
    WIP_LIVE_LIST="$(printf '%s\n' "$WIP_ROWS" | awk -F'\t' '$1 == "pr" && $10 != "-" {
      label = ($3 == "-") ? "#" $2 " (" $5 ")" : "#" $2 " (" $3 ")"
      out = out (out == "" ? "" : "; ") label ": " $10
    } END { print out }')"
    say "open PRs: $WIP_COUNT own in $WIP_WHERE, ${WIP_LIVE:-0} more with a live run or lane; no count holds a ticket or closes a PR"
    [ -n "$WIP_LIVE_LIST" ] && say "open PRs: in work: $WIP_LIVE_LIST"
    # AN APPROVED, ARMED PR NEEDS NO RUN (ASK-7806). The pick took its ticket like any
    # other, and the run then skipped at gate 10: 9 converge runs in 24h on 2026-12-21
    # (ASK-7494 dispatched 15 times on one approved PR). The same two reads that run
    # makes, asked here: approved_head_why (approved at its current head, no conflict)
    # and the auto-merge record arm_automerge writes. Not armed, or the record absent,
    # keeps the pick: that run is what arms it.
    # CI RED KEEPS IT TOO (PR #1384 review, major): the run is also what writes the
    # receipt validate requires and re-asks GitHub, so only a PR that waits on CI
    # (pending or green, approved_waits.ci_word: the closers' one answer) is skipped.
    # Only tickets in this run's pool are asked (review minor: no skip line for a
    # ticket the pick never held, and no gh call for it).
    W_POOL=" $(printf '%s' "$PICKED" | python3 -c 'import json,sys; print(" ".join(r.get("id","") for r in json.load(sys.stdin).get("ready") or []))' 2>/dev/null) "
    while IFS=$'\t' read -r _wk w_pr w_issue _w_rest; do
      [ "$_wk" = "pr" ] && [ "$w_issue" != "-" ] || continue
      case "$W_POOL" in *" $w_issue "*) ;; *) continue ;; esac
      approved_head_why "$w_pr" >/dev/null || continue
      [ "$(automerge_from_record "$REVIEWS_DIR/$(artifact_key "$TARGET_SLUG" "$w_pr").automerge")" = "armed" ] || continue
      # shellcheck disable=SC2086  # unquoted on purpose: empty must expand to nothing
      w_ci="$(gh pr view "$w_pr" ${KIPI_GH_REPO_ARGS:-} --json statusCheckRollup -q .statusCheckRollup 2>/dev/null \
        | python3 -c 'import importlib.util,json,sys
s = importlib.util.spec_from_file_location("approved_waits_pick", sys.argv[1])
m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
print(m.ci_word(json.load(sys.stdin)))' "$SCRIPT_DIR/approved_waits.py" 2>/dev/null)"
      case "$w_ci" in pending|green) ;; *) continue ;; esac
      WIP_ARMED_SKIP="${WIP_ARMED_SKIP:-} $w_issue"
      say "pick: skip $w_issue: PR #$w_pr is approved at its head and auto-merge is armed; GitHub merges it, no run needed"
    done <<<"$WIP_ROWS"
    WIP_EXITS="$(wip_exit_rows)"
    [ -n "$WIP_EXITS" ] || say "WARN: no exit table at $WIP_EXITS_FILE (wip_release.kinds), so no PR is closed this run"
    WIP_PICKED=0; WIP_PASSED=""; WIP_REL=""
    while IFS=$'\t' read -r _wk w_pr w_issue w_state w_branch w_kind w_ticket _w_created w_hold w_live w_cut; do
      [ "$_wk" = "pr" ] || continue
      # LIVE FIRST, BEFORE ANY KIND (ASK-4111). A PR whose ticket has live
      # evidence is not a candidate for a rework or a close, whatever its
      # PR-side kind. 2026-11-09T00:36:40Z: PR #666 was closed here with its ticket
      # in Backlog after a failed run; a lane moved it back 14 minutes later.
      [ "$w_live" != "-" ] && continue
      if [ "$w_issue" = "-" ]; then w_label="#$w_pr ($w_branch)"; else w_label="#$w_pr ($w_issue)"; fi
      # A lane PR gets no rework here, but nobody else cuts one that is too big (Chief PR 1054, consulting PR 1215).
      if [ "$w_cut" = cut ] && too_big_refused "$w_pr" "$(pr_head_sha "$w_pr")" && [[ "$(next_actor "$w_ticket")" = "cut|"* ]]; then w_issue="$w_ticket"; w_hold="-"; fi
      if [ "$w_hold" != "-" ]; then
        w_why="$w_kind|$w_hold"
        # AN APPROVED PR IS NOT CLOSED UNDER A COMPLETED TICKET (ASK-3866, ASK-7814):
        # it is about to merge, or a merge from main moves it. A canceled ticket is a
        # deliberate stop, so its PR still closes.
        if [ "$w_kind:$w_state" = "ticket-closed:completed" ]; then
          w_ap="$(approved_head_why "$w_pr" || approved_conflict_why "$w_pr")" && w_why="$w_ap"
        fi
      elif [ "$WIP_PICKED" -ge 1 ]; then
        # ONE OFFER A PASS. wip_move_why reads GitHub about six times per PR, and the
        # dispatcher asks again in this tick with the offered ticket left out.
        continue
      else
        w_why="$(wip_move_why "$w_issue" "$w_pr")"
        # SPENT ROUNDS GET ONE MORE RUN, WITH NO BUILD: cap-ladder.py reads only the
        # conflict_paged flag and the redrive only drift_paged, and the run's own gate
        # sets them. Read as a wait here, a PR with neither flag had no mover at all.
        case "${w_why%%|*}" in conflict|drift)
          [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$w_issue" "${w_why%%|*}_paged" "" 2>/dev/null </dev/null)" = "True" ] || w_why="" ;;
        esac
        # A red head nobody may read is the worker's repair, not the redrive's wait (chief PRs 1202 and 1204).
        case "${w_why%%|*}" in unreviewed|drift) [[ "$(next_actor "$w_issue" </dev/null)" != "worker-red|"* ]] || w_why="" ;; esac
        # The issue loop skips a held ticket, so an offer here is spent for nothing (PR 1975 round 2).
        [ -n "$w_why" ] || ! held_on_decision "$w_issue" \
          || w_why="attempts|held by cap-ladder.py on a recorded decision; it re-enters on an event"
        # THE OFFER HONOURS THE SET-ASIDE LIST (ASK-3993, PR #651 round 1, major): a
        # set-aside issue came straight back as the pick and the dispatcher refused it
        # every tick. Asked LAST, of a PR every other check calls movable (round 2,
        # minor), so a cap or a drift keeps its own kind and its own mover.
        if [ -z "$w_why" ] && wip_set_aside "$w_issue"; then
          w_why="$(printf 'set-aside|%s' "set aside for a day after a branch refusal, or already offered in this tick (ASK-3993)")"
        fi
      fi
      if [ -n "$w_why" ]; then
        w_kind="${w_why%%|*}"
        WIP_PASSED="${WIP_PASSED:+$WIP_PASSED; }$w_label: ${w_why#*|}"
        if [ -z "$WIP_REL" ] && grep -qxF "$w_kind"$'\t'"close-comment" <<<"$WIP_EXITS"; then
          WIP_REL="$w_pr"$'\t'"$w_ticket"$'\t'"$w_kind"$'\t'"$w_branch"$'\t'"${w_why#*|}"
        fi
        continue
      fi
      WIP_PICKED=$((WIP_PICKED + 1))
      say "open PRs: offers a rework of PR $w_label, the oldest one a worker round can move"
      WIP_FEED="$WIP_FEED$(python3 -c 'import json,sys;print(json.dumps({"id": sys.argv[1], "state": sys.argv[2], "why": sys.argv[3]}))' "$w_issue" "$w_state" "rework PR #$w_pr, the oldest movable of $WIP_COUNT open own PRs")"$'\n'
    done <<<"$WIP_ROWS"
    # BESIDE NEW TICKETS, NOT INSTEAD OF THEM (ASK-7444). The dispatcher takes the
    # first line of this list. A rework leads only while no rework round runs in this
    # repo; with one running, the new tickets lead and the other lanes take them.
    [ "${WIP_REWORK_LIVE:-0}" = "1" ] && WIP_FRONT=0
    [ -n "$WIP_PASSED" ] && say "open PRs: not offered, oldest first, each with its own mover: $WIP_PASSED"
    # ONE CALL SITE, AFTER THE LOOP: the loop reads $WIP_ROWS on stdin, and a
    # release reads gh and Linear. test-worker-wip-liveness.sh L12 cuts this call.
    if [ -n "$WIP_REL" ]; then
      IFS=$'\t' read -r r_pr r_ticket r_kind r_branch r_why <<<"$WIP_REL"
      wip_release "$r_pr" "$r_ticket" "$r_kind" "$r_branch" "$r_why"
    fi
  fi
fi
# ONE REWRITE OF THE LOOP FEED, and the halt report after the loop reads the
# same list, so what the loop was handed and what it reports cannot disagree.
if [ "$WIP_REPLACE" = "1" ] || [ -n "$WIP_FEED${WIP_ARMED_SKIP:-}" ]; then
  PICKED="$(printf '%s' "$PICKED" | python3 -c 'import json,sys
d = json.load(sys.stdin)
feed = [json.loads(l) for l in sys.argv[1].splitlines() if l.strip()]
skip = set(sys.argv[2].split()) | {r["id"] for r in feed}
fresh = [] if sys.argv[4] == "1" else [r for r in d["ready"] if r.get("id") not in skip]
d["ready"] = feed + fresh if sys.argv[3] == "1" else fresh + feed
print(json.dumps(d))' "$WIP_FEED" "${WIP_ARMED_SKIP:-}" "$WIP_FRONT" "$WIP_REPLACE")"
fi
# THE APPLY PASS STOPS HERE (ASK-3866). kipi-dispatch.sh picks with a dry run
# and launches converge --issue, which never reaches the block above, so the
# dispatcher applies a release its dry pick named with --release-only --apply.
# That pass must start no issue and no rework round: those go through converge.
if [ "$RELEASE_ONLY" = "1" ]; then
  say "release-only: the run stops before the issue loop; any rework or new issue goes through the dispatcher pick"
  exit 0
fi

# One line per issue: id, the state the picker saw, and why a started one is in
# the pool (ASK-3825). The loop header stays `while IFS= read -r ISSUE; do`
# byte for byte, because test-terminal-states.sh finds the issue loop by that
# exact shape, and the fields are split inside it. Ids and state types carry no
# spaces, so the reason is everything after the second one.
printf '%s' "$PICKED" | python3 -c 'import json,sys;[print(i["id"], i.get("state") or "-", i.get("why") or "") for i in json.load(sys.stdin)["ready"]]' | \
while IFS= read -r ISSUE; do
  flush_run_tokens ""
  PICK_STATE=""; PICK_WHY=""
  RUN_RESULT=""
  # Reset per issue: a done claim from the previous issue must never close this one.
  ALREADY_DONE_WHY=""
  case "$ISSUE" in
    *" "*) PICK_REST="${ISSUE#* }"; ISSUE="${ISSUE%% *}"
           PICK_STATE="${PICK_REST%% *}"
           case "$PICK_REST" in *" "*) PICK_WHY="${PICK_REST#* }" ;; esac ;;
  esac
  TARGET_SLUG="$RUN_TARGET_SLUG"
  KIPI_GH_REPO_ARGS="$RUN_KIPI_GH_REPO_ARGS"
  # The directory whose checkout owns the PR number, for gh calls that bind by
  # cwd rather than -R (auto-merge arm/disarm). Normally the target; when this
  # issue's tree is on another remote, the tree (PR #1533 review round 1).
  PR_SCOPE_DIR="$TARGET_REPO"
  TREE="$STATE_DIR/worktrees/$(echo "$ISSUE" | tr 'A-Z' 'a-z')"
  if [ -d "$TREE" ]; then
    _tree_slug="$(slug_for_repo "$TREE" "${KIPI_SLUG_REGISTRY:-$SKEL/instance-registry.json}")"
    if [ -n "$_tree_slug" ]; then
      TARGET_SLUG="$_tree_slug"
      KIPI_GH_REPO_ARGS="$(gh_repo_args "$TARGET_SLUG")"
      PR_SCOPE_DIR="$TREE"
    fi
  fi
  export KIPI_GH_REPO_ARGS
  [ "$DONE" -ge "$LIMIT" ] && break

  N="$(attempts_for "$ISSUE")"
  if [ "$N" -ge "$MAX_ATTEMPTS" ] && [[ "$(next_actor "$ISSUE")" != "cut|"* ]]; then
    # NOTHING IS TERMINAL WITHOUT A NAMED HUMAN ACTION (sp-58f0ec83).
    #
    # This branch said "a human decides next" to a LOG FILE and continued, every
    # heartbeat, forever. No Linear comment, no page, no statement of what the
    # human was supposed to decide. So "stuck" was indistinguishable from
    # "nobody has looked yet", and an issue could sit there indefinitely while
    # the log repeated a sentence nobody reads.
    #
    # Every other gate in this repo distinguishes REFUSED from PASSED. This one
    # did not, which is the same defect that let a correct BLOCKED diagnosis on
    # ASK-149 read as success (the agent had done the right thing and the worker
    # could not tell). The fix is not "add a BLOCKED state" -- it is that a
    # terminal state must carry the ONE action that ends it. If the loop cannot
    # name that action, it has not finished diagnosing and must say SO rather
    # than parking the issue quietly.
    #
    # Paged ONCE via the shared claim_page_once flag, not per heartbeat: a
    # repeated "still stuck" every 15 minutes is the cry-wolf failure that trains
    # the reader to mute the channel (founder-notifications.md).
    STUCK_WHY="$(python3 "$LEDGER" "$ATTEMPTS" get "$ISSUE" why "" 2>/dev/null)"
    if [ -z "$STUCK_WHY" ]; then
      # The honest degraded case. An unexplained cap is itself the finding: the
      # loop burned its whole budget and cannot say what a human should do.
      STUCK_WHY="the worker recorded no reason, which means it never diagnosed why this fails"
    fi
    # The words "is STUCK after" stay: linear-alert-triage.py's worker-stuck shape
    # reads them to close the old alert tickets this branch used to file. ASK-4014
    # retires that shape once its file is free (PR #657).
    say "skip $ISSUE: $ISSUE is STUCK after $N/$MAX_ATTEMPTS attempts. Last reason: $STUCK_WHY. cap-ladder.py takes this cap at its next run (every 2h) (ASK-3824)."
    # THE CAP HANDS OFF TO THE LADDER, IT DOES NOT PAGE (ASK-3824). This used to
    # write "Human action needed" and page, and nothing read either: the issue
    # was skipped here every tick, forever. cap-ladder.py reads the attempt count
    # this branch tests, and moves the ticket on: a fresh RCA and a continue, then
    # a different runner, then a re-scope, then one recorded decision. One comment so
    # the ticket says who acts next; stuck_paged keeps it to one.
    if page_once "$ISSUE" stuck_paged; then
      python3 "$SYNC" progress "$ISSUE" \
        "**Capped after $N/$MAX_ATTEMPTS attempts.** Last recorded reason: $STUCK_WHY

**Next:** cap-ladder.py (com.kipi.cap-ladder, every 2h) takes this cap: a fresh RCA of the full packet, then the work continues. A second cap runs on the other runner, a third re-scopes the Definition of Ready, and the fourth ends in one recorded decision: split, close, or blocked on an owned blocker, which re-enters only when that blocker or the code moves." \
        --agent sana >/dev/null 2>&1 || true
    fi
    # Only when the picker saw it started: this skip fires on every tick, and a
    # Backlog ticket needs no Linear read to stay where it is.
    [ "$PICK_STATE" = "started" ] && requeue_issue "$ISSUE" cap "$N of $MAX_ATTEMPTS attempts spent; last reason: $STUCK_WHY"
    continue
  fi

  # HELD ON A RECORDED DECISION (ASK-3824). cap-ladder.py sets ladder_hold when
  # a capped ticket's RCA agent decides BLOCKED-ON an owned ticket, a fleet PR or
  # a FOUNDER-DECISION, and clears it the night an event lands (the blocker
  # closes, a file it touched changes on main, its description changes, the
  # model config changes). Re-running it before then retries the same failure on
  # an unchanged ticket, which is the timed retry the founder ruled out. Checked
  # before the dry pick, so the dispatcher moves to the next ticket.
  if [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$ISSUE" ladder_hold "" 2>/dev/null)" = "True" ]; then
    say "skip $ISSUE: held by cap-ladder.py on a recorded BLOCKED-ON decision; it re-enters on an event, not a clock (ASK-3824)"
    continue
  fi

  # STEP 0: SHOULD THIS TICKET EXIST (ASK-5802). Founder, 2026-11-26: "chekcing
  # if the ticket should exist should be step 0". Runs before the dry pick, so
  # a dry run shows the stop and the dispatcher moves to the next ticket, and
  # before any claim or model call. ticket_step0.py is the one decision and
  # the one writer (cap-ladder.py rung 0 runs the same two); it is offline and
  # fails open with a NOT CHECKED line, so a broken check never holds the fleet.
  # A STOP IS A LABEL, NEVER A CANCEL (founder decision on ASK-5802,
  # 2026-11-27; rca-ask5802-five-rounds-step0-cancel-2026-11-27.md). With
  # --apply it posts one comment naming the file and adds step0:already-built,
  # which ready() skips. Removing the label lets the ticket through: the
  # step0_labelled flag in this ledger makes step 0 stand down for it.
  STEP0_RC=0
  STEP0_ARGS=(--issue "$ISSUE" --attempts "$ATTEMPTS")
  STEP0_HINT=""
  # A dry pick asks no model: it reads the saved answer of an earlier run (ASK-3829).
  [ "$APPLY" = "1" ] && STEP0_ARGS+=(--apply --ask "$TARGET_REPO" --ref "origin/$DEFAULT_BRANCH")
  # A WIP REWORK ROW HAS NO "text" KEY (the WIP feed rewrites "ready", above):
  # its ticket was checked when first picked, so step 0 is skipped with a quiet
  # line. The loud NOT CHECKED line stays for a checker that could not run
  # (PR #910 round 1, minor 4).
  STEP0_TEXT_KEY="$(printf '%s' "$PICKED" | python3 -c 'import json,sys
print(next(("text" in i for i in json.load(sys.stdin).get("ready", []) if i.get("id") == sys.argv[1]), False))' "$ISSUE" 2>/dev/null)"
  if [ "$STEP0_TEXT_KEY" = "False" ]; then
    say "step 0 $ISSUE: skipped, a rework row (its ticket was checked when it was first picked)"
  else
  STEP0_OUT="$(printf '%s' "$PICKED" | python3 -c 'import json,sys
print(next((i.get("text") or "" for i in json.load(sys.stdin).get("ready", []) if i.get("id") == sys.argv[1]), ""))' "$ISSUE" 2>/dev/null \
    | python3 "$SCRIPT_DIR/ticket_step0.py" "${STEP0_ARGS[@]}" 2>>"$LOG")" || STEP0_RC=$?
  STEP0_LINE="$(printf '%s' "$STEP0_OUT" | python3 -c 'import json,sys;print(json.load(sys.stdin)["line"])' 2>/dev/null)"
  STEP0_HINT="$(printf '%s' "$STEP0_OUT" | python3 -c 'import json,sys;print(json.load(sys.stdin).get("hint",""))' 2>/dev/null)"
  say "${STEP0_LINE:-step 0 $ISSUE: NOT CHECKED (ticket_step0.py exited $STEP0_RC with no line); the ticket proceeds unchecked}"
  fi
  if [ "$STEP0_RC" = "3" ] || [ "$STEP0_RC" = "4" ]; then
    if [ "$STEP0_RC" = "4" ]; then
      say "skip $ISSUE: held at step 0 by base_red.py, not built; no attempt charged and no label written (its line above names the red test), nothing canceled"
    else
      say "skip $ISSUE: stopped at step 0, already built; labelled step0:already-built with the file named (its line above says whether the label landed), nothing canceled"
    fi
    continue
  fi

  FINISH_LIST="$(printf '%s' "$PICKED" | python3 -c 'import json
import sys
rows = json.load(sys.stdin).get("ready", [])
print(next((i.get("finish_list") for i in rows if i.get("id") == sys.argv[1]), None))' "$ISSUE" 2>/dev/null)"
  # Only in the real run: the dispatcher starts what the dry run offers, so a dry skip would strand it.
  if [ "$APPLY" = "1" ] && [ "$FINISH_LIST" = "False" ]; then
    say "skip $ISSUE: it does not say when its work is finished; linear-dor-drafter.py writes the list"
    hand_to_drafter "$ISSUE" "the ticket does not say when its work is finished" "it does not say when the work is finished." "Next: linear-dor-drafter.py writes the Outcome line, now or in its 03:00 run."
    continue
  fi

  # THE ONE QUESTION, ASKED BEFORE THE DRY LINE (ASK-7814): kipi-dispatch.sh takes
  # the first `[dry] would work` it reads, and the severity gate below runs only on
  # --apply. A ticket whose next step is another actor's is skipped with that actor
  # named, in dry and apply runs alike. See next_actor.
  NEXT_ACTOR="$(next_actor "$ISSUE")"
  say "next actor $ISSUE: ${NEXT_ACTOR%%|*} -- ${NEXT_ACTOR#*|}"
  case "${NEXT_ACTOR%%|*}" in
    worker|worker-resume|worker-red|reviewer|handoff|cut) ;;
    *) say "skip $ISSUE: the next step is ${NEXT_ACTOR%%|*}'s, not a worker build: ${NEXT_ACTOR#*|}"
       continue ;;
  esac

  if [ "$APPLY" = "0" ]; then
    # kipi-dispatch.sh greps `[dry] would work ASK-<n>` to choose the next
    # issue; the reason rides AFTER that shape, never inside it.
    say "[dry] would work $ISSUE (attempt $((N+1))/$MAX_ATTEMPTS)${PICK_WHY:+ -- $PICK_WHY}"
    # THE MODEL THE RUN WOULD GET (ASK-4013), on its own line for the same reason
    # as the priority line below. The same read the real run makes, so a dry run
    # shows the routing table's answer before any session is spent on it.
    say "[dry] model $ISSUE $(python3 "$SCRIPT_DIR/model_route.py" pick --job worker --issue "$ISSUE" --repo "$TARGET_SLUG" --tree "$TARGET_REPO" 2>>"$LOG")"
    # THE DISPATCHER URGENT SLOT ASKS WHAT THIS PICK IS WORTH (ASK-3996, D25).
    # Its own line, never a suffix on the one above: kipi-dispatch.sh greps that
    # shape, and a second reader of the pick rules there would drift from ready().
    # Linear priority: 1 Urgent, 2 High, 3 Medium, 4 Low, 0 or none No priority.
    # An expired park reports 0: it sorts after all live work, so it must not win
    # the once-a-day Urgent slot ahead of a live Urgent ticket (PR #663 round 1).
    if [ "${KIPI_PICK_PRIORITY:-0}" = "1" ]; then
      say "[dry] pick priority $ISSUE $(printf '%s' "$PICKED" | python3 -c 'import json,sys
p = [0 if i.get("expired_park") else i.get("priority") for i in json.load(sys.stdin).get("ready", []) if i.get("id") == sys.argv[1]]
print(p[0] if p and p[0] is not None else 0)' "$ISSUE" 2>/dev/null || echo 0)"
    fi
    DONE=$((DONE+1)); continue
  fi

  RUN_STARTED=0; RUN_PR=""; FINISH_PR=""; RUN_HEAD_BEFORE=""; RUN_HEAD_AFTER=""
  RUN_RECORD_ID=""; RUN_KIND=rework
  FINISH_RC=0
  FINISH_BRANCH="$(python3 "$SCRIPT_DIR/cap_states.py" finish-branch --issue "$ISSUE" --slug "$TARGET_SLUG" 2>>"$LOG")" \
    || FINISH_RC=$?
  if [ "$FINISH_RC" != "0" ] && [ "$FINISH_RC" != "4" ]; then
    say "$ISSUE: the ladder finish row could not be read (cap_states.py exit $FINISH_RC); no run on a finish branch this tick"
    continue
  fi
  [ "$FINISH_RC" = "0" ] || FINISH_BRANCH=""
  BRANCH="sana/$(echo "$ISSUE" | tr 'A-Z' 'a-z')"
  if [ -n "$FINISH_BRANCH" ]; then
    BRANCH="$FINISH_BRANCH"
    # A usage pause holds a finish exactly as it holds the Claude link of the
    # Bedrock chain: no attempt, no build, the ticket waits.
    if [ -f "$TARGET_REPO/.kipi-no-dispatch" ] || [ -f "$SKEL/.kipi-no-dispatch" ]; then
      say "$ISSUE: finish waits on .kipi-no-dispatch; no attempt charged"
      continue
    fi
  fi

  # SEVERITY FLOOR GATE (deterministic, before any side effect). Only REQUEST
  # CHANGES or BLOCK starts another rework round: an approved PR waits on the
  # founder, and an unreviewed PR has no spec to rework against. The gate runs
  # BEFORE the claim and the Linear progress note on purpose -- a "Picked up"
  # note on a permanent Linear object followed by an immediate skip is a false
  # alarm, and false alarms train the reader to ignore the real notes.
  # shellcheck disable=SC2086  # unquoted on purpose: empty must expand to nothing
  EXISTING_PR="$(gh pr list $KIPI_GH_REPO_ARGS --head "$BRANCH" --json number -q '.[0].number' 2>/dev/null)"
  RUN_HEAD_BEFORE=""
  [ -z "$EXISTING_PR" ] || RUN_HEAD_BEFORE="$(pr_head_sha "$EXISTING_PR")"
  # ASK-4617: the part this run builds. An open PR's rework block below replaces it.
  PART_NOTE="$(printf '%s' "$PICKED" | python3 -c 'import json, sys
print(next((i.get("part_note") or "" for i in json.load(sys.stdin).get("ready", [])
            if i.get("id") == sys.argv[1]), ""))
' "$ISSUE" 2>/dev/null)"
  REWORK="$PART_NOTE"; ROAD_REFUSED=""; PUSH_OUT=""; PUSH_WHY=""; PUSH_KIND=""
  # The ticket report reads a planned cut from these words in the PR title.
  PART_TAG="$(sed -n 's/^Write "\(part [0-9]* of [0-9]*\)" in the PR title\.$/\1/p' <<<"$PART_NOTE")"
  CONFLICT_ROUND=""; CONFLICT_HELD=""; NO_BUILDER=""; CONFLICT_PRINT=""
  DRIFT_ROUND=""
  RED_ROUND=""
  BUILT_SIZE=""
  if [ -n "$EXISTING_PR" ]; then
    if [ "$APPLY" = 1 ] && ! wait_last_verdict "$EXISTING_PR"; then last_verdict_held "$EXISTING_PR"; continue; fi
    PR_VERDICT="$(verdict_or_old_text "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$EXISTING_PR")" "$EXISTING_PR")"
    # MERGEABILITY IS HALF THE GATE (ASK-212). Read once, through the shared lib,
    # so the worker and the driver cannot drift on what "still merges" means.
    MERGE_STATE="$(pr_merge_state "$EXISTING_PR")"
    # The streak ends the moment the PR merges cleanly again -- see
    # clear_conflict_rounds. Placed before the gate so it runs on every verdict,
    # not just the approving ones: a rework round that also resolves the
    # conflict ended the streak just as much.
    [ "$MERGE_STATE" = "CLEAN" ] && clear_conflict_rounds "$ISSUE"
    # THE VERDICT IS BOUND TO A SHA, NOT A PR NUMBER (ASK-216, armed here by
    # ASK-219, sp-a27722e7). This worker reuses ONE branch and ONE PR across every
    # rework round, so before this call passed a sha, each push landing after an
    # approval inherited that approval silently. The reviewed sha is the one the
    # reviewer pinned into the record; the current head goes through the same
    # shared lib as the merge state so the worker and converge.sh cannot drift on
    # what "the current head" means.
    #
    # APPENDED, NEVER INSERTED: $MERGE_STATE keeps argument 2. Reordering it would
    # silently stop ASK-212's rebase rounds from ever firing again.
    REVIEWED_SHA="$(approved_head_from_record "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$EXISTING_PR")")"
    CURRENT_SHA="$(pr_head_sha "$EXISTING_PR")"
    # WAS THE ONLY REVIEW THE DEGRADED FALLBACK. Read here and said at gate 10,
    # never passed to the gate: ASK-3832 removed gate 50, so a degraded approval
    # is an approval (RULE-2026-11-06-C). Gate 50 used to print a skip line for
    # this state; the gate-10 line below keeps it visible in the run log.
    PR_DEGRADED="$(degraded_from_record "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$EXISTING_PR")")"
    GATE_NOTE="$(rework_gate "$PR_VERDICT" "$MERGE_STATE" "$REVIEWED_SHA" "$CURRENT_SHA")"; GATE=$?
    [ -n "$GATE_NOTE" ] && say "$GATE_NOTE"
    if [ "$GATE" = 40 ] && road_only_closed "$REVIEWED_SHA" "$CURRENT_SHA"; then
      if road_carry "$EXISTING_PR"; then GATE=10
      else say "$ISSUE: PR #$EXISTING_PR changed only its PRD OS order, but the approval did not carry; no build, drift round or attempt"; continue
      fi
    fi
    # THE DRIFT STREAK ENDS ON A STATED NON-DRIFT, and nothing less. Two halves,
    # both of them scars:
    #
    # It sits ABOVE the branches because gates 10 and 20 both `continue`, so a
    # clear placed with the gate-40 block would never run on the one path that
    # matters most -- the review came back, repinned the record, the PR is
    # healthy again. (Observed RED as P5: drift_rounds stayed at 2 through a
    # full heal.)
    #
    # And it requires BOTH shas to have been read, because "the gate did not say
    # 40" is not the same statement as "there is no drift". `pr_head_sha` returns
    # empty on any `gh` failure and the gate then falls toward terminal and
    # returns 10 -- so the bare `!= 40` form treated a head NOBODY COULD READ as
    # proof the drift was over: it reset the streak AND popped `drift_paged`, and
    # one hiccup every other run was enough to make the cap unreachable and the
    # page never fire. clear_conflict_rounds 190 lines up refuses the identical
    # move for the identical reason -- "refilling a budget from a state nobody
    # actually read is how an unresolvable conflict gets infinite rounds"
    # (PR #30 review round 3, major 1; observed RED as P8: 9 runs, 6 rounds, 0
    # pages).
    #
    # This is a readability check on the gate's INPUTS, not a second sha
    # comparison: 40 is still the one reader's own answer to "is this drift?".
    # What it costs, stated: a blind run no longer refills the budget, so a drift
    # that quietly resolved during a blind window can reach the cap one round
    # early. That direction pages ("unreviewed code sits at the head, needs a
    # human") on a run where the gate really did say 40, so the page is true when
    # it fires -- louder, never quieter, which is the only safe way to be wrong
    # about a budget guarding unreviewed code.
    if [ "$GATE" != "40" ] && [ -n "$REVIEWED_SHA" ] && [ -n "$CURRENT_SHA" ]; then
      clear_drift_rounds "$ISSUE"
    fi
    # A red required check is repaired before the close, the arm or a review can skip it again (ASK-3829).
    if [ "${NEXT_ACTOR%%|*}" = "worker-red" ]; then RED_ROUND=1; GATE=10; fi
    if [ "$GATE" = "10" ]; then
      if [ -n "$RED_ROUND" ]; then
        ROAD_REFUSED=$'\n\n## A REQUIRED CHECK IS RED\n'"${NEXT_ACTOR#*|}"$'\nThis is the whole task; no review has a finding to answer here.\nRead the log with `gh pr checks '"$EXISTING_PR"$'` and `gh run view --log-failed`; repair the cause and nothing else.\nWhen the cause is not in this change, change nothing, and write the commands you ran and their real output on the issue and to .sana-already-done in the top folder of your tree. In this round that file closes nothing: it holds the next build until main has moved.'
      else
      # ARM BEFORE THE SKIP (PR #33 review round 3, finding 1 -- major). This
      # branch is the population the issue is named for: approved, clean, pinned
      # to its own head, nothing left to do but merge. And it `continue`d four
      # hundred lines ABOVE the arm at step 5, so it was the one population
      # nothing armed -- while converge.sh paged "auto-merge lands it, no human
      # merge needed" across exactly this state. Arming here does not turn a done
      # PR into a round: no agent, no reviewer, no Linear comment. The skip stays
      # a skip; only the arm is new.
      [ "$PR_DEGRADED" = "1" ] && \
        say "$ISSUE: PR #$EXISTING_PR's only review is the degraded Opus fallback (codex was down). It is an approval and gets the same arm (RULE-2026-11-06-C)"
      # The PR number came from the tree's repo (the lookup above), so the arm
      # must run in that same repo. $TARGET_REPO can be a different checkout.
      if road_close "$EXISTING_PR"; then
      arm_automerge "$EXISTING_PR" "$PR_SCOPE_DIR"
      # AND THE LINE SAYS WHO MERGES IT (round 3, finding 2 -- minor). Round 2
      # fixed this sentence at the closing line and at converge's and left this
      # third site saying "waiting on founder merge". For a PR armed a round ago,
      # nobody is waiting. Three outcomes, three sentences: a hedge covering all
      # of them would make the healthy case -- which is most of them -- unreadable.
      case "$AUTOMERGE" in
        armed)
          say "skip $ISSUE: PR #$EXISTING_PR verdict is '$PR_VERDICT' -- nothing to rework; auto-merge is armed, GitHub merges it once every required check is green" ;;
        unarmed)
          say "skip $ISSUE: PR #$EXISTING_PR verdict is '$PR_VERDICT' -- nothing to rework, but it is NOT armed and will sit green: gh pr merge --auto --squash $EXISTING_PR" ;;
        *)
          say "skip $ISSUE: PR #$EXISTING_PR verdict is '$PR_VERDICT' -- nothing to rework; gh could not read its auto-merge state this run, so check it landed: gh pr merge --auto --squash $EXISTING_PR" ;;
      esac
      continue
      elif [ "$ROAD_RC" != 3 ]; then continue; fi
      ROAD_REFUSED=$'\n\n## THE PRD OS ORDER REFUSED TO CLOSE\nThis goes before the review: repair the code so that the order can close. Refusal: '"$ROAD_WHY"
      [ "$PUSH_KIND" != "build" ] || ROAD_REFUSED="$ROAD_REFUSED"$'\n\n'"$(refusal_rework_note "$PUSH_OUT" push)"
      fi
    fi
    # Below gate 10, and never at it (a refused order comes by here): a second read refused as too big must
    # not close an approved PR.
    if [ "$GATE" != "30" ] && [ "$GATE" != "10" ] && cut_refused_pr "$ISSUE" "$BRANCH" "$EXISTING_PR"; then continue; fi
    if [ "$GATE" = "20" ]; then
      review_unreviewed_pr "$EXISTING_PR" "$ISSUE" || true
      cut_refused_pr "$ISSUE" "$BRANCH" "$EXISTING_PR" || true
      continue
    fi
    if [ "$GATE" = "40" ]; then
      # STALE. The record approves a commit that is no longer the head, so nobody
      # has read the code that is actually there. Dispatch a RE-REVIEW round on
      # its OWN budget: the round ends in a review (step 5 below), and THAT review
      # writes a record pinned to the current head, which is the only thing that
      # clears this. When the reviewer is the thing that is down, nothing clears
      # it -- so the budget below is what stops a dead reviewer at 3am from
      # becoming an unbounded loop of model rounds and undeletable Linear
      # comments with nobody told (PR #30 review round 2, major 2).
      #
      # CONFLICT_ROUND stays empty on purpose even when the PR is also DIRTY. A
      # drift round is a review round, not a rebase round; spending the rebase
      # budget on it would leave a real conflict un-dispatchable later, and the
      # rebase prompt would tell the agent to force-push a diff nobody reviewed.
      DR="$(drift_rounds_for "$ISSUE")"
      if [ "$DR" -ge "$MAX_DRIFT_ROUNDS" ]; then
        say "skip $ISSUE: PR #$EXISTING_PR is '$PR_VERDICT' recorded at $REVIEWED_SHA but the head is $CURRENT_SHA, still never reviewed after $DR/$MAX_DRIFT_ROUNDS drift round(s) -- review-redrive.py re-offers it for review against the live head on a later com.kipi.dispatch tick."
        if page_once "$ISSUE" drift_paged; then
          bash "$NOTIFY" "worker: $ISSUE PR #$EXISTING_PR is approved at $REVIEWED_SHA but its head $CURRENT_SHA is still unreviewed after $MAX_DRIFT_ROUNDS re-review round(s) - unreviewed code sits at the head; review-redrive.py re-offers it against the live head on a later com.kipi.dispatch tick" 2>/dev/null || true
        fi
        [ "$PICK_STATE" = "started" ] && requeue_issue "$ISSUE" cap "PR #$EXISTING_PR head still unreviewed after $DR of $MAX_DRIFT_ROUNDS drift rounds"
        continue
      fi
      # PLANNED, NOT SPENT (same discipline as CONFLICT_ROUND below). Everything
      # between here and the dispatch can still decline the run -- another
      # session's claim, a worktree that cannot be created, a tree that cannot be
      # positioned. Spending the budget here would let two runs skipped by a stale
      # claim burn it having re-reviewed nothing, then page a round count that
      # never happened.
      DRIFT_ROUND=$((DR + 1))
      say "$ISSUE: PR #$EXISTING_PR reads '$PR_VERDICT', but that verdict was recorded at $REVIEWED_SHA and the head is now $CURRENT_SHA -- the code at the head was never reviewed. Dispatching a round so it gets re-reviewed."
    fi
    if [ "$GATE" = "30" ]; then
      # Approved on content, but it no longer merges. Dispatch a REBASE round on
      # its own budget -- and stop dead once that budget is spent, because an
      # unresolvable conflict would otherwise rework forever and write a
      # permanent Linear comment on every round.
      CR="$(conflict_rounds_for "$ISSUE")"
      if [ "$CR" -ge "$MAX_CONFLICT_ROUNDS" ]; then
        say "skip $ISSUE: PR #$EXISTING_PR is '$PR_VERDICT' but $MERGE_STATE after $CR/$MAX_CONFLICT_ROUNDS conflict round(s) -- cap-ladder.py takes this cap at its next run (every 2h) (ASK-3824)."
        # conflict_paged is what cap-ladder.py reads, so the claim stays; the page
        # it used to gate went to nobody and is now one comment naming the ladder.
        if page_once "$ISSUE" conflict_paged; then
          python3 "$SYNC" progress "$ISSUE" \
            "PR #$EXISTING_PR is approved but still $MERGE_STATE after $MAX_CONFLICT_ROUNDS rebase round(s). **Next:** cap-ladder.py (com.kipi.cap-ladder, every 2h) takes this cap: a fresh RCA, then the work continues on a new PR from the same branch." \
            --agent sana >/dev/null 2>&1 || true
        fi
        [ "$PICK_STATE" = "started" ] && requeue_issue "$ISSUE" cap "PR #$EXISTING_PR still $MERGE_STATE after $CR of $MAX_CONFLICT_ROUNDS rebase rounds"
        continue
      fi
      # THE ROUND IS NOT SPENT HERE, only planned (PR #25 review, finding 2).
      # Everything between this line and the dispatch can still decline the run:
      # another session's claim, a worktree that cannot be created, a tree that
      # cannot be positioned on the PR's head. Spending the budget up here meant
      # two runs skipped by a stale claim -- converge.sh's own documented
      # 2026-07-27 scar, a SIGKILL or a sleeping laptop leaving a lock nobody
      # reclaims -- burned the whole budget having dispatched ZERO rebases, then
      # paged the founder a round count that never happened and locked the issue
      # out until someone hand-edited the ledger. The bump and the log line both
      # live at the dispatch site below, where the round actually happens.
      CONFLICT_ROUND=$((CR + 1))
    fi
  fi

  # 1. WORKTREE FIRST, and only then the claim -- in that order, because the
  # claim has to be taken from INSIDE the tree it protects.
  #
  # Scar from this worker's own first live run (ASK-150, 2026-07-26): it branched
  # in place and left the founder's main checkout sitting on sana/ask-150. The
  # claim lock stopped a concurrent AGENT from colliding, but it cannot stop the
  # worker yanking the FOUNDER's working tree out from under them mid-edit --
  # commit 53f2eeb, the scar this whole line of work started from. A worktree
  # makes that collision impossible by construction instead of merely detected.
  TREE="$STATE_DIR/worktrees/$(echo "$ISSUE" | tr 'A-Z' 'a-z')"
  if [ -n "$FINISH_BRANCH" ] && [ "$BRANCH" != "sana/$(echo "$ISSUE" | tr 'A-Z' 'a-z')" ]; then
    # A finish lane has its own worktree, so a tree left on the bare lane never
    # gets re-cut onto (or refuses to leave) a different PR branch.
    TREE="$STATE_DIR/worktrees/$(printf '%s' "$BRANCH" | tr '/' '-')"
  fi
  # WHERE A NEW TREE STARTS DEPENDS ON WHETHER A PR ALREADY EXISTS (PR #25
  # review, finding 1 -- major). `worktree add -B` RESETS the branch to the
  # start point. origin/main is correct for fresh work and destructive for a PR
  # that is already open: the agent gets a tree holding NONE of the PR's
  # commits, and the rebase prompt below then tells it to
  # `git push --force-with-lease`, which deletes the approved diff from the
  # remote branch. The lease does not catch it -- the fetch above just
  # refreshed origin/$BRANCH, so the lease sees no surprise and allows the
  # push. The PR's head is origin/$BRANCH; when there is a PR, that is the
  # only defensible start point.
  BASE="origin/$DEFAULT_BRANCH"
  RESUMED_HEAD=""   # per ticket; already_done_exit reads it
  # A join has no closed PR at its new head, so its subject selects the same resume path.
  CUT_TIP=""
  [ -n "$EXISTING_PR" ] || CUT_TIP="$(git -C "$TARGET_REPO" log -1 --format=%s "origin/$BRANCH" 2>/dev/null)"
  case "$CUT_TIP" in "$CUT_SUBJECT"*) CUT_TIP=1 ;; *) CUT_TIP="" ;; esac
  # RESUME ON THE BRANCH next_actor named (ASK-7814): no open PR, the remote branch
  # at a closed PR's head. Cut from main, the push is rejected. A tree a rejected push
  # left behind is moved onto the branch at step 3 below, its commits saved first.
  if [ -z "$EXISTING_PR" ] && { [ "${NEXT_ACTOR%%|*}" = "worker-resume" ] || [ -n "$CUT_TIP" ]; } \
     && git -C "$TARGET_REPO" rev-parse --verify -q "origin/$BRANCH" >/dev/null 2>&1; then
    BASE="origin/$BRANCH"
    RESUMED_HEAD="$(git -C "$TARGET_REPO" rev-parse "$BASE" 2>/dev/null)"
    if [ -n "$CUT_TIP" ]; then
      say "$ISSUE: no open PR; resuming on origin/$BRANCH (the cut join), so the push is a fast-forward"
    else
      say "$ISSUE: no open PR; resuming on origin/$BRANCH (a closed PR's head), so the push is a fast-forward"
    fi
  fi
  if [ -n "$EXISTING_PR" ]; then
    if git -C "$TARGET_REPO" rev-parse --verify -q "origin/$BRANCH" >/dev/null 2>&1; then
      BASE="origin/$BRANCH"
    else
      # gh named a PR whose head branch is not on the remote (deleted after a
      # merge, pruned by hand). Cutting from main is safe HERE and only here:
      # there is no remote branch left for a force-push to destroy. Said out
      # loud rather than fallen through silently, because an unexplained
      # origin/main is the exact behaviour this block exists to stop -- and
      # refusing instead would stall the issue every cycle with one INFRA line
      # nobody reads.
      say "$ISSUE: PR #$EXISTING_PR is recorded but origin/$BRANCH does not exist; cutting from origin/$DEFAULT_BRANCH (nothing on the remote to overwrite)"
    fi
  fi
  if [ ! -d "$TREE" ]; then
    # DISK FLOOR (ASK-3648). This tree is cut from shell, so the PreToolUse floor
    # never sees it; on 2026-11-08 trees like it took the disk to 0 bytes free.
    # Under the floor no issue gets a tree, so stop the whole run, not just this
    # issue. Nothing was claimed yet (the claim is step 2, inside the tree).
    #
    # IT IS AN ENVIRONMENTAL HALT, AND IT IS MARKED LIKE ONE (PR #656 review,
    # finding 1, major). A bare `break` ended the run with rc 0, no PR and an
    # unmoved counter, which converge.sh reads as "Sana could not open one": it
    # charged an attempt at exit-7 and paged, and three ticks took a healthy issue
    # to TERMINAL. The env_halt flag is what converge reads (converge.sh, the
    # ENV_HALT_MARK branch) to exit 9 with nothing charged and no page, and
    # $ENV_HALT_FILE sends this run to the halt block after the loop and exit 9.
    # Same two markers as step 4a. That block files NO page or note for a disk
    # halt: a free-disk level files nothing anywhere (ASK-7790 ruling), and the
    # shared env-alert claim holds one slot for every condition, so taking it here
    # would silence a usage-limit page for up to a day (PR #656 review round 2,
    # finding 3).
    # kipi-dispatch.sh holds the same floor every heartbeat, runs the worktree
    # reaper, and resumes once space is back. Exit 2 (could not measure)
    # proceeds: `git worktree add` below fails loudly.
    FLOOR_LINE="$(python3 "$SCRIPT_DIR/worktree-disk-floor.py" --check </dev/null 2>>"$LOG")"; FLOOR_RC=$?
    if [ "$FLOOR_RC" -eq 1 ]; then
      say "INFRA: $FLOOR_LINE; no worktree for $ISSUE and no further issue this run (not counted against the issue). kipi-dispatch.sh re-checks the floor every heartbeat."
      python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" env_halt >/dev/null 2>&1 || true
      printf '%s|%s|%s' "$ISSUE" "$DONE" "the disk is under the worktree floor: $FLOOR_LINE" > "$ENV_HALT_FILE" 2>/dev/null || true
      break
    fi
    [ "$FLOOR_RC" -eq 2 ] && say "disk floor: $FLOOR_LINE; proceeding (git worktree add below still fails loudly on a full disk)"
    mkdir -p "$(dirname "$TREE")"
    if ! git -C "$TARGET_REPO" worktree add -q -B "$BRANCH" "$TREE" "$BASE" 2>>"$LOG"; then
      # A finish branch is the PR's own, and git refuses to check one branch out
      # in two worktrees. That is a live tree, not infra: name it, charge nothing
      # and leave it exactly as it is.
      if [ -n "$FINISH_BRANCH" ]; then
        FINISH_HOLDER="$(git -C "$TARGET_REPO" worktree list --porcelain 2>/dev/null | awk -v want="refs/heads/$BRANCH" '
          /^worktree / { path=substr($0,10); next }
          /^branch / && substr($0,8)==want { print path; exit }
        ')"
        if [ -n "$FINISH_HOLDER" ] && [ "$FINISH_HOLDER" != "$TREE" ]; then
          say "$ISSUE: finish branch $BRANCH is already checked out in worktree $FINISH_HOLDER; no attempt charged and that worktree is left alone"
          continue
        fi
      fi
      # A concurrent worker on the SAME issue can create this tree between the
      # test above and this line. That is the collision the claim below exists to
      # adjudicate, not an infra failure -- so fall through and let it, rather
      # than reporting a phantom outage and burning nothing.
      if [ ! -d "$TREE" ]; then
        say "INFRA: could not create worktree for $ISSUE (not counted against the issue)"
        continue
      fi
    fi
  fi

  # 2. CLAIM, from INSIDE $TREE. exit 3 = another session holds THIS tree; that
  # is a skip, not an error.
  #
  # ASK-188: the claim used to run here at step 1, BEFORE the worktree existed,
  # so its cwd was the skeleton. `linear-claim.py::claims_path()` resolves the
  # lock from `git rev-parse --show-toplevel` OF THE CALLER'S CWD, which meant
  # every issue on the board contended for one file at the skeleton root -- one
  # lock, whole repo, total serialization. Measured 2026-07-27: 50+ ready issues
  # behind a queue that could only ever run one. Inside a worktree that same
  # command returns THAT worktree's path, so the lock lands in the tree it
  # actually protects, which is what the function's own docstring says it is for.
  # Two workers on the SAME issue still share one worktree and still collide, so
  # the mutex is unweakened -- that is case 4 of test-linear-worker-parallel.sh.
  #
  # `rc=$?` cannot live under `if ! cmd`: bash sets $? from the NEGATION there, so
  # it read 0 on every failure and the collision branch was unreachable -- a real
  # collision reported as "INFRA: claim failed rc=0". Capture the status directly.
  #
  # --holder-pid IS THIS SCRIPT'S OWN PID (ASK-189). The claiming python3 exits
  # within milliseconds, so its pid means nothing -- but THIS shell lives for the
  # entire run, and until now that fact was simply never written down. With it
  # recorded, a claim left behind by a killed run is reclaimable on read instead
  # of wedging the tree until a human runs `release --holder`. Measured twice
  # 2026-07-27; the kills were SIGKILL, which converge.sh's TERM/INT/HUP trap
  # cannot ever catch.
  #
  # `$$` and not `$BASHPID`: this line runs inside a subshell inside the pipeline
  # subshell of the `while` loop, and `$$` stays the SCRIPT's pid through both
  # (verified). `$BASHPID` would be the innermost subshell, dead on the next line
  # -- and it does not exist at all in the bash 3.2 macOS ships.
  #
  # RESIDUAL, stated rather than papered over: if this shell alone is killed and
  # its backgrounded `claude` child is orphaned, the holder reads dead while work
  # continues. That needs a targeted kill of this pid only; a timeout, a killed
  # process group, a slept laptop or a reboot -- every case actually observed --
  # takes the whole tree down together.
  #
  # STDERR IS KEPT. With `>/dev/null 2>&1` a tree CHANGING HANDS left this log
  # showing a normal `start ASK-xxx` and nothing else, so the one line an
  # operator has while debugging a two-workers-one-tree collision was the one
  # line thrown away -- the fix landing on the detector and not on the report
  # (PR #31 review, finding 2). Only the RECLAIMED line is echoed: an ordinary
  # refusal already gets its own `skip ... claimed by another session` below, and
  # repeating that here would trade a missing signal for a duplicated one.
  CLAIM_ERR="$(mktemp)"
  ( cd "$TREE" && python3 "$CLAIM" claim "$ISSUE" --agent "$AGENT" --session "$SESSION" \
      --holder-pid "$$" ) >/dev/null 2>"$CLAIM_ERR"
  rc=$?
  while IFS= read -r claim_line; do
    case "$claim_line" in RECLAIMED:*) say "$claim_line" ;; esac
  done < "$CLAIM_ERR"
  rm -f "$CLAIM_ERR"
  if [ "$rc" != "0" ]; then
    if [ "$rc" = "3" ]; then say "skip $ISSUE: working tree is claimed by another session"; continue; fi
    say "INFRA: claim failed rc=$rc on $ISSUE (not counted against the issue)"; continue
  fi
  # 3. THE TREE MUST STAND ON THE PR'S HEAD before a round that will push over
  # it. A tree left by an earlier round, or cut by the version of this script
  # that always used origin/main, can be missing every commit the PR is made of
  # -- and the round would then force-push that emptiness over the approved
  # diff. Repositioning happens HERE, after the claim, because it mutates the
  # tree and the claim is what says this session owns it.
  # A worker-resume build is the same case with no open PR: converge.sh keeps a tree
  # whose push was rejected, so without this every later build starts from it again.
  HELD_BY="PR #$EXISTING_PR"
  [ -n "$EXISTING_PR" ] || HELD_BY="origin/$BRANCH (a closed PR's head)"
  [ -z "${CUT_TIP:-}" ] || HELD_BY="origin/$BRANCH (the cut join)"
  if { [ -n "$EXISTING_PR" ] || [ "${NEXT_ACTOR%%|*}" = "worker-resume" ] || [ -n "${CUT_TIP:-}" ] || conflict_open "$TREE" >/dev/null; } \
     && ! tree_holds_pr_head "$TREE" "$BRANCH"; then
    # The note is said only on the branch that just set it: RECUT_NOTE is a global,
    # and a later issue that only repositioned must not print an earlier bundle (PR #1420 r1).
    if position_tree_on_pr_head "$TREE" "$BRANCH"; then
      :
    elif recut_diverged_tree "$TREE" "$BRANCH"; then
      say "$ISSUE: $RECUT_NOTE"
    else
      say "skip $ISSUE: $TREE is missing the commits of $HELD_BY and cannot be moved onto them -- $POSITION_REFUSAL. Refusing a round that would force-push over them. requeue_issue (this file) parks the ticket with this reason; pr-owner.py moves an open PR by its age. Tree: $TREE"
      # The page keeps its words: linear-alert-triage.py closes it by "worktree does not
      # hold PR #<n>". A resume has no PR to key on; its park comment carries the reason.
      if [ -n "$EXISTING_PR" ] && page_once "$ISSUE" tree_paged; then
        bash "$NOTIFY" "worker: $ISSUE worktree does not hold PR #$EXISTING_PR's commits and has local work - $TREE. The ticket is parked with the reason; pr-owner.py moves the PR by its age" 2>/dev/null || true
      fi
      # Release before skipping: a claim held by a run that did nothing wedges
      # this issue for every later run, which is the failure this refusal exists
      # to avoid, one layer out.
      ( cd "$TREE" && python3 "$CLAIM" release "$ISSUE" --agent "$AGENT" --session "$SESSION" ) >/dev/null 2>&1 || true
      requeue_issue "$ISSUE" park "its worktree cannot be moved onto $HELD_BY: $POSITION_REFUSAL"
      continue
    fi
  fi

  # ASK-4617: after a part merged, the kept tree still stands on that part.
  if [ -z "$EXISTING_PR" ] && [ -n "${PART_NOTE:-}" ] \
     && ! start_next_part "$TREE" "$BRANCH" "$ISSUE"; then
    say "skip $ISSUE: the next part cannot start: $PART_WHY"
    ( cd "$TREE" && python3 "$CLAIM" release "$ISSUE" --agent "$AGENT" \
        --session "$SESSION" ) >/dev/null 2>&1 || true
    # converge.sh charges the ticket for a stop without this flag.
    python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" env_halt >/dev/null 2>&1 || true
    mkdir -p "$STATE_DIR/next-part-why" && printf '%s' "the next part cannot start: $PART_WHY" > "$STATE_DIR/next-part-why/$ISSUE" || true
    requeue_issue "$ISSUE" park "the next part cannot start: $PART_WHY"
    continue
  fi

  # Every round, because a kept tree may just have moved onto a pull request
  # that adds a picture.
  _lean_out="$(bash "$SCRIPT_DIR/lean-tree.sh" "$TREE" 2>&1)" || true
  [ -z "$_lean_out" ] || say "$ISSUE: $_lean_out"

  # 3b. THE GUARD SET, decided on the tree the agent will actually run in
  # (ASK-3529). A target that is not an instance carries no .claude/settings.json,
  # so its agent used to run with none of the skeleton's guards. The set comes
  # from the renderer beside this script, so it is the pinned skeleton's, and
  # repo-preflight.sh check 3 approved the same renderer's output.
  #
  # Built here, after the tree is positioned and before anything is spent, so a
  # failure declines the round with the budget intact. FAIL CLOSED: a tree with
  # no settings and no buildable set gets no agent. "Run it unguarded this once"
  # is the hole this exists to close.
  GUARD_JSON="$(python3 "$SCRIPT_DIR/skeleton-guard-settings.py" 2>>"$LOG")" || GUARD_JSON=""
  if [ ! -f "$TREE/.claude/settings.json" ]; then
    if [ -z "$GUARD_JSON" ]; then
      say "INFRA: $ISSUE: $TREE has no .claude/settings.json and the skeleton guard set could not be built; not starting an unguarded agent (not counted against the issue)"
      ( cd "$TREE" && python3 "$CLAIM" release "$ISSUE" --agent "$AGENT" --session "$SESSION" ) >/dev/null 2>&1 || true
      continue
    fi
    say "$ISSUE: $TREE has no .claude/settings.json; the agent runs with the skeleton guard set"
  elif [ -n "$(guard_settings_now)" ]; then
    say "$ISSUE: $TREE lacks skeleton guard hooks its settings predate; the agent gets those hooks through --settings, not the deny rules (ASK-3957, ASK-3979)"
  fi

  ROAD="$(road_mode "$TARGET_SLUG")"; ROAD_KEPT=""; ROAD_HEAD="$(git -C "$TREE" rev-parse HEAD 2>/dev/null)"; ROAD_ANSWER=""; ROAD_ORDER="$ISSUE"
  ROAD_PART="${PART_TAG#part }"; [ -z "$PART_TAG" ] || ROAD_ORDER="$ISSUE-p${ROAD_PART%% *}"
  ROAD_BOX="$STATE_DIR/road/${TARGET_SLUG//\//-}/$ROAD_ORDER"
  PR_STEP="Open a PR. DO NOT MERGE. DO NOT close the issue - closeout runs through /issue-verify and /issue-closeout.
   OPEN IT BEFORE YOUR TURN ENDS. Never finish on \"I'll open the PR once X finishes\" -- your turn
   ends there and the PR never exists, so the review never runs and the work is stranded (observed
   on ASK-184). If a check is still running, open the PR FIRST and post the result as a comment."
  PR_WHEN="open the PR (or push to
the existing one) right after the first green commit"
  if [ "$ROAD" != off ]; then
    PR_WHEN="push right after the
first green commit (step 6 says who opens the PR)"
    PR_STEP="Do NOT open a PR. DO NOT MERGE. DO NOT close the issue. Commit your work before your turn ends: the worker pushes it, runs the order's checks and opens the PR after you exit."
    mkdir -p "$ROAD_BOX" >>"$LOG" 2>&1 || true
    if ! road_open; then
      say "skip $ISSUE: the road did not open, no build and no attempt: ${ROAD_ANSWER:-no answer}"
      ( cd "$TREE" && python3 "$CLAIM" release "$ISSUE" --agent "$AGENT" --session "$SESSION" ) >/dev/null 2>&1 || true
      continue
    fi
  fi
  ROAD_REPAIR=""; ROAD_HELD=""; ROAD_ASKED=""
  # Every round on an open PR, whatever sent it: a conflict round was left out, its answers went out of date, and the
  # approved PR never closed (ASK-3829). prepush-approved-head.py asks the same where the tree holds the order's state.
  if [ "$ROAD" = on ] && [ -n "$EXISTING_PR" ]; then
    ROAD_REPAIR=1
    # Only a refusal of the live head can be read. After a held repair the ledger kept in $ROAD_BOX has the findings.
    if [ -z "${ROAD_REFUSED:-}$CONFLICT_ROUND$DRIFT_ROUND" ] \
       && [ "$(approved_head_from_record "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$EXISTING_PR")")" = "$(pr_head_sha "$EXISTING_PR")" ]; then
      road_call findings --pr "$EXISTING_PR" --repo "$TARGET_SLUG"
    else road_call findings; fi
    case "$ROAD_RC" in
      0) ;;
      3) ROAD_ASKED="$(road_findings_note)" ;;
      *) say "skip $ISSUE: the review of PR #$EXISTING_PR could not be read into the order, no build and no attempt: $ROAD_ANSWER"
         python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" env_halt >/dev/null 2>&1 || true
         requeue_issue "$ISSUE" park "road findings: ${ROAD_WHY:-no valid answer}"
         ( cd "$TREE" && python3 "$CLAIM" release "$ISSUE" --agent "$AGENT" --session "$SESSION" ) >/dev/null 2>&1 || true
         continue ;;
    esac
  fi

  # 4. SPEND THE CONFLICT ROUND, at the dispatch and nowhere earlier. Every
  # decline above this line left the budget intact (PR #25 review, finding 2),
  # so the counter and the log line below both describe rounds that really ran.
  if [ -n "$CONFLICT_ROUND" ]; then
    say "$ISSUE: PR #$EXISTING_PR is '$PR_VERDICT' but $MERGE_STATE -- dispatching rebase round $CONFLICT_ROUND/$MAX_CONFLICT_ROUNDS"
    conflict_start || { CONFLICT_HELD="origin/$DEFAULT_BRANCH could not be taken in"; say "WARN: $ISSUE: could not take origin/$DEFAULT_BRANCH into $TREE (see $LOG)"; }
    ROAD_HEAD="$(git -C "$TREE" rev-parse -q --verify "origin/$BRANCH" || printf '%s' "$ROAD_HEAD")"
    CONFLICT_PATHS="$(git -C "$TREE" status --porcelain | awk '/^(DD|AU|UD|UA|DU|AA|UU) /')"
  fi
  if [ -n "$DRIFT_ROUND" ]; then
    bump_drift_round "$ISSUE"
    say "$ISSUE: PR #$EXISTING_PR is '$PR_VERDICT' at $REVIEWED_SHA but the head is $CURRENT_SHA -- dispatching re-review round $DRIFT_ROUND/$MAX_DRIFT_ROUNDS"
  fi
  say "start $ISSUE on $BRANCH in $TREE (attempt $((N+1))/$MAX_ATTEMPTS)${PICK_WHY:+ -- $PICK_WHY}"
  # ONE PICKUP NOTE PER ATTEMPT THAT RUNS, not one per tick of an outage (PR #421
  # round 6, major). The note goes out BEFORE the runner is reached, so while the
  # account is dead every tick picked the same issue up and posted another
  # identical "Attempt 1 of 3". The attempt charge used to cap that at three;
  # with the outage no longer charged it was unbounded. A halt marks the issue
  # (below, at 4a) and the note already on it stays true, because the attempt it
  # names never ran. The mark is cleared the moment the runner answers.
  if [ "$(python3 "$LEDGER" "$ATTEMPTS" get "$ISSUE" halted_pickup_noted "" 2>/dev/null)" = "True" ]; then
    say "$ISSUE: the pickup note from the outage-halted run still stands (attempt $((N+1)) never ran); not posting it again"
  else
    python3 "$SYNC" progress "$ISSUE" \
      "Picked up by the autonomous worker. Branch \`$BRANCH\`. Attempt $((N+1)) of $MAX_ATTEMPTS." \
      --agent "$AGENT" >/dev/null 2>&1 || true
  fi

  # REWORK: if a PR already exists for this branch, the worker is not starting
  # fresh -- it is answering a review. Without this the prompt would say "do the
  # DoR" to an agent whose work is already written and already criticised, and it
  # would plausibly start over. The review is the spec for this pass.
  # EXISTING_PR was discovered above, before the claim; reaching this line means
  # the severity-floor gate already ruled the verdict REQUEST CHANGES or BLOCK,
  # or ruled it approved-but-unmergeable (gate 30, the conflict branch below).
  #
  # A CONFLICT ROUND IS NOT A REVIEW ROUND, so it does not get the review prompt.
  # The review APPROVED this diff -- handing the agent "the review is the spec,
  # answer every finding" against a review with no findings is how ASK-208's
  # rounds 1 and 2 both did code polish while the conflict went untouched. The
  # spec for this pass is the conflict and nothing else.
  if [ -n "$CONFLICT_ROUND" ]; then
    REWORK="

## THIS IS A CONFLICT ROUND. THE CONFLICT IS THE ONLY TASK.

PR #$EXISTING_PR on this branch was already REVIEWED AND APPROVED ('$PR_VERDICT').
The worker has already merged origin/$DEFAULT_BRANCH into this tree and left the conflict in the files.
This is round $CONFLICT_ROUND of $MAX_CONFLICT_ROUNDS. The conflicting paths and their states are: ${CONFLICT_PATHS:-}

UU or AA: settle every <<<<<<< ======= >>>>>>> block, keeping BOTH intents: yours and whatever landed on $DEFAULT_BRANCH.
The file .sana-conflict-open in the tree's top folder, when it is there, lists the files git cannot mark: one side deleted it, or it is binary.
Keep, change or remove each one on purpose, then delete its line. A line that stays means not settled. Edit files only: no merge, rebase, commit or push.
The worker commits and pushes after you exit, and refuses while a mark or a line is left. Run the tests this PR already ships.

DO NOT redesign, refactor, polish, or 'improve' the approved diff. DO NOT re-open
the design. Any change beyond what resolving the conflict requires costs the PR
its approval and starts the review over.

If the conflict needs a real decision (the two sides changed the same behaviour on purpose), leave the marks or the line in, say so on the issue via progress, and STOP:
  bash $SKEL/kipi linear progress $ISSUE \"<the conflict and the decision it needs>\" --agent sana

Do not open a second PR."
  elif [ -n "$DRIFT_ROUND" ]; then
    # A DRIFT ROUND IS NOT A REVIEW ROUND EITHER, and for the same reason the
    # rebase round is not: the stored review APPROVED, so it carries no findings
    # to answer. Handing it the rework prompt below said "the review is the spec,
    # for EACH finding either fix it or reply why it is not a defect" against a
    # review with no findings -- ASK-208's failure shape exactly, and the most
    # common producer of this drift is a HUMAN (a founder push, GitHub's "Update
    # branch" button), so that prompt sent an agent to invent work on top of
    # someone else's commit and push it to the same branch (PR #30 review, major
    # 1).
    #
    # What actually clears the drift is step 5's review, not this round's edits.
    # So the honest instruction is: read the unreviewed commits, change NOTHING
    # unless they are broken, and let the review run. Doing nothing is a correct
    # outcome here and is stated as one -- otherwise an agent handed a round with
    # no task will manufacture one.
    REWORK="

## THIS IS A RE-REVIEW ROUND. THE CODE AT THE HEAD HAS NEVER BEEN REVIEWED.

PR #$EXISTING_PR on this branch carries a stored verdict of '$PR_VERDICT', but that
verdict was recorded against commit $REVIEWED_SHA. The head of the branch is now
$CURRENT_SHA. Whatever landed in between has never been read by any reviewer.

This is round $DRIFT_ROUND of $MAX_DRIFT_ROUNDS; at the cap the worker stops and pages a human.

THERE ARE NO FINDINGS TO ANSWER. The stored review approved. Do not read it as a
spec, do not re-open the design, and do not restart the task.

The re-review at the end of this round is what clears the drift, not your edits.
So:

  git log --oneline $REVIEWED_SHA..$CURRENT_SHA     # what nobody has reviewed
  git diff $REVIEWED_SHA..$CURRENT_SHA

  1. If those commits are coherent and complete, CHANGE NOTHING. Say so via
     progress and stop. That is a correct and expected outcome for this round --
     the review runs next either way. Inventing work here is the failure mode.
  2. Only if they are actually broken -- a partial push, a botched merge, a WIP
     commit, tests that no longer pass -- fix exactly that, and nothing else.
     Run this PR's tests before you push.

Another writer may have pushed those commits (a founder push, GitHub's 'Update
branch'). Treat them as work you did not write and must not silently rewrite.

Push to the SAME branch $BRANCH. Do not open a second PR."
  elif [ -n "$EXISTING_PR" ]; then
    REWORK="

## THIS IS A REWORK, NOT A FRESH START

PR #$EXISTING_PR already exists for this branch and has been reviewed by CODEX
(gpt-5.6-sol) acting as a senior staff engineer at Meta. It is a DIFFERENT LAB'S
MODEL, not another instance of you -- so when it reports something you are sure is
fine, the default assumption is that it saw something you structurally cannot,
because you and the code share one mental model and it does not.

Read the review before touching anything. It is in two places:

  gh pr view $EXISTING_PR --comments
  python3 $SKEL/q-system/.q-system/scripts/linear-sync.py comments $ISSUE

THE REVIEW IS THE SPEC FOR THIS PASS. Do not restart the task and do not
re-litigate the design. For EACH finding, either:
  - fix it, and add a test that FAILS without the fix (observed red, then green), or
  - answer it with the file:line that already handles it.
A finding names one place. Before you fix it, look for the same fault everywhere with one
git grep for its shape, and fix or answer each place in this same pass.

A minor is fixed only when a review round remains. With no round left, reject it on
the PR with the reason; it is never queued, never a ticket, never a spillover row.
The next review reads only your delta, and zero findings is its normal outcome:
do not add work to give it something to read (ASK-6627, founder 2026-12-10).

## REPLY ON THE LINEAR ISSUE, NOT ONLY THE PR

The review conversation lives on $ISSUE, because that is the one surface both you
and the reviewer read (and the founder reads it too). When you have worked the
findings, post ONE reply there:

  python3 $SKEL/q-system/.q-system/scripts/linear-sync.py progress $ISSUE \\
    \"<one line per finding: fixed + the test that now covers it, or answered + the file:line>\" \\
    --agent sana --evidence \"<the command you ran and its real output>\"

One reply per rework pass, not one per finding: the issue is permanent and a
comment per finding turns one review into ten objects nobody can read.

Findings you disagree with are answered, never silently ignored -- a finding that
gets no response reads as a finding nobody read. \"I ran X and got Y\" is an answer;
\"should be fine\" is not.

IF NO FINDING HOLDS and you change nothing, write that evidence (each finding, the
command you ran, its real output) to $TREE/.sana-already-done and stop. In a rework
round at the review cap the worker records it as a dispute of this review, and
cap-ladder.py runs the test in .sana-dispute.json when there is one, else Opus with
tools judges the evidence once; no rung is spent. Ending with no diff and no file
spends a run and changes nothing.

To dispute a finding with a test on its own input, also write
$TREE/.sana-dispute.json with this shape (test_files is optional):

  {\"claims\": [{\"finding\": \"<the exact FINDINGS line>\",
               \"test\": \"<shell command that drives the finding's own input>\",
               \"test_files\": {\"<repo relative path>\": \"<content>\"},
               \"break\": {\"file\": \"<repo relative path>\",
                         \"anchor\": \"<text that occurs once>\",
                         \"replacement\": \"<text>\"}}]}

The test must be green on this head and red after the break. cap-ladder.py runs
both in a throwaway worktree: green then red strikes the false finding and gives
the review round back. Red without the break leaves the finding open. A test that
stays green with the break, or cannot run, is judged once by Opus with tools.
Keep every path repo relative, never under .git or .claude, and put the exact
FINDINGS line in finding. Do not commit .sana-dispute.json.

The reviewer's own bar applies to your fixes too: a fix with no test that could
have caught the bug is not a fix, it is a patch. Re-read what the reviewer said it
tried and could NOT break, and do not regress those.

## CHECK THE LAYER ABOVE YOUR FIX

Treat this as the likely failure mode of a rework round, not a hypothetical. One
earlier PR (ASK-113) hit it on both of its review rounds:

  round 1: the detector had no update path      -> the fix added one
  round 2: the update path rewrote a CLOSED issue and never reopened it,
           so the detector went permanently dark after the issue was closed, the
           right thing -- WORSE than before the fix
  round 2 also: 'the fix landed on the detector and not on the report'

A local fix that is correct in isolation can create a worse failure one layer out.
Before you call a finding fixed, walk the value you changed to its CONSUMERS and
ask what each now does with it:

- who READS the thing I just started writing? what if it is in a state I did not
  consider (closed, empty, stale, concurrent)?
- does the REPORT (Slack line, counts, dry-run output) still tell the truth after
  this change, or does it now claim something that is not happening?
- is there a SECOND code path doing the same job that I did not touch? Two readers
  of the same input with different semantics is a defect even when each is
  individually defensible.
- what does Sana's alert triage SEE when this fires at 3am, and is that signal or noise?

If a fix makes any downstream thing quieter, say so explicitly on the PR and
justify it. Silence bought by a fix is the most expensive kind.

Push to the SAME branch $BRANCH. Do not open a second PR."
  fi

    # ONE TEXT FOR EVERY RUNNER (ASK-3829): the prompt below and CODEX_PROMPT both take it. The long
    # form is whole_first_block in sana-startup.json, which no fleet run reads. PR #1921 built a wait
    # beside three scripts that owned the step already.
  WHOLE_FIRST="LOOK AT THE WHOLE BEFORE YOU BUILD (RULE-2026-12-29-WHOLE-FIRST):
  - Find the script that already owns this step. Search origin/$DEFAULT_BRANCH twice (git -C $TREE grep): with the words of the state, then with other words. Open what you find and extend that owner. New code only when no script can take the step, with the reason.
  - An owner outside the DoR's Files: refuse and name it, never build a second one beside it.
  - One step, one owner: name what your change replaces, and remove it.
  - Test the hardest real case first (refused twice, two writers, a process killed in the middle), easy made-up ones last.
  - When a review or a test names a fault, look for the same fault everywhere and answer each place.
  - Second break of the same kind: stop repairing. Refuse with the shared cause and two ways forward, each with its size.
  - Write both searches, what you found and what you removed in your progress note, or in your last message if you may not post one."
  PROMPT="You are Sana, the kipi Systems Engineer, working Linear issue $ISSUE.${ROAD_REFUSED:-}$REWORK${ROAD_ASKED:-}

You are in a DEDICATED GIT WORKTREE at $TREE, already on branch $BRANCH off origin/$DEFAULT_BRANCH.
Work here. Never \`cd\` to $TARGET_REPO and never switch this branch -- the founder may be using that checkout.

TIME LIMIT. This run is killed after $TIMEOUT_SECONDS seconds of wall clock, counted from launch.
At the kill, the worker makes a WIP commit only when there are uncommitted edits, and pushes $BRANCH.
With no PR open it opens none for that WIP; the next attempt resumes from $BRANCH. With a PR already
open, the WIP lands on it and is reviewed as it stands. If a commit hook refuses the WIP commit, the
edits stay uncommitted and your earlier commits get a PR as if no WIP was tried. With nothing
uncommitted, nothing is saved.
So: commit each finished step as you go, keep every commit one you would ship, ${PR_WHEN:-}, and do not start a command or a background task
that will outlast the time left. Time spent waiting on background work after your turn ends still counts.

$WHOLE_FIRST

1. Read the issue: \`python3 $SYNC progress $ISSUE\` is for REPORTING; to read it use the Linear MCP or
   \`gh\`-style inspection. The issue carries a Definition of Ready: Outcome, Files, Check, Blast radius, Not doing.
2. Work ONLY what the DoR scopes. The 'Not doing' line is binding.
   Keep a new PR under 300 changed lines, tests counted. If the DoR (with parts: only this run's part) cannot be done in that, refuse it with
   file (a) of step 7 and name the parts in it, each working alone, one line per part in build order:
   \`- [ ] Part 1: <outcome; its files; its check>\`. The drafter writes them into the DoR under
   **Parts:**, never under 'Not doing'.
   A PR over that gets no review, in any round, old or new: it is cut into parts.
3. Follow this repo's discipline: reproducer first and observed RED before green, then the real command output.
   A change of page look, content, data or notes alone needs no reproducer and no test.
4. Commit on branch $BRANCH with the issue id $ISSUE in the message (the commit-msg gate requires it).
5. Post progress with: bash $SKEL/kipi linear progress $ISSUE \"<what happened>\" --agent sana --evidence \"<command and its real output>\"
6. ${PR_STEP:-}
7. If you cannot finish, REFUSE IN A FILE, not only in prose. TWO different files, and
   picking the right one decides who acts next, so do not guess (and a third, c, when
   the right answer is not a repo change at all):

   a) THE SPEC IS WRONG (unbounded, contradictory, names files that do not exist,
      or the step's owner is outside its Files, a second break shows another cause,
      no achievable outcome). The environment is fine; the issue is not workable as written:
        printf '%s' \"<why it cannot be executed as written, and what a workable DoR would scope>\" > $TREE/.sana-needs-scope
      This routes to linear-dor-drafter.py to be re-scoped.

   b) THE SPEC IS FINE, THE RUNNER IS NOT EQUIPPED (a refused harness permission, a
      missing binary, an expired credential, a tool this session does not have):
        printf '%s' \"<the exact capability missing, what refused it, and what it unblocks>\" > $TREE/.sana-blocked-capability
      This does NOT go to the drafter. Re-scoping a correct spec burns a pass and
      returns the same blocked issue. It routes to whoever owns the config.

      ALSO WRITE A PROBE if the capability is one a plain process can test. This is
      what lets the block expire on its own instead of waiting for a human to notice:
        printf '%s' \"bin:<name>\"   > $TREE/.sana-blocked-capability.probe   # a binary on PATH
        printf '%s' \"env:<VAR>\"    > $TREE/.sana-blocked-capability.probe   # a credential in the environment
        printf '%s' \"path:</abs/path>\" > $TREE/.sana-blocked-capability.probe  # a file or dir that must exist
        printf '%s' \"write:</abs/dir>\" > $TREE/.sana-blocked-capability.probe  # a directory that must be writable
      Those four kinds are the whole allowlist; anything else is refused and the block
      has no probe: it never un-parks on a pass and takes a route at day 14. Write NO probe when nothing a plain process runs could
      tell the difference -- a Claude Code harness guard is the standing example, since
      a probe run outside the harness would pass and un-park an issue still blocked.
      A wrong probe is worse than no probe: it un-parks the issue, spends a dispatch,
      and blocks again.

   c) THE RIGHT ANSWER IS NOT A REPO CHANGE. Any one of these:
        - recon proved what the issue asks for is already true;
        - you made it true with a step outside the repo (a job run or kickstart, a
          live check, a state read) and that step's output shows it now holds;
        - no change is the right answer (the premise is false, or the DoR names a
          won't-fix exit that applies) and you can show why.
      EXCEPT a learned-lesson ticket (its title ends \"[learned-lesson:<hex>]\"): it
      never ends in .sana-already-done; the worker refuses that file for it. Its one
      ending is a small PR the reviewer judges: a build (the check plus the change,
      held_by on the lesson file), a held record (held_by naming the test that
      already enforces it, with a one-line break that makes that test fail shown
      in the PR body), or a refusal record (prose_accepted: <date> <reason> on the
      lesson file, naming the ruling it conflicts with or why no check can hold it).
      Write the evidence (what you ran or read, its real output, and which of the
      three it is) and STOP. No commit, no PR, and never invent a diff (a doc, an
      RCA) only so a PR can exist:
        printf '%s' \"<commands run and their real output>\" > $TREE/.sana-already-done
      For each line under \"The work is finished when\" add \"Line N: <what the run showed>\".
      The worker posts it on the issue and moves the issue to Done; this is not a
      failed attempt. If you also leave a diff, the diff wins and the file is ignored.
      Ending with no diff and NO file is the one wrong ending: the worker cannot tell
      it from giving up, so it charges an attempt and dispatches the issue again.

   Choosing (a) when it is really (b) is the costly mistake: it throws away a good
   spec and hides the real constraint. Ask yourself: would a perfectly written DoR
   still fail here? If yes, it is (b).

   Then post the same reasoning via progress and STOP. Do not improvise a different task.
   NEVER route around a refused permission by another route (writing the file through
   Bash, disabling the gate). A gate that is inconvenient is a gate doing its job.
   The file is what makes the refusal stick: a refusal written ONLY as a comment is invisible to the
   loop, and the issue returns as the top pick on the next run.
   Refusing is a correct outcome and is not counted as a failed attempt. Refuse when the DoR is
   genuinely unexecutable, not when it is merely hard.

Three git lessons (ASK-6069):
  - Run git as: git -C $TREE <cmd>. A failed cd falls back to another session's cwd without an error.
  - Before you say a change is shipped, read the branch: git -C $TREE status and git -C $TREE diff --stat origin/$DEFAULT_BRANCH. Staging explicit paths drops edited files silently.
  - A fix on an unmerged branch protects no other worktree. Before you tell anyone to rely on a fix, check git -C $TREE log origin/$DEFAULT_BRANCH -1 -- <path>.

Anything real you find and are not fixing: capture it, never just mention it:
  python3 $SKEL/plugins/prd-os/scripts/prd_runner.py spillover add --source $ISSUE --severity <medium|high|major|blocker> --desc \"...\" (a minor is fixed now or rejected, never queued)"

  [ -z "$STEP0_HINT" ] || PROMPT="$PROMPT"$'\n\n'"$STEP0_HINT"
  if [ -n "$FINISH_BRANCH" ]; then
    PROMPT="$PROMPT

## FINISH THIS PR
You are finishing PR #$EXISTING_PR on its own branch $BRANCH. Same ticket, same branch, same PR: never open a new ticket or a new PR.
1. Read the last review file for this PR under $REVIEWS_DIR, then run \`gh pr checks $EXISTING_PR $KIPI_GH_REPO_ARGS\`.
2. Fix every true finding. Answer every false one with evidence on the ticket: the command you ran and what it printed.
3. Land the PR. If the whole diff is not ready, cut it to the part that is ready and say on the ticket exactly what you cut.
4. Leave the branch on the PR. The ladder's next rung is decide. The scheduled run takes it once finish ran on this PR and a counted review read the head; a hand run needs --rung decide."
  fi

  # CLEAR BEFORE DISPATCH, so presence AFTER the run means exactly one thing:
  # THIS run wrote it (Codex round 2 on PR #141, major).
  #
  # The sentinel protocol always assumed that and never established it. The
  # consumption below deletes the file, but only on a run that REACHES it -- a
  # SIGKILL, a timeout, a slept laptop or a reboot in the window between the
  # agent writing the sentinel and the worker reading it leaves the file in a
  # worktree that is reused across runs by design. The next issue dispatched
  # into that tree is then blocked by a refusal about a different issue, and its
  # Linear comment carries the other issue's reason text.
  #
  # UNTIL NOW AN ACCIDENT COVERED HALF OF IT: a leftover sentinel was untracked,
  # so `git status --porcelain` read the tree dirty and position_tree_on_pr_head
  # declined the round. Gitignoring the sentinels (the fix one round earlier on
  # this same branch) makes them invisible to `status`, so the tree reads clean
  # and the round proceeds. That is why the fix is here and not a restored
  # dirty-tree wedge: the wedge only ever stalled the issue, and it depended on
  # a side effect of the sentinels being un-ignored, which is the property that
  # let one get committed in the first place.
  #
  # `.codex-blocked-capability` already had exactly this clear immediately
  # before the Codex dispatch. This is the same move at the Sana dispatch, so
  # both runners establish the freshness their own readers assume.
  rm -f "${RUNNER_DISPATCH_CLEARED[@]/#/$TREE/}"
  # A PRIVATE CAPTURE, not a byte slice of the shared log (Codex round 3, major).
  # The classifier has to read exactly THIS dispatch's output: a fixed tail of
  # $LOG would let a PREVIOUS dispatch's limit line halt a healthy run, and an
  # offset slice of $LOG lets a CONCURRENT worker's line land inside this one --
  # which hides a real outage, because is_environmental requires every non-blank
  # line to be the machine's. `tee -a` keeps the shared log streaming live for a
  # human tailing it; the classifier reads the file nobody else writes.
  # `set -o pipefail` inside the `bash -c`: shell options do not cross into a new
  # bash, so without it run_bounded would score tee's exit status, not claude's.
  ENV_FAIL=""
  : > "$RUN_OUT_FILE" 2>/dev/null || true
  # $FLEET_CLAUDE at the call, not a top-of-file export a later source could undo
  # (ASK-4311, inverting ASK-2176's subscription-only rule for fleet work). The
  # helper it points at is the only reader of the key; nothing here ever holds one.
  # $2 is the guard set (step 3b), or empty, in which case ${2:+...} adds no
  # argument at all. Positional, never spliced into this string: the JSON holds
  # quotes and globs that would break the quoting here.
  # $3 is the model the routing table gives this issue's class (ASK-4013): before
  # it, this run named no model and took whatever ANTHROPIC_MODEL its parent
  # exported. Empty only when the read itself fails; then no --model, as before.
  if [ -n "$FINISH_BRANCH" ]; then
    # A finish runs on the Claude seat with tools, never Ergo or Codex.
    WORK_MODEL="$(KIPI_ROUTE_SEAT=claude python3 "$SCRIPT_DIR/model_route.py" pick --job worker --issue "$ISSUE" --repo "$TARGET_SLUG" --tree "$TARGET_REPO" 2>>"$LOG")"
  else
    WORK_MODEL="$(python3 "$SCRIPT_DIR/model_route.py" pick --job worker --issue "$ISSUE" --repo "$TARGET_SLUG" --tree "$TARGET_REPO" 2>>"$LOG")"
  fi
  # The ladder's runner change (rung 2) picks the launch; the claude launch keeps
  # its literal shape and its guard set, so test-worker-guard-settings.sh's
  # census still sees it. Codex takes no --settings or --model; it runs in its own
  # workspace-write sandbox, the shape the second-runner path already uses.
  # claude_seat_run: this ticket on the Claude seat. The routed arm below and the last
  # link of the Bedrock chain both call it (ASK-7844).
  claude_seat_run() {
    # --session-id (ASK-4649/4675): the worker has to know WHICH transcript this run
    # wrote, or token cost per run cannot be read. A fresh uuid per launch, never one
    # per issue: claude refuses a session id it has already used, and a rework or
    # retry is a new launch. The read is the SHELL's, after the run, because a guard
    # blocks agent-run programs from reading under ~/.claude.
    RUN_SID="$(python3 -c 'import uuid;print(uuid.uuid4())' 2>/dev/null)"
    # KIPI_DISPATCHED_ISSUE (ASK-5967): focus_gate.py refused every worker's own `gh pr create`,
    # because fleet tickets are on no critical list. With it plus KIPI_AGENT the gate passes this
    # one ticket only. Pinned by tests/test_worker_dispatched_issue_env.py.
    run_bounded "$TIMEOUT_SECONDS" bash -c "set -o pipefail; cd '$TREE' && KIPI_AGENT='$AGENT' KIPI_DISPATCHED_ISSUE='$ISSUE' $FLEET_CLAUDE -p \"\$1\" \${4:+--session-id \"\$4\"} \${3:+--model \"\$3\"} \${2:+--settings \"\$2\"} \${5:+--strict-mcp-config --mcp-config \"\$5\"} </dev/null 2>&1 | tee -a '$LOG' > '$RUN_OUT_FILE'" _ "$PROMPT" "$(lean_settings_now)" "$WORK_MODEL" "$RUN_SID" "$(lean_mcp_config_now)"
    local prc=$?
    RUN_TOKENS_SID="$RUN_SID"
    record_startup "$RUN_SID" "$ISSUE"
    return $prc
  }
  primary_run() {
    BEDROCK_ASKED=""
    SECOND_RUNNER_ASKED=""
    SECOND_RUNNER_LAST_ANSWER=""; SECOND_RUNNER_LAST_RC=0
    SEAT_DOWN=""
    RUN_SID=""; RUN_TOKENS_ISSUE="$ISSUE"; RUN_TOKENS_REPO="$TARGET_SLUG"; RUN_TOKENS_SID=""
    if [ -n "$CONFLICT_ROUND" ] && [ -z "$ANSWERING" ] && ! conflict_open "$TREE" >/dev/null; then
      say "$ISSUE: no conflict with origin/$DEFAULT_BRANCH waits in the files, so no build"
      : > "$RUN_OUT_FILE"; unset RUN_ELAPSED; RUN_TIMED_OUT=0; NO_BUILDER=1
      return 0
    fi
    # A finish runs on the Claude seat with tools. This guard is before both the
    # Bedrock and Codex arms, so no later line can re-pick another runner for it.
    if [ -n "$FINISH_BRANCH" ]; then
      claude_seat_run; return $?
    fi
    if [ "$(ladder_runner_for "$ISSUE")" != "codex" ] && [ "${WORK_MODEL#bedrock:}" != "$WORK_MODEL" ]; then
      # THE BUILD SEAT IS KIMI ON BEDROCK, THEN ERGO (RULE-2026-12-19-ROUTE, ASK-7393). Through
      # fleet-run.sh, never `claude -p`. Shaped like the Codex arm below: the runner
      # only edits, the worker commits, and the push/PR block further down opens the
      # PR. The OpenCode safety bridge (ASK-7392) refuses git push, merge and .claude/
      # writes inside the run, so this order is the only one that works. Bedrock down
      # prints `bedrock is unreachable` (exit 75), which is_environmental reads as a
      # hold below: no attempt charged. The Opus link at the end of this arm is said in the log.
      say "$ISSUE: building on $WORK_MODEL through fleet-run.sh"
      run_bounded "$TIMEOUT_SECONDS" bash -c "set -o pipefail; cd '$TREE' && KIPI_AGENT='$AGENT' KIPI_DISPATCHED_ISSUE='$ISSUE' bash '$SCRIPT_DIR/fleet-run.sh' build --model \"\$2\" --dir '$TREE' -- \"\$1\" </dev/null 2>&1 | tee -a '$LOG' > '$RUN_OUT_FILE'" _ "$PROMPT$(door_build_note)" "$WORK_MODEL"
      local brc=$? commit_rc=0 built="Ergo" BUILT_NAME=""
      # fleet-run.sh names the link that actually ran, so a Kimi build is not
      # recorded in git as Ergo's, and the second runner does not ask it again.
      record_bedrock_run "$WORK_MODEL" "$RUN_OUT_FILE" "$brc"
      built="$BUILT_NAME"
      [ "${RUN_TIMED_OUT:-0}" = "1" ] || [ "$brc" = "75" ] \
        || commit_runner_edits "$TREE" "$ISSUE" "$built build edits, committed by the worker" || commit_rc=$?
      # ONE REWORK PASS ON A REFUSED COMMIT (ASK-7806). The pre-commit checks run
      # after the builder has exited, so it never saw why: 33 runs in 7 days were
      # charged on a pytest or verify refusal, and the next dispatch rebuilt blind.
      # One pass, not a loop: a second refusal is charged as before, with both
      # reasons in the ledger. Only after a build that exited 0; a failed build
      # keeps its own failure path.
      if [ "$commit_rc" = "2" ] && [ "$brc" = "0" ]; then
        local first_why="$COMMIT_REFUSED_WHY"
        say "$ISSUE: $first_why; one rework pass with the refusal output, same tree (ASK-7806)"
        run_bounded "$TIMEOUT_SECONDS" bash -c "set -o pipefail; cd '$TREE' && KIPI_AGENT='$AGENT' KIPI_DISPATCHED_ISSUE='$ISSUE' bash '$SCRIPT_DIR/fleet-run.sh' build --model \"\$2\" --dir '$TREE' -- \"\$1\" </dev/null 2>&1 | tee -a '$LOG' > '$RUN_OUT_FILE'" _ "$PROMPT$(door_build_note)

$(refusal_rework_note "$COMMIT_REFUSED_OUT")" "$WORK_MODEL"
        brc=$?
        record_bedrock_run "$WORK_MODEL" "$RUN_OUT_FILE" "$brc"
        built="$BUILT_NAME"
        COMMIT_REFUSED_WHY=""
        if [ "${RUN_TIMED_OUT:-0}" != "1" ] && [ "$brc" != "75" ]; then
          commit_runner_edits "$TREE" "$ISSUE" "$built build edits after one rework pass on a refused commit, committed by the worker" || true
        fi
        if [ -n "$COMMIT_REFUSED_WHY" ]; then
          COMMIT_REFUSED_WHY="$first_why, then after one rework pass $COMMIT_REFUSED_WHY"
        fi
      fi
      # EVERY BEDROCK LINK REFUSED: THE CHAIN'S LAST LINK IS THE CLAUDE SEAT (founder
      # 2026-12-21, ASK-7844). fleet-run.sh already walked Kimi and Ergo and logged each
      # fall. A pause file means the dispatcher let this run in under the pacer's usage
      # pause because the route starts off Claude, so the Claude link would spend the plan
      # that pause guards; the hold stands (PR #1345 review, major). Not after a refused
      # commit: that tree holds edits nothing recorded, and Claude would build on them.
      if [ "$brc" = "75" ] && [ "$commit_rc" != "2" ] && [ "${RUN_TIMED_OUT:-0}" != "1" ] \
         && python3 "$SCRIPT_DIR/model_route.py" fallback --job worker 2>>"$LOG" | grep -qx 'claude:seat'; then
        if [ -f "$TARGET_REPO/.kipi-no-dispatch" ] || [ -f "$SKEL/.kipi-no-dispatch" ]; then
          say "$ISSUE: every Bedrock link refused and a usage pause is set; held, not built on the Claude seat"
        else
          WORK_MODEL="$(KIPI_ROUTE_SEAT=claude python3 "$SCRIPT_DIR/model_route.py" pick --job worker --issue "$ISSUE" --repo "$TARGET_SLUG" --tree "$TARGET_REPO" 2>>"$LOG")"
          say "$ISSUE: every Bedrock link refused (fleet-run.log has each reason); building on the Claude seat ($WORK_MODEL)"
          claude_seat_run; return $?
        fi
      fi
      return $brc
    elif [ "$(ladder_runner_for "$ISSUE")" = "codex" ]; then
      say "$ISSUE: cap-ladder rung 2 asked for a different runner, so the second runner works this attempt (${SECOND_RUNNER_CHAIN% })"
      # `wip`: not committed on a timeout, because the WIP commit after primary_run owns
      # that tree, so the run is counted as a timeout and gets no PR (PR #912 round 1).
      second_seat_run "$PROMPT$(codex_runner_note "$ISSUE")" "(cap-ladder rung 2)" wip; return $?
    else
      claude_seat_run; return $?
    fi
  }
  # Per issue: a refusal on the previous ticket must not name this one's stop.
  COMMIT_REFUSED_WHY=""; COMMIT_REFUSED_OUT=""; COMMIT_REFUSED_FINAL=""; REFUSED_EDITS_REF=""; PUSH_OUT=""; PUSH_WHY=""; PUSH_KIND=""
  PUSH_NOTE=""; PUSH_TOLD=""
  if [ -z "$CONFLICT_ROUND" ] && hook_refuses_waiting_commit; then
    PUSH_TOLD="$PUSH_WHY"
    PUSH_NOTE=$'\n\n'"$(refusal_rework_note "$PUSH_OUT" push)"
    PROMPT="$PROMPT$PUSH_NOTE"
    say "$ISSUE: the first build is told what refused the last push: $PUSH_WHY"
  fi
  PUSH_OUT=""; PUSH_WHY=""; PUSH_KIND=""
  RUN_RECORD_ID="$(python3 -c 'import uuid;print(uuid.uuid4())' 2>/dev/null)"
  [ -n "$RUN_RECORD_ID" ] || RUN_RECORD_ID="run-$$-$(date +%s)"
  RUN_STARTED=1
  ANSWERING=""; primary_run; PRIMARY_RC=$?
  # ONE MORE TRY FOR AN ANSWER THAT WAS LEFT OUT, not a loop. Not after a run that stopped for another reason.
  # `accepted` needs a committed repair. The Claude seat commits, and Kimi in its copy (bedrock_review.py); every other builder first answers here.
  if [ -n "$ROAD_REPAIR" ] && [ "$PRIMARY_RC" = 0 ] && [ "${RUN_TIMED_OUT:-0}" != 1 ] && [ -z "$COMMIT_REFUSED_WHY$SEAT_DOWN" ] \
     && [ -z "$(ls "${RUNNER_DISPATCH_CLEARED[@]/#/$TREE/}" 2>/dev/null)" ] && ! is_environmental "$(cat "$RUN_OUT_FILE" 2>/dev/null)"; then
    BUILD_PROMPT="${PROMPT/"$ROAD_ASKED"/}"; ANSWER_TRIES="answer the review, one more try"; [ -z "$RUN_TOKENS_SID" ] || ANSWER_TRIES="one more try"
    settle_conflict "$PRIMARY_RC" || ANSWER_TRIES=""   # an answer needs the solved conflict as a commit
    # A builder that wrote why it stops is not asked again: on PR 1915 the same box refused the same command once more. The next builder is, below.
    while [ -n "$ANSWER_TRIES" ] && [ -z "$(ls "${RUNNER_DISPATCH_CLEARED[@]/#/$TREE/}" 2>/dev/null)" ]; do
      road_answers; [ "$ROAD_RC" = 3 ] && [ "$PRIMARY_RC" = 0 ] || break
      say "$ISSUE: ${ANSWER_TRIES%%,*}, a finding has no answer: $ROAD_WHY"
      PROMPT="$BUILD_PROMPT"$'\n\nYOUR EDITS ARE COMMITTED. ONLY ANSWERS ARE MISSING.'"$(road_findings_note)"
      flush_run_tokens "$EXISTING_PR"; ANSWERING=1; primary_run; PRIMARY_RC=$?
      case "$ANSWER_TRIES" in *", "*) ANSWER_TRIES="${ANSWER_TRIES#*, }" ;; *) ANSWER_TRIES="" ;; esac
    done
  fi
  # THE HOOKS OF THE PUSH ARE ASKED WHILE THE BUILDER CAN STILL ANSWER, once (ASK-3829). A dry run calls every
  # pre-push hook and pushes nothing. Asked only at step 5, the same change was built 3 times and never told.
  if [ "$PRIMARY_RC" = 0 ] && [ "${RUN_TIMED_OUT:-0}" != 1 ] && [ -z "$COMMIT_REFUSED_WHY$SEAT_DOWN" ] \
     && [ -z "$(ls "${RUNNER_DISPATCH_CLEARED[@]/#/$TREE/}" 2>/dev/null)" ] && ! is_environmental "$(cat "$RUN_OUT_FILE" 2>/dev/null)"; then
    if { [ -z "$CONFLICT_ROUND" ] || settle_conflict "$PRIMARY_RC"; } \
       && hook_refuses_waiting_commit && [ "$PUSH_WHY" != "$PUSH_TOLD" ]; then
      say "$ISSUE: $PUSH_WHY; one rework pass with what it said (ASK-3829)"
      PROMPT="${PROMPT/"$PUSH_NOTE"/}"
      PUSH_NOTE=$'\n\n'"$(refusal_rework_note "$PUSH_OUT" push)"
      PROMPT="$PROMPT$PUSH_NOTE"
      # The conflict is settled above; with CONFLICT_ROUND set primary_run finds none open and builds nothing.
      HELD_ROUND="$CONFLICT_ROUND"; CONFLICT_ROUND=""; flush_run_tokens "$EXISTING_PR"; primary_run; PRIMARY_RC=$?
      CONFLICT_ROUND="$HELD_ROUND"
    fi
    PUSH_WHY=""; PUSH_KIND=""   # only the real push gives this run its reason
  fi
  # A refused commit is final only after the one rework pass above. A WIP commit
  # refused by the wall clock below is deliberately not cleaned: its edits are
  # the next attempt's starting point.
  [ -n "$COMMIT_REFUSED_WHY" ] && COMMIT_REFUSED_FINAL=1
  # THE WALL CLOCK SAVES THE TREE, AND EVERY RUN SAYS HOW LONG IT TOOK (ASK-5847).
  # One greppable line per run is the data that decides 30 vs 90 minutes later:
  #   grep 'run-duration' ~/.config/kipi/linear-worker.log
  # edits_last_10m > 0 on a timeout means the run was still producing when killed.
  RUN_WIP=""
  EDITS10="$(edits_in_last_10m "$TREE")"
  RUN_OUTCOME="ok"; [ "$PRIMARY_RC" = "0" ] || RUN_OUTCOME="fail rc=$PRIMARY_RC"
  if [ "${RUN_TIMED_OUT:-0}" = "1" ]; then
    commit_runner_edits "$TREE" "$ISSUE" "WIP: the worker's ${TIMEOUT_SECONDS}s wall clock ended this run; partial tree saved so the next attempt resumes"
    case $? in
      0) RUN_WIP=1; RUN_OUTCOME="timeout, WIP committed" ;;
      2)
        RUN_OUTCOME="timeout, WIP commit refused, edits left in the tree"
        emit_private_refusal "$(printf '%s run-duration %s secs=%s limit=%s edits_last_10m=%s session=%s outcome=%s' \
          "$(TS)" "$ISSUE" "${RUN_ELAPSED:-?}" "${TIMEOUT_SECONDS}s" "${EDITS10:-?}" \
          "${RUN_SID:-none}" "$RUN_OUTCOME")"
        ;;
      *) RUN_OUTCOME="timeout, nothing uncommitted to save" ;;
    esac
  fi
  say "run-duration $ISSUE secs=${RUN_ELAPSED:-?} limit=${TIMEOUT_SECONDS}s edits_last_10m=${EDITS10:-?} session=${RUN_SID:-none} outcome=$RUN_OUTCOME"
  # Rung 2 found no runner that answers. Before the failure path below, which charged 52
  # such runs to their tickets, and before 4a, which would halt the whole queue for a
  # chain only this ticket asked for (ASK-3817).
  if [ -n "$SEAT_DOWN" ]; then
    second_seats_down "$ISSUE"
    ( cd "$TREE" && python3 "$CLAIM" release "$ISSUE" --agent "$AGENT" --session "$SESSION" ) >/dev/null 2>&1 || true
    DONE=$((DONE+1)); flush_run_tokens ""; continue
  fi
  if [ "$PRIMARY_RC" = "0" ]; then
    AGENT_OUT="$(cat "$RUN_OUT_FILE" 2>/dev/null)"
    # THE OBSERVED SHAPE EXITS 0 (ASK-873). On 2026-08-15 every `claude -p` on
    # the machine printed the weekly-limit line and exited SUCCESSFULLY, so the
    # rc!=0 branch below never ran and the run reached the no-PR bump at step 5
    # as an ordinary silent agent. Classifying only on failure would leave the
    # exact measured outage unhandled.
    if is_environmental "$AGENT_OUT"; then
      # ON A SUCCESSFUL EXIT THE BYTES ARE THE AGENT'S (ASK-3981). An issue body
      # can steer what a successful agent prints, so a one-line answer shaped like
      # a limit line would carry its tail into the Slack page and the Linear halt
      # note. Only the closed-vocabulary marker leaves the Mac; this log keeps the
      # whole line. A failed exit (below) is the CLI speaking and keeps its line.
      say "$ISSUE: runner refusal read on a successful exit: $(environmental_reason "$AGENT_OUT")"
      ENV_FAIL="$(environmental_marker "$AGENT_OUT") (the rest of the line is in the worker log, not copied here)"
    else
      [ -n "$NO_BUILDER" ] || : > "$RUNNER_OK_FILE" 2>/dev/null || true
      python3 "$LEDGER" "$ATTEMPTS" clear-flag "$ISSUE" halted_pickup_noted >/dev/null 2>&1 || true
      [ -n "$CONFLICT_ROUND" ] || say "ok $ISSUE"
      # Not on a capability refusal: it says so itself below, and with every second runner
      # down this line was the only thing said, once per pass (PR #1550 second seat).
      [ -f "$TREE/.sana-blocked-capability" ] \
        || [ -n "$CONFLICT_ROUND" ] \
        || python3 "$SYNC" progress "$ISSUE" "Worker run completed. See the branch/PR for the diff." \
             --agent "$AGENT" >/dev/null 2>&1 || true
    fi
  else
    rc=$PRIMARY_RC
    AGENT_OUT="$(cat "$RUN_OUT_FILE" 2>/dev/null)"
    if is_environmental "$AGENT_OUT"; then
      # NOT bump_attempt. An exhausted account is a property of the machine,
      # identical for every issue the loop has not reached yet; charging it to
      # THIS issue spends a real task's retry budget on an environment problem,
      # and the attempts ledger makes that permanent. Measured 2026-08-15: 11
      # healthy issues driven to TERMINAL in six hours, four charges each, no
      # branch, no commit, no diff -- the agent never spoke because the account
      # could not answer.
      # The marker here too (PR #644 round 1): a run killed at the timeout exits
      # non-zero with whatever the agent printed, so a failed exit is not proof the
      # line is the CLI's. Slack and Linear get the marker; this log keeps the line.
      say "$ISSUE: runner refusal read on a failed exit (rc=$rc): $(environmental_reason "$AGENT_OUT")"
      ENV_FAIL="$(environmental_marker "$AGENT_OUT") (the rest of the line is in the worker log, not copied here)"
    elif SHAPE_KEY="$(fault_shape_key "claude run failed rc=$rc${COMMIT_REFUSED_WHY:+; $COMMIT_REFUSED_WHY}")" \
         && fault_shape_seen "$STATE_DIR" "$ISSUE" "$SHAPE_KEY"; then
      # A fault no marker names yet, on its third ticket inside the hour (ASK-7806,
      # env-failure-lib.sh). The 4a halt below holds it: no charge, one page.
      say "$ISSUE: $SHAPE_KEY on $ENV_SHAPE_TICKETS different tickets inside ${ENV_SHAPE_WINDOW_S}s; held as the machine's, not charged"
      ENV_FAIL="the same no-PR fault ($SHAPE_KEY) on $ENV_SHAPE_TICKETS different tickets inside an hour"
    else
    # The runner answered and the failure is the issue's: the machine is up.
    : > "$RUNNER_OK_FILE" 2>/dev/null || true
    python3 "$LEDGER" "$ATTEMPTS" clear-flag "$ISSUE" halted_pickup_noted >/dev/null 2>&1 || true
    bump_attempt "$ISSUE" "claude run failed rc=$rc${COMMIT_REFUSED_WHY:+; $COMMIT_REFUSED_WHY}"
    N2="$(attempts_for "$ISSUE")"
    say "fail $ISSUE rc=$rc ($N2/$MAX_ATTEMPTS)"
    python3 "$SYNC" progress "$ISSUE" \
      "Worker run FAILED (attempt $N2 of $MAX_ATTEMPTS, rc=$rc). Log: ~/.config/kipi/linear-worker.log" \
      --agent "$AGENT" >/dev/null 2>&1 || true
    if [ "$N2" -ge "$MAX_ATTEMPTS" ]; then
      say "$ISSUE: stuck after $MAX_ATTEMPTS attempts; cap-ladder.py takes this cap at its next run (every 2h) (ASK-3824)"
      requeue_issue "$ISSUE" cap "claude run failed rc=$rc, attempt $N2 of $MAX_ATTEMPTS"
    else
      requeue_issue "$ISSUE" fail "claude run failed rc=$rc, attempt $N2 of $MAX_ATTEMPTS"
    fi
    fi
  fi

  # 4a. HALT, DO NOT MARCH ON (ASK-873). Every issue after this one would meet
  # the identical dead runner, so continuing spends ~31 minutes per issue to
  # learn a fact already known and charges each of them for it. The loop stops
  # here; the ONE alert is fired after the loop, where the number of unattempted
  # issues is finally knowable.
  if [ -n "$ENV_FAIL" ]; then
    say "$ISSUE: NOT ATTEMPTED -- the runner itself is unavailable ($ENV_FAIL). No attempt charged; halting the run."
    # A DURABLE MARKER, read by converge.sh, for the same reason refused_no_pr is
    # one: converge runs the worker and then charges its OWN attempt at exit-7
    # when the counter did not move. It cannot tell this halt from an interrupted
    # worker -- both leave the counter untouched and no PR -- so without the flag
    # the fix holds inside the worker and leaks straight back in from the driver.
    python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" env_halt >/dev/null 2>&1 || true
    # Its own flag, not env_halt: converge.sh clears env_halt before every run
    # it drives, so it cannot also mean "this issue's pickup note is posted".
    python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" halted_pickup_noted >/dev/null 2>&1 || true
    # NO LINEAR COMMENT HERE (PR #421 round 1, major). It used to be posted on
    # every halted run while the page was deduped, so one outage wrote one
    # comment per tick on the same issue: the measured Aug 15-18 outage is ~288
    # runs. The comment now rides with the page, after the loop, under the same
    # once-per-outage claim.
    ( cd "$TREE" && python3 "$CLAIM" release "$ISSUE" --agent "$AGENT" --session "$SESSION" ) >/dev/null 2>&1 || true
    # ISSUE|DONE: which issue the halt landed on, and how much budget had been
    # spent before it. Both are needed to state the unattempted count honestly --
    # the queue behind it is bounded by --limit, so "every ready issue after this
    # one" would overstate a number a human then cannot reconcile against the log.
    printf '%s|%s|%s' "$ISSUE" "$DONE" "$ENV_FAIL" > "$ENV_HALT_FILE" 2>/dev/null || true
    RUN_RESULT="env-halt"
    flush_run_tokens ""
    RUN_PR="${EXISTING_PR:-}"; FINISH_PR="${EXISTING_PR:-}"
    RUN_HEAD_AFTER="${RUN_HEAD_BEFORE:-}"
    if [ -n "$FINISH_BRANCH" ]; then RUN_KIND=finish; else RUN_KIND=rework; fi
    RECORD_ENV_FAIL="$ENV_FAIL"
    write_run_records
    break
  fi

  # 4b. A REFUSAL IS A DECISION, NOT A FAILURE (ASK-275).
  #
  # Sana already had the judgment and used it correctly on ASK-148 and ASK-149.
  # What she had no way to do was ACT on it. The only lever available was
  # relabelling to owner:assaf -- the founder queue -- so a spec that needed
  # re-scoping became a founder decision. The founder does not do implementation,
  # so that lever was the wrong one and the issue simply came back.
  #
  # A FILE, not a grep of the run log. The agent writes one path; this reads it.
  # Parsing prose out of stdout for the word BLOCKED would make the loop depend on
  # the model phrasing its refusal a particular way, which is exactly the
  # prompt-only enforcement this repo bans. Presence of a file is deterministic.
  #
  # It does NOT bump_attempt: the attempt counter measures runs that failed to
  # produce, and a reasoned refusal produced the correct answer. Counting it would
  # spend a real budget on being right, and after three would mark the issue STUCK
  # and page a human -- routing to the founder by the back door.
  # TWO CLASSES, NOT ONE (ASK-275, corrected 2026-07-30 after first live contact).
  #
  # The first build of this had a single sentinel. On its first real run Sana used
  # it to escape ASK-140 and wrote, in her own words, "blocked on a harness
  # permission, NOT on scope" -- and the worker labelled it needs-scope anyway,
  # which routes the issue to linear-dor-drafter.py to be RE-SCOPED. The spec was
  # already correct. Re-scoping it would rewrite a good DoR and hand the loop the
  # same blocked issue again, having burned a drafter pass to learn nothing.
  #
  # self-healing-retry.md rule 5 already draws this line: environmental-trigger is
  # not latent-defect, and retrying logic cannot fix an environment. One channel
  # for both was my error, and the loop surfaced it in one run.
  #
  #   .sana-needs-scope        the SPEC is wrong    -> needs-scope        -> DoR drafter
  #   .sana-blocked-capability the RUNNER lacks a   -> blocked:capability -> capability grant
  #                            capability; spec ok
  #
  # Both leave the ready pool. They differ in who acts next and what they do, and
  # collapsing them loses exactly the information that decides which.
  # RESET PER ISSUE. $REFUSED gates two decisions further down (the no-PR attempt
  # bump and the budget spend), and this loop reuses every variable across
  # iterations -- a value that survived would make the issue AFTER a refusal
  # inherit its exemptions.
  SENTINEL=""; REFUSE_LABEL=""; REFUSE_KIND=""; REFUSED=""; STANDIN_WHY=""; LABEL_LOST=""; CUT_FAILED=""
  # THE THIRD OUTCOME FILE: .sana-already-done (ASK-7448). Recon proved the
  # outcome already holds. Without it, ASK-7377 ran 5 times on 2026-12-19, each
  # "verified, no diff" run was a failed attempt, and run 5 invented an RCA doc
  # (PR #1292) so a PR could exist. Read and CONSUMED here, for the reasons the
  # refusal sentinels below are consumed (stale file next run, dirty reused tree).
  # It is only a claim at this point: the no-PR branch at step 5 acts on it, and
  # only when the run left no diff. A refusal file beats it: a run that says both
  # "blocked" and "done" is not done.
  # A RUNNER-SENTINEL IS A REGULAR FILE WITH ONE LINK, NEVER A LINK (ASK-8117).
  # `-f` follows a symlink and `head` follows it too, so a runner could point any
  # sentinel at a worker-readable file and have its contents posted to a
  # permanent Linear comment; .sana-already-done would also move the ticket to
  # Done. A hard link is the same read through a second name: `ln secret
  # .sana-already-done` has no `-L` to catch, and link(2) needs no read
  # permission on the target. Remove either link before the read below, and
  # require st_nlink == 1 for the read itself. `-f` still rejects directories,
  # FIFOs and devices, and the target itself is never opened.
  #
  # FAIL CLOSED (review round 2): an unlink can fail. The old code ignored its
  # status and then read the surviving link. The read conditions below therefore
  # also require a single-link regular file, so a sentinel that could not be
  # removed is not read.
  sentinel_link_kind() { # <path> -> prints "symlink" or "hard link", rc 0 only for a link
    if [ -L "$1" ]; then printf 'symlink'; return 0; fi
    if [ -f "$1" ] && [ -n "$(find "$1" -links +1 -print 2>/dev/null)" ]; then
      printf 'hard link'; return 0
    fi
    return 1
  }
  sentinel_is_plain() {
    [ -f "$1" ] && [ ! -L "$1" ] || return 1
    [ -n "$(find "$1" -links 1 -print 2>/dev/null)" ]
  }
  for _sentinel in .sana-already-done .sana-needs-scope .sana-blocked-capability; do
    if _kind="$(sentinel_link_kind "$TREE/$_sentinel")"; then
      if rm -f "$TREE/$_sentinel" 2>/dev/null \
         && [ ! -e "$TREE/$_sentinel" ] && [ ! -L "$TREE/$_sentinel" ]; then
        say "$ISSUE: $_sentinel ignored, it is a $_kind; consumed without reading"
      else
        say "$ISSUE: $_sentinel ignored, it is a $_kind that could not be removed; not read"
      fi
    fi
  done
  unset _sentinel _kind
  ALREADY_DONE_WHY=""
  if sentinel_is_plain "$TREE/.sana-already-done"; then
    # Whitespace-only counts as empty. NO PLACEHOLDER: a claim with no evidence is
    # not a verification, so it is consumed, said, and the run takes the ordinary
    # no-PR path (PR #1293 review r1: a placeholder string closed an issue on nothing).
    ALREADY_DONE_WHY="$(head -c 6000 "$TREE/.sana-already-done" 2>/dev/null)"
    rm -f "$TREE/.sana-already-done"
    if [ -z "$(printf '%s' "$ALREADY_DONE_WHY" | tr -d '[:space:]')" ]; then
      say "$ISSUE: .sana-already-done ignored, it holds no evidence; counted as a normal no-PR run"
      ALREADY_DONE_WHY=""
    fi
    if sentinel_is_plain "$TREE/.sana-blocked-capability" || sentinel_is_plain "$TREE/.sana-needs-scope"; then
      say "$ISSUE: .sana-already-done ignored, the run also wrote a refusal file and the refusal wins"
      ALREADY_DONE_WHY=""
    fi
  fi
  DISPUTED=""
  if [ -z "$RED_ROUND" ] && [ -n "$ALREADY_DONE_WHY" ] && [ -n "$EXISTING_PR" ] && DISPUTED="$(dispute_why "$ISSUE" "$EXISTING_PR" "$TREE" "$ALREADY_DONE_WHY")"; then
    say "$ISSUE: $DISPUTED"
    ALREADY_DONE_WHY=""
  else
    DISPUTED=""
  fi
  # A link that survived the unlink above is not a refusal. Reading it would
  # follow it, so only a single-link regular file selects the refusal path.
  if sentinel_is_plain "$TREE/.sana-blocked-capability"; then
    SENTINEL="$TREE/.sana-blocked-capability"; REFUSE_LABEL="blocked:capability"; REFUSE_KIND="capability"
  elif sentinel_is_plain "$TREE/.sana-needs-scope"; then
    SENTINEL="$TREE/.sana-needs-scope"; REFUSE_LABEL="needs-scope"; REFUSE_KIND="scope"
  fi
  # Capability is checked FIRST: a run that wrote both is telling us the spec is
  # fine and the environment is not, and the environment is the blocking fact.
  if [ -n "$SENTINEL" ]; then
    SCOPE_WHY="$(head -c 1500 "$SENTINEL" 2>/dev/null)"
    [ -n "$SCOPE_WHY" ] || SCOPE_WHY="the run refused the DoR but recorded no reason"
    # CONSUMED, NOT KEPT. Two failures if it survives the run, and the worktree
    # is reused across runs so both are certain rather than theoretical:
    #   1. after the DoR is re-scoped, the next run reads the STALE file and
    #      refuses again -- an issue that can never be un-refused.
    #   2. an untracked file makes the tree dirty, and the position guard above
    #      refuses to reposition a dirty tree, wedging this issue permanently.
    # The durable record is the label plus the Linear comment, not this file.
    # THE PROBE THAT MAKES THE PARK EXPIRABLE (ASK-288).
    #
    # Read BEFORE the sentinels are consumed, because it lives beside them and
    # is deleted with them. A capability block with no probe cannot un-park on a
    # pass: capability_block_expiry.py has nothing to re-test, so it reports the
    # issue as unprobeable each night and at day 14 routes it by the capability
    # it lacks. That is the honest outcome
    # for the classes that genuinely cannot be probed from an unattended process
    # (the Claude Code sensitive-path guard is the standing example), and it is
    # pure loss for the ones that can -- a missing binary, an unset credential,
    # a directory that does not exist yet.
    #
    # VALIDATED HERE, at record time, not at re-test time. An unrunnable probe
    # discovered three weeks later is a block that was never expirable and
    # nobody knew; validating on the way in means the park either carries a
    # probe the expiry script can actually run, or honestly records `none`.
    # VALIDATION LIVES IN capability_block_expiry.py, not in a second copy here.
    # The writer and the reader of a probe drifting apart is a block that reads
    # as expirable and is not, discovered weeks later by nobody.
    read_capability_probe() { # <probe-file> -> a probe spec, or `none`
      local recorded=""
      [ -f "$1" ] || { printf 'none'; return 0; }
      recorded="$(head -c 300 "$1" 2>/dev/null | python3 -c '
import sys
sys.path.insert(0, sys.argv[1])
import capability_block_expiry as cbe
print(cbe.validate_recorded_probe(sys.stdin.read()))
' "$SCRIPT_DIR" 2>/dev/null)"
      printf '%s' "${recorded:-none}"
    }
    CAP_PROBE="$(read_capability_probe "$TREE/.sana-blocked-capability.probe")"
    rm -f "$TREE/.sana-needs-scope" "$TREE/.sana-blocked-capability" \
          "$TREE/.sana-blocked-capability.probe"
    if [ "$REFUSE_KIND" = "capability" ]; then
      say "$ISSUE BLOCKED on a missing capability (the spec is fine, the runner is not): $SCOPE_WHY"
    else
      say "$ISSUE REFUSED as unexecutable: $SCOPE_WHY"
    fi
    # HAND TO THE SECOND RUNNER BEFORE PARKING (ASK-281).
    #
    # Capability class ONLY. A scope refusal says the SPEC is wrong, and a second
    # runner reading the same wrong spec reaches the same wall -- that one really
    # does belong to the drafter. This branch is for "the spec is fine, THIS
    # runner is not equipped", which is a claim about a runner, not about the
    # fleet.
    #
    # RESET PER ISSUE, like $REFUSED above: this loop reuses every variable across
    # iterations, so a $CODEX_WHY that survived would attach the previous issue's
    # Codex refusal to the next issue's Linear comment.
    CODEX_WHY=""; CODEX_CONTINUED=""; SEAT_DOWN=""; STANDIN_WHY=""; CODEX_SCOPE=""
    if [ "$REFUSE_KIND" = "capability" ]; then
      # A stale sentinel from a previous run would be read as this run's refusal,
      # which is the same defect the Sana sentinel already has a comment about.
      rm -f "$TREE/.codex-blocked-capability"
      # NOT committed here: a commit of Sana's leftovers raised AHEAD on a plain
      # refusal and opened a PR on abandoned half-work (PR #912 round 2).
      CODEX_HEAD_BEFORE="$(git -C "$TREE" rev-parse HEAD 2>/dev/null || true)"
      say "$ISSUE handing to the second runner before parking (${SECOND_RUNNER_CHAIN% }; one pass, never a loop)"
      CODEX_PROMPT="You are the SECOND runner on Linear issue $ISSUE.${PART_NOTE:-}${CONFLICT_ROUND:+$REWORK}

Sana (Claude Code) already worked this issue in the git worktree $TREE, on branch
$BRANCH, and stopped. She did NOT judge the spec unworkable -- she judged her own
runner unequipped, and wrote this:

  $SCOPE_WHY

You are a different runner, and what stopped her may not stop you: a Codex harness has
no Claude Code sensitive-path guard over \`.claude/**\`, and a Claude seat has tools the
build runner lacks.
So the question is only: can YOU finish what she could not?

$WHOLE_FIRST

1. Read the issue's Definition of Ready (Outcome, Files, Check, Blast radius, Not
   doing) and read what is already committed on $BRANCH. Sana's work stands --
   you are continuing it, not restarting it.
2. Work ONLY the part she was blocked on, and only what the DoR scopes. The
   'Not doing' line is binding on you exactly as it was on her.
   Keep a new PR under 300 changed lines, tests counted, her commits included.
3. Reproducer first: observe it RED, then make it green, then paste the real
   command output. A fix with no check that could have caught the bug is a patch.
   A change of page look, content, data or notes alone needs no reproducer and no test.
4. Leave your edits in the tree. The worker commits them on $BRANCH, with $ISSUE
   in the message, when you exit (a Codex sandbox cannot write .git).
   A CHANGE IS HOW THIS RUN IS SCORED. Exiting 0 having changed nothing reads as
   a refusal, and the issue gets parked -- which is the correct outcome if you
   genuinely cannot proceed, and the wrong one if you simply changed nothing.
5. If you are ALSO not equipped -- the capability is missing for you too, not
   merely awkward -- say so in a file and stop:
     printf '%s' \"<the exact capability YOU lack, and what refused it>\" > $TREE/.codex-blocked-capability
   Both refusals then go on the Linear issue together, naming what each runner
   lacked, and the issue parks. That is a correct outcome, not a failure.
   If the SPEC is wrong instead (the step's owner is outside its Files, a second break
   shows another cause), write that to the other file and stop; the drafter re-scopes it:
     printf '%s' \"<why, and what a workable DoR would scope>\" > $TREE/.sana-needs-scope
   If a plain process could TEST for that capability, also record how, so the park
   expires on its own instead of waiting for a human:
     printf '%s' \"bin:<name>\" > $TREE/.codex-blocked-capability.probe
   Kinds: bin:<name> | env:<VAR> | path:</abs/path> | write:</abs/dir>. Nothing else.
   Write no probe if no plain process could tell the difference -- a wrong probe
   un-parks the issue, spends a dispatch, and blocks again.

NEVER route around a refused permission by another route (writing through a shell
to dodge a guard, disabling a gate). A gate that is inconvenient is a gate doing
its job -- if the guard is the blocker, that is exactly what step 5 is for."
      # Appended on its own line, so the builder above stays a plain string that
      # test-worker-rework-prompt.sh can render without the worker's functions.
      CODEX_PROMPT="$CODEX_PROMPT$(codex_runner_note "$ISSUE")"
      # Each link is one bounded run and the walk never repeats a link, so the worst case is
      # one short refusal per dead login and one full run (loop-exits.md exit 7).
      own_cut="${RUN_TIMED_OUT:-0}"
      second_seat_run "$CODEX_PROMPT" "(second runner)"; crc=$?
      settle_conflict "$crc" || crc=1; RUN_TIMED_OUT="$own_cut"   # the run record pairs it with PRIMARY_RC, or nobody charges this end
      SECOND_RUNNER="$SEAT_NAME"
      # READ CODEX'S PROBE **AFTER** CODEX RAN (codex, PR #77). The first cut
      # read both runners' probe files in one loop up above -- before the
      # handoff -- so the file Codex is told to write, four paragraphs earlier
      # in its own prompt, was read before it could exist and deleted a line
      # later. Every Codex-recorded probe was dropped and its park stored
      # `none`: unprobeable, never un-parked on a pass, which is the state this issue exists to
      # remove. The deletion also stopped covering it, leaving an untracked
      # `.probe` behind, and the position guard refuses to reposition a dirty
      # tree.
      #
      # Sana's probe wins when both wrote one: hers is the refusal the park's
      # prose is about, so a reader comparing the two sees one story.
      if [ "$CAP_PROBE" = "none" ]; then
        CAP_PROBE="$(read_capability_probe "$TREE/.codex-blocked-capability.probe")"
      fi
      rm -f "$TREE/.codex-blocked-capability.probe"
      # Same rule as Sana's sentinels: Codex can leave a link too, and the old
      # -f/head pair followed it into a permanent Linear comment. Remove it
      # before the read; if the unlink fails, the read below must not happen.
      if _kind="$(sentinel_link_kind "$TREE/.codex-blocked-capability")"; then
        if rm -f "$TREE/.codex-blocked-capability" 2>/dev/null \
           && [ ! -e "$TREE/.codex-blocked-capability" ] && [ ! -L "$TREE/.codex-blocked-capability" ]; then
          say "$ISSUE: .codex-blocked-capability ignored, it is a $_kind; consumed without reading"
        else
          say "$ISSUE: .codex-blocked-capability ignored, it is a $_kind that could not be removed; not read"
        fi
      fi
      if sentinel_is_plain "$TREE/.codex-blocked-capability"; then
        CODEX_WHY="$(head -c 1500 "$TREE/.codex-blocked-capability" 2>/dev/null)"
        [ -n "$CODEX_WHY" ] || CODEX_WHY="the $SECOND_RUNNER run refused but recorded no reason"
        # Consumed for the same reason Sana's is: it is untracked, and the
        # position guard refuses to reposition a dirty tree.
        rm -f "$TREE/.codex-blocked-capability"
      fi
      # THE SECOND RUNNER ANSWERS IN THE FIRST ONE'S FILES TOO (PR #1926, #1927). Its prompt,
      # PART_NOTE and token-guard.py order them, and none was read after it: the reason was lost
      # under "The Definition of Ready is sound". The first runner's copies were consumed above,
      # so these are the second runner's. A link is removed unread.
      # Held by test-worker-refusal.sh, case 8a.
      CODEX_DONE=""
      if sentinel_is_plain "$TREE/.sana-blocked-capability" && [ -z "$CODEX_WHY" ]; then
        CODEX_WHY="$(head -c 1500 "$TREE/.sana-blocked-capability" 2>/dev/null)"
      fi
      if sentinel_is_plain "$TREE/.sana-needs-scope"; then
        CODEX_SCOPE="$(head -c 1500 "$TREE/.sana-needs-scope" 2>/dev/null)"
        [ -n "$CODEX_SCOPE" ] || CODEX_SCOPE="refused the DoR but recorded no reason"
      fi
      if sentinel_is_plain "$TREE/.sana-already-done"; then
        CODEX_DONE="$(head -c 1500 "$TREE/.sana-already-done" 2>/dev/null)"
      fi
      rm -f "$TREE/.sana-blocked-capability" "$TREE/.sana-needs-scope" "$TREE/.sana-already-done"
      CODEX_HEAD_AFTER="$(git -C "$TREE" rev-parse HEAD 2>/dev/null || true)"
      # A NEW COMMIT IS THE BAR, not exit 0. "Exited 0 having done nothing" is the
      # exact shape that stayed invisible to the attempt counter until ASK-221,
      # and here it would be worse: it would un-park an issue nobody worked, with
      # the label gone and nothing on the branch to show for it.
      #
      # AND THE COMMIT MUST HAVE CHANGED FILES. A moved HEAD is not work: an empty
      # commit, an `--amend` that re-points at the same tree, or a rebase that
      # dropped its only hunk all move HEAD while leaving the branch byte-identical.
      # That is the ASK-221 shape one layer deeper -- a runner that believes it
      # worked and did not -- so the tree, not the pointer, is what gets compared.
      #
      # FAIL CLOSED: any git failure here yields an empty diff list and the issue
      # parks. Parking work that WAS done is recoverable (the label names the
      # capability and a human clears it); un-parking work that was NOT done is
      # not, because the label is gone and the picker never offers the issue again.
      CODEX_CHANGED_FILES=""
      if [ -n "$CODEX_HEAD_BEFORE" ] && [ -n "$CODEX_HEAD_AFTER" ] \
         && [ "$CODEX_HEAD_AFTER" != "$CODEX_HEAD_BEFORE" ]; then
        CODEX_CHANGED_FILES="$(git -C "$TREE" diff --name-only "$CODEX_HEAD_BEFORE" "$CODEX_HEAD_AFTER" 2>/dev/null || true)"
      fi
      # A diff wins over "already done", as for the first runner. Without one, a spec that asks
      # for what already holds is the drafter's: nothing closes a ticket on this claim.
      [ -n "$CODEX_SCOPE$CODEX_CHANGED_FILES" ] || CODEX_SCOPE="${CODEX_DONE:+it says the work already holds: $CODEX_DONE}"
      # CHECKED FIRST: no runner answered, so there is no commit, no sentinel and no refusal
      # to read (ASK-873). REFUSE_LABEL empty is the fix: a label is permanent, an outage is
      # not. One unit of --limit is spent, so one pass does not walk the whole queue.
      if [ -n "$SEAT_DOWN" ]; then
        second_seats_down "$ISSUE"
        REFUSE_LABEL=""
        DONE=$((DONE+1))
      elif [ -n "$CODEX_SCOPE" ] && [ -z "$CODEX_WHY" ]; then
        # The same route as the first runner's scope refusal: the label, the note and the drafter.
        # Work it committed first is still pushed and reviewed below, as for any refusal.
        REFUSE_KIND="scope"; REFUSE_LABEL="needs-scope"
        SCOPE_WHY="$SECOND_RUNNER: $CODEX_SCOPE

The first runner had stopped on a missing capability: $SCOPE_WHY"
        say "$ISSUE $SECOND_RUNNER REFUSED it as unexecutable: $CODEX_SCOPE -- parking it for the drafter"
      elif [ "$crc" -eq 0 ] && [ -z "$CODEX_WHY" ] && [ -n "$CODEX_CHANGED_FILES" ]; then
        CODEX_CONTINUED="$CODEX_HEAD_AFTER"
        say "$ISSUE $SECOND_RUNNER CONTINUED the work Sana was not equipped for (HEAD $CODEX_HEAD_BEFORE -> $CODEX_HEAD_AFTER) -- not parking it"
        # Clearing the label is the whole point: with it applied the picker never
        # offers the issue again, so a continuation that still parked would be a
        # continuation nobody could act on.
        REFUSE_LABEL=""
      elif [ "$SECOND_RUNNER" != "Codex" ]; then
        # THE STAND-IN SAID NO (PR #1550 second seat, major). The stand-in may have the
        # guard set of a Claude seat, so a .claude/** refusal repeats there, and a label on
        # it would hold the ticket because Codex is down. It is still an answer: this run is
        # one charged attempt (REFUSED stays empty below), so repeats end at MAX_ATTEMPTS
        # with cap-ladder.py. It touches no other ticket; those go first for an hour.
        #
        # FIXED WORDS, NEVER THE RUNNER'S (PR #1550 round 3, major). This is the ledger `why`
        # (no-pr-reason-lib.sh, closed vocabulary): converge.sh puts it on its stop page and
        # the page's words are the ticket key, so runner text here is a ticket per wording.
        # The full text stays in the line below and in the note on the ticket.
        STANDIN_WHY="opened no PR: the second runner did not finish it either"
        say "$ISSUE $SECOND_RUNNER did not finish it either: ${CODEX_WHY:-no commit (rc=$crc) and no reason} -- NOT parking it, one attempt charged if no PR opens, other tickets go first for an hour"
        REFUSE_LABEL=""
        mkdir -p "$STATE_DIR/second-runner-down" 2>/dev/null && touch "$STATE_DIR/second-runner-down/$ISSUE" 2>/dev/null || true
      elif [ -n "$CODEX_WHY" ]; then
        say "$ISSUE $SECOND_RUNNER is ALSO not equipped: $CODEX_WHY -- parking with both refusals recorded"
      else
        # Named precisely, because "no commit" and "a commit that changed nothing"
        # send a reader to different places: the first says Codex never got that
        # far, the second says it committed and the branch is unchanged anyway.
        if [ -n "$CODEX_HEAD_AFTER" ] && [ "$CODEX_HEAD_AFTER" != "$CODEX_HEAD_BEFORE" ]; then
          CODEX_WHY="the $SECOND_RUNNER run committed but changed no files (rc=$crc) and left no reason"
          say "$ISSUE $SECOND_RUNNER committed but changed no files (rc=$crc) -- parking"
        else
          CODEX_WHY="the $SECOND_RUNNER run produced no commit (rc=$crc) and left no reason"
          say "$ISSUE $SECOND_RUNNER left no commit (rc=$crc) -- parking"
        fi
      fi
    fi
    if [ -z "$REFUSE_LABEL" ]; then
      : # The second runner continued the work, no runner answered, or only the stand-in
        # did and could not. No label in any of them; the say line above names which.
    elif python3 "$SYNC" label "$ISSUE" "$REFUSE_LABEL" >>"$LOG" 2>&1; then
      say "$ISSUE labelled $REFUSE_LABEL -- the picker will stop offering it"
    else
      # The label is the ONLY thing that makes this stick. If it did not land, the
      # issue returns as the top pick next run, so say so rather than reporting a
      # clean refusal: a silent failure here is an infinite redispatch loop.
      say "$ISSUE REFUSED but the $REFUSE_LABEL label did NOT apply (see $LOG) -- it will be offered again"
      LABEL_LOST="$REFUSE_LABEL"
    fi
    # A PARK IS A NON-SUCCESS EXIT TOO (ASK-3825): the label says who acts next,
    # Backlog says nobody is on it now. Not when Codex continued the work or was
    # down: REFUSE_LABEL is empty there and the issue stays as it is.
    [ -n "$REFUSE_LABEL" ] && requeue_issue "$ISSUE" park "refused on $REFUSE_KIND, ${LABEL_LOST:+NOT }labelled $REFUSE_LABEL"
    [ -z "$LABEL_LOST" ] || REFUSE_LABEL=""
    # Different next action per class. A capability block that says "re-scope this"
    # sends the drafter to rewrite a spec that was already right.
    if [ -n "$CODEX_CONTINUED" ]; then
      REFUSE_NOTE="**Sana was not equipped; the second runner was.** Not labelled \`blocked:capability\` -- the issue stays in the pool.

Sana stopped here:

$SCOPE_WHY

The second runner ($SECOND_RUNNER) was handed the same issue and committed on \`$BRANCH\` (HEAD now \`$CODEX_CONTINUED\`). A capability one runner lacks is not a capability the fleet lacks.

**Next:** review the branch/PR as normal. No capability grant is needed and no founder decision is pending."
    elif [ -n "$SEAT_DOWN" ]; then
      REFUSE_NOTE=""
    elif [ -n "$STANDIN_WHY" ]; then
      REFUSE_NOTE="**Not parked: Codex was down and the stand-in could not finish it.** No label was applied. This run counts as one attempt if it opened no PR.

- **Sana:** $SCOPE_WHY
- **$SECOND_RUNNER:** ${CODEX_WHY:-no commit and no reason}

**Next:** the dispatcher offers it again after the other tickets. At $MAX_ATTEMPTS attempts cap-ladder.py takes it."
    elif [ "$REFUSE_KIND" = "capability" ]; then
      REFUSE_NOTE="**Blocked on a missing capability, not on scope.** Labelled \`blocked:capability\`; the picker will not offer it again until the capability exists.

BOTH runners were tried. Neither is equipped:

- **Sana (Claude Code):** $SCOPE_WHY
- **$SECOND_RUNNER:** $CODEX_WHY

**The Definition of Ready is sound.** Do NOT re-scope this: the spec is achievable, neither runner is equipped. Rewriting it would burn a drafter pass and return the same blocked issue.

**Next:** the capability above has to be granted or built. A harness permission is an authorization decision and belongs to whoever owns the config -- it is the one thing an agent must not grant itself. Once it exists, THE LOOP CLEARS THIS ITSELF -- capability_block_expiry.py re-tests the probe below every night at 04:20 and removes the label the night it passes. Nobody has to remember to come back.

<!-- capability-probe: $CAP_PROBE -->"
      # The marker is machine-readable and deliberately invisible in the
      # rendered comment: it is addressed to capability_block_expiry.py, not to
      # the reader, and a park note that spent a paragraph explaining its own
      # bookkeeping would bury the two sentences a human actually needs.
      # \`none\` is written explicitly rather than omitted so the re-test can
      # tell "this park considered a probe and had none" from "this issue was
      # parked before probes existed" -- same distinction, different evidence
      # about whether the record step ran.
      if [ "$CAP_PROBE" = "none" ]; then
        say "$ISSUE parked with NO probe -- nothing can re-test it, so at day 14 it takes a route by the capability it lacks (the runner recorded no way to re-test)"
      else
        say "$ISSUE parked with probe '$CAP_PROBE' -- the nightly 04:20 re-test un-parks it the night it passes"
      fi
    else
      REFUSE_NOTE="**Refused as unexecutable by the autonomous worker.** Labelled \`needs-scope\`; the picker will not offer it again until it is re-scoped.

$SCOPE_WHY

**Next:** linear-dor-drafter.py re-scopes this into a Definition of Ready that is achievable from a non-interactive session, or it is closed. This is engineering work, not a founder decision -- no action is needed from the founder."
    fi
    # Nothing is posted when no runner answered: that is a fact about the machine, and it is
    # in the log. Every other refusal note is a decision about this issue.
    [ -z "$LABEL_LOST" ] || REFUSE_NOTE="**The label $LABEL_LOST did not apply**: the ticket is not held and will be offered again. Below, \"labelled\" is what was asked for.

$REFUSE_NOTE"
    [ -z "$REFUSE_NOTE" ] || python3 "$SYNC" progress "$ISSUE" "$REFUSE_NOTE" --agent "$AGENT" >/dev/null 2>&1 || true
    # A REFUSAL DOES NOT SKIP THE REVIEW (ASK-275, 2026-08-01).
    #
    # This was `release` + `continue` -- jumping the whole of step 5. The
    # reasoning was that a refusal produces no diff, so there is nothing to
    # review. That is false for the capability class, and it is false in the
    # common case: a capability block is usually PARTIAL. Sana ships the half
    # she can, pushes it, opens the PR, and refuses the rest. The `continue`
    # then abandoned that PR: no reviewer, no verdict record, no
    # kipi/reviewer-approved -- and because the blocked:capability label pulls
    # the issue out of the picker, no later run ever comes back for it.
    #
    # Observed on the first three live partial blocks, all on 2026-07-31:
    # PR #49 (ASK-134), #50 (ASK-133), #51 (ASK-132). Each has a real commit,
    # each is still open, none has a verdict. converge.sh reported them
    # correctly ("STOP exit-7: PR #49 has no verdict after round 1 -- the review
    # died or timed out") and its diagnosis was wrong in the only way that
    # mattered: the review did not die, it was never invoked. The loop had just
    # been taught to review every PR it opens, and the refusal path was a second
    # way to open one it would not review.
    #
    # So: FALL THROUGH to step 5 instead of continuing. Step 5 is the single
    # chokepoint where a PR gets armed and reviewed, and a PR that came out of a
    # blocked run is not a different kind of PR -- it is committed code sitting
    # on a branch, which is exactly what the reviewer is for. A second review
    # call in this branch would be a second copy of that chokepoint with its own
    # drift; there is one.
    #
    # $REFUSED carries the refusal past step 5 so the two things a refusal must
    # NOT do still hold: it does not bump the attempt counter, and it does not
    # spend the work budget. Both are enforced below at their own sites. The
    # claim release moves to step 6, which already owns it -- releasing here and
    # then falling through would release the same claim twice from two places.
    #
    # EXCEPT WHEN CODEX CONTINUED IT. $REFUSED is read at three sites below and
    # every one of them is wrong for a continuation, because the issue did not
    # refuse -- a second runner worked it and committed:
    #   - the budget (`[ -n "$REFUSED" ] || DONE=$((DONE+1))`): a continuation is
    #     real work by a real runner, so it spends a dispatch. Carried as a
    #     refusal it costs nothing and an unattended run overruns its own --limit,
    #     which is exactly the silent budget burn ASK-221 was about.
    #   - the closing line: it reports the issue "held at $REFUSE_LABEL", and the
    #     handoff has just deliberately EMPTIED that variable -- so a completed
    #     issue was announced as held at nothing at all.
    #   - the no-PR branch: "a refusal is not a failed attempt" is true of a
    #     refusal. A run that produced commits and left no PR is the ASK-221 shape
    #     and does belong to the counter, whichever runner produced them.
    # The label was already cleared above; this is the same fact reaching the rest
    # of the loop instead of stopping at the label.
    # A stand-in's no is charged for the same reason a continuation is: a runner worked it.
    [ -n "$CODEX_CONTINUED$STANDIN_WHY" ] || REFUSED="$REFUSE_KIND"
  fi

  settle_conflict "$PRIMARY_RC" || true
  # THE REFUSAL IS FINAL and the rework pass has had its one chance. Keep the
  # runner's edits on a ref rather than leaving them in the reusable tree.
  if [ -n "$COMMIT_REFUSED_FINAL" ]; then
    clear_refused_edits "$TREE" "$ISSUE" "$COMMIT_REFUSED_WHY"
  fi

  # 5. REVIEW. Every PR this worker opens gets the adversarial reviewer, with no
  # human having to remember to ask. The author of the PR and the author of the
  # review must not be the same mind: the worker's `claude -p` wrote the diff, so
  # a reviewer inside that same session would re-derive its blind spots rather
  # than find them. This is a separate process with fresh eyes and no memory of
  # why the code looks the way it does.
  PR_NUM="$(cd "$TREE" && gh pr list --head "$BRANCH" --json number -q '.[0].number' 2>/dev/null)"

  # OPEN THE PR IN CODE, not on the agent remembering to. Observed on ASK-184
  # (2026-07-27): Sana pushed two good commits with an observed red-then-green
  # reproducer, then ended her turn on "bar 4 is in flight -- I'll report its
  # exit code, then open the PR". The turn ended; no PR existed; the review
  # never ran and the driver stopped with nothing to look at. Good work
  # stranded on an unopened PR is the most expensive possible failure here,
  # and "tell the agent to remember" is not enforcement.
  # Only fires when there is something to open a PR FOR: commits ahead of
  # origin/main. A branch with no commits still yields no PR, which is a real
  # failure the driver should still see.
  AHEAD="$(cd "$TREE" && git rev-list --count "origin/$DEFAULT_BRANCH..HEAD" 2>/dev/null || echo 0)"
  # A next part's join and a cut branch are ahead by old commits; with no new change there is nothing to open.
  if { [ -n "${PART_NOTE:-}" ] || { [ -n "${CUT_TIP:-}" ] && [ -z "$PR_NUM" ]; }; } \
     && git -C "$TREE" diff --quiet "origin/$DEFAULT_BRANCH...HEAD" 2>/dev/null; then AHEAD=0; fi

  # No kept order means open did not pass (report mode): there is nothing to commit or verify.
  ROAD_GO=""; ROAD_COMMIT_FAILED=""
  if [ -n "$ROAD_KEPT" ] && [ "${AHEAD:-0}" -gt 0 ] && [ -z "$RUN_WIP" ] && road_round_built; then
    ROAD_GO=1; road_commit_order || ROAD_COMMIT_FAILED=1
  fi
  # Asked again here: a later commit of this run can make an answer old.
  if [ -n "$ROAD_REPAIR" ]; then
    road_answers
    case "$ROAD_RC" in 0) ;; 3) ROAD_HELD="$ROAD_WHY"; ROAD_REPAIR=charge ;; *) ROAD_HELD="the answers could not be read: $ROAD_ANSWER" ;; esac
  fi

  # PUSH BEFORE THE REVIEW, ON BOTH PATHS -- not only when this worker opens the
  # PR. The push used to live inside the `[ -z "$PR_NUM" ]` branch below, so it
  # ran only when there was no PR yet. Every commit made AFTER a PR already
  # existed stayed local, and the Codex handoff (step 4b) is exactly that case:
  # a capability block is usually PARTIAL, so Sana ships a half and opens a PR,
  # and only then does the second runner commit. The reviewer was handed that
  # PR, read a remote head that was still Sana's half, and the run reported the
  # issue CONTINUED -- an approval for a diff the continuation is absent from.
  # That is worse than skipping the review: the label is cleared, the issue
  # leaves the parked pool, and the only copy of the work is a worktree on one
  # machine that the next round's position guard will refuse to move.
  #
  # Guarded on the two conditions that make a push meaningful, so a run that
  # produced nothing does not fire a no-op: there are commits past origin/main,
  # and the local tip differs from what the remote already has. A MISSING
  # origin/$BRANCH reads as "differs", which is correct -- nothing is there yet.
  #
  # A failed push is SAID, not swallowed, and the old head of an open PR is not read again (ASK-3829).
  if [ "${AHEAD:-0}" -gt 0 ] && ! conflict_open "$TREE" >/dev/null; then
    LOCAL_TIP="$(cd "$TREE" && git rev-parse HEAD 2>/dev/null || true)"
    REMOTE_TIP="$(cd "$TREE" && git rev-parse "origin/$BRANCH" 2>/dev/null || true)"
    if [ "$LOCAL_TIP" != "$REMOTE_TIP" ]; then
      if push_branch; then
        say "$ISSUE: pushed $BRANCH to origin ($LOCAL_TIP) -- the reviewer reads the remote, not the worktree"
      else
        # NAME THE REASON IN ONE LOG LINE (ASK-3817). The commits stay on
        # $BRANCH, so no cleanup can take them; the next run pushes again.
        push_why="$PUSH_OUT"; [ "$PUSH_KIND" = "fault" ] || push_why="$PUSH_WHY: $(push_refusal_cause "$PUSH_OUT")"
        push_why="$(printf '%s' "$push_why" | tr '\n' ' ' | sed 's/  */ /g' | cut -c1-280)"
        say "WARN: $ISSUE could not push $BRANCH: ${push_why:-git gave no reason}; commits stay on $BRANCH"
      fi
    fi
  fi

  if [ -n "$CONFLICT_ROUND" ] && [ "$(git -C "$TREE" rev-parse -q --verify "origin/$BRANCH" 2>/dev/null)" = "$ROAD_HEAD" ]; then
    CONFLICT_HELD="${CONFLICT_HELD:-${PUSH_WHY:-the push did not arrive}}"
    ROAD_HELD="$CONFLICT_HELD"
  elif [ -n "$CONFLICT_ROUND" ]; then CONFLICT_HELD=""; fi
  # The approved head is still the one on GitHub: a second read of it can only cost the approval. Asked of git,
  # which the push moves at once; GitHub's own answer can lag behind a good push (ASK-3829).
  if [ -n "$RED_ROUND" ] && [ "$(git -C "$TREE" rev-parse -q --verify "origin/$BRANCH" 2>/dev/null)" = "$RUN_HEAD_BEFORE" ]; then
    RED_ROUND=still; ROAD_HELD="a required check is red and this round pushed no change${PUSH_WHY:+; $PUSH_WHY}"
  fi
  [ -z "$ROAD_GO" ] || { road_call verify; [ "$ROAD" = on ] || road_order_out; }

  # A WIP SAVED AT THE WALL CLOCK IS NOT A PR (ASK-5847). It is pushed above so it
  # survives the tree, but opening a PR would hand half a build to the reviewer
  # and spend a review round on it. The next attempt resumes and opens the PR.
  CLOSED_HEAD_WHY=""; CLOSED_HEAD_FAULT=""
  if [ -z "$PR_NUM" ] && [ -n "$RUN_WIP" ] && [ "${AHEAD:-0}" -gt 0 ]; then
    say "$ISSUE: the run timed out with a WIP commit; no PR yet, the next attempt resumes from $BRANCH"
  elif { [ -z "$PR_NUM" ] || [ "$PUSH_KIND$RUN_WIP" = size ]; } && [ "${AHEAD:-0}" -gt 0 ] \
       && BUILT_SIZE="$(python3 "$SCRIPT_DIR/change-size.py" --pr-door --base "origin/$DEFAULT_BRANCH" --repo-root "$TREE" 2>>"$LOG" </dev/null)" \
       && [ "${BUILT_SIZE%%$'\t'*}" = "too-big" ]; then
    # A cut that failed held nothing: it is a run without a PR, and it is counted (PR 1791).
    if cut_too_big "$ISSUE" "$BRANCH" "$(git -C "$TREE" rev-parse HEAD 2>>"$LOG")" \
         "$(printf '%s\n' "$BUILT_SIZE" | cut -f3)" "$PR_NUM"; then
      PR_NUM=""; CONFLICT_ROUND=""; RED_ROUND=""; ROAD_REPAIR=""; ROAD_HELD=""   # the cut closed it: no round is left (ASK-3829)
      REFUSED="scope"; [ -n "$LABEL_LOST" ] || REFUSE_LABEL="needs-scope"
    else
      CUT_FAILED=1; CLOSED_HEAD_WHY="no PR opened: the change is too big and the cut failed, see the WARN line above"
    fi
  elif [ "$ROAD" = on ] && [ -n "$ROAD_GO" ] && [ -z "$PR_NUM" ] && { [ -n "$ROAD_COMMIT_FAILED" ] || [ "$ROAD_RC" != 0 ]; }; then
    if [ -n "$ROAD_COMMIT_FAILED" ]; then
      CLOSED_HEAD_WHY="no PR opened: the order could not be committed; see the WARN line above"; CLOSED_HEAD_FAULT=1
    elif [ "$ROAD_RC" = 3 ]; then CLOSED_HEAD_WHY="no PR opened: the order's check refused, see the road verify line"
    else CLOSED_HEAD_WHY="no PR opened: the order's check gave no answer, see the road verify line"; CLOSED_HEAD_FAULT=1
    fi
    say "$ISSUE: $CLOSED_HEAD_WHY"
  elif [ -z "$PR_NUM" ] && [ -n "$PUSH_WHY" ] && [ "$PUSH_KIND" != "fault" ]; then
    CLOSED_HEAD_WHY="no PR opened: $PUSH_WHY"; say "$ISSUE: $CLOSED_HEAD_WHY"
  elif [ -z "$PR_NUM" ]; then
    if [ "${AHEAD:-0}" -gt 0 ] && ! CLOSED_WHY="$(closed_head_why "$BRANCH")"; then
      say "$ISSUE: no PR opened: ${CLOSED_WHY:-the closed-head check gave no answer}. The work stays on $BRANCH; the next worker run pushes again and opens a PR only at a head no closed PR had"
      # THE REASON TRAVELS (PR #1440 second seat, major): with none, the no-PR
      # accounting wrote "opened no PR", which converge routes as no-diff.
      CLOSED_HEAD_WHY="no PR opened: ${CLOSED_WHY:-the closed-head check gave no answer}"
      case "$CLOSED_WHY" in *"already had head"*) ;; *) CLOSED_HEAD_FAULT=1 ;; esac
    elif [ "${AHEAD:-0}" -gt 0 ]; then
      say "$ISSUE: $AHEAD commit(s) pushed but no PR; opening it (the agent left it unopened)"
      # Not the order's own commit, and never one of main's (a records-only change has no other).
      PR_TITLE="$(git -C "$TREE" log -1 --pretty=%s "origin/$DEFAULT_BRANCH..HEAD" -- . ':!.prd-os' 2>/dev/null)"
      [ -n "$PR_TITLE" ] || PR_TITLE="$(git -C "$TREE" log -1 --pretty=%s)"
      (cd "$TREE" && gh pr create --head "$BRANCH" --base "$DEFAULT_BRANCH" \
         --title "$PR_TITLE${PART_TAG:+ ($PART_TAG)}" \
         --body "Autonomous worker (Sana) on $ISSUE. Opened by the worker because the run ended without opening it.

Commits on this branch:
$(git log --oneline "origin/$DEFAULT_BRANCH..HEAD")

Review runs next. Do not merge without it.${ROAD_ANSWER:+
Road order: $ROAD_ORDER; mode: $ROAD; last answer: ${ROAD_ANSWER%%:*}}" >/dev/null 2>&1) || true
      PR_NUM="$(cd "$TREE" && gh pr list --head "$BRANCH" --json number -q '.[0].number' 2>/dev/null)"
      [ -n "$PR_NUM" ] && say "$ISSUE: opened PR #$PR_NUM"
    fi
  fi
  [ -n "$PR_NUM$CLOSED_HEAD_WHY" ] || [ -z "$PUSH_WHY" ] || CLOSED_HEAD_WHY="no PR opened: $PUSH_WHY"
  # No read of the old head after a push that did not arrive: approved there, it would refuse every later push.
  if [ -n "$PUSH_WHY" ] && [ -n "$PR_NUM" ]; then
    ROAD_HELD="${ROAD_HELD:-$PUSH_WHY}"
    # Those rounds count themselves. A fault is free once per head on GitHub; free for ever, a lasting one built without end.
    [ -n "$CONFLICT_ROUND$RED_ROUND" ] || { [ "$PUSH_KIND" = fault ] \
      && python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" "push_fault_${REMOTE_TIP:0:12}" >>"$LOG" 2>&1; } || ROAD_REPAIR=charge
  fi
  # "Looked, the cause is not in this change" is what the builder SAYS, never what is left when the known bad
  # ends are taken away: each end nobody had listed cost PR 1934 one more review round (ASK-3829).
  RED_LOOKED=""
  if [ -n "$RED_ROUND" ]; then
    [ -z "$ALREADY_DONE_WHY" ] || ! already_done_exit "$ISSUE" "$TREE" "$ALREADY_DONE_WHY" || RED_LOOKED=1
    ALREADY_DONE_WHY=""
  fi
  # A PR IS A DIFF, so a done claim beside it is ignored (ASK-7448): the PR goes
  # through review like any other, and the issue is not moved to Done.
  if [ -n "$PR_NUM" ] && [ -n "$ALREADY_DONE_WHY" ]; then
    say "$ISSUE: .sana-already-done ignored, the run has PR #$PR_NUM; the diff wins"
    ALREADY_DONE_WHY=""
  fi

  if [ -n "$PR_NUM" ]; then
    # ARM AUTO-MERGE, on BOTH paths that resolve $PR_NUM above: the PR the agent
    # opened, and the PR this worker opened because the agent did not. Until this
    # line, arming was a hand-typed `gh pr merge --auto --squash <n>` plus a
    # watcher loop inside an interactive session -- and both die when the terminal
    # closes, so a PR opened after that sat green forever with nobody left to
    # merge it. A human remembering is not enforcement.
    #
    # THE SAME FUNCTION the approved-PR gate calls, not a second copy: one arm,
    # one set of semantics, one place the three-state probe lives. The rationale,
    # the blast radius, and the paging discipline are all stated at its
    # definition. $AUTOMERGE is what it reached, and the closing line below reads
    # it -- without that, the arm landed here and the REPORT two lines down still
    # told the operator a founder owed this PR a merge (PR #33 review round 1,
    # finding 2), which is the pre-fix picture printed underneath the fix.
    arm_automerge "$PR_NUM" "$TREE"
    # Count review ROUNDS per issue, distinct from failed ATTEMPTS. A run that
    # succeeds but comes back REQUEST CHANGES is not a failure, so the attempts
    # counter never sees it -- yet rounds-to-approve is the number that actually
    # decides whether this worker can be trusted unattended. Without it the
    # question "does it converge or oscillate?" is answered by memory, and memory
    # is what this whole system exists to replace.
    # A ROUND IS COUNTED ONLY WHEN THE REVIEWER WROTE A VERDICT (ASK-5847). It was
    # bumped before the call, so a reviewer refused for credit (rc=5, measured
    # 2026-11-27 on ASK-5802) still logged "REQUEST CHANGES (round N)" off the OLD
    # record. The record's checksum before and after is the evidence a verdict
    # was written; pr-review-agent.sh keeps its own disk round count the same way.
    ROUND_RECORD="$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$PR_NUM")"
    ROUND_RECORD_BEFORE="$(read_sum_from_record "$ROUND_RECORD")"
    ROUNDS_PREV="$(python3 -c "
import json
try: d=json.load(open('$ATTEMPTS'))
except Exception: d={}
print(int(d.get('$ISSUE',{}).get('rounds',0)))" 2>/dev/null || echo 0)"
    ROUNDS=$((ROUNDS_PREV + 1))
    say "review PR #$PR_NUM for $ISSUE (round $ROUNDS)"
    # CLAUDE REVIEWS SANA'S WORK (founder-directed 2026-09-06, "forget codex go
    # with the claude fallback"). This REVERSES ASK-221 / the 2026-07-29 directive.
    # The cost is known and accepted: Sana is Claude, so a Claude reviewer shares her
    # lab and model family and re-derives her blind spots, and fresh context is not
    # an independent mind. Availability decided it, not the argument -- codex has
    # been returning "workspace is out of credits" at EXIT 0, and an engine that
    # fails silently cannot hold a required gate. See pr-review-agent.sh's header
    # for the measured chain. `--engine claude`
    # is stated EXPLICITLY here rather than inherited from the reviewer's default,
    # because which model checks this fleet's work is the kind of fact that must be
    # readable at the call site, not two files away.
    #
    # ONE call, not two. It was claude-then-codex, then codex-only, and since
    # 2026-09-06 claude-only: claude owns kipi/reviewer-approved and writes the one
    # verdict record every gate below reads, so a second codex pass would only burn
    # spend and post an advisory status nobody gates on.
    #
    # THERE IS NO FALLBACK IN THIS DIRECTION, and the sentence here used to claim
    # one. The Opus fallback and the DEGRADED marking hang off the reviewer's codex
    # branch, so with claude PRIMARY nothing stands behind a claude outage. That is
    # the SAFE direction, not a gap: the reviewer exits non-zero and posts NO status,
    # reviewer-floor turns an absent verdict into a red required context, and the PR
    # holds. A codex fallback would be worse than none -- codex is out of credits and
    # fails at EXIT 0, so it would fill the required gate with nothing.
    # LABEL THE INVOKER HERE, at one of the two places the scheduled path runs the
    # reviewer (the other is review_unreviewed_pr at gate 20, ASK-5846, same label)
    # (sp-53aad86f). This is what makes a dispatcher-driven review distinguishable
    # from a hand run in the verdict record. It is set on the call rather than
    # exported once, so it cannot leak into an unrelated reviewer invocation.
    REVIEW_LOG_FROM=$(( $(wc -l < "$LOG" 2>/dev/null || echo 0) + 1 ))
    REVIEW_REFUSAL=""
    if [ -n "$DISPUTED" ]; then
      say "$ISSUE: no review started this run: at the cap it would be refused, and the dispute waits on cap-ladder.py"; REVIEW_RC=0
    elif [ -n "$ROAD_HELD" ]; then
      say "$ISSUE: PR #$PR_NUM is held, no review started: $ROAD_HELD. The next worker run asks for the answer again"; REVIEW_RC=0
    else
      KIPI_REVIEW_INVOKER=worker $REVIEWER_CMD "$PR_NUM" --issue "$ISSUE" --post --engine claude --repo "$TREE" >>"$LOG" 2>&1
      REVIEW_RC=$?
    fi
    if [ "$REVIEW_RC" = "14" ]; then
      _ref_head="$(pr_head_sha "$PR_NUM")"
      REVIEW_REFUSAL="$(refusal_line_for "$PR_NUM" "$_ref_head")" || true
      if [ -n "$REVIEW_REFUSAL" ]; then
        printf '%s\n' "$REVIEW_REFUSAL"
        say "$ISSUE: PR #$PR_NUM: $REVIEW_REFUSAL"
      else
        REVIEW_REFUSAL="refused: the reviewer refused PR #$PR_NUM but no refusal record could be read"
        say "$ISSUE: $REVIEW_REFUSAL"
      fi
      cut_refused_pr "$ISSUE" "$BRANCH" "$PR_NUM" || true
    elif [ "$REVIEW_RC" = "9" ]; then
      # The reviewer's RUNNER refused (PR #421 round 16, minor): the same account
      # Sana just used ran out between the two calls. env_halt makes converge exit
      # 9 with no charge and no "review produced no verdict" page.
      # NAME THE CAUSE (ASK-4039, PR #656 round 3, minor 2): exit 9 is the reviewer's code
      # for any machine condition, and since ASK-3648 that includes the disk floor. The
      # line says which one it was, from the REVIEWER'S OWN reason (its "ENV: disk-floor"
      # line in this run's part of the log), not from a second measurement that could
      # disagree with what the reviewer saw (PR #674 review round 1, minor 3).
      # The match names THIS PR: workers share the log, and another worker's line can
      # land inside the window (PR #674 review round 2, minor). Two workers never review
      # one PR at once (the claim lock), so the PR number makes the line this run's.
      if grep -qE "ENV: disk-floor:.*no review tree for PR #${PR_NUM}([^0-9]|\$)" <<<"$(tail -n "+${REVIEW_LOG_FROM:-1}" "$LOG" 2>/dev/null)"; then
        say "$ISSUE: the reviewer stopped because the disk is under the worktree floor -- a condition of the machine; PR #$PR_NUM stands, unreviewed, until kipi-dispatch.sh finds space again"
      elif grep -qE "ENV: another review of PR #${PR_NUM} still holds" <<<"$(tail -n "+${REVIEW_LOG_FROM:-1}" "$LOG" 2>/dev/null)"; then
        say "$ISSUE: the reviewer stopped because another review holds the review tree of PR #$PR_NUM -- the PR stands, unreviewed by this run, and the next run reviews it"
      else
        say "$ISSUE: the reviewer's runner is unavailable -- a condition of the machine; PR #$PR_NUM stands, unreviewed, until it answers"
      fi
      python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" env_halt >/dev/null 2>&1 || true
    elif [ "$REVIEW_RC" = "14" ]; then
      : # the refusal line above is the whole report; no round is counted below
    elif [ "$REVIEW_RC" != "0" ]; then
      say "WARN: the claude reviewer failed on PR #$PR_NUM (the PR stands, unreviewed)"
    fi
    if [ -s "$ROUND_RECORD" ] && [ "$(read_sum_from_record "$ROUND_RECORD")" != "$ROUND_RECORD_BEFORE" ]; then
      ROUNDS="$(python3 -c "
import json
try: d=json.load(open('$ATTEMPTS'))
except Exception: d={}
e=d.setdefault('$ISSUE',{}); e['rounds']=e.get('rounds',0)+1
json.dump(d,open('$ATTEMPTS','w'),indent=2); print(e['rounds'])" 2>/dev/null || echo "?")"
    else
      if [ -n "$REVIEW_REFUSAL" ]; then
        ROUNDS="$ROUNDS_PREV (refused, no review round counted)"
      else
        ROUNDS="$ROUNDS_PREV (this run wrote no verdict, rc=$REVIEW_RC, so no round was counted)"
        say "$ISSUE: the reviewer wrote no verdict for PR #$PR_NUM (rc=$REVIEW_RC); review round not counted"
      fi
    fi
    # Read back the verdict RECORD the reviewer just wrote (never re-grep the
    # review prose) and state what happens next in plain terms. Rework itself
    # fires on the NEXT run, through the severity-floor gate above.
    LAST_OPEN=""; [ -n "$ROAD_HELD$DISPUTED$REVIEW_REFUSAL" ] || wait_last_verdict "$PR_NUM" || last_verdict_held "$PR_NUM"
    FINAL_VERDICT="$(verdict_from_record "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$PR_NUM")")"
    # RE-GATE THE RECORD BEFORE REPORTING ON IT (PR #30 review round 2, major 3).
    # The reviewer above can fail -- it is a `|| say WARN` line, not a hard stop --
    # and when it does, this read returns the SAME record the gate at the top of
    # this run already refused to trust. Reporting "converged ... waits on founder
    # merge" off it put that line two lines below "the code at the head was never
    # reviewed", and the closing line is the one an operator scans. Unreachable
    # before ASK-219 (gate 10 skipped the issue before step 5 could run), which is
    # why arming exit 40 is what exposed it.
    #
    # Both shas are re-read rather than reused: a round that pushed moved the head,
    # so the values from the top of the loop describe a state that no longer
    # exists. The gate is the ONE reader of the comparison -- deriving it here
    # would be a second reader with drifting semantics.
    FINAL_REVIEWED_SHA="$(approved_head_from_record "$(verdict_record_path "$REVIEWS_DIR" "$TARGET_SLUG" "$PR_NUM")")"
    FINAL_CURRENT_SHA="$(pr_head_sha "$PR_NUM")"
    # AND THE GATE'S NOTE IS SAID, NOT SWALLOWED (PR #30 review round 3, minor 2).
    # converge.sh's own call site states the rule this line broke: "Swallowing it
    # would silently grandfather the blind spot it announces." The reviewer always
    # writes head_sha and writes it EMPTY when its own `gh pr view` could not
    # answer, and a fresh issue reaches step 5 with no prior PR -- so the
    # top-of-run gate, the one that does `say` its NOTE, never ran. The run then
    # closed on "converged ... waits on founder merge" with nothing anywhere
    # saying the approval is pinned to no commit, which is the one thing that
    # separates it from a verified one. The BEHAVIOUR is right and settled
    # (absent is not drift, fail toward terminal); the missing thing was the
    # sentence. Adds no per-run noise: the gate is silent whenever both shas were
    # read, which is every healthy round.
    FINAL_GATE_NOTE="$(rework_gate "$FINAL_VERDICT" "" "$FINAL_REVIEWED_SHA" "$FINAL_CURRENT_SHA")"; FINAL_GATE=$?
    [ -n "$FINAL_GATE_NOTE" ] && say "$FINAL_GATE_NOTE"
    # EVERY red round is charged, a pushed repair too, or a check that stays red starts builds for ever: an
    # approval clears no attempt. A builder that failed was charged where it failed (ASK-3829).
    if [ -n "$RED_ROUND" ] && [ "$PRIMARY_RC" = 0 ]; then
      bump_attempt "$ISSUE" "${ROAD_HELD:-a required check was red and this round pushed a repair}"
      # No statement, no mark: the next run builds again, and the attempts cap ends it.
      [ -z "$RED_LOOKED" ] \
        || python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" "red_still_${RUN_HEAD_BEFORE:0:12}" >/dev/null 2>&1 || true
    fi
    if [ -z "$CONFLICT_HELD" ] && [ "$RED_ROUND" != still ] && [ "$FINAL_GATE" = 10 ] && [ "$ROAD" = on ]; then
      if [ -n "$LAST_OPEN" ]; then AUTOMERGE=held; ROAD_WHY="$LAST_OPEN"
      elif road_close "$PR_NUM"; then
        # The build tree follows the close, or converge.sh keeps it as unpushed work.
        { git -C "$TREE" fetch -q origin "$BRANCH" && git -C "$TREE" merge -q --ff-only FETCH_HEAD; } >>"$LOG" 2>&1 || true
        arm_automerge "$PR_NUM" "$TREE"
      else AUTOMERGE=held; [ "$ROAD_RC" != 3 ] || bump_attempt "$ISSUE" "road close refused: $ROAD_WHY"; fi
    elif [ -n "$ROAD_HELD" ] && [ "$ROAD_REPAIR" = charge ] && [ "$PRIMARY_RC" = 0 ] && [ -z "$RUN_WIP$DISPUTED" ]; then
      bump_attempt "$ISSUE" "review held, ${PUSH_WHY:-a finding has no answer: $ROAD_HELD}"
    # At the review cap the build for a refused close gets no read, so no close asks again and charges it. The
    # ladder read each new head, it was approved, and the next build came: 11 builds on 3 attempts (ASK-3829).
    elif [ -n "$ROAD_REFUSED" ] && [ "$FINAL_GATE" = 40 ] && [ "$PRIMARY_RC" = 0 ] && [ "$REVIEW_RC" != 9 ] && [ -z "$RUN_WIP$DISPUTED" ] && [ -z "$RED_ROUND" ]; then
      bump_attempt "$ISSUE" "the order did not close and its repair got no read"
    fi
    # NO PAGE HERE, deliberately, and it is the one place in this pass that buys
    # silence: the NEXT scheduled run gates this same PR at 40, spends a drift
    # round, and pages once at the cap. Paging here too would double-page the same
    # unreviewed head on every round. What this line owes the operator is the
    # truth, not a second alarm.
    #
    # It reports and falls THROUGH to the release at step 6 rather than
    # `continue`-ing: a claim held by a run that already finished wedges this
    # issue for every later run, which is worse than the wrong log line this
    # replaces.
    if [ -n "$CONFLICT_HELD" ]; then
      say "$ISSUE NOT converged: PR #$PR_NUM still conflicts with $DEFAULT_BRANCH: $CONFLICT_HELD"
    elif [ "$RED_ROUND" = "still" ]; then
      say "$ISSUE NOT converged: PR #$PR_NUM (${FINAL_VERDICT:-no verdict}): $ROAD_HELD. At $MAX_ATTEMPTS attempts cap-ladder.py takes it"
    elif [ "$FINAL_GATE" = "40" ]; then
      say "$ISSUE NOT converged: PR #$PR_NUM still reads '$FINAL_VERDICT' recorded at $FINAL_REVIEWED_SHA while the head is $FINAL_CURRENT_SHA -- this round's review wrote no record, so the code at the head is still unreviewed. Re-review next run ($(drift_rounds_for "$ISSUE")/$MAX_DRIFT_ROUNDS drift round(s) spent)."
    else
    case "$FINAL_VERDICT" in
      "APPROVE"|"APPROVE WITH NITS")
        # WHO MERGES IT (PR #33 review, finding 2). This line closed every approved
        # run with "waits on founder merge" -- two lines under the same run's
        # "auto-merge armed on PR #N". Nobody waits; GitHub merges it. The closing
        # line is the one an operator scans, so it reports the state the arm above
        # actually reached instead of the one that was true before this worker
        # armed anything. Three outcomes, three sentences: a hedge that covered all
        # of them would make the healthy case unreadable.
        case "$AUTOMERGE" in
          armed)
            say "$ISSUE converged: $FINAL_VERDICT after $ROUNDS round(s); PR #$PR_NUM has auto-merge armed -- GitHub merges it once every required check is green, no human merge needed" ;;
          held)
            say "$ISSUE: $FINAL_VERDICT after $ROUNDS round(s); PR #$PR_NUM is approved, not armed: the PRD OS order did not close (${ROAD_WHY:-no reason read})" ;;
          unarmed)
            say "$ISSUE converged: $FINAL_VERDICT after $ROUNDS round(s); PR #$PR_NUM is NOT armed and waits on a human merge: gh pr merge --auto --squash $PR_NUM" ;;
          *)
            say "$ISSUE converged: $FINAL_VERDICT after $ROUNDS round(s); PR #$PR_NUM -- gh could not read its auto-merge state this run, so check it landed; if it sits green: gh pr merge --auto --squash $PR_NUM" ;;
        esac ;;
      "REQUEST CHANGES"|"BLOCK")
        say "$ISSUE: $FINAL_VERDICT (round $ROUNDS) -- rework via: kipi work --apply --issue $ISSUE" ;;
      *)
        if [ -n "$REVIEW_REFUSAL" ]; then
          say "$ISSUE: $REVIEW_REFUSAL"
        else
          say "$ISSUE: no verdict recorded for PR #$PR_NUM (round $ROUNDS) -- review may have died; see $REVIEWS_DIR"
        fi ;;
    esac
    fi
  else
    say "no PR found for $BRANCH; nothing to review"
    # A RUN THAT PRODUCED NOTHING IS A FAILED ATTEMPT (ASK-221, 2026-07-30).
    #
    # MAX_ATTEMPTS used to count only runs where `claude` exited non-zero (the
    # note at the top of this file said so deliberately). But the agent can exit
    # 0 having written nothing at all, and that outcome was invisible to the
    # counter: no bump, ledger stays {}, the issue reads `attempt 1/3` forever
    # and is immediately re-dispatchable. It never becomes stuck, so it never
    # stops costing budget.
    #
    # Measured on the founder's machine for budget day 2026-07-30: the loop spent
    # its ENTIRE 3-issue budget on this. 14:15 ASK-149, 14:30 ASK-149 again
    # (third dispatch of that issue overall), 14:45 ASK-148 -- every one exiting
    # `ok` with zero commits, zero dirty files and no remote branch, then
    # converge STOP exit-7. Three unattended dispatches, no PR, and therefore no
    # review and no verdict record on a day the loop ran to its cap.
    #
    # Bumping here reuses the mechanism that already exists rather than adding a
    # new one: three no-output runs mark the issue stuck and a human decides,
    # which is the correct terminal state for "the agent cannot make progress on
    # this spec". The cost of getting it wrong is bounded and visible -- a stuck
    # issue is reported, whereas the current behaviour is silent budget burn.
    #
    # EXCEPT WHEN THE RUN REFUSED. A refusal with no diff is the correct answer,
    # not a failed attempt -- the same reasoning stated at the sentinel above,
    # enforced here because the refusal path now REACHES this line instead of
    # `continue`-ing past it. Without this guard the fall-through would silently
    # start counting every refusal as a failure and mark a correctly-refused
    # issue STUCK after three, which is the founder-queue routing the whole of
    # ASK-275 removed.
    if [ -n "$REFUSED" ]; then
      RUN_RESULT="refused-$REFUSED"
      [ -z "$LABEL_LOST" ] || RUN_RESULT="$RUN_RESULT-unlabelled"   # stall-check.py counts an unknown result as a failure
      say "$ISSUE: refused ($REFUSED) and left no PR -- nothing to review, and a refusal is not a failed attempt"
      # SAY SO WHERE converge CAN READ IT (PR #192 review round 2). converge
      # stops at exit-7 on "no PR" and charges an attempt when nothing else did.
      # It cannot tell this refusal from an interrupted worker: both leave the
      # counter untouched and no PR. Without a durable marker three CORRECT
      # refusals reach the 3-attempt cap and the issue is falsely marked stuck --
      # the founder-queue routing ASK-275 removed, re-entering from the driver.
      # The sentinel files cannot carry it: they are deleted before this line.
      # The ledger can -- both scripts already share it, through one locked writer.
      python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" refused_no_pr >/dev/null 2>&1 || true
    elif [ -n "$ALREADY_DONE_WHY" ] && already_done_exit "$ISSUE" "$TREE" "$ALREADY_DONE_WHY"; then
      RUN_RESULT="already-done"
      # A VERIFIED NO-OP IS A CORRECT ANSWER, NOT A FAILED ATTEMPT (ASK-7448).
      # already_done_exit posted the evidence, moved the issue to Done and set
      # already_done_no_pr, which converge reads so it charges no attempt either.
      # When it returns 1 (a diff exists, or Linear refused) this falls through to
      # the bump below: the old behaviour, which retries rather than closes.
      :
    elif [ -n "$RUN_WIP" ]; then
      RUN_RESULT="timeout"
      # The timeout was charged once at step 4; a second charge here for "no PR"
      # would spend two of three attempts on one killed run.
      say "$ISSUE: WIP saved on $BRANCH; the timeout is this run's one charged attempt"
    elif [ -n "$CLOSED_HEAD_FAULT" ]; then
      RUN_RESULT="env-halt"
      # A closed-head read that failed (gh, or the ladder would not load) is the
      # machine's, not this ticket's: env_halt so converge charges nothing.
      say "$ISSUE: no attempt charged: $CLOSED_HEAD_WHY; the next run asks again"
      python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" env_halt >/dev/null 2>&1 || true
    elif SHAPE_KEY="$(fault_shape_key "$COMMIT_REFUSED_WHY")" \
         && fault_shape_seen "$STATE_DIR" "$ISSUE" "$SHAPE_KEY"; then
      RUN_RESULT="env-halt"
      # The same refusal on its third ticket inside the hour is the machine's, not
      # this ticket's (ASK-7806, env-failure-lib.sh). Held the way step 4a holds a
      # marked line: env_halt so converge charges nothing, the halt file so the
      # loop's one page fires, and the loop stops after this issue.
      say "$ISSUE: NOT ATTEMPTED -- $SHAPE_KEY on $ENV_SHAPE_TICKETS different tickets inside ${ENV_SHAPE_WINDOW_S}s is the machine's fault. No attempt charged; halting the run."
      python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" env_halt >/dev/null 2>&1 || true
      python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" halted_pickup_noted >/dev/null 2>&1 || true
      printf '%s|%s|%s' "$ISSUE" "$DONE" "the same no-PR fault ($SHAPE_KEY) on $ENV_SHAPE_TICKETS different tickets inside an hour" > "$ENV_HALT_FILE" 2>/dev/null || true
      SHAPE_HALT=1
    else
      if [ -n "$COMMIT_REFUSED_WHY" ]; then RUN_RESULT="commit-refused"; elif [ -n "$CUT_FAILED" ]; then RUN_RESULT="cut-failed"; elif [ -n "$CLOSED_HEAD_WHY" ]; then RUN_RESULT="$(no_pr_route "$CLOSED_HEAD_WHY" | cut -f1)"; else RUN_RESULT="no-diff"; fi
      # The refused commit IS the reason when there is one (ASK-7748); converge
      # reads this why back and routes on it (no-pr-reason-lib.sh).
      bump_attempt "$ISSUE" "${COMMIT_REFUSED_WHY:-${CLOSED_HEAD_WHY:-${STANDIN_WHY:-run exited 0 but opened no PR on $BRANCH (no output)}}}"
      N3="$(attempts_for "$ISSUE")"
      if [ "${N3:-0}" -ge "$MAX_ATTEMPTS" ]; then
        requeue_issue "$ISSUE" cap "run exited 0 and opened no PR, attempt $N3 of $MAX_ATTEMPTS"
        # cap-ladder.py is switched off since 2026-12-25, so this cap needs a next step that runs.
        # Once per ticket: the rewritten ticket gets its attempts back, or the worker would skip it for good.
        if [ "$RUN_RESULT" = "order-refused" ] && python3 "$LEDGER" "$ATTEMPTS" claim-flag "$ISSUE" order_redrafted >>"$LOG" 2>&1; then
          road_drop_order || say "WARN: $ISSUE keeps its refused order, so the next build is judged by the old text"
          hand_to_drafter "$ISSUE" "$ROAD_WHY" "the order's check refused the change $N3 times." "Why: $ROAD_WHY. The commits stay on $BRANCH. Next: linear-dor-drafter.py re-scopes the ticket, now or in its 03:00 run; no action from the founder."
          python3 "$LEDGER" "$ATTEMPTS" refund-attempt "$ISSUE" 0 >>"$LOG" 2>&1 || say "WARN: $ISSUE keeps $N3 attempts, so the worker skips the rewritten ticket"
        fi
      else
        requeue_issue "$ISSUE" fail "run exited 0 and opened no PR, attempt $N3 of $MAX_ATTEMPTS"
      fi
    fi
  fi

  # THE RUN RECORD (ASK-3829). It is written after the push, so head_after is
  # what the PR really carries; a failed read falls back to the local head.
  RUN_PR="${PR_NUM:-${EXISTING_PR:-}}"
  RUN_HEAD_AFTER=""
  if [ -n "$RUN_PR" ]; then
    RUN_HEAD_AFTER="$(pr_head_sha "$RUN_PR")"
    [ -n "$RUN_HEAD_AFTER" ] || RUN_HEAD_AFTER="$(git -C "$TREE" rev-parse HEAD 2>/dev/null || true)"
  fi
  FINISH_PR="${PR_NUM:-${EXISTING_PR:-}}"
  if [ -n "$FINISH_BRANCH" ]; then RUN_KIND=finish; else RUN_KIND=rework; fi
  RECORD_ENV_FAIL="${ENV_FAIL:-}"
  [ -z "${SHAPE_HALT:-}" ] || RECORD_ENV_FAIL="${RECORD_ENV_FAIL:-shared fault halt}"
  [ -z "${CLOSED_HEAD_FAULT:-}" ] || RECORD_ENV_FAIL="${RECORD_ENV_FAIL:-closed head read failed}"
  # Sana's rc is 0 on a refusal. With every second runner down nobody finished the work, and
  # `ran` would let cap-ladder.py close out a finish that never happened (ASK-3817).
  [ -z "${SEAT_DOWN:-}" ] || RECORD_ENV_FAIL="${RECORD_ENV_FAIL:-every second runner is down}"
  write_run_records

  # 6. RELEASE at PR-open, not at close, so a reviewer can pick the tree up.
  # From INSIDE $TREE, matching the claim above. A claim taken in one cwd and
  # released in another does not error: release reads a DIFFERENT lock file,
  # finds nothing, prints "not held" and exits 0 while the real lock sits in the
  # worktree forever, wedging that issue permanently. Asserted by case 3 of
  # test-linear-worker-parallel.sh, which reads the lock files back after the run.
  ( cd "$TREE" && python3 "$CLAIM" release "$ISSUE" --agent "$AGENT" --session "$SESSION" ) >/dev/null 2>&1 || true
  # THE CLOSING LINE MUST NOT SAY "converged" ABOUT A BLOCKED ISSUE. The verdict
  # report above speaks for the PR and is correct about it -- an APPROVE on a
  # partial diff is a real approval of the code that is there. It is not a
  # statement about the ISSUE, which is still held at $REFUSE_LABEL and is not
  # done. The closing line is the one an operator scans, so it says which.
  if [ -n "$REFUSED" ] && [ -n "$REFUSE_LABEL" ]; then
    say "$ISSUE is NOT done: held at $REFUSE_LABEL. Any PR above carries only the half that shipped before the block, and the verdict on it is a verdict on that half."
  elif [ -n "$REFUSED" ]; then
    # A refusal that was NOT parked: no second runner answered, so no label was
    # applied. Saying "held at " with nothing after it reads as a bug in the
    # line rather than the fact it is reporting.
    say "$ISSUE is NOT done and is NOT held: no label was applied, so it returns to the pool. Any PR above carries only the half that shipped before the block."
  fi
  # A REFUSAL COSTS A TURN, NOT A DISPATCH. This was a `continue` before the
  # DONE++ at the sentinel above; the fall-through moved the skip here so the
  # budget semantics are unchanged while the review is no longer skipped with
  # them. When the worker holds the pool (no --issue), the loop moves straight to
  # the next ready issue and spends its budget on one that can actually yield a
  # diff.
  # A shape halt at step 5 stops the loop here, after the claim release (ASK-7806).
  # It flushes first: the flush below must stay the body's last line (the loop is
  # the right side of a pipe, so a flush after `done` is dead).
  [ -z "${SHAPE_HALT:-}" ] || { flush_run_tokens ""; break; }
  [ -n "$REFUSED" ] || DONE=$((DONE+1))
  flush_run_tokens "$PR_NUM"
done

# THE ONE ALERT (ASK-873). Fired here rather than at the point of detection so
# it can state how many issues went UNATTEMPTED -- that number is only knowable
# once the loop has stopped. One machine-wide condition, one ticket, naming what
# a human would otherwise reconstruct from eleven identical TERMINAL lines.
rm -f "$RUN_OUT_FILE" 2>/dev/null || true
if [ -f "$ENV_HALT_FILE" ]; then
  HALT_RAW="$(cat "$ENV_HALT_FILE" 2>/dev/null)"
  # CONSUMED ON READ. The marker has now done its whole job, and leaving it on
  # disk is how a run's halt outlives the run: the path is per-pid, so a recycled
  # pid would find a stale marker, and the clear-before-the-loop is then the only
  # thing standing between a dead run's outage and a live run's exit 9.
  rm -f "$ENV_HALT_FILE" 2>/dev/null || true
  HALT_ISSUE="${HALT_RAW%%|*}"
  HALT_REASON="${HALT_RAW#*|*|}"
  HALT_DONE="$(printf '%s' "$HALT_RAW" | cut -d'|' -f2)"
  # BOUNDED BY --limit, NOT BY THE QUEUE LENGTH. The run would never have
  # reached more than LIMIT issues, so counting every ready issue behind the
  # halt reports a number the run-log contradicts -- the ticket arguing with its
  # own evidence (the same correction PR #198 took on the heartbeat's count).
  UNATTEMPTED="$(printf '%s' "$PICKED" | python3 -c '
import json, sys
halt, done, limit = sys.argv[1], int(sys.argv[2] or 0), int(sys.argv[3] or 0)
ids = [i["id"] for i in json.load(sys.stdin)["ready"]]
behind = len(ids) - (ids.index(halt) + 1) if halt in ids else 0
budget = max(0, limit - done - 1)
print(max(0, min(behind, budget)))
' "$HALT_ISSUE" "$HALT_DONE" "$LIMIT" 2>/dev/null || echo 0)"
  # THE LOCAL LINE IS UNCONDITIONAL. Whatever the paging decision below, this
  # run's own log has to say why it stopped, or a reader tracing a quiet exit 9
  # finds nothing at all.
  # A shape halt's runner answered (PR #1382 review, minor): its line names a shared fault.
  case "$HALT_REASON" in
    "the same no-PR fault ("*) HALT_WHAT="a shared check or route failed the same way" ;;
    *) HALT_WHAT="the runner itself is unavailable" ;;
  esac
  say "worker: HALTED on $HALT_ISSUE -- $HALT_WHAT ($HALT_REASON). $UNATTEMPTED issue(s) not attempted."
  # A DISK HALT FILES NOTHING HERE (ASK-3648, PR #656 review round 2, finding 3).
  # The claim below is one condition-free slot (env-alert.claim), so a disk halt
  # taking it would swallow a usage-limit page for up to ENV_OUTAGE_MAX_AGE.
  # A free-disk level files no ticket or page anywhere (ASK-7790 ruling);
  # kipi-dispatch.sh logs the hold as its DISK FLOOR line.
  case "$HALT_REASON" in
    "the disk is under the worktree floor"*)
      say "worker: disk-floor halt; nothing filed: kipi-dispatch.sh logs the DISK FLOOR hold (ASK-7790 ruling)"
      exit 9 ;;
    # A SHAPE HALT IS NOT A DEAD RUNNER (ASK-7806, PR #1382 review). The runner
    # answered; a shared check or route failed the same way on 3 tickets. Same
    # claim and same exit as below, words that name what to fix.
    "the same no-PR fault ("*)
      if env_alert_claim "$STATE_DIR" "$ENV_OUTAGE_MAX_AGE"; then
        python3 "$SYNC" progress "$HALT_ISSUE" \
          "**Not charged.** $HALT_REASON, so the fault is shared, not this issue's. No attempt was charged and the dispatcher halted. Fix the shared check or route; this issue is picked up normally after that." \
          --agent "$AGENT" >/dev/null 2>&1 || true
        bash "$NOTIFY" "kipi worker: dispatch HALTED on $HALT_ISSUE: $HALT_REASON. No attempts were charged. Fix the shared check or route, not the tickets; $UNATTEMPTED issue(s) behind it were not attempted." 2>/dev/null || true
      else
        say "worker: this condition is already filed by another run; not filing a duplicate ticket for it"
      fi
      exit 9 ;;
  esac
  # ONE PAGE PER CONDITION, NOT ONE PER RUN (Codex round 5 on PR #200, major).
  # The alert above was already "one per run", and a run is the wrong unit for a
  # fact about the MACHINE: concurrent workers each meet the same dead account
  # and each file a ticket, and at the 15-minute tick the measured six-hour
  # outage was 24 halted runs. The claim is shared across processes on purpose --
  # the exact opposite of $ENV_HALT_FILE and $RUN_OUT_FILE above, because those
  # carry this RUN's state and this carries the machine's. See env-failure-lib.sh
  # for why mkdir and not a flag file, and for how the claim is released.
  if env_alert_claim "$STATE_DIR" "$ENV_OUTAGE_MAX_AGE"; then
    python3 "$SYNC" progress "$HALT_ISSUE" \
      "**Not attempted.** The runner itself was unavailable ($HALT_REASON), which is a condition of the machine and not of this issue. No attempt was charged and the dispatcher halted rather than marching the rest of the queue into the same dead environment. It will be picked up normally once the runner is available. (One note per outage: later halts during the same outage stay silent.)" \
      --agent "$AGENT" >/dev/null 2>&1 || true
    bash "$NOTIFY" "kipi worker: dispatch HALTED, the runner itself is unavailable ($HALT_REASON). $HALT_ISSUE was not attempted and neither were $UNATTEMPTED issue(s) behind it -- one machine-wide condition, not one fault per issue. No attempts were charged. Nothing to fix per issue; the loop resumes on its own when the runner is available." 2>/dev/null || true
  else
    say "worker: this condition is already filed by another run; not filing a duplicate ticket for it"
  fi
  # 9, THE EXISTING INFRA CODE, never 0. ASK-184 pinned that a failed run must
  # not report success to launchd or fleet-health-daily.py's launchd-failing
  # detector goes blind to this job, and a halt is a failed run: the dispatcher
  # stopped early with work still ready. It is not 1 (usage error) for the same
  # reason the git-fetch guard is not: a caller has to be able to tell a dead
  # environment from a bad invocation.
  exit 9
fi

# THE STATE CHANGE BACK UP, and it is what keeps the guard above a dedupe rather
# than a mute. Reaching this line means the loop finished with no environmental
# halt, so this run OBSERVED a working runner -- the closest thing to an
# "outage ended" event that exists, since nothing tells us when the account
# resets. Releasing here re-arms the edge, so the next outage pages again.
# ONLY IF THIS RUN ACTUALLY REACHED THE RUNNER (PR #421 round 5): finishing the
# loop is not the same as observing a working runner when every issue was
# skipped before dispatch. See $RUNNER_OK_FILE.
if [ -f "$RUNNER_OK_FILE" ]; then
  env_alert_release "$STATE_DIR"
fi
rm -f "$RUNNER_OK_FILE" 2>/dev/null || true
say "worker: run complete"
# The `exit 0` below is the last statement INSIDE the ASK-351 brace, and it has to
# stay last and stay unconditional: it is what stops bash from ever reading this
# file again. See the header. Nothing may be added below the closing brace.
exit 0
}
