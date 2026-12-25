#!/usr/bin/env bash
# THE review agent for every PR in this fleet. Fresh eyes, adversarial, reproducer-or-it-didn't-happen.
#
# WHO IT IS
# ---------
# A senior staff engineer from Meta who has never seen this codebase. That
# persona is chosen for two specific properties, not for flavour:
#
#   FRESH EYES. It has no memory of why anything here is the way it is, so it
#   cannot be talked out of a finding by a comment that says "this is fine". The
#   author of this repo (and the agent that wrote the PR) share one mental model;
#   a reviewer inside that model re-derives the same blind spots. Measured on this
#   very fleet 2026-07-26: a hand-rolled test fixture used a JSON key no producer
#   emits, so a mutex's remote half never fired while its suite stayed green. Only
#   an outsider checking the real payload caught it.
#
#   OPERATIONAL BAR. Meta staff review is about what happens at 3am: blast
#   radius, failure modes, what pages a human, what cannot be rolled back. This
#   fleet runs unattended agents against permanent Linear objects and a public
#   repo. That is exactly the bar it needs.
#
# THE STANDING RULE
# -----------------
# EVERY finding must ship a RUNNABLE REPRODUCER that was actually executed. A
# finding with no repro is an opinion and is rejected at triage. This is not
# politeness: the substitute reviewer earned its keep on 2026-07-25 and 07-26 by
# producing repros, and the same discipline is what stops an adversarial reviewer
# from generating plausible-sounding noise.
#
# PROVENANCE
# ----------
# Reviews are recorded as `claude-adversarial`, which findings_writer.py accepts
# as a REVIEWER_SOURCE. It did not before 2026-07-26: a Claude reviewer had to
# either stamp `codex-adversarial` (a false record) or skip the stamp and never
# approve. In a repo whose thesis is receipts, the honest token had to exist first.
#
# TWO ENGINES, ONE SCRIPT -- CLAUDE IS THE ONE THAT GATES (founder-directed 2026-09-06)
# ---------------------------------------------------------------------------------
# THIS REVERSES the 2026-07-29 directive recorded below. Founder, 2026-09-06, said
# twice: "forget codex use claude for fallback" / "forget codex go with the claude
# fallback". So claude is now THE reviewer: it owns `kipi/reviewer-approved` and
# writes the ONE verdict record converge.sh and linear-worker.sh gate on. codex keeps
# the same script but posts an ADVISORY `kipi/codex-approved` out of the gate's way.
#
# THE COST IS REAL AND IS ACCEPTED, not overlooked. Sana (the PR author) is Claude, so
# a Claude reviewer shares her lab and model family and re-derives her blind spots;
# fresh context is not an independent mind. That was the whole argument for the
# 2026-07-29 directive, "codex with gpt-5.6 as a sr. staff swe at Meta is the agent
# that checks sana's work", and it is still true. What changed is availability, not
# the argument. Restoring independence is `KIPI_REVIEW_ENGINE=codex
# KIPI_REVIEW_PRIMARY_ENGINE=codex`, both together, or flipping the two defaults back.
#
# WHY IT CHANGED, measured 2026-09-06 as three stacked failures each masking the next:
# ~/.codex/config.toml asked for `gpt-6-astra` when the fleet is on Sol; codex-cli
# 0.147.0 was too old for that model and returned HTTP 400; and underneath both, the
# workspace is OUT OF CREDITS, which `gpt-5.6-sol` returns too. `codex exec` exits 0
# on all three, so two sessions reviewed for a full evening on the Opus fallback and
# nothing said so. An engine that fails silently cannot hold a required gate.
#
# BOTH DEFAULTS MOVE TOGETHER OR THE GATE WEDGES. The branch below posts
# `kipi/reviewer-approved` only when ENGINE equals PRIMARY_ENGINE. Setting
# KIPI_REVIEW_ENGINE=claude alone leaves PRIMARY_ENGINE=codex, so every review lands
# on the advisory context and every open PR waits forever on a status nobody posts.
#
# THERE IS NO FALLBACK IN THE NEW DIRECTION, and saying so plainly is the point.
# The Opus fallback and the whole DEGRADED apparatus hang off the codex branch:
# codex down -> claude fills the slot -> the status says DEGRADED. With claude
# PRIMARY that branch is only reachable on an advisory `--engine codex` hand-run,
# so a claude outage has nothing behind it. That is the SAFE direction and not an
# oversight: the primary path exits non-zero and posts NO status, and absent is
# not approved, so a claude outage holds PRs instead of greening them. It is not
# a second lab either way -- codex is out of credits, so a codex fallback would
# fail at exit 0, which is the outage this flip exists to end. Restoring a real
# fallback means restoring codex, which is the same act as restoring independence.
#
# It is a FLAG, not a second script, on purpose: sha capture (ASK-216), verdict
# derivation from labelled severities, the commit-status post (ASK-217) and
# spillover capture all stay shared and identical. A separate codex script would
# be a second writer with its own semantics -- the defect class this repo keeps
# finding. What the engine changes is exactly three things: which binary runs,
# which status context it posts, and which directory its artifacts land in.
#
# Usage:  pr-review-agent.sh <pr-number> [--issue ASK-nnn] [--post]
#                            [--engine claude|codex] [--full | --base <sha>]
#         --post also comments the review on the PR and the Linear issue.
#         DEFAULT (ASK-5093): reviews only `git diff <last reviewed sha> <head>`,
#         the sha read from this engine's verdict record; with no usable record,
#         a base that is not an ancestor, or nothing new since it, it reads the
#         whole PR and logs why. --full forces the whole PR. --delta is accepted
#         as a no-op (it was the opt-in flag before delta became the default).
#         --base <sha> names the base directly; it is trusted as the caller's
#         last reviewed sha. Either way the verdict and kipi/reviewer-approved
#         land on the head. With --base, an empty delta or a base equal to the
#         head refuses: no review runs.
#         On a PUBLIC repo the PR comment is the verdict and finding counts
#         only, never the review text or the diff (ASK-2893).
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# git grep without gigabytes of memory (ASK-7562). A missing wrapper leaves the plain git.
[ ! -x "${HOME:-}/.local/state/kipi/shims/git" ] || export PATH="$HOME/.local/state/kipi/shims:$PATH"
DISK_FLOOR_PY="$SCRIPT_DIR/worktree-disk-floor.py"   # ASK-3648, read by review_worktree
# Review copies leave out pictures the repository says no build needs.
LEAN_TREE_SH="$SCRIPT_DIR/lean-tree.sh"
SKEL="$(cd "$SCRIPT_DIR/../../.." && pwd)"

# REFUSE unless SKEL is actually a repo root. `../../..` encodes "this script
# lives exactly 3 levels below the root" and nothing ever asserted it. A copy
# dropped 2 levels deep (.pr28rev/scripts/) overshoots by one and lands OUTSIDE
# the repo: on 2026-08-04 one resolved to the checkout's PARENT directory (the
# one holding every project), which is
# not a git repo, so `gh pr diff` returned nothing and the model formed a
# verdict from the prompt alone -- then that empty review was posted as a
# passing commit status. Measured 2026-08-05: 79 of 102 copies on this box
# resolve SKEL to a non-repo.
#
# Every downstream check that could have caught it degrades to "warn and
# proceed" (a reviewer that cannot fetch should not wedge the loop), and codex's
# own repo check is disabled by --skip-git-repo-check. So the assertion has to
# be here, at the point of resolution, and it has to REFUSE. Reviewing nothing
# and reporting APPROVE is worse than not running: it manufactures evidence.
#
# Compares against the toplevel rather than just `rev-parse` succeeding, because
# a path merely INSIDE a repo would otherwise pass while reviewing a subtree.
#
# Both sides are resolved to PHYSICAL paths before comparing. `pwd` keeps
# symlinks while git reports the real path, so on macOS a repo under /var
# resolves to /var/... on one side and /private/var/... on the other and a naive
# string compare refuses a perfectly good canonical checkout. A guard that false
# -refuses gets switched off, and a gate that is off protects nothing. Caught by
# this guard's own test on first run (2026-08-05).
_SKEL_TOPLEVEL="$(git -C "$SKEL" rev-parse --show-toplevel 2>/dev/null || true)"
if [ -n "$_SKEL_TOPLEVEL" ]; then
  _SKEL_TOPLEVEL="$(cd "$_SKEL_TOPLEVEL" 2>/dev/null && pwd -P || echo "$_SKEL_TOPLEVEL")"
fi
_SKEL_PHYS="$(cd "$SKEL" && pwd -P)"
if [ -z "$_SKEL_TOPLEVEL" ] || [ "$_SKEL_TOPLEVEL" != "$_SKEL_PHYS" ]; then
  echo "REFUSING: resolved review root is not a git repository root." >&2
  echo "  script:        ${BASH_SOURCE[0]}" >&2
  echo "  resolved root: $SKEL" >&2
  echo "  git toplevel:  ${_SKEL_TOPLEVEL:-<not a git repository>}" >&2
  echo "This script must live exactly 3 levels below the repo root" >&2
  echo "(<repo>/q-system/.q-system/scripts/). Run the canonical copy, not a" >&2
  echo "copy inside a review-scratch tree." >&2
  exit 2
fi
unset _SKEL_TOPLEVEL _SKEL_PHYS

# AN OLD LANE COPY HANDS OVER TO THE DEPLOYED REVIEWER (ASK-7444). A fix to this script reached a
# hand-started review only when the lane took main: on 2026-12-23, half an hour after the fix for
# 100 needless GitHub reads per review was deployed, a review from a lane still made them, and 33
# lane copies were old. Kept on its own copy: a lane that changes the reviewer (its test drives
# must run what it wrote), a copy that is not behind the deployed one, and any checkout of another
# git store, which is what every fixture and every instance is.
hand_over_to_deployed() {
  local dep base d="q-system/.q-system/scripts"
  dep="${KIPI_REVIEW_DEPLOYED:-$HOME/.local/state/kipi/dispatch/kipi-system}"
  [ -z "${KIPI_REVIEW_HANDED_OVER:-}" ] && [ -f "$dep/$d/pr-review-agent.sh" ] || return 0
  [ "$(git -C "$SKEL" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" = \
    "$(git -C "$dep" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" ] || return 0
  dep="$(cd "$dep" && pwd -P)"
  base="$(git -C "$SKEL" merge-base HEAD "$(git -C "$dep" rev-parse HEAD 2>/dev/null)" 2>/dev/null)" || return 0
  set -- "$dep" "$base" "$d/pr-review-agent.sh" "$d/*-lib.sh" "$d/fleet-run.sh" "$d/model_route.py"
  shift 2
  git -C "$dep" diff --quiet "$base" HEAD -- "$@" && return 0   # the deployed copy has nothing newer
  git -C "$SKEL" diff --quiet "$base" -- "$@" || return 0       # this lane changes the reviewer
  HAND_OVER_TO="$dep/$d/pr-review-agent.sh"
}
HAND_OVER_TO=""; hand_over_to_deployed
if [ -n "$HAND_OVER_TO" ]; then
  echo "pr-review-agent: this copy is older than the deployed reviewer, so the deployed one runs: $HAND_OVER_TO" >&2
  # The PR stays the same one: --repo goes along, and without it both copies resolve to this repo.
  export KIPI_REVIEW_HANDED_OVER=1
  exec bash "$HAND_OVER_TO" "$@"
fi
SYNC="$SCRIPT_DIR/linear-sync.py"
OUT_DIR="$HOME/.config/kipi/pr-reviews"
# KIPI_REVIEW_TIMEOUT overrides the cap for one run (ASK-4511). It was hardcoded,
# so a review that needed a probe or a shorter proof run could not be bounded
# without editing the script. A value that is not a positive integer falls back
# to 2400: a cap of 0 or a string would kill the engine at once or crash
# run_bounded, and either reads as "the reviewer is down".
TIMEOUT_SECONDS="${KIPI_REVIEW_TIMEOUT:-2400}"
case "$TIMEOUT_SECONDS" in ''|*[!0-9]*|0) TIMEOUT_SECONDS=2400 ;; esac
# Floor of 300: a cap of 1 to 5 seconds is a positive integer but kills the
# engine before it can read the diff, and that reads as "the reviewer is down".
if [ "$TIMEOUT_SECONDS" -lt 300 ]; then
  echo "KIPI_REVIEW_TIMEOUT=$TIMEOUT_SECONDS is below the 300s floor; using 2400" >&2
  TIMEOUT_SECONDS=2400
fi
NOTIFY="${KIPI_NOTIFY:-$SCRIPT_DIR/slack-notify.sh}"

# PIN THE REVIEWER'S IDENTITY. Before ASK-221 the claude engine passed no
# --model and silently inherited whatever the calling session defaulted to, so
# "the reviewer" was a different model depending on who woke it. A reviewer whose
# identity drifts cannot be reasoned about: the severity anchors are calibrated
# against a specific bar, and a weaker model drops exactly the subtle findings
# that earn this thing its keep. Env-overridable so a model bump is a config
# change, not an edit to a script that gates every PR in the repo.
#
# THE PIN IS THE ROUTING TABLE NOW (ASK-4013, founder 2026-11-08: "make that a
# rule in code"). It was an env var the dispatch plist set to Sonnet and the
# hosted workflow copied, so the table could not have decided anything. Nothing
# reads that var any more. This first read is the table's answer for a PR whose
# files are not known yet (class unknown, Opus); the class pick after pr.diff
# below replaces it. Empty only if python itself is broken: the opus alias then.
CLAUDE_MODEL="$(python3 "$SCRIPT_DIR/model_route.py" pick --job review --seat claude 2>/dev/null)"
CLAUDE_MODEL="${CLAUDE_MODEL:-opus}"
# THE REVIEW CHAIN (RULE-2026-12-19-ROUTE, ASK-7393; the fork is ASK-7844). A change with
# any code: Codex on the primary login, Codex on the second login, Kimi with a shell while its
# test receipt passes the bar, then the Claude seat above.
# A text-only change: Kimi, then the Claude seat, which is a seat of that chain too: a text
# that Kimi built or could not read was held by converge.sh as DEGRADED (ASK-7844). Read
# from the routing table, one link per line, once pr.files is known; a call with no files
# gets the code chain. A reply with no `provider:` link (KIPI_ROUTE_SEAT=claude, or a table
# with no route) is the Claude seat alone: the pre-route reviewer, not degraded.
review_chain() {  # review_chain [model_route.py pick args...]
  local c
  c="$(python3 "$SCRIPT_DIR/model_route.py" pick --job review "$@" 2>/dev/null | grep -E '^(codex|bedrock|claude):' | tr '\n' ' ')"
  echo "${c:-claude:seat}"
}
REVIEW_CHAIN="$(review_chain)"
CHAIN_BY=""
# The one door to a fleet `claude -p` (ASK-4311): it reads the API key from the
# Keychain, meters the run's own reported cost, and fails over key 1 to key 2.
# Defined here beside the model so both halves of "how this reviewer runs" sit
# together. Resolved as a path, never as a key: nothing in this file holds one.
#
# THE OFF SWITCH IS RESOLVED HERE TOO, not only inside fleet-claude.sh: with
# KIPI_FLEET_API_KEYS=0 the call is the pre-ASK-4311 `env -u ANTHROPIC_API_KEY
# claude` byte for byte, so it works in a test skeleton that copies this file
# without the shim (rc=127 in 9 reviewer suites at c7650286 before this).
# ASK-6059 (PR #959 review): the plan path below skips fleet-claude.sh; the connectors switch comes from fleet_door.py.
_hx="$(python3 -I -S "$SCRIPT_DIR/fleet_door.py" headless-exports)" || echo "pr-review-agent: connectors policy NOT applied (fleet_door.py failed)" >&2; eval "$_hx"
if [ "${KIPI_FLEET_API_KEYS:-1}" != "0" ]; then
  FLEET_CLAUDE="${KIPI_FLEET_CLAUDE:-$SCRIPT_DIR/fleet-claude.sh}"
  [ -x "$FLEET_CLAUDE" ] || FLEET_CLAUDE="bash $SCRIPT_DIR/fleet-claude.sh"
else
  echo "pr-review-agent: KIPI_FLEET_API_KEYS=0 -- the review bills the PLAN, not the API credit" >&2
  # The plan is a LOGIN: a limit on one is answered by the other (RULE-2026-11-30-S,
  # ASK-6053). Raw only when the helper is not beside this file, which is a test
  # skeleton that copied this script alone; said on stderr so it is never silent.
  if [ -f "$SCRIPT_DIR/claude_failover.py" ]; then
    FLEET_CLAUDE="bash $SCRIPT_DIR/claude-failover.sh --caller pr-review-agent -- claude"
  else
    echo "pr-review-agent: claude_failover.py missing beside this script -- no login failover" >&2
    FLEET_CLAUDE="env -u ANTHROPIC_API_KEY claude"
  fi
fi
CODEX_MODEL="${KIPI_REVIEW_CODEX_MODEL:-gpt-5.6-sol}"
# Verdict semantics live in ONE place, shared with the worker. Two scripts each
# grepping the review prose with their own regex is two readers with different
# semantics -- the defect class review round 2 flagged on this very PR line.
. "$SCRIPT_DIR/pr-verdict-lib.sh"
# THE ONE SLUG DERIVATION (ASK-738).
. "$SCRIPT_DIR/repo-slug-lib.sh"
# The outage classifier the worker uses (PR #421 round 16): a limit refusal here
# is the machine's, not an unusable review. See the claude dispatch below.
. "$SCRIPT_DIR/env-failure-lib.sh"
. "$SCRIPT_DIR/reviewer-token-lib.sh"
# The lean half of the claude line (ASK-4743): default on; KIPI_REVIEW_LEAN=0 is the old line.
. "$SCRIPT_DIR/review-lean-lib.sh"
review_lean_args "$SCRIPT_DIR"
# Approval by risk (ASK-7787): a HIGH-risk approval waits for a second signal.
[ -f "$SCRIPT_DIR/review-risk-lib.sh" ] && . "$SCRIPT_DIR/review-risk-lib.sh"



# CODEX BY DEFAULT. Env-overridable so a codex outage long enough to matter is a
# config change (`KIPI_REVIEW_ENGINE=claude`), not an edit to the script that
# gates every PR in the repo.
PR=""; ISSUE=""; POST=0; ENGINE="${KIPI_REVIEW_ENGINE:-claude}"; TARGET_REPO_ARG=""
REVIEW_BASE_ARG=""; DELTA=1; FULL=0; BASE_FLAG=0
REPLAY=0; REPLAY_HEAD=""; REPLAY_ROUND=""; REPLAY_OUT=""; REPLAY_BEFORE=""; GATE_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --issue)  shift; ISSUE="${1:-}" ;;
    # DELTA ROUNDS (ASK-3884). --base names the last reviewed sha; --delta reads
    # it from this engine's own verdict record. Neither given is a full review,
    # exactly as before. Resolved below, next to the PR fetch.
    --base)   shift; REVIEW_BASE_ARG="${1:-}"; BASE_FLAG=1 ;;
    # DELTA IS THE DEFAULT (ASK-5093). It was opt-in through --delta and no
    # caller passed it: linear-worker.sh called this bare, and consulting PR
    # #578 got three whole-PR reviews on 2026-11-14. --delta stays a no-op so an
    # old caller keeps working; --full is the one way to force a whole read.
    --delta)  : ;;
    --full)   FULL=1; DELTA=0 ;;
    --engine) shift; ENGINE="${1:-}" ;;
    # WHICH REPO THE WORK IS IN (ASK-738). $SKEL is where this CODE lives; it is
    # not where the PR lives. Before this argument the two were the same
    # variable, so a review of an external PR number resolved against the home
    # repo -- and if that number existed there, the wrong repository's code was
    # reviewed and got the verdict and the commit status.
    --repo)   shift; TARGET_REPO_ARG="${1:-}" ;;
    --post)   POST=1 ;;
    # Re-run the gate on the head's RECORDED verdict, never a model (ASK-7787): cap-ladder.py's
    # risk_sweep, for a held head whose second seat died or was refused. See below.
    --gate-only) GATE_ONLY=1 ;;
    # REPLAY (ASK-6627 job 1): re-run the reviewer on a FROZEN past commit to
    # compare two prompts. Writes only --replay-out and <out>.json. No status, no
    # comment, no verdict record, no round-counted file, no cap, no spillover.
    --replay)        shift; REPLAY=1; REPLAY_HEAD="${1:-}" ;;
    --replay-round)  shift; REPLAY_ROUND="${1:-}" ;;
    --replay-out)    shift; REPLAY_OUT="${1:-}" ;;
    # Earlier rounds shown to the reviewer are only the review files named before
    # this stamp (YYYYmmdd-HHMMSS), so a replay never sees a later round.
    --replay-before) shift; REPLAY_BEFORE="${1:-}" ;;
    -*) echo "unknown arg: $1" >&2; exit 1 ;;
    *) PR="$1" ;;
  esac
  shift || true
done

# RESOLVED AFTER THE ARGUMENT LOOP, and that placement is the whole point.
# This block first sat above the loop, so it read TARGET_REPO_ARG before the
# loop had parsed it AND before line "PR=\"\"; ISSUE=..." reset it to empty --
# `--repo` was a DEAD FLAG that silently fell through to $SKEL. Caught by codex
# on PR #146; my own test missed it because it drove the env form
# (KIPI_TARGET_REPO), which resolves the same either way. A flag with no test
# that exercises the FLAG is an untested flag.
# REVIEW_REPO is the repo UNDER REVIEW. $SKEL stays what it always was: where the
# control code lives. Every git read that asks "does this tree hold the PR"
# targets REVIEW_REPO; every gh call is scoped to its slug. Defaults to $SKEL, so
# every existing caller behaves exactly as before.
# WHAT MODE THIS RUN IS IN, DERIVED ONCE (ASK-758). The OUTWARD side effects --
# the PR comment, the commit status, the Linear post -- are inside `if POST=1`,
# but the verdict line and the closing line are not, so a default invocation
# printed `verdict: APPROVE` and `done` with nothing a human or a required check
# could see. The dry transcript and the real approving transcript were the same
# text; the difference was only discoverable by going and proving zero statuses
# exist. One derivation, appended at both places a reader forms a belief, so the
# two can never disagree about the mode.
#
# THE NOTE SAYS WHAT IS AND IS NOT TRUE, and the first draft got the second half
# wrong: it read "no gate moved". A dry run DOES move a gate. The verdict record
# is written below at the `verdict_record_write_path` call, ~100 lines ABOVE the
# `if [ "$POST" = "1" ]` block -- so it is written on every run -- and that
# record is the one converge.sh:748 and linear-worker.sh:1054 read to decide
# approve-vs-rework. Telling a reader no gate moved is the same silent-dry-run
# defect aimed at the reader who did read the label, and worse, because they
# trusted it. So the note names both halves: what was withheld, and what landed.
if [ "$REPLAY" = "1" ]; then
  [ "$POST" = "0" ] || { echo "--replay never posts: drop --post" >&2; exit 1; }
  printf '%s' "$REPLAY_HEAD" | grep -qE '^[0-9a-f]{40}$' || { echo "--replay needs a full 40-hex commit sha" >&2; exit 1; }
  case "$REPLAY_ROUND" in ''|*[!0-9]*|0) echo "--replay needs --replay-round <n>, n >= 1" >&2; exit 1 ;; esac
  [ -n "$REPLAY_OUT" ] || { echo "--replay needs --replay-out <file>" >&2; exit 1; }
  # A replay reviews with the claude engine only: the codex path writes the shared
  # degraded state and can notify.
  ENGINE=claude
  # No --base means the whole PR at that commit, never a base read from the live record.
  [ "$BASE_FLAG" = "1" ] || { FULL=1; DELTA=0; }
fi
DRY_NOTE=""
[ "$POST" = "1" ] || DRY_NOTE=" (DRY RUN -- nothing posted to GitHub or Linear; the verdict record WAS written and the loop still gates on it; re-run with --post)"

REVIEW_REPO="${TARGET_REPO_ARG:-${KIPI_TARGET_REPO:-$SKEL}}"
# NO REPO NAMED: THE CWD'S REPO, NOT THE SCRIPT'S (ASK-6916). On 2026-12-11
# `pr-review-agent.sh 132 --issue ASK-6875 --post`, run from a client
# worktree, reviewed kipi-system PR #132 (a merged ASK-533 PR), set
# kipi/reviewer-approved=success on it and posted that review to ASK-6875: the
# default was $SKEL whatever the caller's folder. Now a cwd inside a repo whose
# origin slug differs from $SKEL's is the repo under review. Same slug (any
# kipi-system worktree, the dispatcher's own checkout) keeps $SKEL, so those
# callers are byte-for-byte unchanged.
if [ -z "$TARGET_REPO_ARG" ] && [ -z "${KIPI_TARGET_REPO:-}" ]; then
  _cwd_top="$(git rev-parse --show-toplevel 2>/dev/null || true)"
  _slug_reg="${KIPI_SLUG_REGISTRY:-$SKEL/instance-registry.json}"
  if [ -z "$_cwd_top" ]; then
    echo "  note: no --repo and the cwd is not in a git repo; reviewing $SKEL (the script's own checkout)" >&2
  else
    _cwd_slug="$(slug_for_repo "$_cwd_top" "$_slug_reg")"
    _skel_slug="$(slug_for_repo "$SKEL" "$_slug_reg")"
    # Both slugs must resolve. A $SKEL with no origin is a fixture copy run from
    # inside the real tree (test-verdict-usability, test-review-tree-guard): an
    # empty slug "differing" from the cwd's switched those tests onto the live
    # kipi-system repo in the first cut of this change.
    if [ -n "$_cwd_slug" ] && [ -n "$_skel_slug" ] && [ "$_cwd_slug" != "$_skel_slug" ]; then
      REVIEW_REPO="$_cwd_top"
      echo "  note: no --repo; reviewing the cwd's repo $_cwd_slug ($_cwd_top), not the script's own ${_skel_slug:-checkout}" >&2
    elif [ -z "$_cwd_slug" ]; then
      echo "  note: no --repo and the cwd's repo has no resolvable origin; reviewing $SKEL (the script's own checkout)" >&2
    fi
  fi
fi
[ -d "$REVIEW_REPO" ] || { echo "--repo: no such directory: $REVIEW_REPO" >&2; exit 1; }
REVIEW_REPO="$(cd "$REVIEW_REPO" && pwd)"
REVIEW_SLUG="$(slug_for_repo "$REVIEW_REPO" "${KIPI_SLUG_REGISTRY:-$SKEL/instance-registry.json}")"
KIPI_GH_REPO_ARGS="$(gh_repo_args "$REVIEW_SLUG")"
export KIPI_GH_REPO_ARGS
# The prompt below tells the MODEL to run `gh pr view` / `gh pr diff` itself. An
# unscoped instruction there reads another repository's diff no matter what this
# script does, so the scope has to travel INTO the prompt text too.
GH_R_PROMPT=""
[ -n "$REVIEW_SLUG" ] && GH_R_PROMPT="-R $REVIEW_SLUG "
# `gh api` cannot take -R (see post_status). Empty slug keeps the placeholder
# form, which is what every pre-ASK-738 caller and fixture already relies on.
STATUS_REPO_PATH="{owner}/{repo}"
[ -n "$REVIEW_SLUG" ] && STATUS_REPO_PATH="$REVIEW_SLUG"
[ -n "$PR" ] || { echo "usage: pr-review-agent.sh <pr-number> [--issue ASK-nnn] [--post] [--engine claude|codex] [--full | --base <sha>]" >&2; exit 1; }
# NO REVIEW ON THE OLD SETUP (ASK-6893). Gated on $REVIEW_REPO, the repo resolved
# above, not $PWD: the dispatcher runs this from its own checkout (PR #1098 review).
_NSG="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/new-setup-gate.sh"
if [ -f "$_NSG" ]; then bash "$_NSG" reviewer "$REVIEW_REPO" || exit 2; fi

# WHAT THE ENGINE CHANGES. Everything else below this block is shared, which is
# the whole reason this is a flag and not a second script.
#
# TWO SEPARATE DIRECTORY QUESTIONS, deliberately decoupled -- conflating them is
# what made codex non-gating before the founder directive, and naively swapping
# the pair would have introduced a fresh defect in the other direction:
#
#   ENGINE_DIR (reviews + ROUND COUNTER). review_round() globs this repo's own
#   `<owner>_<repo>__pr-<N>-*.md` (ASK-1957; it globbed the legacy `pr-<N>-*.md`
#   and therefore counted nothing at all until then), so
#   an engine reading another engine's review files counts their rounds as its own
#   and arms the anti-re-litigation rule early. Each engine therefore KEEPS its
#   historical directory across this change -- claude's rounds stay in $OUT_DIR,
#   codex's in $OUT_DIR/codex. Nothing about the counters moves.
#
#   VERDICT_DIR (the ONE record the loop gates on). converge.sh:36 and
#   linear-worker.sh:76 both read `$STATE_DIR/pr-reviews/pr-<N>.verdict.json` --
#   the ROOT, not a subdir. So "claude is the gate" means claude writes THAT path,
#   and codex's record moves down into $OUT_DIR/codex to get out of its way.
#   Exactly one engine writes the gating record: single writer, preserved.
#
#   THIS SENTENCE READ THE OTHER WAY ROUND UNTIL 2026-09-06 and is the map people
#   read to understand the contract, so it flips with the defaults rather than
#   being left as an artifact of the previous direction. Note the asymmetry it
#   creates: for the PRIMARY engine ENGINE_DIR and VERDICT_DIR are now the SAME
#   directory ($OUT_DIR). That is safe because the round counter matches
#   `<key>-*.md` and the record is `<key>.verdict.json` -- the `-` after the key
#   is required, so the record's name can never satisfy the counter's pattern.
#   (Before ASK-1957 the counter's pattern was the legacy `pr-<N>-*.md`, which
#   could not match either, for the different and much worse reason that it
#   matched none of the repo-keyed files the writer has produced since ASK-738.)
PRIMARY_ENGINE="${KIPI_REVIEW_PRIMARY_ENGINE:-claude}"

# WHO ASKED FOR THIS REVIEW (sp-53aad86f). The verdict record proved that A CODEX
# REVIEW RAN; it could not prove THE DISPATCHER RAN ONE UNATTENDED, which is the
# only thing that actually closes the loop. A hand-run review and a scheduled one
# wrote byte-identical evidence, so no number of green checks answered the
# question -- every proof shown to the founder had this hole in it.
#
# DEFAULT IS `manual`, AND THAT IS THE WHOLE SAFETY PROPERTY. An unlabelled run
# must never pass as dispatcher-driven, or the field manufactures exactly the
# evidence it exists to supply. Same posture as the commit status: absent is not
# approved. Records written before this field existed carry no key at all, and the
# verifier treats a missing key as not-dispatcher for the same reason.
#
# Set by linear-worker.sh at its single reviewer call site, so the label follows
# the real invocation path rather than being something a human remembers to pass.
INVOKER="${KIPI_REVIEW_INVOKER:-manual}"
case "$ENGINE" in
  claude) ENGINE_DIR="$OUT_DIR" ;;
  codex)  ENGINE_DIR="$OUT_DIR/codex" ;;
  *) echo "unknown engine: '$ENGINE' (expected claude|codex)" >&2; exit 1 ;;
esac
# The gate belongs to the PRIMARY engine; the other engine is advisory. Naming the
# advisory context per-engine (never `kipi/reviewer-approved`) is what stops two
# writers from ever answering for the same slot.
if [ "$ENGINE" = "$PRIMARY_ENGINE" ]; then
  VERDICT_DIR="$OUT_DIR";              STATUS_CONTEXT="kipi/reviewer-approved"; MINOR_TAG=""
else
  VERDICT_DIR="$OUT_DIR/$ENGINE";      STATUS_CONTEXT="kipi/$ENGINE-approved";  MINOR_TAG="$ENGINE "
fi
# Degraded is a property of the ENGINE, not of a PR: codex being down is one
# fact, and paging per-PR would turn one outage into a page per open PR.
DEGRADED_STATE="$OUT_DIR/codex/degraded.state"
DEGRADED=0
# Set when THE REVIEW IN THE PRIMARY SLOT is not parseable, whichever engine
# produced it. It is a SEPARATE flag from the derived verdict because
# verdict_from_findings reads an unclosed FINDINGS block as an EMPTY one and
# returns APPROVE -- so "the derivation produced something" is not evidence that
# the review said anything. Caught by the truncated-stream case in
# test-severity-floor.sh, which passed the first cut of this fix.
#
# It was CODEX_UNUSABLE and checked only on the codex path. Codex itself found the
# hole on 2026-07-29 reviewing this branch (major, pr-review-agent.sh:403): the
# Opus FALLBACK path had no such check, so a fallback that exited 0 with truncated
# output would derive APPROVE and post state=success on the REQUIRED context --
# a green gate for a review nobody read, which is the worst outcome in this script.
# The flag is a property of the SLOT, not of the engine.
REVIEW_UNUSABLE=0

mkdir -p "$ENGINE_DIR" "$VERDICT_DIR"
TS() { date -u +%Y-%m-%dT%H:%M:%SZ; }
# Through the shared convention (repo-slug-lib.sh), never assembled here: the
# round counter reads these files back with review_md_name_glob, and the last
# time this line spelled the shape itself the two drifted for good (ASK-1957).
REVIEW="$(review_md_path "$ENGINE_DIR" "$REVIEW_SLUG" "$PR" "$(date +%Y%m%d-%H%M%S)")"
# A replay writes outside the round-counted directory, so it never spends a round.
if [ "$REPLAY" = "1" ]; then mkdir -p "$(dirname "$REPLAY_OUT")"; REVIEW="$REPLAY_OUT"; fi
# A RUN THAT WRITES NO VERDICT IS NOT A ROUND (ASK-5847). review_round counts
# every .md beside this one, and every exit below that leaves no verdict record
# (exit 9 for a runner refusal, a failed engine) used to leave its partial .md
# behind, so the NEXT real review was numbered one round too high. Measured
# 2026-11-27 on ASK-5802: a refusal with rc=5 ("every known key's cycle credit is
# spent") was followed by a review logged at the next round. The 3-round cap
# itself filters with review_is_usable and never counted these (PR #912 review);
# this keeps the round NUMBER honest too. The file is kept under a name the round
# glob does not match, the same move the codex branch makes with .codex-failed.
# A RUN KILLED MID-ENGINE NEVER REACHES THIS (ASK-7321): chief #597 round 5 left a
# .md holding only its billing line, and nothing read it for 21h. The killed process
# cannot clean up, so the reader does: stall-sweep.py killed_review_stubs (hourly)
# files the "review produced no verdict" line and makes this same rename, only on a
# file older than any review run (STUB_MIN_AGE_HOURS), so it never races this one.
retire_unverdicted_review() {
  [ -e "$REVIEW" ] || return 0
  mv -f "$REVIEW" "$REVIEW.no-verdict" 2>/dev/null || true
  echo "$(TS) no verdict this run, so no round spent; partial output kept at $REVIEW.no-verdict" >&2
}

# Same bash wall clock as the worker: macOS ships no `timeout` without coreutils,
# and a review that never returns is worse than one that fails.
# THE WATCHDOG DIES WITH THE JOB AND NEVER HOLDS THE CALLER'S PIPE (ASK-3695). It
# was `( sleep "$secs"; ... ) &`: `kill "$w"` ended the subshell but not its sleep
# child, which was reparented to pid 1 still holding inherited stdout/stderr. PR
# 599 round 3 (2026-11-02): the verdict posted at 22:16Z and `... | tail -12` was
# still blocked at 22:35Z on a lone `sleep 2400`. Now the sleep is the subshell's
# own background child, a TERM trap kills it, and sleeps write to /dev/null.
#
# THE LIMIT ENDS EVERYTHING THE RUN STARTED (ASK-7444). It signalled one pid, the `bash -c`
# wrapper, so at 2400s on 2026-12-23 the reviewer of PR 1554 lived on with its scratch folder
# deleted, and 8 minutes later it was running a test suite nobody would read. Each one adds to
# the load that makes the next review time out. The run gets its own process group, as in
# linear-worker.sh run_bounded, but the group is not enough: claude starts each command in a
# new group (measured the same evening: reviewer in 75664, its test suite in 92095). So every
# descendant is ended too: end_run, in env-failure-lib.sh.
RUN_PID=""; RUN_WATCH=""
run_bounded() {
  local secs="$1"; shift
  # </dev/null: bash gives a background job that by itself, but not under `set -m`, and codex
  # exec would then wait on whatever input our caller holds open.
  set -m; "$@" </dev/null & local job=$!; set +m; RUN_PID="$job"
  local t0="$SECONDS" cl=""
  # No single command of the run may eat the read: four reads on 2026-12-24 gave no verdict after
  # 22 to 31 of their 40 minutes went into their own commands (ASK-7973).
  # Only in the default mode: with KIPI_REVIEW_LEAN=0 the reader starts plugin servers, which look
  # like commands from outside (rca-ask7973-pr1735-three-rounds-2026-12-24.md).
  if [ "${KIPI_REVIEW_LEAN:-1}" != "0" ] && [ -f "${SCRIPT_DIR:-}/review-command-limit.py" ]; then
    python3 "$SCRIPT_DIR/review-command-limit.py" "$job" --seconds "${KIPI_REVIEW_COMMAND_SECONDS:-180}" </dev/null >/dev/null &
    cl=$!
  fi
  ( _s=""
    trap '[ -n "$_s" ] && kill "$_s" 2>/dev/null; exit 0' TERM
    sleep "$secs" >/dev/null 2>&1 & _s=$!
    wait "$_s"
    kill -0 "$job" 2>/dev/null && {
      # ASK-7416: name our timeout before sending the signal, in the caller's log.
      echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) run_bounded: ${secs}s timeout expired; sending SIGTERM to pid $job" >&2
      end_run "$job" >/dev/null
    }
  ) >/dev/null &
  local w=$!; RUN_WATCH="$w"; wait "$job"; local rc=$?
  # At the limit the wrapper dies first and `wait` returns while end_run is still ending the rest.
  [ "$SECONDS" -lt "$((t0 + secs))" ] && kill "$w" 2>/dev/null
  wait "$w" 2>/dev/null
  [ -n "$cl" ] && { kill "$cl"; wait "$cl"; } 2>/dev/null
  end_run "$job"; RUN_PID=""   # what is left in its group; end_strays has the rest
  return "$rc"
}

# scratch-sweep-begin
SCRATCH_BASE="${KIPI_REVIEW_SCRATCH_BASE:-$HOME/.config/kipi/review-scratch}"
# A review's own tests can leave a mode-000 folder that rm cannot empty. Open it and
# retry; cleanup never fails the review (ASK-7790 item 64). Folders only: a file in here
# can be a hard link, and its mode would change outside this folder too.
drop_scratch() {
  command rm -rf -- "$1" 2>/dev/null || true
  if [ -d "$1" ]; then
    find "$1" -type d ! -perm -700 -exec chmod u+rwx {} \; 2>/dev/null || true
    command rm -rf -- "$1" 2>/dev/null || true
  fi
  return 0
}
# Reap what a SIGKILLed run left: the EXIT trap does not fire on SIGKILL. The number in
# .review-pid says whose folder it is, so a dead run's folder goes now and not after 12
# hours, which was GBs (ASK-7790 item 64). A folder with no number keeps the 12 hours.
# Before every exit below: it stood after the model run was set up, so a head whose verdict was
# already on record, a capped PR and a light-lane change never reached it (PR 1664 review).
scratch_owner_lives() {
  kill -0 "$1" 2>/dev/null || return 1
  # A killed run its parent has not collected still answers kill -0, and it writes nothing more.
  case "$(ps -o stat= -p "$1" 2>/dev/null)" in *Z*) return 1 ;; esac
  return 0
}
for _old in "$SCRATCH_BASE"/run.* "$SCRATCH_BASE"/ctx.*; do
  [ -d "$_old" ] || continue
  _scratch_pid=""
  if [ -f "$_old/.review-pid" ]; then
    _scratch_pid="$(cat "$_old/.review-pid" 2>/dev/null)" || _scratch_pid=""
  fi
  case "$_scratch_pid" in
    ''|*[!0-9]*) ;;
    *)
      if scratch_owner_lives "$_scratch_pid"; then
        if python3 "$SCRIPT_DIR/linear-claim.py" started-after "$_scratch_pid" "$_old/.review-pid" 2>/dev/null; then
          drop_scratch "$_old"
        fi
      else
        drop_scratch "$_old"
      fi
      continue
      ;;
  esac
  if [ -n "$(find "$_old" -maxdepth 0 -mmin +720 2>/dev/null)" ]; then
    drop_scratch "$_old"
  fi
done
# scratch-sweep-end

command -v gh >/dev/null 2>&1 || { echo "gh CLI required" >&2; exit 1; }
# ONE read of the PR's state, and the head sha comes out of it (ASK-216).
# Capturing it here -- before the reviewer is dispatched, in the same API read
# that proves the PR exists -- is the whole point: looked up AFTER the review,
# a push landing mid-review would make the record claim a commit the reviewer
# never saw, which is worse than no sha because it looks authoritative. Erring
# the other way (a push between here and the reviewer's own `gh pr diff`) pins
# the OLDER sha, which reads as drift and routes to a re-review. Safe direction.
# The sha is first in the tuple so a tab inside a PR title cannot displace it.
#
# A READ GITHUB REFUSED IS NOT "NO PR" (ASK-7444). On 2026-12-23 this printed "no PR #1552" three
# times while GitHub's hourly limit was used up. gh_read.py exits 75 for that and says when the
# limit resets; the review waits for the reset once and asks again. Nothing has been claimed yet,
# so no round and no failure is counted. Exit 9 is the code every caller already reads as the
# machine's condition: the worker releases the start and spends no attempt on it.
GH_READ=(gh); [ -f "$SCRIPT_DIR/gh_read.py" ] && GH_READ=(python3 "$SCRIPT_DIR/gh_read.py")
_meta_err="$(mktemp "${TMPDIR:-/tmp}/review-meta.XXXXXX")"
read_meta() { "${GH_READ[@]}" pr view "$PR" $KIPI_GH_REPO_ARGS --json headRefOid,title -q '.headRefOid + "\t" + .title' 2>"$_meta_err"; }
PR_META="$(read_meta)"; _meta_rc=$?
if [ "$_meta_rc" = 75 ]; then
  _wait="$(sed -n 's/.*(in \([0-9]*\)s).*/\1/p' "$_meta_err")"
  echo "PR #$PR: $(cat "$_meta_err"). No round and no failure is counted; asking again in ${_wait:=60}s." >&2
  sleep "${KIPI_REVIEW_REFUSED_WAIT_S:-$_wait}"
  PR_META="$(read_meta)"; _meta_rc=$?
fi
if [ "$_meta_rc" != 0 ]; then
  if [ "$_meta_rc" = 75 ]; then echo "PR #$PR: $(cat "$_meta_err"). No review ran, no round and no failure is counted (a condition of the machine, exit 9)." >&2; _meta_rc=9
  else echo "no PR #$PR: $(head -c 200 "$_meta_err" | tr '\n' ' ')" >&2; _meta_rc=1; fi
  rm -f -- "$_meta_err"; exit "$_meta_rc"
fi
rm -f -- "$_meta_err"
HEAD_SHA="${PR_META%%$'\t'*}"
PR_TITLE="${PR_META#*$'\t'}"
# --issue MUST BE THIS PR'S ISSUE (ASK-6916). The 2026-12-11 run above posted a
# review of an ASK-533 PR to ASK-6875 because nothing compared the two. Checked
# here, before any model call or post. Title first (already read); body and head
# branch only when the title misses. A failed read refuses too: the cost is one
# re-run, the alternative is an approval stamped on the wrong ticket's PR.
_issue_named_in() {
  printf '%s' "$2" | grep -qiE "(^|[^A-Za-z0-9])$1([^0-9]|\$)"
}
if [ -n "$ISSUE" ] && ! printf '%s' "$ISSUE" | grep -qE '^[A-Za-z0-9]+-[A-Za-z0-9]+$'; then
  echo "REFUSING: --issue '$ISSUE' is not an issue id like ASK-123. No review ran; nothing posted." >&2
  exit 1
fi
if [ -n "$ISSUE" ] && ! _issue_named_in "$ISSUE" "$PR_TITLE"; then
  if ! _pr_more="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json headRefName,body -q '.headRefName + "\n" + .body' 2>/dev/null)"; then
    echo "REFUSING: --issue $ISSUE is not in PR #$PR's title, and its branch and body could not be read to check further. No review ran; nothing posted." >&2
    exit 1
  fi
  if ! _issue_named_in "$ISSUE" "$_pr_more"; then
    _pr_ids="$(printf '%s\n%s' "$PR_TITLE" "$_pr_more" | grep -oiE 'ASK-[0-9]+' | tr '[:lower:]' '[:upper:]' | sort -u | tr '\n' ' ')"
    echo "REFUSING: --issue $ISSUE is not named in PR #$PR (${REVIEW_SLUG:-$REVIEW_REPO}) title, body or head branch; the PR names: ${_pr_ids:-no ASK id}. Wrong PR number, wrong repo (pass --repo), or wrong --issue. No review ran; nothing posted." >&2
    exit 1
  fi
fi

# CONFIRM THE HEAD HAS SETTLED (sp-f8edcdeb). The comment above reasons that
# pinning an OLDER sha is the safe direction because it reads as drift and routes
# to a re-review. That is true of the GATE, and it was still wrong in practice:
# on 2026-07-30 a push and a review ran in the same command, `gh pr view` returned
# the PRE-PUSH sha, and the run posted kipi/reviewer-approved=SUCCESS on it. The
# newest commits went unreviewed while a green required check sat on the branch.
# Drift catches it on the next worker pass; a human reading the PR in between sees
# a green codex check that does not cover the top commits.
#
# A second read a few seconds later is enough, because the failure is propagation
# delay, not a persistent disagreement. Refuse rather than adopt the newer value:
# if the head is moving RIGHT NOW, whatever we pick may be stale again by the time
# the model finishes, and a review nobody ran is cheaper than a green check on the
# wrong code. Also catches a concurrent push by anyone, which the caller cannot.
#
# The confirm read uses the IDENTICAL query and the IDENTICAL extraction as the
# first one. A differently-shaped second query is a second reader of one fact:
# my first cut asked for `--json headRefOid -q .headRefOid` while the first read
# asked for the sha+title tuple, so the two strings never matched and the check
# refused every review. Caught by test-review-tree-guard going 1/23.
sleep 3
PR_META_CONFIRM="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json headRefOid,title -q '.headRefOid + "\t" + .title' 2>/dev/null || true)"
HEAD_SHA_CONFIRM="${PR_META_CONFIRM%%$'\t'*}"
if [ -n "$HEAD_SHA_CONFIRM" ] && [ "$HEAD_SHA_CONFIRM" != "$HEAD_SHA" ]; then
  echo "REFUSING: PR #$PR's head moved between two reads (${HEAD_SHA:0:8} then ${HEAD_SHA_CONFIRM:0:8})." >&2
  echo "  Something is pushing to this branch right now. Reviewing either sha risks a green status on code the reviewer did not read." >&2
  echo "  Re-run once the branch settles. No review was dispatched and NO status was posted." >&2
  exit 1
fi
# THE CALLER'S HEAD, WHEN IT HAS ONE (ASK-318, PR #437 round 2). The hosted
# reviewer verifies that ITS event's head sha is in the checkout, but the head
# this script reviews and posts on is resolved above through gh. A push landing
# between the event and this read gives a head the checkout does not hold: the
# agent would read the base tree and post on a sha it never opened. So a caller
# that knows which head it verified pins it, and any other head is refused. The
# newer push triggers its own run.
if [ -n "${KIPI_REVIEW_EXPECT_HEAD:-}" ] && [ "$HEAD_SHA" != "$KIPI_REVIEW_EXPECT_HEAD" ]; then
  echo "REFUSING: PR #$PR's head is ${HEAD_SHA:0:12}, but the caller verified ${KIPI_REVIEW_EXPECT_HEAD:0:12} (KIPI_REVIEW_EXPECT_HEAD)." >&2
  echo "  The checkout holds the caller's head, not this one. No review was dispatched and NO status was posted." >&2
  exit 1
fi
# A replay reviews the frozen commit, never the live head (set after the two head
# checks above, which compare live reads with each other).
[ "$REPLAY" = "1" ] && HEAD_SHA="$REPLAY_HEAD"
[ -n "$ISSUE" ] || ISSUE="$(printf '%s' "$PR_TITLE" | grep -oE 'ASK-[0-9]+' | head -1)"
# >>> critical-ticket routing (TestTheReviewerProducesTheFlags extracts and runs this block)
# A focus-gate critical ticket bills the plan (founder 2026-11-24: "for the critical jobs we
# use the normal account, not the api key"; fleet_door.critical_ticket). It rides as the
# fleet-claude.sh shim's own flags on the reviewer call, never as env: env reached the
# reviewer's test runs, which then read the live gate (PR #874 rounds 3 and 4, PR #875 round
# 1). Only for the default shim (an override or the off switch is not that shim), and only
# an ASK id and a quote-free path are spliced into the bash -c string. Appended to
# FLEET_CLAUDE itself, so the reviewer line keeps its literal text (test_model_routing).
_focus_gate="$HOME/.config/kipi/focus-gate/focus.json"
if [ "${KIPI_FLEET_API_KEYS:-1}" != "0" ] && [ -z "${KIPI_FLEET_CLAUDE:-}" ]; then
  case "$ISSUE" in
    ASK-[0-9]*) case "$ISSUE$_focus_gate" in
        *[!A-Za-z0-9_./-]*)
          echo "  critical-ticket routing skipped: $ISSUE or $_focus_gate holds a character outside [A-Za-z0-9_./-]" >&2 ;;
        *) FLEET_CLAUDE="$FLEET_CLAUDE --kipi-ticket '$ISSUE' --kipi-focus-gate '$_focus_gate'" ;;
      esac ;;
  esac
fi
# <<< critical-ticket routing

echo "$(TS) reviewing PR #$PR: $PR_TITLE"
echo "  head sha under review: ${HEAD_SHA:-unknown}"
[ -n "$ISSUE" ] && echo "  linked issue: $ISSUE"

# DEFINED ABOVE THE CAP, NOT BESIDE ITS --post CALLER BELOW: the cap block
# posts a recorded approval through this same writer (ASK-5605), and a bash
# function must exist before the line that calls it. Moved, not copied: one
# writer of the gate.
# THE SECOND READER'S REFUSAL STARTS THE REPAIR (ASK-7973). The worker's run ends with the
# first reader's approval, so no run is alive when the second one refuses minutes later, and
# only the dispatcher's 15-minute clock saw it: 7 repairs of 2026-12-21 to 23 waited 274
# minutes for it, 50 with this start. launchd drops a start of a running job, so it goes
# through start_after_run.py, which waits for that run's end and never starts a live job from
# a test. A session's lane repairs its own PR and needs no tick. KIPI_DISPATCH_KICK overrides
# the command.
kick_dispatcher() {
  [ "$REPLAY" = "1" ] && return 0
  [ -n "$ISSUE" ] || return 0
  local lane
  lane="$(python3 -c 'import importlib.util as u, sys
s = u.spec_from_file_location("ls", sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m)
print(m.lane_marker(sys.argv[2]))' "$SCRIPT_DIR/linear-sync.py" "$ISSUE" 2>/dev/null)"
  if [ -n "$lane" ]; then echo "  no dispatcher start for PR #$PR: $lane"; return 0; fi
  if [ -n "${KIPI_DISPATCH_KICK:-}" ]; then
    $KIPI_DISPATCH_KICK >/dev/null 2>&1 || true
  else
    python3 "$SCRIPT_DIR/start_after_run.py" com.kipi.dispatch --why "PR #$PR was refused" || true
  fi
}

# The verdict as a COMMIT STATUS on the sha the reviewer read (ASK-217).
#
# WHY THIS EXISTS: the verdict record above is a LOCAL file. GitHub cannot see
# it, so no platform mechanism can gate on it, so every approved PR ends its
# life waiting on a human. Every prior-art integrator (merge queue, Bors,
# Mergify, Kodiak) has one shape: every precondition is a required status check
# and the platform does the merging. pr-receipt-gate.py is already a CI step;
# this was the one piece still stuck on disk.
#
# WHY A STATUS AND NOT A PR REVIEW: a commit status needs no second identity. A
# PR *review* would deadlock -- this agent runs as the account that authors
# these PRs, and GitHub forbids self-approval. Proven live on PR #23, 2026-07-27.
#
# ABSENT IS NOT APPROVED, and that is the point. A reviewer that fails or times
# out exits well above this, before the verdict is even computed, so no status is
# posted at all. Once this context becomes a REQUIRED check, "absent" is what
# holds the PR -- the safe direction. Nothing on an error path here invents one.
# A CAP STARTS THE LADDER NOW (ASK-5788). cap-ladder.py ran once a day, then
# every 2h, so a capped PR waited for a clock that protected nothing. The 2h
# schedule stays as the backstop. Never from a test: a run whose HOME is not the
# account's home is a fixture world, and kicking the live job from it would run
# the real ladder (start_after_run.py holds that rule). KIPI_CAP_LADDER_KICK overrides
# the command (a test points it at a stub). Best effort: a failed kick leaves the 2h run
# to take the cap.
kick_cap_ladder() {
  [ "$REPLAY" = "1" ] && return 0   # a replay moves nothing
  if [ -n "${KIPI_CAP_LADDER_KICK:-}" ]; then
    $KIPI_CAP_LADDER_KICK >/dev/null 2>&1 || true
  else
    python3 "$SCRIPT_DIR/start_after_run.py" com.kipi.cap-ladder --why "PR #$PR is at its cap" || true
  fi
}

post_reviewer_status() {
  [ "$REPLAY" = "1" ] && return 0   # a replay never writes the gate
  local sha="$1" verdict="$2" target="$3"
  # The context is the ENGINE's slot: kipi/reviewer-approved for claude,
  # kipi/codex-approved for the independent second opinion. Two contexts, one
  # writer each, so a gate can require either or both without either engine
  # being able to answer for the other.
  local context="$STATUS_CONTEXT" state="failure" desc
  # ONE reader of the verdict. $VERDICT is the derived-over-stated value already
  # written to the record; re-grepping the review prose here would be a second
  # reader with its own semantics, which is the defect class this repo keeps
  # finding. Anything that is not an approval -- including an unstated verdict --
  # is a failure, so an unparseable review cannot pass a gate by accident.
  case "$verdict" in
    "APPROVE"|"APPROVE WITH NITS") state="success" ;;
  esac
  desc="${verdict:-unstated: no verdict parsed from the review}"
  # ASK-7787: one reviewer approval is not enough for a HIGH-risk change.
  RISK_HOLD=""
  if [ "$state" = success ] && [ "$context" = "kipi/reviewer-approved" ] && command -v risk_hold >/dev/null \
     && ! risk_hold "$sha"; then
    state="pending"; risk_kick_second_seat "$sha"
    # THE SEAT'S REFUSAL IS THE LAST WORD (PR 1453 round 1, the seat's major). The kick may find
    # the seat already answered with a refusal and demote the record, posting failure. A pending
    # "risk hold: APPROVE" posted after it would overwrite that failure, and review-redrive.py
    # would skip the PR for good. Read the record again; if it is no longer an approval, stop.
    case "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("verdict","") if d.get("head_sha")==sys.argv[2] else "")' \
            "$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")" "$sha" 2>/dev/null)" in
      "APPROVE"|"APPROVE WITH NITS") ;;
      *) echo "  risk hold on ${sha:0:12}: the second seat's refusal stands; no pending status over it"; return 0 ;;
    esac
  fi
  # SAY IT IN THE SLOT ITSELF. The page fires once on the transition and is gone;
  # the status description is what a human reads on the PR weeks later. Without
  # this marker a green kipi/codex-approved is indistinguishable from a real
  # second opinion, and the whole point of this engine is that it is not Claude.
  [ "$DEGRADED" = "1" ] && desc="DEGRADED (codex down, Opus fallback): $desc"
  # A delta approval covers the commits since the base, not the whole PR; the
  # required check says so rather than reading like a full read (ASK-3884).
  [ -n "${REVIEW_BASE:-}" ] && desc="delta ${REVIEW_BASE:0:8}..${sha:0:8}: $desc"
  # A carried approval says where it came from, so it never reads as a review of this sha (ASK-6785).
  [ -n "${CARRY_FROM:-}" ] && desc="carried ${CARRY_FROM:0:8}->${sha:0:8}, PR diff unchanged, no new review: $desc"
  # A light-lane approval says so, so it never reads as a model's review (ASK-6245).
  [ -n "${LIGHT_NOTE:-}" ] && desc="light lane, ${LIGHT_NOTE}, no model review: $desc"
  [ -n "$RISK_HOLD" ] && desc="risk hold (${RISK_HOLD}): $desc"
  desc="$(printf '%.140s' "$desc")"
  # STATUS_REPO_PATH, not {owner}/{repo}: `gh api` resolves those placeholders
  # from the CWD repo and accepts no -R, so an unattended run posted
  # kipi/reviewer-approved onto the home repo for a review of another one.
  local args=(api -X POST "repos/$STATUS_REPO_PATH/statuses/$sha"
              -f "state=$state" -f "context=$context" -f "description=$desc")
  # Link only a real URL. The PR comment just above is what --post creates; when
  # that failed there is nothing to link, and a local file path is not a URL.
  case "$target" in https://*) args+=(-f "target_url=$target") ;; esac
  # WHO WRITES THE GATE (ASK-362 stage 2): reviewer_status_run is the one rule,
  # shared with receipt-carry-approval.sh's carry_post. Configured-but-empty
  # returns REVIEWER_TOKEN_REFUSED and posts nothing; an absent status holds the
  # PR, which is the safe side.
  local rc=0 err
  err="$(reviewer_status_run gh "${args[@]}" 2>&1 >/dev/null)" || rc=$?
  # :-3, not bare: a missing lib must not kill the agent under set -u at the
  # one step that writes the gate (PR #431 round 2). It then fails the post loudly.
  if [ "$rc" = "${REVIEWER_TOKEN_REFUSED:-3}" ]; then
    printf '  %s\n' "$err" >&2
    echo "  NO commit status posted on $sha" >&2
    return 0
  fi
  if [ "$rc" = 0 ]; then
    echo "  commit status posted: $context=$state on $sha"
    # ASK-7787: the advisory seat's approval may be the second signal a hold waits on.
    if [ "$state" = success ] && [ "$context" != "kipi/reviewer-approved" ] && command -v risk_promote >/dev/null; then
      risk_promote "$sha"
    fi
    # ASK-7787: the advisory seat's refusal is the hold's other exit (review-risk-lib.sh).
    if [ "$state" != success ] && [ "$context" != "kipi/reviewer-approved" ] && command -v risk_demote >/dev/null; then
      risk_demote "$sha"
      case "$verdict" in "REQUEST CHANGES"|BLOCK) kick_dispatcher ;; esac
    fi
  else
    # gh's own reason, already captured in $err: an expired reviewer token and a
    # network blip need different fixes, and "NO gate moved" alone names neither
    # (PR #431 review nit).
    echo "  WARN: could not post commit status '$context' (state=$state) on sha $sha; the review is recorded but NO gate moved. gh: $(printf '%s' "${err:-printed no reason}" | tr '\n' ' ' | cut -c1-300)" >&2
  fi
}

# THE ROUND CAP. Every call below is a full paid model run, and nothing bounded
# how many one PR could take: 4 to 7 rounds was routine and one PR took 16. The
# round counter already existed but only fed a prompt hint, so the loop that
# re-invokes this script had no brake. Past the cap this refuses BEFORE any tree
# or model work, posts one comment and a PENDING status (never success: a cap is
# not an approval, and never failure: it is not a finding), and exits 0 so the
# caller stops instead of retrying.
#
# THERE IS NO WAY PAST IT FROM A SHELL (ASK-6627, founder 2026-12-15). This line used to
# read KIPI_REVIEW_MAX_ROUNDS, and an agent set it to 4 to finish PR #1210. The limit is
# now the constant 3. The only raise is cap-ladder.py's: it writes a one-round raise file
# that review-rounds.py `allow` honours only when the ladder's own raises.jsonl holds the
# same row. Extra rounds for a PRD or an issue go through review-cap-decide.py.
MAX_ROUNDS=3
REVIEW_REFUSED=14
# Count only USABLE rounds. A provider blip or auth failure still leaves a
# review .md on disk, and counting those would cap a PR nobody ever reviewed
# (PR review round 1, major). review_is_usable is the same predicate that
# decides whether a round may set the gate, so "a round" means one thing.
PRIOR_ROUNDS=0
for _f in $(review_md_glob "$ENGINE_DIR" "$REVIEW_SLUG" "$PR"); do
  [ -f "$_f" ] || continue
  review_is_usable "$_f" || continue
  # Both this per-PR count and review-rounds.py count ask round_counts, and the
  # larger wins. Fixing only one count leaves the other one capping a round that a
  # dispute gave back, so both call the same verb. A failed python read prints no 0, so
  # the round counts: unknown is not a free round.
  _counts="$(python3 "$SCRIPT_DIR/review-rounds.py" counts --dir "$ENGINE_DIR" --slug "$REVIEW_SLUG" --review "$_f" 2>/dev/null)"
  [ "$_counts" = "0" ] || PRIOR_ROUNDS=$((PRIOR_ROUNDS + 1))
done
# THE COUNT IS KEYED BY THE WORK, NOT THE PR (ASK-6627). A successor PR for the same issue
# or branch reset the per-PR count above to 0, and a renamed `.round-cap-*` marker hid the
# capped sibling from the reopen check below. review-rounds.py keeps one row per usable
# round keyed by issue id and head branch; the count is the larger of the two views, so
# neither a new PR number nor a moved marker lowers it. A failed read of the PR is unknown:
# the per-PR count stands (the same hands-off rule as the reopen check).
WORK_ISSUE=""; WORK_BRANCH=""; _rb_ref=""; _rb_fresh=0
if [ "$REPLAY" != "1" ] && _wm="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json headRefName,title -q '.headRefName + "\t" + .title' 2>/dev/null)"; then
  WORK_BRANCH="${_wm%%$'\t'*}"
  WORK_ISSUE="$(printf '%s' "${_wm#*$'\t'}" | grep -oE 'ASK-[0-9]+' | head -1)"
  [ -n "$WORK_ISSUE" ] || WORK_ISSUE="$(printf '%s' "$WORK_BRANCH" | grep -oiE 'ask-[0-9]+' | head -1 | tr a-z A-Z)"
  # The base branch tip, once, for the count AND the reopen guard below: a capped head already on
  # it is merged work, not this PR's work (ASK-7106). Fetched fresh; a stale origin/<base> hides a merge.
  _rb_name="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json baseRefName -q .baseRefName 2>/dev/null || true)"
  [ -n "$_rb_name" ] || _rb_name="main"
  # _rb_fresh says whether the tip below was fetched this run (ASK-7148): a failed fetch leaves a
  # stale origin/<base> that hides a merge, and the reopen guard must not refuse on it.
  if [ "${KIPI_REVIEW_LOCAL_DIFF_NO_FETCH:-0}" = 1 ] || git -C "$REVIEW_REPO" fetch -q origin "$_rb_name" 2>/dev/null; then
    _rb_fresh=1
  fi
  _rb_ref="$(git -C "$REVIEW_REPO" rev-parse --verify --quiet "refs/remotes/origin/${_rb_name}^{commit}" 2>/dev/null \
    || git -C "$REVIEW_REPO" rev-parse --verify --quiet "refs/heads/${_rb_name}^{commit}" 2>/dev/null || true)"
  # A stale base tip counts merged capped rounds as this PR's work and caps it before the reopen
  # guard runs (PR #1239 review, major). Unknown base, unknown count: warn and keep the per-PR
  # count, which still caps this PR at the same limit. Same standard as the guard below.
  if [ "$_rb_fresh" = 1 ]; then
    _wk="$(python3 "$SCRIPT_DIR/review-rounds.py" count --dir "$ENGINE_DIR" --slug "$REVIEW_SLUG" --issue "$WORK_ISSUE" --branch "$WORK_BRANCH" --head "${HEAD_SHA:-}" --repo "$REVIEW_REPO" --base "${_rb_ref:-}" 2>/dev/null || true)"
  else
    # Only the other-branch arm reads the base; same-branch rows never do, so they still count
    # (PR #1239 review round 2, major: zeroing them gave a capped branch fresh rounds on a fetch
    # failure). An empty --issue turns the base-dependent arm off and keeps the branch arm.
    echo "  WARN: could not fetch the base branch; other-branch rounds not counted (unknown), this branch's rounds still count" >&2
    _wk="$(python3 "$SCRIPT_DIR/review-rounds.py" count --dir "$ENGINE_DIR" --slug "$REVIEW_SLUG" --issue "" --branch "$WORK_BRANCH" --head "${HEAD_SHA:-}" --repo "$REVIEW_REPO" 2>/dev/null || true)"
  fi
  case "$_wk" in ''|*[!0-9]*) _wk=0 ;; esac
  [ "$_wk" -le "$PRIOR_ROUNDS" ] || PRIOR_ROUNDS="$_wk"
fi
# The cap-ladder's one-round raise, verified against the ladder's own log.
if [ "$REPLAY" != "1" ] && [ "$PRIOR_ROUNDS" -ge 3 ]; then
  _al="$(python3 "$SCRIPT_DIR/review-rounds.py" allow --dir "$ENGINE_DIR" --slug "$REVIEW_SLUG" --pr "$PR" --prior "$PRIOR_ROUNDS" --ladder-log "$HOME/.local/state/kipi/cap-ladder/raises.jsonl" 2>/dev/null || true)"
  case "$_al" in ''|*[!0-9]*) ;; *) MAX_ROUNDS="$_al" ;; esac
fi
# A REOPEN IS NOT A NEW ROUND (ASK-5485, RULE-2026-11-19-A). On 2026-11-18 five
# capped PRs were closed and reopened from the same branch (#610, #619, #839,
# #847, #856) so this counter started again at 0. The per-PR count above cannot
# see that, so look across PRs: a CLOSED PR on the same head branch, or for the
# same Linear issue, that left a cap marker was closed while capped. Refuse its
# successor and route it to cap-ladder.py, whose rung 1 is an RCA. The ONE
# successor allowed is the one cap-ladder.py itself opened (its state history
# names it as new_pr), because that PR is the ladder doing the routing.
# Version-only and merge-only rounds are not reopens: they take the re-attest path.
REOPEN_OF=""
# A replay states its own round and skips the cap and the reopen check.
[ "$REPLAY" = "1" ] && PRIOR_ROUNDS=$((REPLAY_ROUND - 1))
if [ "$REPLAY" != "1" ] && [ "$PRIOR_ROUNDS" -lt "$MAX_ROUNDS" ]; then
  _meta="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json headRefName,state,title -q '.headRefName + "\t" + .state + "\t" + .title' 2>/dev/null || true)"
  _head="${_meta%%$'\t'*}"
  _mrest="${_meta#*$'\t'}"; _mtitle="${_mrest#*$'\t'}"
  # The issue id comes from THIS PR's title, read in the same call as the head
  # branch (ASK-5485: $ISSUE was not the title's id, so the same-issue case never matched).
  _myissue="$(printf '%s' "$_mtitle" | grep -oE 'ASK-[0-9]+' | head -1)"
  _ladder_state="${CAP_LADDER_STATE:-$HOME/.local/state/kipi/cap-ladder/state.json}"
  _capq=""; _capn=0
  for _m in "$ENGINE_DIR"/.round-cap-"${REVIEW_SLUG//\//_}"-pr-*; do
    [ -f "$_m" ] || continue
    _n="${_m##*-pr-}"
    case "$_n" in ''|*[!0-9]*|"$PR") continue ;; esac
    _capq="$_capq p$_n:pullRequest(number:$_n){number headRefName state title}"; _capn=$((_capn + 1))
  done
  # ONE QUERY FOR ALL CAPPED PRS, NOT ONE PER PR (ASK-7444). This block asked GitHub about each
  # marker by itself: 117 calls and 65 to 80 seconds in every review on 2026-12-23. That was 5,932
  # of about 9,100 GraphQL calls an hour, over the 5,000 GitHub allows one login, so GitHub refused
  # the whole fleet's pull request reads. One query with every number costs 1 point.
  _closed=""
  if [ -n "$_capq" ]; then
    # -F, so an empty slug keeps gh's own {owner}/{repo} placeholders (see STATUS_REPO_PATH).
    _capout="$(gh api graphql -F owner="${STATUS_REPO_PATH%%/*}" -F name="${STATUS_REPO_PATH#*/}" \
      -f query="query(\$owner:String!,\$name:String!){repository(owner:\$owner,name:\$name){$_capq}}" 2>&1)" || true
    # Exit 3 = GitHub gave no list. That is unknown, never "no capped PR": say it, do not refuse.
    _closed="$(CAPOUT="$_capout" python3 -c '
import json, os, sys
raw = os.environ["CAPOUT"]
try:
    rows = json.JSONDecoder().raw_decode(raw[raw.index("{"):])[0]["data"]["repository"].values()
except (ValueError, KeyError, TypeError, AttributeError):
    sys.exit(3)
for r in rows:
    if r and r["state"] == "CLOSED":
        print(r["number"], r["headRefName"], " ".join(r["title"].split()), sep="\t")
')" || echo "  WARN: could not read the $_capn capped PR(s) of ${REVIEW_SLUG:-this repo} from GitHub; reopen check skipped (unknown, not refused): $(printf '%s' "$_capout" | tr '\n' ' ' | cut -c1-200)" >&2
  fi
  # fd 3, not stdin: git and gh run inside this loop and would eat the list.
  while IFS=$'\t' read -r _n _ohead _otitle <&3; do
    [ -n "$_n" ] || continue
    _oissue="$(printf '%s' "$_otitle" | grep -oE 'ASK-[0-9]+' | head -1)"
    if { [ -n "$_head" ] && [ "$_head" = "$_ohead" ]; } || { [ -n "$_myissue" ] && [ "$_myissue" = "$_oissue" ]; }; then
      # A REOPEN NEEDS THE CAPPED WORK TO BE LIVE (ASK-6627, ASK-7106). Same rule as
      # review-rounds.py count: the capped PR's head commit decides, not the shared issue id.
      # PR #1231 (new work on ASK-2551, cut fresh from main) was refused as a reopen of capped
      # #1201 although #1201's work was done: two holes.
      #   1. The capped head was never fetched here, so the history test could not run, and
      #      unknown meant refuse. Fetch refs/pull/<n>/head first; still unknown stays a refusal.
      #   2. A capped head that is already an ancestor of the base branch is moot: its work
      #      merged (through a successor), and every PR cut from main has it in its history.
      # Otherwise: another branch is a reopen only when the capped head is in this PR's history.
      _osha="$(gh pr view "$_n" $KIPI_GH_REPO_ARGS --json headRefOid -q .headRefOid 2>/dev/null || true)"
      if [ -n "$_osha" ] && ! git -C "$REVIEW_REPO" cat-file -e "$_osha^{commit}" 2>/dev/null \
         && [ "${KIPI_REVIEW_LOCAL_DIFF_NO_FETCH:-0}" != 1 ]; then
        git -C "$REVIEW_REPO" fetch -q origin "refs/pull/$_n/head" 2>/dev/null || true
      fi
      if [ -n "$_osha" ] && git -C "$REVIEW_REPO" cat-file -e "$_osha^{commit}" 2>/dev/null; then
        # The count block resolves the base tip only when ITS gh read worked. One failed read must not
        # switch the base test off here and re-refuse merged work (PR #1232 round 2, minor): ask again.
        if [ -z "$_rb_ref" ]; then
          _rb_name="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json baseRefName -q .baseRefName 2>/dev/null || true)"
          [ -n "$_rb_name" ] || _rb_name="main"
          # Fetched here too (ASK-7148): this path runs exactly when the count block's read failed,
          # so nothing has refreshed origin/<base> yet, and a stale tip hides merged capped work.
          if [ "${KIPI_REVIEW_LOCAL_DIFF_NO_FETCH:-0}" = 1 ] || git -C "$REVIEW_REPO" fetch -q origin "$_rb_name" 2>/dev/null; then
            _rb_fresh=1
          fi
          _rb_ref="$(git -C "$REVIEW_REPO" rev-parse --verify --quiet "refs/remotes/origin/${_rb_name}^{commit}" 2>/dev/null \
            || git -C "$REVIEW_REPO" rev-parse --verify --quiet "refs/heads/${_rb_name}^{commit}" 2>/dev/null || true)"
        fi
        if [ -n "$_rb_ref" ] && git -C "$REVIEW_REPO" merge-base --is-ancestor "$_osha" "$_rb_ref" 2>/dev/null; then
          continue
        fi
        if [ "$_head" != "$_ohead" ] && [ -n "${HEAD_SHA:-}" ] \
           && ! git -C "$REVIEW_REPO" merge-base --is-ancestor "$_osha" "$HEAD_SHA" 2>/dev/null; then
          continue
        fi
        # ANOTHER BRANCH CARRYING THE CAPPED HEAD, AND THE BASE TIP COULD NOT BE FETCHED (ASK-7148).
        # The capped work may have merged after the stale tip, and every PR cut from the real base
        # carries it. Unknown, not refused: the same standard as the failed body read below. The
        # round count, keyed by issue and branch, still bounds this PR.
        if [ "$_head" != "$_ohead" ] && [ "$_rb_fresh" != 1 ]; then
          echo "  WARN: could not fetch the base branch; reopen check of capped #$_n skipped (unknown, not refused)" >&2
          continue
        fi
      fi
      # Fail closed on the allowance: no readable ladder record means refuse.
      if [ -f "$_ladder_state" ] && grep -q "/pull/$PR\"" "$_ladder_state"; then continue; fi
      # THE SUCCESSOR CARRIES ITS OWN PROOF (PR #866 rounds 1-2). The ladder state
      # is written once at the end of a nightly run and release() never records
      # new_pr; a per-predecessor "Resumes #N." named only the latest marker. So
      # cap-ladder.py open_from_branch puts "Ladder-successor:" on line one of every
      # successor body, and ONLY line one counts (a mention on line 3 is a hand-made
      # reopen). "Resumes #N" on line one stays accepted for successors already open.
      # A FAILED body read is UNKNOWN, never "no proof" (PR #866 round 3): refusing on
      # a network blip marked the ladder's own successor capped and cost a rung. Same
      # standard as READ_OK below: unknown means hands off, so warn and do not refuse.
      if ! _bfull="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json body -q .body 2>/dev/null)"; then
        echo "  WARN: could not read the body of PR #$PR; reopen check skipped (unknown, not refused)" >&2
        continue
      fi
      _bline="$(printf '%s\n' "$_bfull" | head -1)"
      # The legacy form must name THIS capped PR: a number-blind glob let "Resumes #11."
      # excuse a reopen of #1.
      case "$_bline" in "Ladder-successor: opened by cap-ladder.py"*|"Resumes #$_n"|"Resumes #$_n"[!0-9]*) continue ;; esac
      # THE LADDER'S OWN UNSPENT RAISE IS NOT A REOPEN (ASK-3829). It is
      # one-shot and tied to this PR by review-rounds.py, the rule `allow` reads too.
      if python3 "$SCRIPT_DIR/review-rounds.py" raise-covers \
           --dir "$ENGINE_DIR" --slug "$REVIEW_SLUG" --pr "$PR" \
           --ladder-log "$HOME/.local/state/kipi/cap-ladder/raises.jsonl" 2>/dev/null; then
        continue
      fi
      REOPEN_OF="$_n"; break
    fi
  done 3<<EOF_CAPPED
$_closed
EOF_CAPPED
fi
# CARRY AN APPROVAL ONLY ACROSS A PUSH THAT LEAVES THE PR'S OWN DIFF UNCHANGED (ASK-6785,
# narrowed by ASK-6902). Any push after an approval voided the required status, so an
# update-branch merge sent a done PR back for a round, and at the cap nothing could approve it
# (#1065, #1073, #1074, 2026-12-09). ASK-6785 first carried any push that stayed inside the
# PR's files; that posted success on fix commits no model read (#1101, #1102, #1103,
# 2026-12-11). Now approval_carry_paths carries only when the PR's diff at the new head is
# byte-identical to the approved one (a pure merge of the base, an empty commit), and GitHub
# agrees on both heads (approval_carry_live). The verdict goes through post_reviewer_status,
# the one writer. No model call, no review file, so no round is spent. Any edit to a PR line
# falls through to the delta review below, which starts at the head a model read because the
# record is NOT rewritten here. Placed BEFORE the cap check on purpose: an update-branch merge
# after the round-3 approval is the case this exists for. --full, --base and a reopen never
# carry: each asks for a read.
# --gate-only (ASK-7787): the one evaluation of a held head that spends no round and calls no
# model. It posts this engine's recorded approval of the CURRENT head through
# post_reviewer_status, the one writer of the gate; a HIGH change then goes through risk_hold,
# which restarts a dead seat (two-start rule) or makes the seat's refusal stand. Anything else
# (no record, another head, not usable, not an approval) posts nothing. Before this, only a
# full reviewer run re-evaluated a held head, and nothing scheduled one: PR 1416 merged only
# after a lane ran the reviewer by hand.
if [ "$GATE_ONLY" = "1" ]; then
  [ "$REPLAY" = "1" ] && { echo "REFUSING: --gate-only and --replay contradict each other." >&2; exit 2; }
  _go_rec="$(verdict_record_path "$VERDICT_DIR" "$REVIEW_SLUG" "$PR")"
  _go_fields="$(python3 -c 'import json,sys
try:
    d=json.load(open(sys.argv[1]))
    print("\t".join(["1" if d.get("usable") is True else "0", d.get("verdict","") or "-", d.get("head_sha","") or "-", "1" if d.get("degraded") is True else "0", d.get("review_base","") or ""]))
except Exception: print("0")' "$_go_rec" 2>/dev/null || echo 0)"
  IFS=$'\t' read -r _go_usable _go_verdict _go_head _go_degraded _go_base <<<"$_go_fields"
  case "${_go_verdict:-}" in "APPROVE"|"APPROVE WITH NITS") _go_ok=1 ;; *) _go_ok=0 ;; esac
  if [ "${_go_usable:-0}" = "1" ] && [ "$_go_ok" = "1" ] && [ -n "$HEAD_SHA" ] && [ "${_go_head:-}" = "$HEAD_SHA" ]; then
    echo "  gate only: the recorded verdict for PR #$PR is a usable $_go_verdict on the current head ${HEAD_SHA:0:12}. No model call made."
    if [ "$POST" = "1" ]; then
      DEGRADED="${_go_degraded:-0}"; REVIEW_BASE="${_go_base:-}"
      post_reviewer_status "$HEAD_SHA" "$_go_verdict" ""
    else
      echo "  dry run: --post would post the recorded verdict ($_go_verdict) as $STATUS_CONTEXT on ${HEAD_SHA:0:12}"
    fi
  else
    echo "  gate only: no usable approval of the current head ${HEAD_SHA:0:12} in $(basename "$_go_rec") (verdict ${_go_verdict:--}, head ${_go_head:0:12}); nothing posted, no model call."
  fi
  exit 0
fi
CARRY_FROM=""
if [ "$FULL" = "0" ] && [ -z "$REVIEW_BASE_ARG" ] && [ -z "$REOPEN_OF" ] && [ -n "$HEAD_SHA" ]; then
  _cr_rec="$(verdict_record_path "$VERDICT_DIR" "$REVIEW_SLUG" "$PR")"
  _cr_fields="$(python3 -c 'import json,sys
try:
    d=json.load(open(sys.argv[1]))
    print("\t".join(["1" if d.get("usable") is True else "0", d.get("verdict","") or "-", d.get("head_sha","") or "-", "1" if d.get("degraded") is True else "0"]))
except Exception: print("0")' "$_cr_rec" 2>/dev/null || echo 0)"
  IFS=$'\t' read -r _cr_usable _cr_verdict _cr_head _cr_degraded <<<"$_cr_fields"
  case "${_cr_verdict:-}" in "APPROVE"|"APPROVE WITH NITS") _cr_approves=1 ;; *) _cr_approves=0 ;; esac
  if [ "${_cr_usable:-0}" = "1" ] && [ "$_cr_approves" = "1" ] && [ "${_cr_head:--}" != "-" ] && [ "$_cr_head" != "$HEAD_SHA" ]; then
    _cr_base_name="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json baseRefName -q .baseRefName 2>/dev/null || true)"
    _cr_base_ref=""
    # FRESH REFS FIRST (PR #1082 review, major 1 and minor 4): a stale origin/<base> hides an
    # update-branch merge, and an unfetched head reads as a rebase. It honours the same
    # no-fetch switch as the diff path's base fetch; a failed fetch is said, and the paths
    # check then refuses on whatever is missing.
    if [ -n "$_cr_base_name" ] && [ "${KIPI_REVIEW_LOCAL_DIFF_NO_FETCH:-0}" != 1 ]; then
      git -C "$REVIEW_REPO" fetch -q origin "$_cr_base_name" "refs/pull/$PR/head" 2>/dev/null \
        || echo "  WARN: carry: could not refresh origin/$_cr_base_name and PR #$PR's head; deciding on the refs on disk" >&2
    fi
    if [ -n "$_cr_base_name" ]; then
      _cr_base_ref="$(git -C "$REVIEW_REPO" rev-parse --verify --quiet "refs/remotes/origin/${_cr_base_name}^{commit}" 2>/dev/null \
        || git -C "$REVIEW_REPO" rev-parse --verify --quiet "refs/heads/${_cr_base_name}^{commit}" 2>/dev/null || true)"
    fi
    _cr_why="$(approval_carry_paths "$REVIEW_REPO" "$_cr_base_ref" "$_cr_head" "$HEAD_SHA")"
    [ "$_cr_why" != "carry" ] || _cr_why="$(approval_carry_live "$STATUS_REPO_PATH" "$STATUS_CONTEXT" "$_cr_head" "$HEAD_SHA")"
    [ "$_cr_why" != "carry" ] || ! command -v risk_carry_ok >/dev/null || risk_carry_ok "$HEAD_SHA" \
      || _cr_why="no: a high-risk change, and not both readers have approved"
    if [ "$_cr_why" = "carry" ]; then
      echo "  approval carried: ${_cr_head} -> ${HEAD_SHA} ($_cr_verdict); the PR's own diff is unchanged (base merge or empty commit). No model call, no round spent."
      if [ "$POST" = "1" ]; then
        DEGRADED="${_cr_degraded:-0}"; REVIEW_BASE=""; CARRY_FROM="$_cr_head"
        post_reviewer_status "$HEAD_SHA" "$_cr_verdict" ""
      else
        echo "  dry run: --post would post the carried verdict ($_cr_verdict) as $STATUS_CONTEXT on ${HEAD_SHA:0:12}"
      fi
      exit 0
    fi
    echo "  approval not carried from ${_cr_head:0:12} to ${HEAD_SHA:0:12}: ${_cr_why#no: }"
  fi
fi
# ONE DELTA READ PAST THE CAP FOR A POST-APPROVAL FIX (ASK-7788). Above, a push that edits
# a PR line is never carried (ASK-6902: covered files are not reviewed lines). At the cap
# that left an approved PR's real fix no round to be read in, and cap-ladder.py closed it.
# So exactly at the cap (not past it: one extension per PR, never a loop), when the last
# usable verdict approved an earlier head and approval_confirm_paths says the push only
# modifies approved files and touches no protected path, the run falls through to the
# normal delta review with --base <approved head>. It is a real model read of approved..head,
# spends a round, and posts whatever that read says; a non-approval goes to cap-ladder.py
# through the existing post-round kick. --full, --base and a reopen never take this path.
CAP_CONFIRM=""
if [ "$REPLAY" != "1" ] && [ "$PRIOR_ROUNDS" -eq "$MAX_ROUNDS" ] && [ -z "$REOPEN_OF" ] \
   && [ "$FULL" = "0" ] && [ -z "$REVIEW_BASE_ARG" ] && [ -n "$HEAD_SHA" ] \
   && [ "${_cr_usable:-0}" = "1" ] && [ "${_cr_approves:-0}" = "1" ] \
   && [ -n "${_cr_head:-}" ] && [ "${_cr_head:-}" != "-" ] && [ "${_cr_head:-}" != "$HEAD_SHA" ]; then
  _cf_why="$(approval_confirm_paths "$REVIEW_REPO" "${_cr_base_ref:-}" "$_cr_head" "$HEAD_SHA")"
  if [ "$_cf_why" = "confirm" ]; then
    echo "  cap confirm: round $MAX_ROUNDS approved ${_cr_head:0:12}; the push to ${HEAD_SHA:0:12} only modifies approved files, so one delta review of ${_cr_head:0:12}..${HEAD_SHA:0:12} runs instead of the cap hand-off."
    CAP_CONFIRM=1; REVIEW_BASE_ARG="$_cr_head"; BASE_FLAG=1
  else
    echo "  no cap confirm from ${_cr_head:0:12} to ${HEAD_SHA:0:12}: ${_cf_why#no: }"
  fi
fi
# THE SECOND SEAT'S ONE READ AT THE CAP (ASK-7787). PR 1427's seat at 1b494733 was refused
# here at 3 codex rounds, so the HIGH gate had no exit for a capped PR, which is every PR
# cap-ladder.py holds. risk_seat_cap_pass (review-risk-lib.sh) is the bound: only the
# process risk_kick_second_seat started for this head, starts 1 or 2, no verdict yet.
SEAT_PASS=""
if [ "$REPLAY" != "1" ] && [ "$CAP_CONFIRM" != "1" ] && [ -z "$REOPEN_OF" ] && [ "$ENGINE" = "codex" ] \
   && [ "$STATUS_CONTEXT" != "kipi/reviewer-approved" ] && [ "$PRIOR_ROUNDS" -ge "$MAX_ROUNDS" ] \
   && [ -n "${HEAD_SHA:-}" ] && command -v risk_seat_cap_pass >/dev/null; then
  if _sp_why="$(risk_seat_cap_pass "$HEAD_SHA" 2>&1)"; then
    SEAT_PASS=1
    echo "  second seat past the cap: $PRIOR_ROUNDS $ENGINE rounds, one read of ${HEAD_SHA:0:12} for the risk hold ($_sp_why)"
  elif [ -n "${KIPI_RISK_SEAT_SHA:-}" ]; then
    echo "  second seat not past the cap: ${_sp_why:-refused}"
  fi
fi
if [ "$REPLAY" != "1" ] && [ "$CAP_CONFIRM" != "1" ] && [ "$SEAT_PASS" != "1" ] && { [ "$PRIOR_ROUNDS" -ge "$MAX_ROUNDS" ] || [ -n "$REOPEN_OF" ]; }; then
  CAP_MSG="review cap reached ($MAX_ROUNDS); cap-ladder.py takes this PR (woken when the cap is first hit, else its 2h run)"
  CAP_NOTE="$CAP_MSG"
  [ -z "$REOPEN_OF" ] || CAP_MSG="PR #$PR reopens capped #$REOPEN_OF (same branch or its commits); use cap-ladder.py"
  CAP_MSG=${CAP_MSG:0:140}  # GitHub refuses a status description over 140 chars; CAP_MSG is what the pending status posts (P35)
  [ -z "$REOPEN_OF" ] || CAP_NOTE="PR #$PR reopens capped PR #$REOPEN_OF (same branch, or it carries the capped commits and they are not on the base branch); a capped PR goes to cap-ladder.py (RCA), never a reopen. cap-ladder.py maps a PR by its sana/ask-N branch or the ASK id in its title. New work on the same ticket needs a branch cut from the base that does not carry the capped commits"
  # THE CAP DOES NOT HOLD A PR IT ALREADY APPROVED (ASK-5605). Consulting #644
  # and #645 were approved at round 3 by dry runs, so kipi/reviewer-approved was
  # never posted; every later --post hit this cap and cap-ladder.py does not take
  # an approved PR. Nothing moved them. When THIS engine's record is a usable
  # approval of the PR's CURRENT head, --post posts that verdict through
  # post_reviewer_status (the one writer of the gate) and stops. No model call.
  # Anything else (a moved head, an unusable or non-approving record, a reopen,
  # no --post) falls through to the refusal below unchanged.
  if [ -z "$REOPEN_OF" ] && [ -n "$HEAD_SHA" ]; then
    _cap_rec="$(verdict_record_path "$VERDICT_DIR" "$REVIEW_SLUG" "$PR")"
    _cap_fields="$(python3 -c 'import json,sys
try:
    d=json.load(open(sys.argv[1]))
    print("\t".join(["1" if d.get("usable") is True else "0", d.get("verdict","") or "", d.get("head_sha","") or "", "1" if d.get("degraded") is True else "0", d.get("review_base","") or ""]))
except Exception: print("0")' "$_cap_rec" 2>/dev/null || echo 0)"
    IFS=$'\t' read -r _cap_usable _cap_verdict _cap_head _cap_degraded _cap_base <<<"$_cap_fields"
    case "$_cap_verdict" in "APPROVE"|"APPROVE WITH NITS") _cap_approves=1 ;; *) _cap_approves=0 ;; esac
    if [ "${_cap_usable:-0}" = "1" ] && [ "$_cap_approves" = "1" ] && [ "${_cap_head:-}" = "$HEAD_SHA" ]; then
      echo "  cap reached ($PRIOR_ROUNDS $ENGINE rounds), but the recorded verdict for PR #$PR is a usable $_cap_verdict on the current head ${HEAD_SHA:0:12}. No model call made."
      if [ "$POST" = "1" ]; then
        # The record's own provenance rides into the status description, as it
        # did when that round would have posted it.
        DEGRADED="${_cap_degraded:-0}"; REVIEW_BASE="${_cap_base:-}"
        echo "  posting the recorded verdict ($_cap_verdict, record $(basename "$_cap_rec")) as $STATUS_CONTEXT"
        post_reviewer_status "$HEAD_SHA" "$_cap_verdict" ""
      else
        echo "  dry run: --post would post the recorded verdict ($_cap_verdict) as $STATUS_CONTEXT on ${HEAD_SHA:0:12}"
      fi
      exit 0
    fi
  fi
  # ONE WRITER, BOTH REFUSALS (ASK-3829): the cap and the reopen. The next
  # actor is the ladder; a failed write is said but the refusal still exits 14.
  if [ -n "$REOPEN_OF" ]; then
    REFUSAL_REASON="reopen of #$REOPEN_OF"
  else
    REFUSAL_REASON="review cap reached ($MAX_ROUNDS)"
  fi
  if ! python3 "$SCRIPT_DIR/review-rounds.py" refuse --dir "$VERDICT_DIR" \
       --slug "$REVIEW_SLUG" --pr "$PR" --head "${HEAD_SHA:-}" \
       --reason "$REFUSAL_REASON" --next-actor cap-ladder.py; then
    echo "  WARN: could not write the refusal record for PR #$PR; still refused" >&2
  fi
  echo "  REFUSING: PR #$PR already has $PRIOR_ROUNDS $ENGINE review round(s). $CAP_NOTE. No model call made."
  if [ "$POST" = "1" ]; then
    # One comment per PR, not one per refused call: the loop may keep calling.
    # THE MARKER IS THE HAND-OFF (ASK-3824). cap-ladder.py reads this marker on
    # an open PR, writes a fresh RCA, closes the PR (branch kept) and opens a new
    # one on the same branch, so the round count starts again under the ladder's
    # own count. The ticket this used to file went into a 1054-deep alert lane
    # asking a person to "decide merge, rework or close", and the pending status
    # below takes the PR out of review-redrive, so nothing else read it.
    # The marker goes down BEFORE the comment: when it waited on the comment, a
    # failed comment re-fired the send on every later call (PR #501 review).
    CAP_MARK="$ENGINE_DIR/.round-cap-${REVIEW_SLUG//\//_}-pr-$PR"
    if [ ! -f "$CAP_MARK" ] && : > "$CAP_MARK"; then
      gh pr comment "$PR" $KIPI_GH_REPO_ARGS --body "$CAP_NOTE" >/dev/null 2>&1 \
        || echo "  WARN: could not post the cap comment on PR #$PR" >&2
      kick_cap_ladder
    fi
    # Never downgrade an approval. A cap is not a finding, so a sha that is
    # already green stays green; pending goes only over a non-success state.
    # A FAILED read is not "no status": treating it as empty posted pending over
    # a live success (PR review round 2, major). Unknown means hands off.
    CUR_STATE=""; READ_OK=0
    if [ -n "$HEAD_SHA" ] && CUR_STATE="$(gh api "repos/$STATUS_REPO_PATH/commits/$HEAD_SHA/statuses" \
        --jq "[.[] | select(.context==\"$STATUS_CONTEXT\")][0].state" 2>/dev/null)"; then
      READ_OK=1
    fi
    [ -n "$HEAD_SHA" ] && [ "$READ_OK" = 0 ] \
      && echo "  WARN: could not read $STATUS_CONTEXT on $HEAD_SHA; status left untouched" >&2
    if [ "$READ_OK" = 1 ] && [ "$CUR_STATE" != "success" ]; then
      reviewer_status_run gh api -X POST "repos/$STATUS_REPO_PATH/statuses/$HEAD_SHA" \
          -f state=pending -f "context=$STATUS_CONTEXT" -f "description=$CAP_MSG" >/dev/null 2>&1 \
        || echo "  WARN: could not set $STATUS_CONTEXT=pending on $HEAD_SHA" >&2
    fi
    # ASK-7787: an advisory seat refused at its cap gives no second signal, ever, at
    # this head. #1345 sat held on 2026-12-21 with exactly this refusal.
    if [ "$STATUS_CONTEXT" != "kipi/reviewer-approved" ] && command -v risk_demote >/dev/null; then
      risk_demote "$HEAD_SHA"
    fi
  fi
  exit "$REVIEW_REFUSED"
fi

# THE TREE MUST ACTUALLY CONTAIN THE PR (sp-a72a9567). $SKEL comes from this
# script's own location, and the diff comes from `gh pr diff <N>` -- two
# independent sources that nothing was checking against each other. Run from
# worktree A against a PR on branch B and the reviewer reads A's files off disk
# while B's diff scrolls past, then writes a verdict record and a commit status
# attributing its findings to B's head sha.
#
# Not hypothetical. 2026-07-29, run from the ask-221 worktree against PR #35: it
# returned three findings in linear-sync.py, a file PR #35's diff does not touch at
# all. The findings were real bugs in ask-221; the PROVENANCE was false. That is
# worse than a wrong verdict, because the record looks authoritative.
#
# TWO TIERS, because a flat equality check would be wrong twice over. The PR's head
# may legitimately be BEHIND local HEAD (a push landing after the `gh pr view`
# above), so equality would refuse healthy runs -- ancestry is the real question.
# And an UNKNOWN object is not evidence of a mismatch: a stale or partial clone
# cannot prove ancestry either way, and inventing a refusal there would wedge the
# loop on a fetch problem. Unknown warns; known-but-unrelated refuses.
#
# WHY THIS RESOLVES INSTEAD OF REFUSING (codex review round 1 of PR #34, major).
# The first cut of this guard compared $HEAD_SHA against $SKEL's HEAD and exited 1
# on a mismatch. That reads correctly and is still wrong, because $SKEL is derived
# from BASH_SOURCE -- the script's own location -- and the autonomous caller is
# `linear-worker.sh:1133`, which runs `bash $SCRIPT_DIR/pr-review-agent.sh` out of
# the MAIN checkout while the PR's commits live in a worktree it cut at
# $STATE_DIR/worktrees/<issue>. cwd is irrelevant; BASH_SOURCE wins. So the PR head
# is never an ancestor of main's HEAD, the guard refuses EVERY autonomous review,
# and the worker's call site swallows it as `|| say WARN ... (the PR stands,
# unreviewed)`. A guard whose success case is "the loop silently reviews nothing"
# is worse than the hole it closed.
#
# The question the scar actually asks is not "is SKEL right?" but "which tree on
# this machine holds the code this PR's diff describes?" Worktrees share one object
# database, so the answer is discoverable: ask each worktree. Refusal is kept for
# the case where NO tree holds the commit -- that is the sp-a72a9567 shape, and it
# still must never be reviewed.
# THE DEFAULT IS THE REPO UNDER REVIEW, NOT THE SCRIPT'S OWN (PR #265 major).
#
# This defaulted to $SKEL, the tree this script lives in. For an EXTERNAL target
# (--target / KIPI_TARGET_REPO) that is a different repository entirely, and the
# WARN-and-proceed branch below leaves the default in place -- so the reviewer
# read files out of the skeleton and stamped the verdict with another repo's PR
# sha. Findings about a repository nobody asked about, with provenance saying
# otherwise. When no target is given REVIEW_REPO already IS $SKEL, so this
# changes nothing for the common case and fixes the case that was wrong.
REVIEW_ROOT="$REVIEW_REPO"

# REVIEW IN A DEDICATED DETACHED WORKTREE, NEVER IN A CHECKOUT SOMEONE IS USING
# (sp-8f95bba0). The search below correctly finds A tree holding the PR head --
# but when the live checkout happens to sit at that sha, "a tree that holds it"
# IS the founder's working directory, and that is where the review ran. Both
# PR #47 rounds recorded `workdir: <the founder's live checkout>` with
# `sandbox: workspace-write`.
#
# Two failures at once, and the second is the worse one:
#   READ  -- an edit during a 7-13 minute review means the reviewer judged a tree
#            state that never existed as a commit, while the verdict is stamped on
#            a head_sha whose content it did not read. The provenance is false in
#            exactly the way the tree guard exists to prevent.
#   WRITE -- workspace-write lets the reviewer modify the founder's live checkout.
#
# The workaround was "everyone holds still for 13 minutes", which is not a control.
# A detached worktree pinned to the exact sha is: it cannot drift while the review
# runs, nobody else is editing it, and the tree/PR match becomes true by
# construction rather than by search.
#
# One tree per PR, reused across rounds by re-detaching rather than removing --
# removal is a destructive op on a path this script does not own, and re-checkout
# reaches the same state.
# EVERY bail out of review_worktree clears the ref, not just the last one.
#
# CODEX MAJOR ON PR #265, round 2 -- this change reviewing itself, twice. The
# first cut deleted the ref only on the update-ref failure at the bottom. The
# four EARLIER bails (mkdir, checkout, worktree add, sha mismatch) returned
# without touching it, so a round that failed to materialise its tree left
# whatever the PREVIOUS round wrote. assert_pr_ref_not_stale then found a ref
# pointing at an old sha and `exit 1`s -- with no self-heal, on every subsequent
# round, until a human runs update-ref -d by hand. A guard whose only recovery
# is a human is an outage with a good error message.
#
# CLEARS BOTH TREES, and that is not belt-and-braces. refs/remotes/* lives in the
# common ref store for a real `git worktree`, so one clear would be enough THERE
# -- but the review tree is not always that. The suite's fixture builds it as an
# independent checkout with its OWN ref store, and clearing only through
# $REVIEW_REPO left the stale ref exactly where it was. Two cases went red
# immediately. That is the whole reason to run the test instead of trusting the
# reasoning about how git stores refs.
#
# $wt may not exist yet on the earliest bail; `git -C` on a missing directory
# just fails, and the redirect absorbs it, so passing it unconditionally is safe.
#
# Clearing is the safe direction, for the reason the bottom of this function
# already records: absent fails CLOSED (`git show pr/<N>:<file>` errors, which is
# answerable), stale fails OPEN (the same command silently returns old content).
_wt_bail() {  # _wt_bail <worktree-path>
  local wt="${1:-}"
  [ -n "$wt" ] && git -C "$wt" update-ref -d "refs/remotes/pr/$PR" >/dev/null 2>&1
  # AND THROUGH $REVIEW_REPO (PR #265 codex major, round 2). The earliest bail
  # is mkdir, and when THAT fails there is no review tree to clear through, so
  # clearing only $wt left the previous round's ref exactly where it was and
  # assert_pr_ref_not_stale wedged every later unattended review. For a real
  # `git worktree` the two share one ref store and the second clear is a no-op;
  # where they do not, it is the only one that runs.
  git -C "$REVIEW_REPO" update-ref -d "refs/remotes/pr/$PR" >/dev/null 2>&1
  return 1
}

# ONE RUN PER REVIEW TREE (PR #265 major). review_worktree re-detaches a SHARED
# path (review-trees/<slug>__pr-<N>) rather than making a fresh one, so two
# concurrent reviews of the same repo and PR point at one mutable checkout: run A
# is reading files while run B re-checkouts it to a different sha. Neither run
# can tell, and both stamp their verdicts with the sha they THINK they read.
#
# The lock is a PID file, written atomically and decided under a kernel flock
# (ASK-3930 round 3, see acquire_wt_lock). A stale lock whose holder is gone is
# reclaimed, because an operator who must clear locks by hand eventually clears
# one while a run is live.
_wt_lock_path=""
# Exit codes are FOUR-VALUED, and only 1 lets a caller treat the tree as nobody's.
# PR #265 round 2 split "could not lock" from "busy" because the stale-ref cleanup
# that is right when nobody has a tree deletes a live owner's evidence when
# somebody does. But "could not lock" stayed the DEFAULT, so python3 failing to
# launch, an unopenable mutex, a mutex timeout or an unreadable lock file each
# read as "nobody has it" and sent review_worktree to _wt_bail. Rounds 4 and 5 of
# ASK-3930 found two of those, one per round. So 1 is now earned, never defaulted:
# it is returned only on proof, and every outcome nobody planned for is 3.
#   0 = held by us: the helper said so AND the lock file names this run
#   1 = nobody owns it and the claim could not be written: an absent or dead
#       holder read inside the mutex. With clear-stale-ref, _wt_bail has already
#       run, inside the mutex. No other path returns 1.
#   2 = busy: a live holder that is not this run, read inside the mutex
#   3 = ownership unknown: anything else. Nothing may clear a ref on it.
acquire_wt_lock() {  # acquire_wt_lock <worktree-path> [clear-stale-ref]
  # EVERY CLAIM IS ONE KERNEL-LOCKED CRITICAL SECTION (ASK-3930 round 3). The PID
  # file is still the ownership record every reader uses, but deciding who gets it
  # (first claim, re-entry, stale reclaim, the reaper's claim) happens only while
  # holding an flock on one mutex file per review-trees directory. Rounds 1 to 3
  # each patched a userspace version: noclobber plus a stale reclaim let two
  # callers that read one dead PID both win; a mkdir mutex fixed that but needed
  # its own reclaim for a killed holder, an age check then rmdir by pathname, which
  # let a delayed contender delete a fresh mutex and both win again. Any userspace
  # lock that must survive a crashed holder needs that reclaim. The kernel drops an
  # flock when its holder dies, so this one has none, and the mutex file is never
  # unlinked, so no path can be swapped under a holder.
  # macOS ships no flock(1), so python3 takes it (the kipi-promote.sh take_lock
  # idiom); -I keeps a review tree's own files off its import path. The PID goes in
  # by link(), so the lock file is never seen empty. An empty one can only come
  # from a pre-round-3 run mid-create, so it gets a moment before it counts as stale.
  # RE-ENTRANT for this run: review_worktree is called more than once per review.
  local wt="$1" lock="$1.lock" clear="${2:-}" dir mutex rc
  dir="$(dirname "$wt")"; mutex="$dir/.tree-lock.mutex"
  # A failed mkdir proves nothing about the tree, so it is unknown (3) and clears
  # nothing. Round 6 first called it "no directory, so no owner" and cleared the
  # ref outside any mutex; Codex showed EACCES on a parent fails mkdir while the
  # tree exists and a live run owns it, and that run's ref was deleted.
  mkdir -p "$dir" 2>/dev/null || return 3
  # THIS SHELL HOLDS THE MUTEX, on fd 8, until the verdict AND any ref cleanup are
  # done. python3 flocks the inherited fd (the kipi-promote.sh take_lock idiom),
  # and an flock lives on the open file description, so it outlasts the python
  # child and is dropped only by the close below or by this shell dying. Round 5
  # named the gap: a cleanup run after the mutex is let go lets another run claim
  # the tree in between, and the cleanup then deletes that run's fresh ref.
  # The braces matter: a bare `exec 8>>f 2>/dev/null` silences this shell's stderr
  # for the rest of the run. Children started inside this window (cat, and git in
  # _wt_bail) inherit fd 8 too; bash 3.2 cannot hide it from them. A child that
  # outlived the window would hold the mutex, and every later claim then times out
  # as unknown (3), which keeps refs, so that leak fails closed.
  [ -e "$mutex" ] || (umask 077; : >> "$mutex") 2>/dev/null
  { exec 8>>"$mutex"; } 2>/dev/null || return 3
  python3 -I - "$lock" "$$" 8 "${SCRIPT_DIR:-}/linear-claim.py" <<'PYLOCK' 2>/dev/null
import fcntl, os, sys, time
lock, me, fd = sys.argv[1], sys.argv[2], int(sys.argv[3])
# 0, BUSY and UNOWNED are the only verdicts. Every other exit, an uncaught
# exception's 1 and a signal's 128+n included, reaches the shell as unknown (3).
BUSY, UNOWNED, TIMEOUT = 20, 21, 22

def holder():
    try:
        with open(lock, encoding="ascii", errors="replace") as fh:
            return fh.read().strip()
    except FileNotFoundError:
        return None

def proven_dead(text):
    # Only ESRCH proves a PID has no process. Until round 6 ANY kill() error read
    # as dead, so a liveness check that merely failed reclaimed a live owner's lock.
    try:
        pid = int(text)
    except ValueError:
        return True   # not a PID: no writer of this file names an owner this way
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OverflowError:
        return True   # past pid_t: no process can hold it
    except PermissionError:
        pass          # another user's live process
    return started_after_lock(pid)

def started_after_lock(pid):
    # A number given out again is no holder (ASK-7562). No answer: the lock stands.
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("linear_claim", sys.argv[4])
        claim = importlib.util.module_from_spec(spec)
        sys.modules["linear_claim"] = claim
        spec.loader.exec_module(claim)
        return claim.started_after(pid, lock)
    except Exception:
        return False

deadline = time.monotonic() + 5
while True:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
    except BlockingIOError:
        # Another process is inside the mutex, which covers the whole directory,
        # so a timeout says nothing about who owns THIS tree: unknown, never busy
        # and never unowned (ASK-3930 rounds 4 and 6).
        if time.monotonic() > deadline:
            sys.exit(TIMEOUT)
        time.sleep(0.02)
h = holder()
if h == "":
    time.sleep(0.2)
    h = holder()
if h == me:
    sys.exit(0)
if h is not None and not proven_dead(h):
    sys.exit(BUSY)
# PROOF IN HAND: inside the mutex, the holder is absent or dead. Only from here
# may a failure report UNOWNED, the one verdict that lets a ref be cleared.
tmp = "%s.%s.tmp" % (lock, me)
code = UNOWNED
try:
    if h is not None:
        try:
            os.unlink(lock)
        except FileNotFoundError:
            pass
    with open(tmp, "w") as fh:
        fh.write(me)
    os.link(tmp, lock)
    code = 0
except FileExistsError:
    code = BUSY   # a pre-round-3 run created it outside the mutex
except OSError:
    pass
finally:
    # Best effort. The link decides the claim, so failing to tidy the tmp name must
    # not turn a lock this run holds into a reported failure.
    try:
        os.unlink(tmp)
    except OSError:
        pass
sys.exit(code)
PYLOCK
  rc=$?
  case "$rc" in
    0)  [ "$(cat "$lock" 2>/dev/null)" = "$$" ] || rc=3 ;;
    20) rc=2 ;;
    21) rc=1; [ "$clear" = clear-stale-ref ] && _wt_bail "$wt" ;;
    *)  rc=3 ;;
  esac
  exec 8>&-
  [ "$rc" = 0 ] && _wt_lock_path="$lock"
  return "$rc"
}
release_wt_lock() {
  [ -n "$_wt_lock_path" ] || return 0
  if [ "$(cat "$_wt_lock_path" 2>/dev/null || true)" = "$$" ]; then
    command rm -f "$_wt_lock_path" 2>/dev/null || true
  fi
  _wt_lock_path=""
}
trap 'release_wt_lock' EXIT

review_worktree() {  # review_worktree <sha> -> prints path, or nothing
  # KEYED BY REPO AND PR (ASK-738). One shared review-trees/pr-<N> path meant
  # two repos' PR #42 shared a single detached worktree, re-checked out to
  # whichever repo asked last -- a review reading the wrong repository's files.
  local sha="$1" wt; wt="$(review_tree_path "$HOME/.config/kipi" "$REVIEW_SLUG" "$PR")"
  # Refuse rather than share. A second run gets rc 2 here and its caller waits for
  # the tree: the fallback search would hand it the builder's own checkout (ASK-7973).
  # A failure to materialise clears the stale ref -- EXCEPT when the reason is
  # that another run owns the tree.
  #
  # The first cut cleared on every failure, and codex caught the consequence: a
  # concurrent reviewer that LOST the lock deleted refs/remotes/pr/<N> out from
  # under the reviewer that WON it, invalidating a live review's evidence. My own
  # two fixes colliding -- the ref cleanup is right when nobody has a tree and
  # destructive when somebody does.
  #
  # This arm never calls _wt_bail itself (ASK-3930 round 6). acquire_wt_lock clears
  # the ref only when it has proven nobody owns the tree, and while it still holds
  # the claim mutex, so no run can claim the tree between the proof and the clear.
  # Unknown ownership leaves the ref: if it is stale, assert_pr_ref_not_stale
  # refuses this run, a refusal and never a review of the wrong commit, and the
  # next run that can lock refreshes it.
  acquire_wt_lock "$wt" clear-stale-ref
  case "$?" in
    0) : ;;
    2) echo "  WARN: another review holds $wt; leaving its ref alone." >&2
       return 2 ;;
    1) echo "  WARN: could not lock $wt, which nobody owns; its stale ref was cleared under the claim mutex." >&2
       return 1 ;;
    *) echo "  WARN: could not tell who owns $wt; leaving its ref alone and falling back." >&2
       return 1 ;;
  esac
  mkdir -p "$(dirname "$wt")" 2>/dev/null || _wt_bail "$wt" || return 1
  if [ -d "$wt/.git" ] || [ -f "$wt/.git" ]; then
    git -C "$wt" checkout --detach --force "$sha" >/dev/null 2>&1 || _wt_bail "$wt" || return 1
  else
    # DISK FLOOR (ASK-3648, PR #656 review). A NEW tree is cut from shell, so the
    # PreToolUse floor never sees it. Under the floor this bails like any failed
    # add, and the caller's documented fallback (tree search, with its WARN)
    # reviews without allocating. Re-detaching an existing tree, above, costs no
    # disk and is never refused. ${DISK_FLOOR_PY:-} is empty when a test lifts
    # this function out alone; empty or missing means proceed, as does exit 2.
    if [ -n "${DISK_FLOOR_PY:-}" ] && [ -f "$DISK_FLOOR_PY" ]; then
      local floor_line
      floor_line="$(python3 "$DISK_FLOOR_PY" --check </dev/null 2>/dev/null)"
      case "$?" in
        1) echo "  WARN: $floor_line; no new review tree for PR #$PR." >&2
           _wt_bail "$wt" || return 1
           return 1 ;;
        2) echo "  WARN: $floor_line; proceeding without the floor." >&2 ;;
      esac
    fi
    git -C "$REVIEW_REPO" worktree add --detach "$wt" "$sha" >/dev/null 2>&1 || _wt_bail "$wt" || return 1
  fi
  # A moved tree may now hold a pull request that changes a picture, so it is asked every round.
  if [ -n "${LEAN_TREE_SH:-}" ] && [ -f "$LEAN_TREE_SH" ]; then
    bash "$LEAN_TREE_SH" "$wt" >&2 || true
  fi
  # Prove it landed where we asked. A worktree silently sitting at the wrong sha
  # is the same false-provenance bug in a new costume.
  [ "$(git -C "$wt" rev-parse HEAD 2>/dev/null)" = "$sha" ] || _wt_bail "$wt" || return 1

  # REFRESH refs/remotes/pr/<N> TOO. Re-detaching moved HEAD but left this ref
  # wherever the FIRST round put it, and the reviewer's reproducers read the PR
  # through it (`git show pr/<N>:<file>`). So from round 2 onward the tree was
  # correct and the ref was stale, and the reviewer re-raised findings against
  # code the author had already fixed.
  #
  # Measured 2026-08-29: pr/253 sat at the pre-fix sha while the PR head had
  # moved, and that round's verdict was issued without the fix in view. On
  # ASK-353 it cost two whole rounds of re-raised findings before anyone looked
  # at the ref rather than at the code.
  #
  # This is a gate reading the wrong input, which is worse than a gate that
  # fails: it produces a confident verdict about a file that is not there.
  # Anchored here because this is the single place that pins tree-to-sha, so the
  # ref cannot drift from HEAD without this line drifting too.
  #
  # AND IF IT CANNOT BE MADE CORRECT, DELETE IT (Codex major on PR #265, which is
  # this change reviewing itself). The first cut just returned 1 here. But the
  # caller wraps this in `|| true` and degrades to reviewing the live tree, so a
  # swallowed failure left the tree re-detached, the ref stale, and the review
  # running anyway -- the exact state this function exists to prevent, reached
  # through its own error path.
  #
  # Deleting fails CLOSED: `git show pr/<N>:<file>` then errors on a missing ref,
  # which is answerable. Leaving it fails OPEN: the same command silently returns
  # round-1 content and the reviewer never knows it read the wrong file. No answer
  # beats a confident wrong one.
  if ! git -C "$wt" update-ref "refs/remotes/pr/$PR" "$sha" >/dev/null 2>&1 ||
     [ "$(git -C "$wt" rev-parse "refs/remotes/pr/$PR" 2>/dev/null)" != "$sha" ]; then
    git -C "$wt" update-ref -d "refs/remotes/pr/$PR" >/dev/null 2>&1 || true
    git -C "$REVIEW_REPO" update-ref -d "refs/remotes/pr/$PR" >/dev/null 2>&1 || true
    return 1
  fi
  printf '%s' "$wt"
}

# NO REVIEW MAY START WHILE A STALE pr/<N> REF EXISTS. Checked HERE, at the
# caller, because nothing review_worktree returns can enforce it: it is invoked
# inside `$( )`, so it runs in a SUBSHELL -- `return 1` is swallowed by the
# `|| true` below, and even `exit` would only leave the subshell. A guard whose
# every failure signal is discarded by its own call site is not a guard.
#
# So the invariant is asserted independently of the function's result: after the
# call, the ref is either absent or equal to the sha under review. Anything else
# and the reproducers would read another commit's files while reporting this sha
# (sp-690ba60b / ASK-1120), which is a confident wrong answer rather than a
# failure, so this refuses instead of degrading.
#
# Codex found this twice on PR #265, both times correctly. Round 1: returning 1
# left the ref stale because the caller degrades. Round 2: the cleanup's own
# `|| true` meant a failed DELETE was swallowed too. Both are the same shape --
# an error path that lands in the exact state the guard exists to prevent.
assert_pr_ref_not_stale() {  # assert_pr_ref_not_stale <dir> <sha>
  local dir="$1" sha="$2" now
  # --verify --quiet IS LOAD-BEARING. Bare `rev-parse <missing-ref>` prints the
  # REF NAME on stdout and exits non-zero, so `now` came back as the literal
  # string "refs/remotes/pr/<N>" -- non-empty, not equal to the sha, and the
  # assertion refused every FIRST-round review, where absent is the normal state.
  # Caught by the absent-ref case below, which is why that case exists.
  now="$(git -C "$dir" rev-parse --verify --quiet "refs/remotes/pr/$PR" 2>/dev/null || true)"
  [ -z "$now" ] && return 0          # absent is safe: a reproducer errors loudly
  [ "$now" = "$sha" ] && return 0
  echo "FATAL: refs/remotes/pr/$PR is stale (${now:0:8}, reviewing ${sha:0:8}) and could not be corrected or removed." >&2
  echo "       Refusing to review: the reproducers read the PR through that ref and would report on the wrong commit." >&2
  echo "       Clear it by hand:  git -C $dir update-ref -d refs/remotes/pr/$PR" >&2
  exit 1
}

if [ -n "$HEAD_SHA" ] && git -C "$REVIEW_REPO" cat-file -e "${HEAD_SHA}^{commit}" 2>/dev/null; then
  # A TREE IN USE IS WAITED FOR, NEVER REPLACED (ASK-7973). The search below takes any checkout
  # at this commit, and that is the builder's own: on 2026-12-24 a second reader of PR 1648 read
  # one there while deliberate breaks ran in it, for 47 seconds. A first reader that has just
  # started this one ends within seconds; a whole second read running beside it does not.
  _tree_waited=0
  while :; do
    ISOLATED="$(review_worktree "$HEAD_SHA")"; _tree_rc=$?
    [ "$_tree_rc" = 2 ] || break
    if ! [ "$_tree_waited" -lt "${KIPI_REVIEW_TREE_WAIT:-300}" ]; then
      echo "  ENV: another review of PR #$PR still holds the review tree after ${_tree_waited}s, so no review this run (exit 9). Start it again when that one has ended." >&2
      exit 9
    fi
    sleep 5; _tree_waited=$((_tree_waited + 5))
  done
  assert_pr_ref_not_stale "${ISOLATED:-$REVIEW_REPO}" "$HEAD_SHA"
  if [ -n "$ISOLATED" ]; then
    REVIEW_ROOT="$ISOLATED"
    echo "  tree: $REVIEW_ROOT (detached at ${HEAD_SHA:0:8}; isolated from any checkout in use)"
    HEAD_SHA_ISOLATED=1
  else
    # UNDER THE DISK FLOOR IS THE MACHINE, NOT THE REVIEW (ASK-3648, PR #656
    # review round 2, finding 1). review_worktree refused a new tree; that runs in
    # a subshell, so the floor is read again here. Exit 9 is this script's code
    # for a machine condition (see the runner-unavailable exits below), and
    # linear-worker.sh reads 9 as env_halt: no charge, no "reviewer failed" line.
    # The fallback below would refuse anyway, with no tree at this sha, and blame
    # the clone.
    if [ -n "${DISK_FLOOR_PY:-}" ] && [ -f "$DISK_FLOOR_PY" ]; then
      FLOOR_LINE="$(python3 "$DISK_FLOOR_PY" --check </dev/null 2>/dev/null)"
      if [ "$?" -eq 1 ]; then
        echo "  ENV: $FLOOR_LINE; no review tree for PR #$PR, so no review this run. A condition of the machine (exit 9), not of the PR; the next run reviews it once space is back." >&2
        exit 9
      fi
    fi
    # Say it out loud rather than quietly reviewing the live tree. A degraded run
    # that nobody knows is degraded is how the original defect stayed invisible.
    echo "  WARN: could not materialise an isolated worktree at ${HEAD_SHA:0:8}; falling back to tree search. A concurrent edit during this review would corrupt its provenance (sp-8f95bba0)." >&2
    HEAD_SHA_ISOLATED=0
  fi
elif [ -n "$HEAD_SHA" ]; then
  # OBJECT ABSENT -> fall through to the ORIGINAL tier-1 path (warn, proceed).
  # I briefly made this refuse, on the reasoning that no tree can be built at a
  # missing object so the provenance must be false. The tree-guard suite refused
  # the change and was right: a stale or partial clone cannot prove ancestry
  # EITHER WAY, so refusing wedges the loop on a fetch problem, and every reviewer
  # case in test-severity-floor.sh reports a fabricated sha and takes exactly this
  # branch. Isolation raises the floor for the case that actually occurs (the
  # object is present); it does not get to redefine the case it cannot serve.
  HEAD_SHA_ISOLATED=0
else
  HEAD_SHA_ISOLATED=0
fi

if [ "$HEAD_SHA_ISOLATED" != "1" ] && [ -n "$HEAD_SHA" ]; then
  if ! git -C "$REVIEW_REPO" cat-file -e "${HEAD_SHA}^{commit}" 2>/dev/null; then
    echo "  WARN: $REVIEW_REPO does not have commit $HEAD_SHA, so the tree/PR match cannot be proven (stale or partial clone?). Proceeding; a review of the wrong tree would report findings absent from this diff." >&2
  elif [ "$(git -C "$REVIEW_REPO" rev-parse HEAD 2>/dev/null)" != "$HEAD_SHA" ]; then
    # THE TRIGGER HAD THE SAME BUG AS THE SELECTION, and my own reproducer for
    # the selection is what found it. This asked whether $REVIEW_REPO CONTAINS
    # the PR head, and short-circuited to reviewing $REVIEW_REPO when it did --
    # so a checkout ten commits past the PR was used directly, with no check at
    # all. Fixing only the loop below would have left the commoner path open.
    #
    # Now: $REVIEW_REPO qualifies only when it is checked out AT the sha.
    # Anything else falls into the search, which also demands exact equality and
    # refuses if nothing matches.
    #
    # Blast radius is small by construction: the PRIMARY path is an isolated
    # worktree materialised AT the sha, and this whole branch runs only when that
    # materialisation failed. Tightening a degraded path costs refusals that name
    # the commit; leaving it costs confident reviews of code the PR does not have.
    #
    # SKEL does not hold the PR at its head. Find a worktree that does.
    # `worktree list --porcelain` emits a `worktree <path>` line per tree, SKEL
    # included; testing SKEL again is harmless and keeps the loop free of a
    # special case.
    # EXACTLY AT THE SHA, not merely containing it (PR #265 codex major).
    #
    # This asked `--is-ancestor "$HEAD_SHA" HEAD`, which is true for every
    # DESCENDANT. A worktree ten commits past the PR head satisfied it, so the
    # reviewer read FILES from newer code and the verdict was stamped with the
    # captured older sha -- findings cited lines the PR does not contain, and the
    # provenance said otherwise. That is the same false-provenance defect the
    # isolated-worktree path above exists to prevent, reached through its
    # fallback.
    #
    # Tightening this means MORE refusals, and that is the correct direction: the
    # refusal below names the commit and how to get it, while a descendant tree
    # produces a confident review of the wrong code with nothing saying so. No
    # answer beats a wrong one, and this is the degraded path, not the normal one.
    FOUND_ROOT=""
    while IFS= read -r wt; do
      [ -n "$wt" ] || continue
      [ -d "$wt" ] || continue
      if [ "$(git -C "$wt" rev-parse HEAD 2>/dev/null)" = "$HEAD_SHA" ]; then
        FOUND_ROOT="$wt"; break
      fi
    done < <(git -C "$REVIEW_REPO" worktree list --porcelain 2>/dev/null | awk '/^worktree /{print substr($0,10)}')

    if [ -n "$FOUND_ROOT" ]; then
      REVIEW_ROOT="$FOUND_ROOT"
      echo "  tree: $REVIEW_ROOT (holds PR #$PR at ${HEAD_SHA:0:8}; the script itself lives in $SKEL, the code under review in $REVIEW_REPO)"
    else
      echo "REFUSING: PR #$PR is at $HEAD_SHA, and no worktree of $REVIEW_REPO (HEAD $(git -C "$REVIEW_REPO" rev-parse --short HEAD 2>/dev/null)) is checked out AT that commit. A tree that merely CONTAINS it holds newer files, which would be reviewed and then stamped with this sha." >&2
      echo "  The reviewer reads FILES from a tree and the DIFF from the PR. With no tree holding this commit, every finding would cite code that is not in this PR, stamped with this PR's sha." >&2
      echo "  Fetch the PR's head, or run it from a tree that has it. No review was dispatched and NO status was posted -- absent is not approved." >&2
      exit 1
    fi
  fi
fi

# $REVIEW is only a variable at this point -- the file is not created until the
# reviewer's stdout redirect at the bottom -- so review_round's "existing + 1" is
# exactly this run's round number. (Counting after the redirect would double it.)
# The SLUG is passed because the counter keys on it exactly as this script's
# writer does. Without it the counter globs the legacy `pr-<N>-*.md`, matches
# none of the repo-keyed files written since ASK-738, and reports round 1 on
# every run -- which is how ROUND_RULE below sat unarmed (ASK-1957).
ROUND="$(review_round "$ENGINE_DIR" "$PR" "$REVIEW_SLUG")"
[ "$REPLAY" = "1" ] && ROUND="$REPLAY_ROUND"
echo "  round: $ROUND (engine: $ENGINE)"

# DELTA ROUNDS (ASK-3884, sp-ff374488). Founder rule 11, 2026-11-06: "option 1.
# not all changes need a full cycle review". Round 1 reads the whole PR; a later
# round reads only `git diff <last reviewed sha> <head>`. Before this the only
# flags were --issue, --engine, --repo and --post, so every round re-read the
# whole PR, and on [client] PR #23 the delta round had to go to a separate agent
# that could not post kipi/reviewer-approved.
#
# Every doubtful case falls back to a FULL read, never to a smaller one: a full
# review of a delta is wasted tokens, a delta review standing in for an unread
# change is an unearned green. So:
#   - the receipt's head_sha is a base only when that record says usable. A
#     provider blip writes a record too, and nobody read the sha it names.
#   - a base that is not an ancestor of the head (a rebase, a force-push) has no
#     meaningful delta, so the whole PR is read and the log says why.
# Two explicit-input mistakes REFUSE instead, because guessing what the caller
# meant is worse than saying no: a --base that is not a commit here, and a base
# equal to the head (nothing new; the verdict on that sha already stands).
REVIEW_BASE=""
SAME_HEAD_REC=""
# --full and --base ask for opposite things; picking one silently hides the
# caller's mistake behind a run that looks fine.
if [ "$FULL" = "1" ] && [ "$BASE_FLAG" = "1" ]; then
  echo "REFUSING: --full and --base contradict each other. No review ran; no verdict posted." >&2
  exit 1
fi
[ "$FULL" = "1" ] && echo "  delta: --full given; reading the whole PR."
# `--base` with no value is a caller mistake, not a request for a full review;
# reading it as one would hide the mistake behind a run that looks fine.
if [ "$BASE_FLAG" = "1" ] && [ -z "$REVIEW_BASE_ARG" ]; then
  echo "REFUSING: --base needs a sha. No review ran; no verdict posted." >&2
  exit 1
fi
if [ -n "$REVIEW_BASE_ARG" ]; then
  REVIEW_BASE="$(git -C "$REVIEW_REPO" rev-parse --verify --quiet "${REVIEW_BASE_ARG}^{commit}" 2>/dev/null || true)"
  if [ -z "$REVIEW_BASE" ]; then
    echo "REFUSING: --base $REVIEW_BASE_ARG is not a commit in $REVIEW_REPO. No review ran; no verdict posted." >&2
    exit 1
  fi
  BASE_SOURCE="--base"
elif [ "$DELTA" = "1" ]; then
  _rec="$(verdict_record_path "$VERDICT_DIR" "$REVIEW_SLUG" "$PR")"
  _usable="$(python3 -c 'import json,sys
try: print("1" if json.load(open(sys.argv[1])).get("usable") is True else "0")
except Exception: print("0")' "$_rec" 2>/dev/null || echo 0)"
  _prev="$(head_sha_from_record "$_rec")"
  if [ "$_usable" = "1" ] && [ -n "$_prev" ]; then
    REVIEW_BASE="$(git -C "$REVIEW_REPO" rev-parse --verify --quiet "${_prev}^{commit}" 2>/dev/null || true)"
    [ -n "$REVIEW_BASE" ] || echo "  WARN: delta: last reviewed sha ${_prev:0:12} is not in $REVIEW_REPO; reading the whole PR." >&2
  else
    echo "  delta: no usable earlier review of PR #$PR on record; reading the whole PR (round 1)."
  fi
  BASE_SOURCE="this engine's verdict record"
  # NOTHING NEW SINCE THE RECORD, ON THE DEFAULT PATH: read the whole PR, never
  # refuse. The refusals below exist for an explicit --base. A record is also
  # written by a dry run and by a REQUEST CHANGES round, so refusing here would
  # leave a --post run on that head, or a CI re-trigger commit with the same
  # tree, unable to put any status on the head (ASK-5093).
  # THE SAME SHA IS NOT RE-READ (ASK-6052). It used to fall to a whole read
  # here too: 18 of 48 round-2+ full reads in the 7 days to 2026-11-30 were a
  # re-review of the exact head already on record (about $10/day on opus-5),
  # mostly linear-worker.sh reviewing again after a build attempt that failed
  # without a push. The reuse check sits below the model route, because the
  # record is reused only when this run would use the model that wrote it.
  # A same-tree commit with a NEW sha (a CI re-trigger) still reads the whole PR:
  # the record names a different sha, and a status is a claim about one sha.
  if [ -n "$REVIEW_BASE" ] && [ "$REVIEW_BASE" = "$HEAD_SHA" ]; then
    SAME_HEAD_REC="$_rec"
    REVIEW_BASE=""
  elif [ -n "$REVIEW_BASE" ] && git -C "$REVIEW_REPO" diff --quiet "$REVIEW_BASE" "$HEAD_SHA" 2>/dev/null; then
    echo "  delta: nothing new since the last reviewed sha ${REVIEW_BASE:0:12}; reading the whole PR."
    REVIEW_BASE=""
  fi
fi
if [ -n "$REVIEW_BASE" ]; then
  if [ "$REVIEW_BASE" = "$HEAD_SHA" ]; then
    echo "REFUSING: nothing to review since ${REVIEW_BASE:0:12}, which is the head of PR #$PR. The verdict on that sha stands. No review ran; no verdict posted." >&2
    exit 1
  fi
  if [ -z "$HEAD_SHA" ] || ! git -C "$REVIEW_REPO" merge-base --is-ancestor "$REVIEW_BASE" "$HEAD_SHA" 2>/dev/null; then
    echo "  WARN: delta base ${REVIEW_BASE:0:12} is not an ancestor of head ${HEAD_SHA:0:12} (rebase or force-push?); reading the whole PR." >&2
    REVIEW_BASE=""
  elif git -C "$REVIEW_REPO" diff --quiet "$REVIEW_BASE" "$HEAD_SHA" 2>/dev/null; then
    # An EMPTY delta: a new sha whose tree equals the reviewed one (an empty
    # commit to re-trigger CI, a revert and reapply). The sha check above lets it
    # through, and the first cut handed the engine a 0-byte diff and posted green
    # on the head (PR #619 review round 2, major, repro'd). A round that reads
    # nothing must not move the gate. A full review (no flag) is the way to put a
    # verdict on this head.
    echo "REFUSING: nothing to review: the tree at head ${HEAD_SHA:0:12} is identical to the tree at ${REVIEW_BASE:0:12}. No review ran; no verdict posted. Run without --base, or with --full, for a full review of this head." >&2
    exit 1
  else
    # A RANGE THAT CROSSES A MERGE OF THE BASE BRANCH (PR #821 round 1, major).
    # The delta is a two-dot diff, so base-branch commits merged into the PR
    # between rounds land in pr.diff as if the PR owned them. pr-owner.py runs
    # `gh pr update-branch`, which writes exactly that merge commit, and the
    # repro'd round 2 read only another PR's code and posted green. When the
    # fork point against the base moved, read the whole PR (anchored at the
    # merge base, like gh pr diff). baseRefName is its own gh call rather than a
    # third field in PR_META at the head read: dozens of test stubs answer that
    # read with exactly two tab fields. No base name or no local ref for it:
    # the move cannot be ruled out, so the whole PR.
    _base_name="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json baseRefName -q .baseRefName 2>/dev/null || true)"
    _base_ref=""
    if [ -n "$_base_name" ]; then
      _base_ref="$(git -C "$REVIEW_REPO" rev-parse --verify --quiet "refs/remotes/origin/${_base_name}^{commit}" 2>/dev/null \
        || git -C "$REVIEW_REPO" rev-parse --verify --quiet "refs/heads/${_base_name}^{commit}" 2>/dev/null || true)"
    fi
    _mb_old=""; _mb_new=""
    if [ -n "$_base_ref" ]; then
      _mb_old="$(git -C "$REVIEW_REPO" merge-base "$_base_ref" "$REVIEW_BASE" 2>/dev/null || true)"
      _mb_new="$(git -C "$REVIEW_REPO" merge-base "$_base_ref" "$HEAD_SHA" 2>/dev/null || true)"
    fi
    if [ -z "$_base_ref" ] || [ -z "$_mb_old" ] || [ "$_mb_old" != "$_mb_new" ]; then
      if [ -z "$_base_ref" ]; then
        echo "  WARN: delta: could not resolve the PR's base branch '${_base_name:-?}' locally, so a merge of it into ${REVIEW_BASE:0:12}..${HEAD_SHA:0:12} cannot be ruled out; reading the whole PR." >&2
      else
        echo "  WARN: delta: the range ${REVIEW_BASE:0:12}..${HEAD_SHA:0:12} crosses a merge of base branch '$_base_name' (merge base moved ${_mb_old:0:12} -> ${_mb_new:0:12}); reading the whole PR." >&2
      fi
      REVIEW_BASE=""
    else
      echo "  delta: reviewing only ${REVIEW_BASE:0:12}..${HEAD_SHA:0:12} (base from $BASE_SOURCE)"
    fi
  fi
fi

# A repeat review must not re-litigate. Fresh eyes on the CODE is the point;
# fresh eyes on the ARGUMENT is how a PR grinds forever (PR #11 reached round 4
# with findings still arriving). So from round 2 on, the reviewer is told the
# round and is required to re-prove any finding it wants to raise again.
# FETCH THE PR FRESH, OUTSIDE THE SANDBOX (2026-10-13). The reviewer is offline
# on purpose (CODEX_SANDBOX), so the script reads GitHub at review start and the
# prompt points at these files. A failed fetch is the machine's failure, not a
# review: exit 9, no status posted (absent is not approved).
PR_CONTEXT_DIR="$(mkdir -p "$SCRATCH_BASE" && mktemp -d "$SCRATCH_BASE/ctx.XXXXXX")" || {
  echo "REFUSING: cannot create a PR context dir under $SCRATCH_BASE. No review ran; no verdict posted." >&2
  exit 4; }
printf '%s\n' "$$" > "$PR_CONTEXT_DIR/.review-pid" 2>/dev/null || true
# A delta round's pr.diff is the local `git diff <base> <head>`; both shas were
# proven present and ordered above. The PR view is still fetched, so the PR's
# title, body and state come from GitHub either way.
#
# A PR OVER 300 FILES HAS NO gh DIFF (ASK-6292). `gh pr diff` answers HTTP 406
# "exceeded the maximum number of files (300)", the fetch below failed, the script
# exited 9 and no verdict ever existed. kipi/reviewer-approved is a required check
# in a consulting instance, so its PR #109 (2872 files) could never merge. On exactly
# that refusal the diff is built locally: merge-base(base branch, head)..head in the
# review tree, which is what GitHub's three-dot diff is. Any other gh failure is
# still the machine's failure (exit 9), so a 500 or an auth error never becomes a
# silent whole-tree read.
#
# CASE DATA STAYS OUT OF THE ENGINE'S READ. A PR that large is a landing of a whole
# investigation tree. The paths below are excluded from the diff on every route (by
# pathspec on a local diff, by filter_case_blocks on a gh diff), their
# list is written to $REVIEW_EXCLUDED_LIST and printed to the run log, and the
# prompt tells the engine not to open them. Only PATHS are logged, never contents.
# Residual, named in the prompt rather than hidden: the tree on disk still holds
# those files; the engine is told, not sandboxed, away from them.
CASE_DATA_PATHS="${KIPI_REVIEW_CASE_PATHS:-q-investigate/investigations/}"
# A whitespace-only override yields zero words: no exclusion, and an empty array
# that bash 3.2 (the system shell) treats as unbound under set -u (review round 2).
[ -n "$(printf '%s' "$CASE_DATA_PATHS" | tr -d '[:space:]')" ] || CASE_DATA_PATHS="q-investigate/investigations/"
LOCAL_DIFF_MODE=0; EXCLUDED_COUNT=0; REVIEW_EXCLUDED_LIST=""
# CASE CODE IS REVIEWED, CASE DATA IS NOT (ASK-6917). The whole case tree was left
# out, so a PR holding only case code (a case's method/*.py) was "nothing to review",
# got no kipi/reviewer-approved and could not merge; it was reviewed only by
# narrowing KIPI_REVIEW_CASE_PATHS by hand. Code is decided by PATH, one rule on both
# routes: under a case path, inside a method/ or tests/ directory, ending .py or .sh.
# Everything else under a case path is data, so an unknown kind (a .json in tests/,
# a .py in evidence/) fails toward being left out.
_case_code_globs() {  # _case_code_globs <prefix>: the git glob pathspecs for its code
  local p="${1%/}/" d x
  for d in method tests; do for x in py sh; do printf '%s**/%s/**/*.%s\n' "$p" "$d" "$x"; done; done
}
_CASE_CODE_RE='(^|/)(method|tests)/(.*/)?[^/]+[.](py|sh)$'
_case_excludes() {  # the whole case paths, as exclude pathspecs
  local p; for p in $CASE_DATA_PATHS; do printf ':(exclude)%s\n' "$p"; done
}
_case_code_includes() {  # the case code, as positive glob pathspecs
  local p g; for p in $CASE_DATA_PATHS; do
    while IFS= read -r g; do printf ':(glob)%s\n' "$g"; done < <(_case_code_globs "$p")
  done
}
local_pr_diff() {  # local_pr_diff <from> <to> [--name-only|--shortstat]; case data excluded
  local from="$1" to="$2" mode="${3:-}" ex=() inc=()
  while IFS= read -r _l; do ex+=("$_l"); done < <(_case_excludes)
  while IFS= read -r _l; do inc+=("$_l"); done < <(_case_code_includes)
  # Two reads: a path matching a positive pathspec AND an exclude is excluded, so case
  # code cannot be re-admitted in the first read. The second holds only case code,
  # which the first left out, so no file is in both.
  if [ "$mode" = "--shortstat" ]; then
    # Two shortstat lines would be two summaries; sum one numstat instead.
    { git -C "$REVIEW_ROOT" diff --numstat "$from" "$to" -- . ${ex[@]+"${ex[@]}"} &&
      git -C "$REVIEW_ROOT" diff --numstat "$from" "$to" -- ${inc[@]+"${inc[@]}"}; } |
      awk -F '\t' '{ f++; if ($1 != "-") a += $1; if ($2 != "-") d += $2 }
        END { if (!f) exit   # git print_stat_summary: a zero side is shown only when both are zero
          s = sprintf(" %d file%s changed", f, (f == 1 ? "" : "s"))
          if (a || !d) s = s sprintf(", %d insertion%s(+)", a, (a == 1 ? "" : "s"))
          if (d || !a) s = s sprintf(", %d deletion%s(-)", d, (d == 1 ? "" : "s"))
          print s }'
    return "${PIPESTATUS[0]}"
  fi
  git -C "$REVIEW_ROOT" diff $mode "$from" "$to" -- . ${ex[@]+"${ex[@]}"} || return 1
  git -C "$REVIEW_ROOT" diff $mode "$from" "$to" -- ${inc[@]+"${inc[@]}"}
}
note_excluded_case_paths() {  # note_excluded_case_paths <from> <to>: list + log
  local from="$1" to="$2" p g cx
  for p in $CASE_DATA_PATHS; do
    cx=()
    while IFS= read -r g; do cx+=(":(exclude,glob)$g"); done < <(_case_code_globs "$p")
    git -C "$REVIEW_ROOT" diff --name-only "$from" "$to" -- "$p" "${cx[@]}" >> "$REVIEW_EXCLUDED_LIST" 2>/dev/null || true
  done
  log_excluded_case_paths
}
# A gh-served diff is filtered here, from the diff's own headers, so the count is
# exactly the blocks removed (review round 4, major: a count from one read and a diff
# from another told the engine and a public PR that case data was left out of a diff
# that held it). A header under a case path on EITHER side drops the block, so a
# rename out of case data is dropped too: the filter fails toward leaving out more.
filter_case_blocks() {  # stdin: a git diff; stdout: it without case-path blocks
  awk -v prefixes="$CASE_DATA_PATHS" -v names="$REVIEW_EXCLUDED_LIST" -v code="$_CASE_CODE_RE" '
    BEGIN { n = split(prefixes, P, " ") }   # " " trims, so no empty prefix
    # A side is data when it sits under a case path and is not case code: the same
    # rule as _case_code_globs, so the gh route and the local route agree.
    function is_data(path,   i, r) {
      for (i = 1; i <= n; i++) if (index(path, P[i]) == 1) {
        r = substr(path, length(P[i]) + 1)
        return (r ~ code) ? 0 : 1
      }
      return 0
    }
    /^diff --git / {
      h = substr($0, 12); gsub(/"/, "", h); skip = 0
      sa = h; sub(/ b\/.*$/, "", sa); sub(/^a\//, "", sa)
      sb = h; sub(/^a\/.* b\//, "", sb)
      if (is_data(sa)) skip = 1
      else if (is_data(sb)) skip = 2
      # Name the side that is case data: a rename OUT of it named the non-case
      # destination (PR #1021 review round 1, minor).
      if (skip == 1) { nm = h; sub(/ b\/.*$/, "", nm); sub(/^a\//, "", nm); print nm >> names }
      if (skip == 2) { nm = h; sub(/^a\/.* b\//, "", nm); print nm >> names }
    }
    !skip { print }'
}
log_excluded_case_paths() {
  EXCLUDED_COUNT="$(wc -l < "$REVIEW_EXCLUDED_LIST" | tr -d ' ')"
  [ "$EXCLUDED_COUNT" -gt 0 ] || return 0
  # fetch_pr_diff's stderr is the caller's err file, so the log lines wait in a file
  # that the caller prints to the real log once the fetch is done.
  {
    echo "  excluded from the engine's read ($EXCLUDED_COUNT case-data paths under: $CASE_DATA_PATHS):"
    sed 's/^/    excluded: /' "$REVIEW_EXCLUDED_LIST"
  } >> "$PR_CONTEXT_DIR/local-diff.log"
}
fetch_pr_diff() {
  if [ -n "$REVIEW_BASE" ]; then
    # Case data is excluded from a delta too: round 2 of a 2872-file PR is still
    # a read of that landing.
    note_excluded_case_paths "$REVIEW_BASE" "$HEAD_SHA"
    local_pr_diff "$REVIEW_BASE" "$HEAD_SHA"
    return
  fi
  local _gout="$PR_CONTEXT_DIR/gh-diff.out" _gerr="$PR_CONTEXT_DIR/gh-diff.err" _rc=0
  # A replay's whole read is the frozen commit against its merge base, built
  # locally: gh only serves the live head's diff.
  if [ "$REPLAY" != "1" ]; then
  gh pr diff "$PR" $KIPI_GH_REPO_ARGS >"$_gout" 2>"$_gerr" || _rc=$?
  if [ "$_rc" = 0 ]; then filter_case_blocks < "$_gout"; log_excluded_case_paths; return 0; fi
  cat "$_gerr" >&2
  # Both phrases, so a different 406 stays exit 9. "of files" and "of lines" are the
  # same size refusal; a 2872-file PR may get either (PR #1021 review round 1, minor).
  # gh also refuses a diff holding raw terminal escape bytes (PR #1340, 2026-12-21:
  # its fixtures carry real ANSI log lines). The bytes are not a hazard in a file the
  # model reads, so that refusal takes the same local-diff route as a size refusal.
  if ! grep -qi "contains terminal escape sequences" "$_gerr"; then
  if ! grep -q "406" "$_gerr" || ! grep -qi "exceeded the maximum number of" "$_gerr"; then return "$_rc"; fi
  fi
  fi
  local _bn _br _mb
  _bn="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json baseRefName -q .baseRefName 2>/dev/null || true)"
  [ -n "$_bn" ] || { echo "  local diff: PR #$PR has no readable base branch name" >&2; return "$_rc"; }
  # A stale origin/<base> makes the merge base older than the real fork point and
  # pulls other, already-merged PRs' commits into the diff, which then got a green
  # with no warning (PR #1021 review round 1, major: the fetch failure was swallowed).
  # A failed refresh is the machine's failure: exit 9, like any other failed fetch.
  # Skippable only so a test never reaches the network.
  if [ "${KIPI_REVIEW_LOCAL_DIFF_NO_FETCH:-0}" != 1 ] && ! git -C "$REVIEW_ROOT" fetch -q origin "$_bn" 2>/dev/null; then
    echo "  local diff: could not refresh origin/$_bn in $REVIEW_ROOT; a stale base would put other PRs' commits in the diff" >&2
    return 1
  fi
  _br="$(git -C "$REVIEW_ROOT" rev-parse --verify --quiet "refs/remotes/origin/${_bn}^{commit}" 2>/dev/null \
    || git -C "$REVIEW_ROOT" rev-parse --verify --quiet "refs/heads/${_bn}^{commit}" 2>/dev/null || true)"
  _mb=""; [ -n "$_br" ] && [ -n "$HEAD_SHA" ] && _mb="$(git -C "$REVIEW_ROOT" merge-base "$_br" "$HEAD_SHA" 2>/dev/null || true)"
  [ -n "$_mb" ] || { echo "  local diff: no merge base for '$_bn' and ${HEAD_SHA:0:12} in $REVIEW_ROOT" >&2; return "$_rc"; }
  echo "  gh refused the diff (HTTP 406, too many files); building it locally: ${_mb:0:12}..${HEAD_SHA:0:12} in $REVIEW_ROOT" >> "$PR_CONTEXT_DIR/local-diff.log"
  LOCAL_DIFF_MODE=1
  note_excluded_case_paths "$_mb" "$HEAD_SHA"
  local_pr_diff "$_mb" "$HEAD_SHA" > "$PR_CONTEXT_DIR/pr.diff.local" || return 1
  local_pr_diff "$_mb" "$HEAD_SHA" --name-only > "$PR_CONTEXT_DIR/pr.files.local" || return 1
  cat "$PR_CONTEXT_DIR/pr.diff.local"
}
# THE ONE PRODUCER OF pr.diff (ASK-6292 review round 4). Rounds 2, 3 and 4 each
# found a defect in a route the previous fix did not list: a delta, a delta emptied
# by the filter, and that fallback landing on gh with the delta's counters still
# set. So every route goes through here, the counters start from zero on every
# call, and the route table in rca-ask-6292-pr1020-three-rounds-2026-12-05.md is
# the spec. A failed fetch is exit 9 on every route.
produce_pr_diff() {
  # The list IS the counter state: every route recounts EXCLUDED_COUNT from it, and
  # LOCAL_DIFF_MODE is only ever set by a whole read, which a fallback never follows.
  REVIEW_EXCLUDED_LIST="$PR_CONTEXT_DIR/pr.excluded"; : > "$REVIEW_EXCLUDED_LIST"
  if ! fetch_pr_diff > "$PR_CONTEXT_DIR/pr.diff" 2>>"$PR_CONTEXT_DIR/err"; then
    echo "$(TS) could not fetch PR #$PR from GitHub ($(head -c 200 "$PR_CONTEXT_DIR/err")); no review, no status. Exit 9." >&2
    command rm -rf -- "$PR_CONTEXT_DIR"   # the EXIT trap is not installed yet
    exit 9
  fi
  [ -s "$PR_CONTEXT_DIR/local-diff.log" ] && { cat "$PR_CONTEXT_DIR/local-diff.log"; : > "$PR_CONTEXT_DIR/local-diff.log"; }
  return 0
}
if ! gh pr view "$PR" $KIPI_GH_REPO_ARGS > "$PR_CONTEXT_DIR/pr.txt" 2>"$PR_CONTEXT_DIR/err"; then
  echo "$(TS) could not fetch PR #$PR from GitHub ($(head -c 200 "$PR_CONTEXT_DIR/err")); no review, no status. Exit 9." >&2
  command rm -rf -- "$PR_CONTEXT_DIR"
  exit 9
fi
produce_pr_diff
# A DELTA that the case-path filter empties reads the whole PR instead of refusing
# (ASK-6292 review round 3, major): an investigation landing is a push of case data
# only, and a refusal there left the required status absent on the head for every
# later unattended run. A full read of that head is a legitimate verdict.
if [ -n "$REVIEW_BASE" ] && [ ! -s "$PR_CONTEXT_DIR/pr.diff" ]; then
  echo "  delta: the commits since ${REVIEW_BASE:0:12} change only excluded case-data paths; reading the whole PR." >&2
  REVIEW_BASE=""
  produce_pr_diff
fi
# A round that reads nothing must not move the gate (PR #619 round 2, the same
# 0-byte green). On EVERY route: round 3 narrowed this to the local routes and
# round 4 posted green on an empty rc-0 gh diff after the delta fallback.
if [ ! -s "$PR_CONTEXT_DIR/pr.diff" ]; then
  if [ "$EXCLUDED_COUNT" -gt 0 ]; then
    echo "REFUSING: nothing to review: after leaving out $EXCLUDED_COUNT case-data paths the diff for PR #$PR is empty. No review ran; no verdict posted." >&2
  else
    echo "REFUSING: nothing to review: the diff read for PR #$PR is empty and no case-data path was left out (head inside its base, a stale local base ref, or an empty gh diff). No review ran; no verdict posted." >&2
  fi
  command rm -rf -- "$PR_CONTEXT_DIR"
  exit 1
fi
# THE REVIEWER'S MODEL, BY THE PR'S CLASS (ASK-4013). The WHOLE PR's file list,
# not pr.diff: a delta round's diff holds only the new commits, and a test-only
# delta on a dispatcher PR is still a dispatcher review. A failed list leaves the
# class unknown, which the table routes to Opus.
if [ "$LOCAL_DIFF_MODE" = 1 ]; then
  cp "$PR_CONTEXT_DIR/pr.files.local" "$PR_CONTEXT_DIR/pr.files"   # gh refuses --name-only too
elif [ "$REPLAY" = "1" ]; then
  local_pr_diff "$REVIEW_BASE" "$HEAD_SHA" --name-only > "$PR_CONTEXT_DIR/pr.files" 2>>"$PR_CONTEXT_DIR/err" || : > "$PR_CONTEXT_DIR/pr.files"
else
  gh pr diff "$PR" $KIPI_GH_REPO_ARGS --name-only > "$PR_CONTEXT_DIR/pr.files" 2>>"$PR_CONTEXT_DIR/err" || : > "$PR_CONTEXT_DIR/pr.files"
fi
_ROUTED="$(python3 "$SCRIPT_DIR/model_route.py" pick --job review --seat claude --files-from "$PR_CONTEXT_DIR/pr.files" --repo "$REVIEW_SLUG" --diff-from "$PR_CONTEXT_DIR/pr.diff" --tree "$REVIEW_REPO" 2>>"$PR_CONTEXT_DIR/err")"
[ -n "$_ROUTED" ] && CLAUDE_MODEL="$_ROUTED"
# Read once and dropped, so a ladder or seat this run starts does not inherit it.
REVIEW_SEAT="${KIPI_REVIEW_SEAT:-}"; unset KIPI_REVIEW_SEAT
# This script still reads it below; a program the reader starts must not. A test run by the
# second seat took itself for a second read and blocked PR #1508 on a red GitHub never had.
export -n KIPI_RISK_SEAT_SHA 2>/dev/null || true
cp "$PR_CONTEXT_DIR/pr.files" "$PR_CONTEXT_DIR/pr.fork"
REVIEW_CHAIN="$(review_chain --files-from "$PR_CONTEXT_DIR/pr.fork" --diff-from "$PR_CONTEXT_DIR/pr.diff")"
# --name-only prints the new name of a rename only, and a delta round's pr.diff holds just the
# new commits, so code renamed to text in round 1 read as text in round 2 (PR 1568 second
# read, major). Before a later round goes to a seat without tools, both names of every file in
# the whole PR are read from its diff headers. A failed read is code.
case "${REVIEW_BASE:+delta }$REVIEW_CHAIN" in
  "delta bedrock:"*)
    gh pr diff "$PR" $KIPI_GH_REPO_ARGS 2>>"$PR_CONTEXT_DIR/err" | grep '^diff --git ' > "$PR_CONTEXT_DIR/pr.fork" || : > "$PR_CONTEXT_DIR/pr.fork"
    REVIEW_CHAIN="$(review_chain --files-from "$PR_CONTEXT_DIR/pr.fork" --diff-from "$PR_CONTEXT_DIR/pr.diff")" ;;
esac
# REUSE THE VERDICT ON AN UNMOVED HEAD (ASK-6052). Set in the delta block above
# only on the default path, so --full and --base never get here. A model call on
# the sha this engine already reviewed returns the same code to the same model:
# about $3.42 a run for a verdict already on disk. Every caller (linear-worker.sh
# retry, review-redrive.py, converge.sh, cap-ladder.py, pr-owner.py) runs this
# script, so the reuse lives here, once. The record is re-read, not trusted from
# the delta block: another run may have rewritten it since. It is reused only if
# it is still a usable, non-degraded verdict on THIS head by THIS run's model; a
# degraded record is exactly what rearm-degraded-approvals.sh re-reviews, and a
# re-route to another model is a request for that model's read. No new .md and
# no record write, so no round is spent (the cap and linear-worker.sh's round
# counter both key on those). --post re-posts through post_reviewer_status, the
# one writer of the gate, with the record's own provenance, as the cap block's
# ASK-5605 reuse does.
if [ -n "$SAME_HEAD_REC" ] && [ "$REPLAY" != "1" ]; then
  _want_model="$CLAUDE_MODEL"; [ "$ENGINE" = "claude" ] || [ "$REVIEW_SEAT" = "claude" ] || _want_model="$CODEX_MODEL"
  _same_fields="$(python3 -c 'import json,sys
try:
    d=json.load(open(sys.argv[1]))
    print("\t".join(["1" if d.get("usable") is True else "0", "1" if d.get("degraded") is True else "0", d.get("verdict","") or "-", d.get("head_sha","") or "-", d.get("reviewed_by","") or "-", d.get("review_base","") or "-"]))
except Exception: print("0")' "$SAME_HEAD_REC" 2>/dev/null || echo 0)"
  IFS=$'\t' read -r _same_usable _same_degraded _same_verdict _same_head _same_by _same_base <<<"$_same_fields"
  _same_why=""
  # A record is reused only when it was written by the model THIS run routed. On an unmoved head
  # REVIEW_BASE is cleared above, so pr.diff is the WHOLE PR and the wanted model is the routing
  # of the whole PR. A record from a cheaper delta round is re-read, never reused: the safe
  # direction (PR #1055 rounds 1 and 2 asked for symmetric acceptance, which would reuse a cheap
  # verdict where Opus is routed). The cost, one re-read, exists only once the small-diff row
  # names a non-Opus model, and that needs a receipt that does not exist (RULE-2026-11-13-B).
  [ "${_same_by:--}" = "$_want_model" ] || _same_why="it was written by ${_same_by:-an unnamed model} and this run uses $_want_model"
  [ "${_same_degraded:-1}" = "0" ] || _same_why="it is a degraded (fallback-model) review"
  [ "${_same_verdict:--}" != "-" ] || _same_why="it names no verdict"
  [ "${_same_head:--}" = "$HEAD_SHA" ] || _same_why="its head_sha is no longer ${HEAD_SHA:0:12}"
  [ "${_same_usable:-0}" = "1" ] || _same_why="it is no longer usable"
  if [ -z "$_same_why" ]; then
    echo "  delta: nothing new since the last reviewed sha ${HEAD_SHA:0:12}; reusing the recorded $_same_verdict ($(basename "$SAME_HEAD_REC"), $_same_by). No model call made. --full forces a new whole read."
    command rm -rf -- "$PR_CONTEXT_DIR"   # the EXIT trap does not clean it yet
    if [ "$POST" = "1" ]; then
      DEGRADED=0; REVIEW_BASE=""; [ "$_same_base" = "-" ] || REVIEW_BASE="$_same_base"
      post_reviewer_status "$HEAD_SHA" "$_same_verdict" ""
    else
      echo "  dry run: --post would post the recorded verdict ($_same_verdict) as $STATUS_CONTEXT on ${HEAD_SHA:0:12}"
    fi
    exit 0
  fi
  echo "  delta: nothing new since the last reviewed sha ${HEAD_SHA:0:12}, but the record is not reused ($_same_why); reading the whole PR."
fi

# LIGHT LANE (ASK-6245). Founder 2026-12-02: "File it, don't do a full review on a tiny
# change." Consulting PR #742 (one function, one test, two config rows) waited ~10 min for
# a full model review on top of a 9-min commit hook and 10-13 min of CI.
# THE THRESHOLD IS NOT A NEW NUMBER. Light means BOTH, read from the whole PR (base...head),
# never the delta: change-size.py says tier S (at most 20 changed lines of app code and no
# escalator: the fleet's one definition of small, the same one that sizes CI), AND
# review-tier.py finds no EXPLICIT trigger (a loop-critical script, settings wiring, a
# required check, a data path, a single-writer chokepoint, a scar comment). Its "unknown is
# not safe" catch-all is not a trigger here: it would make every code change full-review and
# the lane would carry docs only. The light check is that size test plus CI green on the
# head; the status says "light lane" so nobody reads it as a model's read.
# KIPI_REVIEW_LIGHT=0 turns the lane off.
LIGHT_NOTE=""
light_lane_why() {   # prints why this PR is NOT light, or LIGHT:<note> when it is (runs in $(), so it cannot set vars)
  [ "${KIPI_REVIEW_LIGHT:-1}" = "0" ] && { echo "KIPI_REVIEW_LIGHT=0"; return; }
  [ "$REPLAY" = "1" ] && { echo "a replay"; return; }
  [ "$ENGINE" = "claude" ] || { echo "engine $ENGINE"; return; }
  # AN OPEN REQUEST FOR CHANGES IS ANSWERED BY A REVIEW (PR #1175 round 1, major 2): a PR
  # whose last model verdict asked for changes could shrink to tier S and get a green no
  # model looked at. Only a PR with no verdict yet, or an approving one, can go light.
  local prev cw
  prev="$(verdict_from_record "$(verdict_record_path "$VERDICT_DIR" "$REVIEW_SLUG" "$PR")" 2>/dev/null || true)"
  # AN EXACT COPY FIRST (ASK-7405). A refusal of one can only name kipi-system's own files, and
  # a sync PR may not change those, so no answer to it can come. On 2026-12-24 four of the 12
  # open sync PRs stood on such a refusal.
  # A BLOCK STAYS: equal bytes do not show that a file belongs in this project.
  cw="$(carry_lane_why)"
  case "$cw|$prev" in
    # In front: the posted status is cut at 140 characters (PR 1717 review).
    LIGHT:*"|REQUEST CHANGES") echo "LIGHT:sync carry, over an earlier REQUEST CHANGES, ${cw#LIGHT:sync carry, }"; return ;;
    LIGHT:*"|"|LIGHT:*"|APPROVE"|LIGHT:*"|APPROVE WITH NITS") echo "$cw"; return ;;
    "a carry, but "*) echo "$cw"; return ;;
  esac
  case "$prev" in
    ""|"APPROVE"|"APPROVE WITH NITS") ;;
    *) echo "the last review said $prev; a full review checks it was answered"; return ;;
  esac
  # PAST THE CAP ONLY A MODEL READ APPROVES (ASK-3829). The cap confirm let a run past the cap to
  # buy one delta read, and a PR that had shrunk to size S got a green here with no read and no
  # round spent, on every later push too. The count and not CAP_CONFIRM: a ladder raise passes
  # the cap too. And 3 and not MAX_ROUNDS: the raise lifts that one above the count.
  [ "$PRIOR_ROUNDS" -lt 3 ] || { echo "$PRIOR_ROUNDS model rounds already used; past the cap only a model read approves"; return; }
  local bn base sz rt
  bn="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json baseRefName -q .baseRefName 2>/dev/null || true)"
  base="$(git -C "$REVIEW_ROOT" rev-parse --verify --quiet "refs/remotes/origin/${bn:-main}^{commit}" 2>/dev/null || true)"
  [ -n "$base" ] || { echo "no origin/${bn:-main} in the review tree to size the PR against"; return; }
  sz="$(python3 "$SCRIPT_DIR/change-size.py" --base "$base" --repo-root "$REVIEW_ROOT" --json 2>/dev/null \
        | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["tier"], d["app_lines"], "; ".join(d["reasons"])[:120])' 2>/dev/null || true)"
  case "$sz" in
    "S "*) ;;
    "") echo "change-size.py could not size the PR"; return ;;
    *) echo "size tier ${sz%% *} (${sz#* })"; return ;;
  esac
  git -C "$REVIEW_ROOT" diff "$base...HEAD" > "$PR_CONTEXT_DIR/light.diff" 2>/dev/null \
    || { echo "could not read the PR diff for review-tier.py"; return; }
  rt="$(python3 "$SCRIPT_DIR/review-tier.py" --diff-file "$PR_CONTEXT_DIR/light.diff" --root "$REVIEW_ROOT" --json 2>/dev/null \
        | python3 -c 'import json,sys; d=json.load(sys.stdin); print("ok" if d.get("explicit") is False else "x " + (d["reasons"] or ["?"])[0][:120])' 2>/dev/null || true)"
  [ "$rt" = "ok" ] || { echo "review-tier.py: ${rt#x }"; return; }
  local rest="${sz#S }"; echo "LIGHT:size S (${rest%% *} app lines), no explicit review-tier trigger"
}
# no_ci_here -> 0 when neither the base branch nor this head has a workflow file. Any git or gh
# failure is "not known", so the lane keeps waiting. Real scar (ASK-7945): a sync carry in an
# instance with no workflows waited 30 minutes for a check that could never come, ended exit 9,
# and com.kipi.pr-owner did that again every hour and exited 2 each time.
no_ci_here() {
  local bn ref out
  bn="$(gh pr view "$PR" $KIPI_GH_REPO_ARGS --json baseRefName -q .baseRefName 2>/dev/null)" && [ -n "$bn" ] || return 1
  for ref in "refs/remotes/origin/$bn" "$HEAD_SHA"; do
    out="$(git -C "$REVIEW_ROOT" ls-tree --name-only "$ref" .github/workflows/ 2>/dev/null)" || return 1
    [ -z "$out" ] || return 1
  done
}
# light_ci_state -> pass | pending | none | fail:<names>. "none" = GitHub answered that no check
# is reported AND no_ci_here; a gh that failed is "pending". The reviewer's own contexts are left out:
# the hosted reviewer runs THIS script inside CI, and waiting on itself would never end.
# gh pr checks EXITS NON-ZERO while a check is pending (8) or failing (1), so its output is
# taken first and its code ignored: under pipefail a `| python3 ... || echo pending` added a
# second line and the lane never saw "pass" (PR #1175 round 1, major 1).
light_ci_state() {
  local rows state
  rows="$(gh pr checks "$PR" $KIPI_GH_REPO_ARGS --json name,bucket 2>/dev/null || true)"
  # For a head with no check gh prints a sentence on stderr and no list, as it does for an
  # error, so the sentence is read to tell the two apart.
  if [ -z "$rows" ]; then
    case "$(gh pr checks "$PR" $KIPI_GH_REPO_ARGS --json name,bucket 2>&1 >/dev/null || true)" in
      *"no checks reported on the "*) rows="[]" ;;
    esac
  fi
  state="$(printf '%s' "$rows" | python3 -c '
import json, sys
own = {"kipi/reviewer-approved", "kipi/codex-approved", "reviewer-floor", "reviewer-hosted"}
try:
    rows = [r for r in json.load(sys.stdin) if r.get("name") not in own]
except Exception:
    print("pending"); sys.exit()
bad = sorted({r["name"] for r in rows if r.get("bucket") in ("fail", "cancel")})
if bad:
    print("fail:" + ",".join(bad))
elif not rows:
    print("empty")
elif any(r.get("bucket") == "pending" for r in rows):
    print("pending")
else:
    print("pass")' 2>/dev/null || echo pending)"
  if [ "$state" = "empty" ]; then no_ci_here && state="none" || state="pending"; fi
  echo "$state"
}
_light_why="$(light_lane_why)"
case "$_light_why" in LIGHT:*) LIGHT_NOTE="${_light_why#LIGHT:}"; _light_why="" ;; esac
if [ -z "$_light_why" ] && [ -n "$LIGHT_NOTE" ]; then
  echo "  light lane: $LIGHT_NOTE. Waiting for CI on ${HEAD_SHA:0:12}; no model review."
  _ci="pending"; _ci_end=$((SECONDS + ${KIPI_REVIEW_LIGHT_CI_WAIT:-1800}))
  while :; do
    _ci="$(light_ci_state)"
    [ "$_ci" = "pending" ] && [ "$SECONDS" -lt "$_ci_end" ] || break
    sleep "${KIPI_REVIEW_LIGHT_POLL:-30}"
  done
  # A repo with no checks: a carry's bytes already passed kipi-system's own checks on main, so
  # it is approved and the status says so. Any other small change gets the model's read, because
  # that read is the only check the repo has.
  if [ "$_ci" = "none" ]; then
    case "$LIGHT_NOTE" in
      "sync carry, "*) LIGHT_NOTE="$LIGHT_NOTE, no checks in this repo"; _ci="carry-no-ci" ;;
      *) _light_why="this repo has no checks, so the review is its only one"; LIGHT_NOTE="" ;;
    esac
  fi
fi
if [ -z "$_light_why" ] && [ -n "$LIGHT_NOTE" ]; then
  command rm -rf -- "$PR_CONTEXT_DIR"
  case "$_ci" in
    pass|carry-no-ci)
      [ "$_ci" = "carry-no-ci" ] || LIGHT_NOTE="$LIGHT_NOTE, CI green"
      VERDICT="APPROVE"; DEGRADED=0; REVIEW_BASE=""
      # The same record shape every reader already takes, marked light, written by the one
      # path builder. No review .md, so no round is spent.
      python3 - "$(verdict_record_write_path "$VERDICT_DIR" "$REVIEW_SLUG" "$PR")" "$PR" "$ISSUE" "$HEAD_SHA" "$ENGINE" "${INVOKER:-}" "$LIGHT_NOTE" "$(TS)" <<'PY'
import json, sys
out, pr, issue, head, engine, invoker, note, ts = sys.argv[1:9]
json.dump({"pr": int(pr), "issue": issue, "verdict": "APPROVE", "stated": "APPROVE",
           "derived": "", "source": "light-lane", "engine": engine, "reviewed_by": "light-lane",
           "degraded": False, "invoker": invoker, "usable": True, "light": True,
           "light_reason": note, "round": 0, "review": "", "head_sha": head, "ts": ts},
          open(out, "w"), indent=2)
PY
      echo "  light-lane verdict: APPROVE ($LIGHT_NOTE)"
      if [ "$POST" = "1" ]; then
        post_reviewer_status "$HEAD_SHA" "$VERDICT" ""
      else
        echo "  dry run: --post would post $STATUS_CONTEXT=success (light lane) on ${HEAD_SHA:0:12}"
      fi
      exit 0 ;;
    fail:*)
      # RECORD THE RED BUILD AS ITS OWN OUTCOME (ASK-7321, chief #604). Exit 1 with no
      # record read everywhere as "review wrote no verdict": converge paged a review
      # problem (ASK-7314) and review-redrive.py spent its one re-review on a red build.
      # ci_red.py writes <key>.ci-red.json (check + first error line) beside the verdict
      # record, in the base reviews dir converge reads, keyed on this head.
      python3 "$SCRIPT_DIR/ci_red.py" write --records "$OUT_DIR" --slug "$REVIEW_SLUG" \
        --pr "$PR" --head "$HEAD_SHA" --checks "${_ci#fail:}" --repo "${REVIEW_SLUG}" >&2 || true
      echo "REFUSING (light lane): CI is red on ${HEAD_SHA:0:12} (${_ci#fail:}). A tiny change gets no model review, and no approval while CI fails. Fix CI and re-run. No status posted." >&2
      exit 1 ;;
    *)
      echo "  light lane: CI still pending after ${KIPI_REVIEW_LIGHT_CI_WAIT:-1800}s on ${HEAD_SHA:0:12}; no status posted. The next run re-checks (a condition of the machine, exit 9)." >&2
      exit 9 ;;
  esac
fi
[ -n "$_light_why" ] && echo "  full review: not light ($_light_why)"
if [ "$ROUND" -gt 1 ]; then
  if [ "$REPLAY" = "1" ]; then
    : > "$PR_CONTEXT_DIR/comments.txt"   # live comments hold later rounds
  else
  gh pr view "$PR" $KIPI_GH_REPO_ARGS --comments > "$PR_CONTEXT_DIR/comments.txt" 2>/dev/null || true
  fi
  # A PUBLIC PR CARRIES ONLY COUNTS (ASK-2893, the post block below), so the
  # earlier rounds' findings are not in its comments any more. Without this the
  # round rule below points the reviewer at a file with no findings in it, and
  # the anti-re-litigation rule has nothing to apply to. The findings come from
  # the review files on this machine, through findings_block, the one reader.
  # The header goes down only over at least one usable round (PR #557 round 1,
  # minor): a header with nothing under it says earlier findings exist and then
  # shows none.
  if [ "$REPLAY" = "1" ] || [ "$(repo_visibility "$REVIEW_SLUG")" != "PRIVATE" ]; then
    _EARLIER=""
    for _f in $(review_md_glob "$ENGINE_DIR" "$REVIEW_SLUG" "$PR"); do
      [ -f "$_f" ] && review_is_usable "$_f" || continue
      if [ "$REPLAY" = "1" ]; then
        _stamp="$(basename "$_f" .md)"; _stamp="${_stamp##*-pr-$PR-}"
        [ -n "$REPLAY_BEFORE" ] && [[ "$_stamp" < "$REPLAY_BEFORE" ]] || continue
      fi
      _EARLIER="$_EARLIER
$(basename "$_f")
$(findings_block "$_f")
"
    done
    [ -z "$_EARLIER" ] || printf '\n\n--- Earlier rounds of this review, from the review files on this machine. The repository is public, so they are not in the PR comments above. ---\n%s' \
      "$_EARLIER" >> "$PR_CONTEXT_DIR/comments.txt"
  fi
fi

ROUND_RULE=""
# Fresh eyes first on a FULL later round. On a DELTA round the earlier findings
# are the checklist itself, so they are read first (ASK-6021, DELTA_RULE below).
_EARLIER_ORDER="Read them
AFTER you have formed your own read of the code, never before -- your value is
that you did not inherit anyone's frame."
[ -n "$REVIEW_BASE" ] && _EARLIER_ORDER="This is a delta round: read them
first, as the checklist for job 1 below."
if [ "$ROUND" -gt 1 ]; then
  ROUND_RULE="

## This is review round $ROUND of this PR

Earlier rounds' findings are in $PR_CONTEXT_DIR/comments.txt. $_EARLIER_ORDER

- A finding that was fixed, or that the author rejected with a reason, is closed.
  Raise it again only if your own reproducer shows it is still live, and paste
  that reproducer.
- Keep the severity an earlier round gave an issue unless you show a consequence
  nobody had seen; name it.
- A new finding in a later round belongs on lines changed since the last reviewed
  commit, or on code those lines change the behaviour of."
fi

# WHICH TESTS A READER RUNS (ASK-7973). The second reader gets GitHub's results for this commit
# and runs only what GitHub cannot: on 2026-12-24 the second read of PR 1508 used up its 40 minutes
# twice on tests that were green there and gave no verdict. The second time it ran one file eight
# times, the PR's and main's in turn, to judge a time limit; another file took over 580 seconds here
# and 38 there. The first reader keeps its text word for word, so each pair of reads shows whether
# the new text finds less. With no answer from GitHub the second reader keeps it too.
TEST_RULE="Run only the test files the PR adds or changes, plus the files that import a
changed module (find them with grep), passed by path."
DELTA_TESTS="Run only the test files the delta adds or changes, or that import a file it
changes."
if [ "$STATUS_CONTEXT" != "kipi/reviewer-approved" ]; then
  CI_STATE_TEXT="$(python3 "$SCRIPT_DIR/review-ci-state.py" --repo "$REVIEW_SLUG" --sha "$HEAD_SHA" \
    --files-from "$PR_CONTEXT_DIR/pr.files" --record-out "$PR_CONTEXT_DIR/ci-tests.txt" 2>>"$PR_CONTEXT_DIR/err")" || CI_STATE_TEXT=""
  [ -n "$CI_STATE_TEXT" ] || CI_STATE_TEXT="State: not known."
  echo "  tests on GitHub: ${CI_STATE_TEXT%%$'\n'*}"
  if [ "${CI_STATE_TEXT#State: not known}" = "$CI_STATE_TEXT" ]; then
    DELTA_TESTS="Which tests to run is said under Test runs."
    CI_RECORD_TEXT=""   # a repo whose checks print no table leaves the record empty
    [ -s "$PR_CONTEXT_DIR/ci-tests.txt" ] && CI_RECORD_TEXT="$PR_CONTEXT_DIR/ci-tests.txt has one line with result and seconds for each test
file GitHub ran on this commit, merged with main. It is long: grep it by path.

"
    TEST_RULE="What GitHub said about the tests of this commit when this review started:

$CI_STATE_TEXT

$CI_RECORD_TEXT- A test file that passed there: do not run it again to see that it passes. Read
  what it checks. A run here can take many times GitHub's seconds.
- Judge a time limit, or a test that got slower, on GitHub's seconds only. Never
  time a test here: this machine is shared and its load changes all the time.
- Run only what GitHub cannot: your own reproducer, or one test file against your
  copy of the tree with the change broken or taken out. A test that stays green
  then is a finding.
- A test file that is not in the record: the check named verify runs the changed
  test files of its suites without naming them. Run it only to prove a finding.
- State running: do not wait for GitHub and do not run its tests for it. The merge
  waits for that result, not you.
- State red: read whether this PR caused it, and report it if it did."
  fi
fi

# The delta round's instructions. Empty on a full review, so the full-review
# prompt stays byte-identical to what every earlier round was given.
DELTA_RULE=""
PR_DIFF_LABEL="(gh ${GH_R_PROMPT}pr diff $PR)"
if [ "$LOCAL_DIFF_MODE" = 1 ]; then
  PR_DIFF_LABEL="(built locally, git diff merge-base..${HEAD_SHA:0:12}: GitHub refused the diff, over 300 files)"
  [ "$REPLAY" = "1" ] && PR_DIFF_LABEL="(git diff merge-base..${HEAD_SHA:0:12}: the whole PR at that commit)"
fi
if [ -n "$REVIEW_BASE" ]; then
  PR_DIFF_LABEL="(git diff ${REVIEW_BASE:0:12} ${HEAD_SHA:0:12}: ONLY the commits since the last reviewed round)"
  # THE JOB, NOT ONLY THE DIFF (ASK-6021). The first delta prompt said what pr.diff
  # held and nothing about the scope of the work. Measured 2026-11-30 over 7 days:
  # delta rounds were handed a median 17% of the PR's lines and still cost 78% of
  # round 1 ($57/day); a 3-line delta (PR #921) ran 59 requests re-auditing CI,
  # plists and tests of code it never touched. The size is computed so the
  # reviewer sees how small the delta is instead of inferring it.
  _DELTA_STAT="$(local_pr_diff "$REVIEW_BASE" "$HEAD_SHA" --shortstat 2>/dev/null | sed 's/^ *//')"
  DELTA_RULE="

## This is a delta round: review the change since the last reviewed commit

An earlier round read this PR up to commit ${REVIEW_BASE:0:12}. pr.diff below holds only
git diff ${REVIEW_BASE:0:12} ${HEAD_SHA:0:12}: ${_DELTA_STAT:-size unknown}. The rest of
the PR was reviewed already and is out of scope.

Two jobs, in this order, then the verdict:

1. Earlier findings. comments.txt lists them. For each earlier blocker or major,
   say FIXED or STILL LIVE, settled by one check: the fix site at the head, or the
   one test that covers it. One line each for earlier minors.
2. New problems in the delta. Read every hunk of pr.diff. For each function the
   delta changes, grep once for its callers and read the ones whose behaviour the
   change alters. Code outside the delta is in scope only when a delta line
   changes how it behaves; cite that delta line.

$DELTA_TESTS"
  # MEDIUM EFFORT ON A DELTA ROUND ONLY (ASK-6021). The scoped prompt alone did not
  # cut cost: replayed 2026-11-30 it moved PR #906 -17% and #908 +33%. With
  # --effort medium both fell below the old delta prompt, and a regression planted
  # in the delta was still caught. Round 1 and --full keep the model default. The
  # model is unchanged; Part H showed a cheaper model drops breadth.
  REVIEW_LEAN_FLAGS="${REVIEW_LEAN_FLAGS:-} --effort medium"
fi
# Said to the engine on every round that left paths out, full or delta (review
# round 2 of ASK-6292: the delta round dropped hunks and told nobody).
if [ "$EXCLUDED_COUNT" -gt 0 ]; then
  PR_DIFF_LABEL="$PR_DIFF_LABEL
  NOTE: $EXCLUDED_COUNT case-data paths under $CASE_DATA_PATHS are EXCLUDED from pr.diff; their names are in $REVIEW_EXCLUDED_LIST. Do NOT open, read, grep or cite any file under those paths, in the diff or in the tree: they are case data. The one exception is case code that pr.diff itself shows (.py or .sh inside a method/ or tests/ directory); review those files, and open no other file under those paths."
fi

PROMPT="You are reviewing pull request #$PR in $REVIEW_ROOT. You have not seen this
codebase before, so judge what the code does, not what its comments, commit
messages or docs say it does.$ROUND_RULE$DELTA_RULE

## How this run works

This run is headless: nobody reads your output while it runs and nobody can
answer a question. Start right away and finish in one pass, ending with the
verdict and the findings block. The repo-wide skills you inherit include an
interactive rule (state a plan, wait for OK). It does not apply here, because
waiting produces no review (measured 2026-08-04, PR #97: a reviewer asked for an
OK, wrote no findings block, and the round was spent).

The PR was fetched when this review started. Under codex the sandbox has no
network, so read these copies:

  $PR_CONTEXT_DIR/pr.txt     (gh ${GH_R_PROMPT}pr view $PR)
  $PR_CONTEXT_DIR/pr.diff    $PR_DIFF_LABEL

## The goal

Find the problems in this change that would hurt if it merged. A finding is
worth reporting when it is worth the author's next push: each one costs a review
round, and a PR that never converges ships nothing. The bar is on what you
report, not on how far you look: read every hunk, the callers it changes and the
environments it runs in (CI, launchd, a fresh checkout) as thoroughly as for any
review, then report only what qualifies below.

Report an issue only when this PR introduces it and it would cause one of these:
- wrong behaviour: the code does something other than what it is for. This
  includes a test that cannot fail, a fixture shaped unlike what the real
  producer emits, and a comment that claims enforcement no code performs;
- data loss, or damage to work that cannot be recovered;
- a security or privacy exposure, such as a credential or a client name written
  to this public repo or to a Linear issue (Linear issues cannot be deleted here);
- a broken contract: a caller, reader, file format, exit code or flag that other
  code depends on stops working;
- an incomplete fix: the PR says it fixes a failure, and the same failure is
  still live at another site the PR's stated goal covers. Name that site.
  When the fix changes how one caller reads a shared input (a guard, helper,
  file or command), every other caller in this repo that reads that input the
  same broken way is covered, even when the PR title names only one caller:
  the failure sets the scope, not the title.

Leave out:
- style, naming, formatting, wording, and comment or docstring polish;
- issues that existed before this PR, in code the diff neither changes nor newly
  calls. A live copy of the failure the PR sets out to fix is not one of these:
  it is an incomplete fix;
- cases that need an input no producer in this repo emits;
- suggestions for more tests, logging or hardening where nothing is wrong.

When one mistake repeats in several places, report it once as a pattern and list
the places inside that one finding.

## What sets the stakes

This fleet runs unattended agents on a schedule, against Linear issues that
cannot be deleted, in a public repo. Useful questions: what happens when this
fires at 3am with nobody watching; what is left behind if it dies halfway; can it
be rolled back; what breaks when two copies run at once. A check that alerts on
every run teaches its readers to ignore it, so a false alarm on every run counts
as wrong behaviour.

## Severity

Severity is blast radius and recoverability, not how hard the issue was to find.
- blocker: unrecoverable if merged. Publishes a credential, destroys founder
  work, or permanently disables the check the change adds.
- major: wrong behaviour unattended that leaves a recoverable cleanup. Files
  duplicate permanent issues, raises a false alarm on every run, or reports
  success for work that did not happen. A run that exits 0 or prints a clean
  summary after it skipped or failed its work is a major, whatever its message
  says, because nothing downstream can tell it apart from a good run.
- minor: real, reproducible and bounded. A wrong result on an input that is rare
  today, or a message that misstates what the code did while the outcome and
  the exit code are still right.
Nits are not reported.

If you cannot say what has to be done about it at 3am, it is not a blocker or a
major. If your reproducer fails only on an input you had to construct, lower it
a level or drop it.

## Evidence

Each finding comes with a reproducer you ran and its real output. If you cannot
make it fail, drop it; that is a correct outcome. Write reproducers under
\$TMPDIR. For a copy of the tree to change, run git worktree add --detach
\"\$TMPDIR/copy\" HEAD from the tree you are in; if that is refused, run
git archive -o \"\$TMPDIR/copy.tar\" HEAD and unpack it there. Do not clone and do not write
outside \$TMPDIR: it is deleted when you finish, and a copy elsewhere outlives the
review and fills the disk. Do not modify the repo, commit or push.

## Test runs

$TEST_RULE The whole suite runs in
CI, not here: a reviewer that ran it repeatedly was killed at the 2400 s cap with
no verdict (2026-11-10). Run each command once with its output saved under
\$TMPDIR, then read that file as often as you like.
A command that runs longer than ${KIPI_REVIEW_COMMAND_SECONDS:-180} seconds is ended. That is no finding:
say which test you could not run.
If the review tree has no virtualenv, use the system python3; if the tests need
packages it lacks, say so in one line and review by reading.

## Output

For each finding: severity, a one-sentence claim, the exact file:line, the
reproducer command and its real output.

Then:
- **What is sound**: the attacks you tried that the code survived.
- **VERDICT:** from the findings:
    - a blocker, or a major not marked nonblocking => REQUEST CHANGES (BLOCK only
      if merging as-is would cause unrecoverable damage)
    - only minors, or majors all marked nonblocking => APPROVE WITH NITS
    - no findings => APPROVE
  No findings is a normal, expected result for a sound change: approve it. A
  major you believe must be fixed is not marked nonblocking: it blocks. Mark a
  major nonblocking only when you reject it as a reason to hold this merge, for
  example when it only bites in code the PR states is report-only or dry-run,
  and say why in its claim. A nonblocking major is NOT filed as a ticket: it
  stays on this PR as a rejected finding. One exception: a security or privacy
  exposure, or a data-loss risk, in code outside this PR's diff. Start that
  claim with [security] or [data-loss]; only those are filed. A blocker always
  blocks. State the verdict and, if there is one, the first thing to fix.
- **Last, the machine-readable findings block**, in exactly this shape, one line
  per finding, and an empty block when there are none. The pipeline parses it,
  so keep prose out of it. To mark a major nonblocking, end its line with
  |nonblocking after file:line:

FINDINGS:
severity|one-sentence claim|file:line
END FINDINGS"

# ONE ATTEMPT PER ENGINE, and the fallback is one more. Codex costs real tokens
# per PR (~26k on a trivial prompt, far more on a real diff), so a retry loop
# here is a runaway bill on every scheduled run against every open PR. Bounded
# exactly as the existing reviewer already is: the same wall clock, no retries.
#
# `codex exec` READS STDIN and hangs without a redirect (observed: "Reading
# additional input from stdin..."), and outside a trusted directory it refuses
# with "Not inside a trusted directory". Both are load-bearing, not decoration.
#
# ONE SCRATCH DIR PER RUN, REMOVED ON EXIT (2026-10-01). The Opus fallback built
# its reproducers in /tmp/pr16head (a 1.4G worktree) and /tmp/pr16rev (a 1.8G FULL
# clone) on cole-gtm PR #16, kept them across rounds, and filled the disk mid-review:
# the verdict came back empty and posted kipi/reviewer-approved=failure on a sha
# nothing had found fault with. So the engine gets $TMPDIR pointed at a dir this
# script owns and deletes, any worktree the model cut from the review tree is
# pruned with it, and the claude engine cannot run `git clone` at all.
REVIEW_SCRATCH=""
WT_BEFORE=""
# Worktrees of the review repo as "<path> <sha> <detached>" lines.
_wt_rows() {
  git -C "$REVIEW_REPO" worktree list --porcelain 2>/dev/null | awk '
    /^worktree /{p=substr($0,10); h=""; d=0}
    /^HEAD /{h=$2}
    /^detached/{d=1}
    /^$/{if(p!="")print p" "h" "d; p=""}
    END{if(p!="")print p" "h" "d}'
}
# WHAT A RUN THAT ENDED BY ITSELF LEFT BEHIND (ASK-7444, PR 1582 review). end_run follows parent
# links, and a child that moved to its own group has none once the run is gone. Measured
# 2026-12-23 21:08 PT: 13 such processes, the oldest 41 minutes old. Each still had its working
# folder in a finished review's tree, so the folder is the link: no live parent, and working in
# the tree this review holds locked or in its own scratch folder.
end_strays() {
  local line pid="" tree="${ISOLATED:-}" own=""
  [ -n "${REVIEW_SCRATCH:-}" ] && own="$(cd "$REVIEW_SCRATCH" 2>/dev/null && pwd -P)"
  [ -n "$tree$own" ] || return 0
  while IFS= read -r line; do
    case "$line" in
      p*) pid="${line#p}" ;;
      "n${tree:-//}"|"n${tree:-//}"/*|"n${own:-//}"|"n${own:-//}"/*)
        [ "$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ')" = 1 ] && kill -KILL "$pid" 2>/dev/null \
          && echo "  ended pid $pid, left behind by this review in ${line#n}" >&2 ;;
    esac
  done < <(lsof -w -n -P -a -u "$(id -u)" -d cwd -Fpn 2>/dev/null)
  return 0
}
review_scratch_cleanup() {
  # Empty would make "$own"/* read as /*, claiming every path: use a sentinel.
  local own="${REVIEW_SCRATCH:-/nonexistent-review-scratch}"
  # git lists PHYSICAL paths (macOS: /var/folders is /private/var/folders), so
  # both prefixes are resolved the same way before any comparison.
  local own_p base_p
  own_p="$(cd "$own" 2>/dev/null && pwd -P)" || own_p="$own"
  base_p="$(cd "$SCRATCH_BASE" 2>/dev/null && pwd -P)" || base_p="$SCRATCH_BASE"
  case "$REVIEW_SCRATCH" in
    "$SCRATCH_BASE"/run.*) drop_scratch "$REVIEW_SCRATCH" ;;
  esac
  case "${PR_CONTEXT_DIR:-}" in
    "$SCRATCH_BASE"/ctx.*) drop_scratch "$PR_CONTEXT_DIR" ;;
  esac
  REVIEW_SCRATCH=""
  # ONLY THIS RUN'S OWN DIR IS DELETED; everything else new is REPORTED.
  # PR #495 took four rounds to rule out each wrong owner of a worktree found by
  # location: a base-revision copy (round 2), a concurrent review's scratch
  # (round 3), verify.sh's mktemp -d snapshot (round 4). Nothing outside our own
  # dir can be proven ours, so nothing outside it is removed. A new worktree
  # under a temp root (the scar's /tmp/pr16head shape) is printed with its size,
  # so a run that ignored the prompt's $TMPDIR rule is visible, not silent.
  if [ -n "$WT_BEFORE" ]; then
    _wt_rows | while read -r path sha det; do
      grep -qxF "$path" <<<"$WT_BEFORE" && continue
      case "$path" in
        "$own"/*|"$own_p"/*) git -C "$REVIEW_REPO" worktree remove --force "$path" 2>/dev/null || true ;;
        "$SCRATCH_BASE"/*|"$base_p"/*|*/review-trees/*) ;;
        /tmp/*|/private/tmp/*|/var/folders/*|/private/var/folders/*)
          echo "  WARN: a worktree appeared at $path during this review ($(du -sh "$path" 2>/dev/null | cut -f1)); not removed, its owner cannot be proven. If it is this engine's, it broke the \$TMPDIR rule." >&2 ;;
      esac
    done
  fi
  git -C "$REVIEW_REPO" worktree prune 2>/dev/null || true
}
# The run first: a reviewer that is itself stopped must not leave its model run without a folder.
# Its timer goes too, or it would signal that pid 40 minutes later, whoever has it by then.
# 2s, not 5: our own caller sends KILL 5s after its TERM, and a longer wait here meant the lock and
# the scratch folder were never released (PR 1582 review).
trap '[ -z "$RUN_PID" ] || { kill "$RUN_WATCH"; end_run "$RUN_PID" 2; } 2>/dev/null; end_strays; release_wt_lock; review_scratch_cleanup' EXIT

# reap-merged-trees-begin
# REVIEW TREES OF MERGED OR CLOSED PRs ARE REMOVED AT THE START OF EVERY RUN (ASK-3506).
# review_worktree keeps one detached tree per (repo, PR) and nothing ever removed
# one. Measured 2026-10-30: 22 merged consulting PRs each held a 450-500 MB tree
# (12 GB) and the disk fell to 313 MiB free, which is also how a review dies
# mid-run with an empty verdict. Only trees whose key this repo's own
# review_tree_path would produce are candidates, so another repo's tree is never
# named. FAIL CLOSED: a gh error, an OPEN state, the PR under review, or a live
# lock holder all leave the tree alone, because a wrongly kept tree costs disk
# and a wrongly removed one costs a live review its evidence.
# Temp worktrees under $TMPDIR/tmp.*/wt are only REPORTED: no marker proves which
# run made them (the PR #495 lesson recorded in review_scratch_cleanup above).

# ASK-3930: keep a finished review tree's unique files before the tree goes.
# Args: tree path, PR number, list file (NUL-separated untracked paths that are NOT
# byte-identical to the main checkout copy), 1 when tracked files differ from HEAD,
# and the number of list records the caller counted on its own: a list cut short
# (a full TMPDIR mid-append drops the last record) is caught by that count, not
# trusted. Tracked changes go in as TWO binary patches, the index against HEAD and
# the worktree against the index, so a staged version that differs from both ends
# survives; textconv and external diff drivers are off, because their output need
# not restore the bytes. Prints the archive path and returns 0 only when the
# archive lists back every member. Returns 2 (printing the payload in KB) over KIPI_REVIEW_ARCHIVE_MAX_KB,
# and 1 on any other failure, leaving no archive behind: the caller then KEEPS the
# tree. An untracked directory (a nested repo) is not copied, so it fails closed
# here instead of being measured as zero bytes and copied whole.
_archive_review_tree() {
  local path="$1" n="$2" list="$3" tracked="$4" expect_n="$5" name dir stage arch rel
  local bytes=0 kb want=1 got seen=0 side
  local cap="${KIPI_REVIEW_ARCHIVE_MAX_KB:-51200}"
  [ -n "$list" ] && [ -f "$list" ] || return 1
  name="${path##*/}"; dir="$HOME/.config/kipi/review-tree-archive"
  while IFS= read -r -d '' rel; do
    seen=$((seen+1))
    [ -L "$path/$rel" ] && continue
    [ -f "$path/$rel" ] || return 1
    bytes=$(( bytes + $(wc -c < "$path/$rel") )) || return 1
  done < "$list"
  [ "$seen" = "$expect_n" ] || return 1
  stage="$(mktemp -d "${TMPDIR:-/tmp}/review-archive.XXXXXX")" || return 1
  if ! mkdir -p "$stage/$name/untracked"; then command rm -rf -- "$stage"; return 1; fi
  if [ "$tracked" = 1 ]; then
    for side in staged unstaged; do
      if [ "$side" = staged ]; then set -- --cached; else set --; fi
      if ! git -C "$path" diff "$@" --binary --no-textconv --no-ext-diff --no-color \
           > "$stage/$name/$side.patch" 2>/dev/null; then
        command rm -rf -- "$stage"; return 1
      fi
      want=$((want+1)); bytes=$(( bytes + $(wc -c < "$stage/$name/$side.patch") ))
    done
  fi
  kb=$(( (bytes + 1023) / 1024 ))
  if [ "$kb" -gt "$cap" ]; then command rm -rf -- "$stage"; echo "$kb"; return 2; fi
  while IFS= read -r -d '' rel; do
    if ! { mkdir -p "$stage/$name/untracked/$(dirname "$rel")" && cp -pP "$path/$rel" "$stage/$name/untracked/$rel"; }; then
      command rm -rf -- "$stage"; return 1
    fi
    want=$((want+1))
  done < "$list"
  {
    printf 'tree: %s\npr: %s\nhead: %s\nmain_checkout: %s\narchived_utc: %s\nstatus:\n' \
      "$name" "$n" "$(git -C "$path" rev-parse HEAD 2>/dev/null)" "$REVIEW_REPO" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    git -C "$path" status --porcelain=v1 -uall --no-renames 2>/dev/null | sed 's/^/  /'
  } > "$stage/$name/MANIFEST.txt"
  mkdir -p "$dir" || { command rm -rf -- "$stage"; return 1; }
  arch="$dir/$name-$(date -u +%Y%m%dT%H%M%SZ)-$$.tar.gz"
  if ! tar -czf "$arch" -C "$stage" "$name" 2>/dev/null; then
    command rm -f -- "$arch"; command rm -rf -- "$stage"; return 1
  fi
  command rm -rf -- "$stage"
  got="$(tar -tzf "$arch" 2>/dev/null </dev/null | grep -vc '/$')" || got=0
  if [ "$got" != "$want" ]; then command rm -f -- "$arch"; return 1; fi
  echo "$arch"
}

# ASK-3930: the reaper HOLDS a finished tree's lock from inventory to removal, so a
# review that starts after the holder check cannot write into a tree that is being
# archived and removed. Round 2: it claims through acquire_wt_lock itself, so there
# is ONE claim protocol and one reclaim mutex for reviews and the reaper. The
# review's own _wt_lock_path is saved and put back, so its EXIT trap still releases
# the review's tree and never one the reaper handled.
# 0 = held by this process, nonzero = another live run holds it or it could not be taken.
_reap_take_lock() {  # <tree path>
  local saved="${_wt_lock_path:-}" rc
  acquire_wt_lock "$1"; rc=$?
  _wt_lock_path="$saved"
  [ "$rc" = 0 ]
}
_reap_release_lock() {
  if [ -n "$1" ] && [ "$(cat "$1" 2>/dev/null || true)" = "$$" ]; then
    command rm -f "$1" 2>/dev/null || true
  fi
  return 0
}

reap_finished_review_trees() {
  local path sha det n state lock expect kept=0 gone=0 forced=0 unk=0 archived=0
  local list arch arc any unreadable tracked nondup code rel rec cwds force held="" listbad
  list="$(mktemp "${TMPDIR:-/tmp}/review-archive.list.XXXXXX" 2>/dev/null)" || list=""
  while read -r path sha det; do
    # Every `continue` below lands here, so a held lock is always given back.
    _reap_release_lock "$held"; held=""
    case "$path" in
      */review-trees/*__pr-*)
        n="${path##*__pr-}"
        case "$n" in ''|*[!0-9]*) continue ;; esac
        expect="$(review_tree_path "$HOME/.config/kipi" "$REVIEW_SLUG" "$n")"
        # basename compare: git lists PHYSICAL paths (macOS /var is /private/var).
        [ "${path##*/}" = "${expect##*/}" ] || continue
        [ "$n" = "$PR" ] && { kept=$((kept+1)); continue; }
        lock="$path.lock"
        state="$(gh pr view "$n" $KIPI_GH_REPO_ARGS --json state -q .state 2>/dev/null || true)"
        case "$state" in
          # OPEN too (ASK-7562): 31 of 44 trees, 1.9 GB, waited between two rounds, and a new
          # one takes 5 to 9 seconds. The lock below keeps the tree of a review that runs.
          MERGED|CLOSED|OPEN)
            # ASK-3508: `--force` below discards untracked files and removes the
            # tree under any process standing in it (PR 568 shipped without
            # either check). A merged PR is not proof the tree is idle: skip a
            # dirty tree and a tree that is a live process's cwd, say why, and
            # FAIL CLOSED when lsof is missing or the status read fails.
            # ASK-3621 (disk 98%, 2026-10-31): 22 of 36 finished consulting trees
            # (11 GB) were skipped HERE for one reason: untracked q-consult/output/rca
            # files, byte-identical to files in the repo's own main checkout, appear in
            # every tree seconds after it is created. So the dirty skip kept every
            # tree for good and the reaper above freed nothing. A tree is still dirty
            # when ANY entry is not a plain untracked file, or when an untracked file
            # is absent from or differs from the main checkout copy: that is work
            # nobody else holds. Only a provable duplicate may be removed with --force.
            # NUL records must never pass through $(...), which drops them: the
            # first cut did, saw one fused record, and removed every dirty tree.
            # The sentinel makes a failed status read keep the tree.
            # ASK-3930 (disk 99%, 2026-11-07): the dirty skip still kept 22 finished
            # trees (3.4 GB) for good, because review sessions write into their own
            # trees (.active-case, the sycophancy stamp, last-handoff.md, reproducer
            # scratch). Nothing in a review tree is anyone's only copy for long, but
            # "for long" is not proof, so a tree's unique files (the tracked diff and
            # every untracked file that is not a main-checkout duplicate) are ARCHIVED
            # and verified first, and the tree goes only when that archive lists back.
            # --no-renames keeps every record a single path.
            if ! _reap_take_lock "$path"; then
              echo "  review-tree skip: PR $n tree lock is held by another run"
              kept=$((kept+1)); continue
            fi
            held="$lock"
            force=""; any=0; unreadable=0; tracked=0; nondup=0; listbad=0
            if [ -z "$list" ] || ! : > "$list"; then listbad=1; fi
            while IFS= read -r -d '' rec; do
              [ -n "$rec" ] || continue
              any=1; code="${rec:0:2}"; rel="${rec:3}"
              if [ "$code" = '!!' ]; then unreadable=1
              elif [ "$code" != '??' ]; then tracked=1
              elif [ -f "$path/$rel" ] && [ ! -L "$path/$rel" ] && [ -f "$REVIEW_REPO/$rel" ] \
                   && cmp -s "$path/$rel" "$REVIEW_REPO/$rel"; then :
              else
                nondup=$((nondup+1))
                if [ "$listbad" = 0 ] && ! printf '%s\0' "$rel" >> "$list" 2>/dev/null; then listbad=1; fi
              fi
            done < <(git -C "$path" status --porcelain=v1 -z -uall --no-renames 2>/dev/null || printf '!!unreadable\0')
            if [ "$unreadable" = 1 ]; then
              echo "  review-tree skip: PR $n tree status is unreadable"
              kept=$((kept+1)); continue
            fi
            # An open PR's next round may want what git ignores, and the archive above does
            # not see it (PR 1713 review). 44 trees held only these two caches, 2026-12-24.
            if [ "$state" = OPEN ] && [ -n "$({ git -C "$path" status --porcelain --ignored -uall 2>/dev/null \
                 || echo '!! unreadable'; } | grep '^!!' | grep -vE '[ /"](__pycache__|\.pytest_cache)/')" ]; then
              echo "  review-tree skip: PR $n is open and its tree holds an ignored file"
              kept=$((kept+1)); continue
            fi
            if ! command -v lsof >/dev/null 2>&1; then
              echo "  review-tree skip: PR $n tree kept, lsof missing so live processes cannot be ruled out"
              kept=$((kept+1)); continue
            fi
            cwds="$(lsof -d cwd -Fn 2>/dev/null || true)"
            if printf '%s\n' "$cwds" | grep -qxF "n$path" || printf '%s\n' "$cwds" | grep -qF "n$path/"; then
              echo "  review-tree skip: PR $n tree is the cwd of a live process"
              kept=$((kept+1)); continue
            fi
            if [ "$tracked" = 1 ] || [ "$nondup" -gt 0 ]; then
              if [ "$listbad" = 1 ]; then arc=1; arch=""
              else arch="$(_archive_review_tree "$path" "$n" "$list" "$tracked" "$nondup")"; arc=$?; fi
              case "$arc" in
                0) archived=$((archived+1)) ;;
                2) echo "  review-tree skip: PR $n tree holds ${arch}K unique, over the ${KIPI_REVIEW_ARCHIVE_MAX_KB:-51200}K archive cap"
                   kept=$((kept+1)); continue ;;
                *) echo "  review-tree skip: PR $n tree kept, its unique files could not be archived and verified"
                   kept=$((kept+1)); continue ;;
              esac
            fi
            [ "$any" = 1 ] && force="--force"
            if git -C "$REVIEW_REPO" worktree remove $force "$path" 2>/dev/null; then
              gone=$((gone+1)); [ -n "$force" ] && forced=$((forced+1)); command rm -f "$lock" 2>/dev/null || true
              held=""
            else kept=$((kept+1)); fi ;;
          *) kept=$((kept+1)) ;;
        esac ;;
      /tmp/*/wt|/private/tmp/*/wt|/var/folders/*/tmp.*/wt|/private/var/folders/*/tmp.*/wt) unk=$((unk+1)) ;;
    esac
  done < <(_wt_rows)
  _reap_release_lock "$held"; held=""
  git -C "$REVIEW_REPO" worktree prune 2>/dev/null || true
  [ -n "$list" ] && command rm -f -- "$list"
  # ASK-3630 minor: say how many trees were force-removed. ASK-3930: and how many had
  # their unique files archived first, and where.
  echo "  review-tree cleanup: removed $gone finished ($forced of them force-removed; $archived archived to $HOME/.config/kipi/review-tree-archive first), kept $kept; $unk temp tree(s) of unproven owner left alone"
}
# reap-merged-trees-end
reap_finished_review_trees

# codex-sandbox-begin
# THE SCRIPT READS GITHUB FOR THE REVIEWER. A reviewer with network AND a
# logged-in gh, reading a PR author's diff, can be talked into posting
# kipi/reviewer-approved=success or running gh pr merge itself (independent
# review of this change, 2026-10-13). The PR is fetched FRESH at review start
# into PR_CONTEXT_DIR, which the prompt points at. codex runs read-only, which
# also means offline. The claude engine keeps its network; run_engine blocks the
# direct `gh` and `curl` Bash calls, which is NOT containment: python3 (allowed
# in user settings) can still shell out to gh, WebFetch is open, and claude runs
# inside the PR's worktree so it loads that PR's own .claude/settings.json.
# Follow-up ASK-2648: no gh token in the claude engine's environment, or no Bash.
CODEX_SANDBOX="-s read-only"
# The chain's Codex may also write in this run's own temp folder, and nowhere else (ASK-7844):
# read-only, it could not run one test (PR #1622 round 2: "Runtime tests could not start").
# None of the reasons above moves: still no network, no gh, no write into a checkout or the
# review records. fleet-run.sh turns the word into the box.
CODEX_CHAIN_SANDBOX="scratch"
# codex-sandbox-end
# THE LIMIT DOES NOT TAKE THE REVIEW WITH IT (ASK-7973). The session that ran into the 40 minutes
# is asked once for its verdict; it answered in 45 seconds on PR 1684, with a major the cut read
# had found and lost. 10 of 696 Claude reads from 2026-12-20 to 12-24 ended with nothing.
# The words and the check are bedrock_review.py's, which asks Kimi the same at its limit of turns:
# an approval is taken only when its NOT READ line says none.
LATE_SECONDS=300
late_verdict() {   # late_verdict <destination-file> -> 0 when the review is in it now
  local late="$1.late" why ask
  ask="$(python3 "$SCRIPT_DIR/bedrock_review.py" limit 2>/dev/null)" && [ -n "$ask" ] || return 1
  echo "$(TS) the ${TIMEOUT_SECONDS}s are over; asking the same session once for its verdict (bounded at ${LATE_SECONDS}s)" >&2
  KIPI_BLOCKED_CLAIM_LINT_MODE=advisory run_bounded "$LATE_SECONDS" bash -c \
    "cd '$REVIEW_ROOT' && ${REVIEW_LEAN_ENV}KIPI_AGENT=pr-reviewer $FLEET_CLAUDE -p --model '$CLAUDE_MODEL' \"\$1\" --resume '$REVIEW_SESSION' --disallowedTools Bash${REVIEW_LEAN_FLAGS} </dev/null > '$late' 2>&1" _ "$ask"
  if ! review_is_usable "$late"; then why="it is not a usable review"
  else why="$(python3 "$SCRIPT_DIR/bedrock_review.py" limit --review "$late" 2>&1)" || why="${why:-the check could not run}"; fi
  if [ -n "$why" ]; then
    echo "$(TS) the late verdict is not taken: $why. It is kept at $late" >&2
    return 1
  fi
  mv -f "$late" "$1" && echo "$(TS) the late verdict is taken" >&2
}

run_engine() {   # run_engine <claude|codex> <destination-file>
  local _live="$2.live" _rc
  if [ -z "$REVIEW_SCRATCH" ]; then
    WT_BEFORE="$(_wt_rows | cut -d' ' -f1)"
    # A full disk is not "codex is down" (PR #495 review): stop here, named,
    # rather than return 1 into the codex branch, which pages a wrong cause.
    REVIEW_SCRATCH="$(mkdir -p "$SCRATCH_BASE" && mktemp -d "$SCRATCH_BASE/run.XXXXXX")" || {
      echo "REFUSING: cannot create a review scratch dir under $SCRATCH_BASE (disk full?). No review ran; no verdict posted." >&2
      exit 4; }
    printf '%s\n' "$$" > "$REVIEW_SCRATCH/.review-pid" 2>/dev/null || true
  fi
  export TMPDIR="$REVIEW_SCRATCH"
  # The claude engine is told by its own CLI to use a session scratchpad under /private/tmp and
  # not $TMPDIR. All 12 reviews of 2026-12-23 that were read did, so their copies of the repo
  # outlived them. This moves that scratchpad into the folder deleted here (ASK-7844).
  export CLAUDE_CODE_TMPDIR="$REVIEW_SCRATCH"
  # LIVENESS, NOT AGE (ASK-7321). stall-sweep.py may see a review file older than
  # its 3h age floor while a supported KIPI_REVIEW_TIMEOUT is still running. This
  # marker is the writer's proof: the sweep skips a file whose marker names a live
  # PID. A killed run cannot remove it, and a dead PID is what marks the stub.
  printf '%s\n' "$$" > "$_live" 2>/dev/null || true
  REVIEW_SESSION="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  local _t0="$SECONDS"
  case "$1" in
    # KIPI_BLOCKED_CLAIM_LINT_MODE=advisory (ASK-459): the reviewer's FINAL text is
    # its verdict and the FINDINGS block this script parses. A Stop hook that exits 2
    # forces one more turn, and that turn's text replaces the verdict. Measured on a
    # week of real transcripts: reviewer verdicts say "does not exist" routinely
    # ("cites a backstop that does not exist"). The lint still logs them advisory.
    # $FLEET_CLAUDE at the call, not a top-of-file export a later source could
    # undo (ASK-4311). The reviewer is fleet work, so it bills an Ultra Console
    # API credit rather than the founder's plan, through the one helper that
    # reads the key and meters the run. This inverts ASK-2176's subscription-only
    # rule for this call site only; KIPI_FLEET_API_KEYS=0 puts it back, loudly.
    # The lean half (env before KIPI_AGENT=, flags before the redirect) is set once by
    # review_lean_args at the top; both are empty when lean is off. The arm stays main's
    # text apart from those two splices, so call_sites.py and every test that reads this
    # file still see the call (ASK-4796).
    claude) KIPI_BLOCKED_CLAIM_LINT_MODE=advisory run_bounded "$TIMEOUT_SECONDS" bash -c \
              "cd '$REVIEW_ROOT' && ${REVIEW_LEAN_ENV}KIPI_AGENT=pr-reviewer $FLEET_CLAUDE -p --model '$CLAUDE_MODEL' \"\$1\" --disallowedTools 'Bash(git clone:*)' 'Bash(gh:*)' 'Bash(curl:*)' --session-id '$REVIEW_SESSION'${REVIEW_LEAN_FLAGS} </dev/null > '$2' 2>&1" _ "$PROMPT" ;;
    # The single-login arm: it runs only when the table gives no chain (CHAIN_TRIED=0),
    # so it keeps main's codex call and CODEX_HOME. Routing it through the door's login
    # check made 3 suites with an isolated HOME exit 76 and go DEGRADED (CI run 50533057162).
    codex)  run_bounded "$TIMEOUT_SECONDS" bash -c \
              "bash '$SCRIPT_DIR/fleet-run.sh' codex-exec -- --ignore-user-config --skip-git-repo-check $CODEX_SANDBOX --model '$CODEX_MODEL' -C '$REVIEW_ROOT' \"\$1\" </dev/null > '$2' 2>&1" _ "$PROMPT" ;;
    # One chain link through fleet-run.sh (ASK-7393). The door picks the Codex login
    # by CODEX_HOME or runs Kimi through Bedrock Converse; this script never names a
    # profile, region or login dir. The door gives Kimi a closed shell in REVIEW_ROOT
    # once its test receipt passes the bar (ASK-7844), else the inlined PR context.
    link)   if [ "${3%%:*}" = "bedrock" ]; then
              printf '%s' "$PROMPT" > "$REVIEW_SCRATCH/chain-prompt.txt"
              run_bounded "$TIMEOUT_SECONDS" bash -c \
                "bash '$SCRIPT_DIR/fleet-run.sh' review --model '$3' --prompt-file '$REVIEW_SCRATCH/chain-prompt.txt' --context-dir '$PR_CONTEXT_DIR' --files-from '$PR_CONTEXT_DIR/pr.fork' --root '$REVIEW_ROOT' </dev/null > '$2' 2>&1"
            else
              run_bounded "$TIMEOUT_SECONDS" bash -c \
                "bash '$SCRIPT_DIR/fleet-run.sh' review --model '$3' --root '$REVIEW_ROOT' --codex-model '$CODEX_MODEL' --sandbox '$CODEX_CHAIN_SANDBOX' -- \"\$1\" </dev/null > '$2' 2>&1" _ "$PROMPT"
            fi ;;
  esac
  _rc=$?
  if [ "$1" = claude ] && [ "$_rc" != 0 ] && [ "$((SECONDS - _t0))" -ge "$TIMEOUT_SECONDS" ]; then
    late_verdict "$2" && _rc=0
  fi
  command rm -f -- "$_live" 2>/dev/null || true
  return "$_rc"
}

# THE REVIEWER READS GITHUB THROUGH THE SCRIPT (founder-directed 2026-10-13:
# "it should still read. That is the only way to stay updated"). With no -s flag
# codex ran in its default read-only sandbox, which has NO NETWORK: every
# `gh pr view/diff` it tried since the first codex review on 2026-07-29 failed.
# The fix is not to give the reviewer the network (see CODEX_SANDBOX above); it
# is fetch_pr_context, which reads the PR from GitHub when the review starts.
#
# --ignore-user-config KEEPS OUR OWN AGENT CONFIG OUT OF THE REVIEWER (sp-cc9955db).
# Without it, `codex exec` loads THIS FLEET'S config into the reviewer's session.
# The 2026-08-03 artifact shows it announcing "I'm using the assaf-voice,
# audhd-executive-function, and fable-discipline skills", firing SessionStart and
# UserPromptSubmit hooks, and then applying the founder's own "state your planned
# approach and wait for OK before executing" rule TO ITS OWN REVIEW. It answered
# with a plan in 12 seconds and reviewed nothing. sp-df1a458f is what that did to
# the gate downstream: the echoed prompt template became the findings block.
#
# THE REVIEWER'S WHOLE VALUE IS THAT IT IS NOT US. A reviewer wearing the author's
# skills, voice rules and hooks is not the independent second opinion this engine
# exists to buy -- it is the same mental model with a different model id, which is
# the correlated-blind-spot problem the codex engine was chosen to escape.
#
# THE CWD ISOLATION DOES NOT COVER IT. `-C $REVIEW_ROOT` already runs the review in
# a detached worktree and the round-1 artifact shows the same config loading anyway:
# it resolves from the USER HOME, not from the project directory, so no amount of
# cwd isolation reaches it.
#
# WHAT THIS FLAG ACTUALLY BUYS, MEASURED, NOT ASSUMED (2026-08-03, same prompt run
# twice against codex v0.146.0 from a neutral cwd):
#     without the flag:  12 `hook: ` lines   -- SessionStart/UserPromptSubmit/Stop
#     with the flag:      0 `hook: ` lines
# The hooks are the layer that injected the plan-and-await instruction, and they
# are gone. It is NOT total isolation: the "Skill descriptions were shortened to
# fit the 2% skills context budget" warning appears in BOTH runs, so codex can
# still SEE the skill catalogue with the flag set. Claiming this severs skills
# would be an overclaim; captured separately rather than asserted here.
#
# NOT `--disable skills`: that flag does not exist on this codex build and errors
# with "Unknown feature flag: skills", which would send every review down the Opus
# fallback and mark the gate DEGRADED fleet-wide.
#
# sp-df1a458f's guard is the backstop either way: if a future codex build finds a
# new road to the same behaviour, review_is_usable refuses the stream instead of
# letting it fill a required check.


# A codex answer is usable only if it carries a COMPLETE machine-readable block
# AND is actually a review. A truncated -- or unstarted -- stream that green-lights
# a PR nobody read is the worst outcome available in this script.
#
# THE PREDICATE LIVES IN THE LIB, next to the reader that defines it
# (sp-c0a9dac3). Its own two-marker grep here was a SECOND definition of
# "complete": both markers, anywhere, in any order. That passes a review whose
# only complete block is a quoted prior round while the real trailing block is
# truncated -- unusable stays off, the gate goes green, and the verdict comes from
# findings the review itself withdrew. One definition, one reader.
#
# IT NOW ASKS review_is_usable, WHICH IS A WIDER QUESTION (sp-df1a458f). Block
# completeness alone said YES to a stream where the model answered "Reply `OK`
# and I'll execute exactly that plan" and the only complete block was the
# PROMPT'S OWN echoed template. Both dispatch sites below call this, and the
# second one -- the Opus fallback -- is where this exact class hid last time.
# No local wrapper: both sites call review_is_usable directly. The wrapper existed
# only to forward to the lib, and a forwarder is one more place the two dispatch
# paths can be made to disagree about the same file.

# PAGE ON THE TRANSITION ONLY. A ping every run while codex stays down is the
# cry-wolf failure: it trains the operator to skim, which costs the real alert
# later. Both edges earn their one line -- going degraded means the two statuses
# stopped being independent, and an operator who never hears the recovery cannot
# tell a live second opinion from an Opus stand-in wearing its context.
note_degraded_transition() {   # note_degraded_transition <0|1> [reason]
  local now="$1" reason="${2:-}" prev="" msg
  [ -f "$DEGRADED_STATE" ] && prev="$(tr -dc '01' < "$DEGRADED_STATE" 2>/dev/null | head -c1)"
  [ -n "$prev" ] || prev=0
  mkdir -p "$(dirname "$DEGRADED_STATE")"
  printf '%s\n' "$now" > "$DEGRADED_STATE"
  [ "$now" = "$prev" ] && return 0
  if [ "$now" = "1" ]; then
    msg="reviewer: codex is not producing an independent review (PR #$PR): $reason. $STATUS_CONTEXT stops being a second lab's opinion until codex is back."
  else
    msg="reviewer: codex is BACK (PR #$PR) -- $STATUS_CONTEXT is an independent second opinion again."
  fi
  bash "$NOTIFY" "$msg" 2>/dev/null || true
}

# THE SECOND READ OF A HEAD IS ANOTHER MODEL (ASK-7844). The advisory engine is what
# risk_kick_second_seat starts for a HIGH change. When the approval it seconds came from the
# Claude seat and both Codex logins are out, this run ends on the Claude seat too, and one
# model's two approvals are no second signal: the approval was withdrawn and the PR went to
# cap-ladder.py. So it asks the table for the other Claude model.
# When Codex gave the first read, the caller asks for the Claude seat (KIPI_ROUTE_SEAT=claude:
# review-risk-lib.sh, cap-ladder.py) and gets it. Before, that chain fell into the single-login
# arm below and Codex primary read its own approval, or, out of credit, withdrew it.
# KIPI_RISK_SEAT_SHA is set by the hold's own launcher, so that start is a second read also when
# a push moved the head after it. No first read is on record at the new head then: Codex primary
# gave both reads, or with Codex out one Opus model did and the hold had no end. So the start
# takes the first reader's name from the PR's record at any head.
SECOND_READ=0
[ "$ENGINE" = "codex" ] && [ -n "${KIPI_RISK_SEAT_SHA:-}" ] && SECOND_READ=1
if [ "$ENGINE" = "codex" ] && [ -n "${HEAD_SHA:-}" ]; then
  _first_by="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("reviewed_by") or "" if sys.argv[3] or d.get("head_sha")==sys.argv[2] else "")' \
                 "$(verdict_record_path "$OUT_DIR" "$REVIEW_SLUG" "$PR")" "$HEAD_SHA" "${KIPI_RISK_SEAT_SHA:-}" 2>/dev/null || true)"
  [ -n "$_first_by" ] && SECOND_READ=1
  if [ -n "$_first_by" ] && [ "$_first_by" = "$CLAUDE_MODEL" ]; then
    _other="$(python3 "$SCRIPT_DIR/model_route.py" pick --job review --seat claude --not-model "$_first_by" --files-from "$PR_CONTEXT_DIR/pr.files" --repo "$REVIEW_SLUG" --tree "$REVIEW_REPO" 2>/dev/null)"
    [ -n "$_other" ] && CLAUDE_MODEL="$_other"
  fi
  # Kimi gave the first read: it is not asked for the second one.
  case "$_first_by" in bedrock:*) REVIEW_CHAIN="${REVIEW_CHAIN//$_first_by /}"; REVIEW_CHAIN="${REVIEW_CHAIN:-claude:seat}" ;; esac
fi
echo "$(TS) running the $ENGINE reviewer (bounded at ${TIMEOUT_SECONDS}s)..."
# WALK THE CHAIN BEFORE THE CLAUDE SEAT (RULE-2026-12-19-ROUTE, ASK-7393). Founder,
# 2026-12-19: "if one is out of credit, you gotta switch to the other account", and
# 2026-12-23: "if codex is down, you switch to opus." Each link
# must pass the SAME review_is_usable bar as the Claude seat. Any link that does not
# (out of credit exits 0 with no FINDINGS block, a crash, a timeout) hands the slot
# to the next link; that is not inventing a verdict, because the next link reviews
# the PR itself. Exit 76 is a login this machine does not have: skipped, not tried,
# so it never makes the Claude seat degraded. When the chain itself names claude:seat (any
# change with code), Opus there is the ruled seat with tools and is not DEGRADED. It is
# DEGRADED only as the stand-in behind a chain that ends without it, once a link was tried.
# A SEAT THAT FAILS IS NAMED WITH ITS ERROR (ASK-7844, RULE-2026-11-06-C "never fails
# silently"): in this review's record (seats_failed) and once a day for each seat in
# review-seats-health.log. A line in a run's own log was all there was.
export KIPI_SEATS_FAILED=""   # set here, so a seat this run starts begins with none
seat_failed() {  # seat_failed <link> <rc> <its output>
  local why log="${KIPI_STATE_DIR:-$HOME/.config/kipi}/review-seats-health.log" day
  # The LAST such line: Codex prints a failed Canva login first and its own cause at the end.
  why="$(grep -aiE 'error|limit|credit|did not answer|refused|denied' "$3" 2>/dev/null | tail -1)"
  [ -n "$why" ] || why="$(grep -av '^[[:space:]]*$' "$3" 2>/dev/null | tail -1)"
  why="$(printf '%s' "${why:-no output}" | tr -d '\000-\037' | cut -c1-240)"
  KIPI_SEATS_FAILED="$KIPI_SEATS_FAILED$1 rc=$2: $why
"
  day="$(date +%F)"; mkdir -p "${log%/*}" 2>/dev/null
  grep -qF "$day $1 " "$log" 2>/dev/null || printf '%s %s rc=%s PR %s: %s\n' "$day" "$1" "$2" "$PR" "$why" >> "$log" \
    || echo "$(TS) WARN: no health line for $1 in $log" >&2
}
CHAIN_TRIED=0
CLAUDE_LINK=0   # 1 when claude:seat takes the review as a seat of its own, not as a stand-in
# EVERY ENGINE WALKS IT, `--engine codex` included (PR #1278 round 1, major): that
# path used to try the primary login once and drop straight to Opus, skipping the
# second login and Kimi. Its own single-login arm below now runs only when no chain
# link was tried, which is a table with no route.
for _link in $REVIEW_CHAIN; do
    [ "$_link" = "claude:seat" ] && { { [ "$REVIEW_CHAIN" = "claude:seat" ] && [ "$SECOND_READ" = 0 ]; } || CLAUDE_LINK=1; break; }
    run_engine link "$REVIEW" "$_link"; _lrc=$?
    if [ "$_lrc" = "76" ]; then
      echo "$(TS) review chain: $_link not provisioned on this machine; next link" >&2
      continue
    fi
    CHAIN_TRIED=1
    if [ "$_lrc" = "0" ] && review_is_usable "$REVIEW"; then
      CHAIN_BY="$_link"; [ "${_link%%:*}" = "codex" ] && CHAIN_BY="$_link/$CODEX_MODEL"
      break
    fi
    seat_failed "$_link" "$_lrc" "$REVIEW"
    mv -f "$REVIEW" "$REVIEW.${_link//[:\/]/-}-failed" 2>/dev/null || true
    echo "$(TS) review chain: $_link gave no usable review (rc=$_lrc); next link. Output: $REVIEW.${_link//[:\/]/-}-failed" >&2
done
if [ -n "$CHAIN_BY" ]; then
  note_degraded_transition 0
  echo "$(TS) review written by $CHAIN_BY: $REVIEW"
elif [ "$ENGINE" != "codex" ] || [ "$CLAUDE_LINK" = "1" ] || [ "$REVIEW_SEAT" = "claude" ]; then
  # KIPI_REVIEW_SEAT=claude asks for the Claude arm even on --engine codex. Not
  # KIPI_ROUTE_SEAT: that one means "no chain, the single Codex login", and reading
  # it here skipped a healthy Codex (CI run 51437003638).
  if [ "$CLAUDE_LINK" = "1" ]; then
    echo "$(TS) review chain: claude:seat ($CLAUDE_MODEL) takes the review; the links before it are named above" >&2
  elif [ "$CHAIN_TRIED" = "1" ]; then
    DEGRADED=1
    note_degraded_transition 1 \
      "every link in the review chain failed, so the Claude seat ($CLAUDE_MODEL) filled the slot and the status is marked DEGRADED"
  fi
  if run_engine claude "$REVIEW"; then
    # THE CLAUDE PATH GETS THE SAME PARSEABILITY BAR AS THE OTHER TWO, and this
    # line is the whole reason it is here (review of PR #319). Until the
    # 2026-09-06 flip this branch was ADVISORY ONLY, so an unread review landed
    # on kipi/claude-approved and gated nothing; the bar lived on the codex path
    # and, after codex found the same hole in it on 2026-07-29, on the Opus
    # fallback. The flip moved the REQUIRED kipi/reviewer-approved onto the one
    # path in this script that never asked the question.
    #
    # REPRODUCED, not reasoned about, before this line existed: the suite's own
    # CODEX_TRUNCATED fixture (harness noise, prose "VERDICT: APPROVE", a
    # FINDINGS: block that is never closed, exit 0) posted
    #   state=success -f context=kipi/reviewer-approved -f description=APPROVE
    # on the default path, while the verdict record it wrote beside it said
    # "usable": false. The identical stream through the codex path correctly
    # posted state=failure. Nothing paged. An unclosed FINDINGS block parses as
    # an EMPTY findings list and an empty list derives APPROVE, so exiting 0 is
    # not evidence the reviewer said anything -- and a green required gate over
    # a review nobody read is the worst outcome available in this script.
    if review_is_usable "$REVIEW"; then
      echo "$(TS) review written: $REVIEW"
    elif is_environmental "$(cat "$REVIEW" 2>/dev/null)"; then
      # THE RUNNER REFUSED, NOT THE REVIEW (PR #421 round 16, minor). A limit
      # line exits 0 and has no FINDINGS block, so it read as an unusable review
      # and converge paged "review produced no verdict", blaming the review for a
      # machine outage. Exit 9, the machine's code: no status is posted (absent
      # is not approved), and the worker marks env_halt for converge.
      echo "$(TS) the $ENGINE reviewer's runner is unavailable ($(environmental_reason "$(cat "$REVIEW")")); no review, no status. Exit 9." >&2
      retire_unverdicted_review
      exit 9
    else
      REVIEW_UNUSABLE=1
      echo "$(TS) the $ENGINE reviewer answered with no complete FINDINGS block (empty or truncated); verdict stays UNSTATED. Output kept at: $REVIEW" >&2
    fi
  else
    rc=$?
    if is_environmental "$(cat "$REVIEW" 2>/dev/null)"; then
      echo "$(TS) the $ENGINE reviewer's runner is unavailable ($(environmental_reason "$(cat "$REVIEW")")); no review, no status. Exit 9." >&2
      retire_unverdicted_review
      exit 9
    fi
    echo "$(TS) reviewer failed or timed out (rc=$rc). Partial output: $REVIEW" >&2
    retire_unverdicted_review
    exit "$rc"
  fi
elif [ "$CHAIN_TRIED" = "0" ] && run_engine codex "$REVIEW"; then
  if review_is_usable "$REVIEW"; then
    note_degraded_transition 0
    echo "$(TS) review written: $REVIEW"
  else
    # Codex ANSWERED and said nothing parseable. Deliberately NOT the fallback
    # path: an outage leaves no review to trust, but this is an attempted review
    # whose CONTENT cannot be trusted, and filling the slot with an Opus approval
    # over it would invent a verdict for a review that said nothing. It falls
    # through UNSTATED, and unstated posts state=failure a few lines below.
    REVIEW_UNUSABLE=1
    note_degraded_transition 1 \
      "it answered with no complete FINDINGS block (empty or truncated), so the status is UNSTATED rather than a fabricated APPROVE"
    echo "$(TS) codex answered with no complete FINDINGS block (empty or truncated); verdict stays UNSTATED. Output kept at: $REVIEW" >&2
  fi
else
  # Codex is DOWN. If nothing filled $STATUS_CONTEXT and it were a required
  # check, every PR in the repo would wedge forever -- so the Opus reviewer fills
  # the slot, and the status says DEGRADED out loud. A SILENT fallback is the
  # real hazard: both statuses would come from one model family and nobody would
  # know the independence this engine exists to buy had been lost.
  rc=$?
  DEGRADED=1
  mv -f "$REVIEW" "$REVIEW.codex-failed" 2>/dev/null || true
  echo "$(TS) codex failed or timed out (rc=$rc); running the Opus fallback so $STATUS_CONTEXT does not wedge. Partial codex output: $REVIEW.codex-failed" >&2
  note_degraded_transition 1 \
    "it exited $rc, so the Opus fallback filled the slot and the status is marked DEGRADED"
  if run_engine claude "$REVIEW"; then
    # THE FALLBACK GETS THE SAME PARSEABILITY BAR AS CODEX. Exiting 0 is not
    # evidence it said anything: a truncated stream leaves an unclosed FINDINGS
    # block, which derives APPROVE and would post state=success on the REQUIRED
    # context. Filling the gate with an unread approval is worse than leaving it
    # unstated, because unstated holds the PR and green releases it.
    if review_is_usable "$REVIEW"; then
      echo "$(TS) DEGRADED review written by the Opus fallback: $REVIEW"
    else
      REVIEW_UNUSABLE=1
      echo "$(TS) the Opus fallback answered with no complete FINDINGS block (empty or truncated); verdict stays UNSTATED. Output kept at: $REVIEW" >&2
    fi
  else
    rc=$?
    echo "$(TS) the Opus fallback ALSO failed (rc=$rc). No status is posted at all; absent is not approved." >&2
    retire_unverdicted_review
    exit "$rc"
  fi
fi

# LATER-ROUND SCOPE AND CLOSURE, IN CODE (ASK-6756). The prompt says "delta only" and
# "never reopen a closed finding", and the ASK-6627 replay showed a prompt cannot hold
# either steady (22% of later-round findings sat outside the delta). So before the verdict
# is derived, the parser drops a row that cites no delta line, or that reopens a finding the
# last earlier round stopped raising. Placed HERE, after the usability decision and before
# verdict_from_findings, so the derived verdict, the record and the status all read the
# same block. Round 1 has no earlier round and is untouched; a full later round applies the
# closure rule only. The drop is written into the review file, so it is printed in the
# review a human reads.
SCOPE_DROPS=0
# The pre-drop verdict decides whether the stated verdict may yield (verdict_after_drops).
DERIVED_BEFORE_DROPS="$(verdict_from_findings "$REVIEW")"
if [ "$REVIEW_UNUSABLE" != "1" ] && [ "$PRIOR_ROUNDS" -gt 0 ]; then
  _EARLIER_FILES=()
  for _f in $(review_md_glob "$ENGINE_DIR" "$REVIEW_SLUG" "$PR"); do
    [ -f "$_f" ] && [ "$_f" != "$REVIEW" ] && review_is_usable "$_f" && _EARLIER_FILES+=("$_f")
  done
  _DELTA_DIFF=""
  [ -n "${REVIEW_BASE:-}" ] && _DELTA_DIFF="$PR_CONTEXT_DIR/pr.diff"
  if [ "${#_EARLIER_FILES[@]}" -gt 0 ]; then
    SCOPE_DROPS="$(later_round_drop_apply "$REVIEW" "$_DELTA_DIFF" "${_EARLIER_FILES[@]}")"
    [ "$SCOPE_DROPS" = "0" ] || echo "  SCOPE: dropped $SCOPE_DROPS later-round finding(s) before the verdict (ASK-6756); each is listed at the end of $REVIEW" >&2
  fi
fi

# The verdict is COMPUTED from the labelled severities when the reviewer emitted
# a findings block, and only read from prose when it did not. The prompt's
# grading rule is guidance; this is the enforcement. Both are recorded so a
# reviewer that grades against its own labels stays visible instead of silently
# setting the gate.
STATED_VERDICT="$(extract_verdict "$REVIEW")"
DERIVED_VERDICT="$(verdict_from_findings "$REVIEW")"
if [ "$REVIEW_UNUSABLE" = "1" ]; then
  # UNUSABLE WINS OVER THE DERIVATION, and this ordering is the whole fix. An
  # unclosed `FINDINGS:` block parses as an EMPTY findings list, and an empty
  # list derives APPROVE -- so a stream that died one line into the block would
  # otherwise green-light the PR, with the truncated prose "VERDICT: APPROVE"
  # above it agreeing. There is also no prose fallback on this slot: codex stdout
  # carries harness noise (`hook: Stop`, `tokens used`, a repeated final line)
  # that a whole-file token grep reads an APPROVE out of. Unstated posts
  # state=failure, which is the safe direction -- absent evidence is not consent.
  VERDICT=""
  echo "  NOTE: no complete FINDINGS block from codex; verdict UNSTATED. An empty or truncated review never derives APPROVE."
elif [ -n "$DERIVED_VERDICT" ]; then
  # A DISAGREEMENT MAY NEVER RESOLVE TOWARD APPROVAL (ASK-312). This used to read
  # VERDICT="$DERIVED_VERDICT" unconditionally, printing a NOTE and proceeding --
  # which twice turned a reviewer's own "REQUEST CHANGES" into APPROVE and posted
  # kipi/reviewer-approved=success on a PR nobody had read. resolve_verdict takes
  # the harsher of the two, so the severity floor still overrides a reviewer that
  # logged a blocker and then said APPROVE, while silence can no longer overrule a
  # reviewer that said stop.
  VERDICT="$(resolve_verdict "$STATED_VERDICT" "$DERIVED_VERDICT")"
  # After a scope drop (ASK-6756) the stated verdict may rest on removed rows; see
  # verdict_after_drops. Only a drop reaches it, so the line above stays the rule
  # (test-review-gate-no-fake-green.sh pins that call site).
  [ "$SCOPE_DROPS" = "0" ] || VERDICT="$(verdict_after_drops "$STATED_VERDICT" "$DERIVED_VERDICT" "$SCOPE_DROPS" "$DERIVED_BEFORE_DROPS")"
  if [ "$STATED_VERDICT" != "$DERIVED_VERDICT" ]; then
    echo "  NOTE: reviewer stated '${STATED_VERDICT:-none}' but its own findings imply '$DERIVED_VERDICT'; taking the harsher: '$VERDICT'"
  fi
else
  VERDICT="$STATED_VERDICT"
  echo "  NOTE: no FINDINGS block; verdict read from prose (weaker)"
fi
# FIX IN THE PR, NOT IN A TICKET (ASK-6627, sp-5547e18c). A nonblocking major
# naming a file this PR changes goes back as rework while rounds remain: the
# verdict becomes REQUEST CHANGES for this round and nothing is filed. Since
# ASK-6892 the last round (MAX_ROUNDS) blocks too: the cap ends in an RCA, not a ticket.
# Placed BEFORE the record and status are written so they agree with the verdict.
# Minors are untouched: a minor already rides along in a REQUEST CHANGES review.
if [ -n "$ISSUE" ]; then
  _V_BEFORE="$VERDICT"
  VERDICT="$(fix_in_pr_apply "$REVIEW" "$PR_CONTEXT_DIR/pr.files" "$((PRIOR_ROUNDS + 1))" "$MAX_ROUNDS" "$VERDICT")"
  [ "$VERDICT" = "$_V_BEFORE" ] || echo "  FIX-IN-PR: nonblocking major(s) name a file in this PR's diff (round $((PRIOR_ROUNDS + 1)) of $MAX_ROUNDS); verdict $_V_BEFORE -> $VERDICT, nothing filed." >&2
fi
echo "  verdict: ${VERDICT:-unstated}$DRY_NOTE"

# --- the analysed tree must be the tree the status names (ASK-830) ------------
# THIS IS NOT THE HEAD-MOVED RACE. That one (the HEAD_SHA_CONFIRM refusal ~500
# lines up, ASK-221) compares two READS of the PR head and fires when something
# pushes mid-review. It is a good guard and it stays. It structurally cannot see
# this defect: here NOTHING moves. The wrapper checks out the correct tree, hands
# it to the model, and the model reads a DIFFERENT one anyway. Two reads of the
# head agree perfectly while the review is of another commit.
#
# MEASURED, PR #165 round 2, 2026-08-14 PT. The wrapper detached a review tree at
# c87245b0 and logged `commit status posted: kipi/reviewer-approved=failure on
# c87245b0`. The review body says in its own words "GitHub was also unreachable,
# so the review used the locally available PR tip `0880859e`", and every one of
# its reproducers runs `git show 0880859e:fleet-unblock.py`. 0880859e is the
# merge-base from BEFORE the fixes under review. It re-emitted round 1's two
# findings verbatim, at round 1's pre-fix line numbers (138, 287), against code
# where both were already fixed. Attempt 2 of the same command, same head, read
# the right tree and returned two entirely different findings.
#
# WHY THE REVIEW'S OWN COMMANDS AND NOT ITS PROSE. "the body mentions the head
# sha" would have PASSED round 2 -- its body carries c87245b0 as well. The
# discriminator has to be a statement about what was READ, so this reads the
# reviewer's own `git show <sha>:<path>` invocations and its tip declaration.
# Those are the reviewer telling you which tree it opened.
#
# WHY IT GROUPS BY PATH AND NOT BY SHA (ASK-830 round 2 review, PR #197).
# The first version refused on the FIRST declared sha that was not the head, and
# that is too strong in a way that costs more than the defect: a correct review
# doing before/after verification runs BOTH `git show <head>:f` and
# `git show <base>:f` to show the fix landed, and it was refused with no status
# and no comment -- wedging the PR behind this required check.
#
# The naive repair ("pass if the head appears in ANY show position") is wrong on
# the measured payload, which is why it is not what this does. Round 2's body
# carries `git show c87245b0:test_fleet_unblock.py` -- it read the TEST from the
# right tree while reading fleet-unblock.py and fleet-reach-audit.py, the files
# its findings are about, from 0880859e. Under the any-match rule the live defect
# passes. Measured, not reasoned: round2 declares c87245b0 once and 0880859e nine
# times, split by path.
#
# So the unit is the PATH. A path the review opened at the head is fine no matter
# what else it opened alongside (that is a comparison). A path it opened ONLY
# from another tree is the contradiction: its findings about that file describe a
# commit nobody is merging. A bare sha with no path (`git checkout <sha>`, the
# prose tip declaration) is a whole-tree claim and gets its own bucket.
#
# WHAT THIS DOES AND DOES NOT PROVE, stated plainly because a REQUIRED check with
# enforce_admins on main earns the honesty: it detects a CONTRADICTION, not a
# match. A review that declares no tree at all is not refused -- there is nothing
# to contradict, and refusing silence would wedge every review that does not
# happen to print a git command. Under-refusal here costs a wrong review; a
# false refusal costs every correct PR in the fleet at once, escapable only via
# break-glass-main-protection.sh, which disables protection fleet-wide.
#
# KNOWN RESIDUAL, not a surprise: a text scan cannot tell "I ran this" from "I am
# quoting this". Round 4 measured that cutting both ways -- the guard refused the
# review of its own PR for quoting the lines this change adds. The quote rule
# below moves the error to the cheap side (a citation in prose is a quote), which
# leaves the mirror residual: a command genuinely run and written inline in prose
# is no longer counted. Spillover sp-926c177b, ASK-830, carries both directions.
#
# ALSO GIVEN UP HERE, deliberately: a review that reads a WRONG local tip using
# only worktree reads and never runs a git command declares nothing and is not
# refused. Bounded, not open: this script detaches the review worktree at the
# head sha before dispatch (the `git -C "$wt" checkout --detach` above), so a
# worktree read IS a head read unless something moved that tree -- which is
# either `git checkout <sha>` (still a declaration, case 8) or the ASK-221
# head-moved guard's territory.
#
# analysed_tree_conflict <review-file> <head-sha>
# Prints the first off-head sha for a path the review never opened at the head,
# or nothing. A short sha is matched by PREFIX on purpose: the reviewer writes 8
# characters, gh reports 40, and treating that as drift would refuse every review.
analysed_tree_conflict() {
  # $3 is a file listing the paths this PR changed, one per line. Optional: an
  # absent or empty list means the question cannot be answered, and an unanswered
  # question does NOT become an exemption (see outside_the_diff below).
  local f="${1:-}" head="${2:-}" changed="${3:-}"
  [ -s "$f" ] || return 0
  [ -n "$head" ] || return 0
  python3 - "$f" "$head" "$changed" <<'ANALYSED_TREE_PY'
import re
import subprocess
import sys

review_path, head = sys.argv[1], sys.argv[2].strip().lower()
try:
    with open(review_path, encoding="utf-8", errors="replace") as fh:
        body = fh.read()
except OSError:
    sys.exit(0)

# Shapes taken from the real payload:
#   shell        git show 0880859e:fleet-unblock.py
#   flagged      git show --stat 0880859e     (the 6-char window missed this; the
#                                              flag run below is why it no longer does)
#   python-quoted "git","show","0880859e:fleet-unblock.py"
#   the SAME, re-escaped   \"git\",\"show\",\"0880859e:fleet-unblock.py\"
# `git` is required in front of show/checkout so ordinary prose ("the diff shows
# 1234567 rows") cannot manufacture a declaration and refuse a correct review.
#
# WHY THE WINDOW IS 8 AND NOT 4 (PR #197 round 4, major 2). The payload writes
# its python-quoted show BOTH ways, in the same file: `"git","show"` (3 chars
# between the tokens) and `\",\"` (5). A 4-char window spans the first and not
# the second, so the shape that carries the defect's finding-bearing path was
# invisible and the guard found ZERO declarations when fed that form alone.
# The window admits only NON-WORD characters, so widening it cannot let prose
# join two words; measured across 81 real reviews (3.4 MB) the 8-window finds
# exactly 2 declarations the 4-window missed, and both are genuine python-quoted
# `git show` commands. Cost of the widening, on the real corpus: zero false
# declarations.
#
# THE PROSE TIP IS NOT A DECLARATION (PR #197 round 4, minor). `\btip\b` plus a
# nearby sha turned ordinary review prose -- "baseline is main's tip (`85f556dc`)"
# -- into a whole-tree claim and refused a review that ran no git command at all,
# with no escape, because the whole-tree bucket is deliberately unclearable. What
# it bought back is small and measurable: on the one payload we have, every tip
# line is accompanied by eleven command-position `git show <sha>:<path>` reads,
# so dropping it changes nothing about that detection (case 1 still refuses).
# What it costs is the residual noted at the foot of this comment.
DECLARATION = re.compile(
    r"git"
    r"(?:[^\w]{1,8}-C[^\w]{1,8}[^\s\"'`,;)]+)?"        # optional `-C <dir>` (minor 2)
    r"[^\w]{1,8}(?:show|checkout)"                     # what opened a tree
    # ANY RUN OF FLAGS -- WRITTEN UNAMBIGUOUSLY ON PURPOSE (PR #197 round 5,
    # minor 1). This was `(?:[^\w]{0,3}--?[A-Za-z][\w-]*(?:=[^\s]*)?)*`, where a
    # `-b` segment could be consumed EITHER by the inner `[\w-]*` or by another
    # turn of the outer loop through a zero-width separator. That ambiguity
    # backtracks exponentially: `git show --a=` + `-b`*22 took 1.9s and doubled
    # per added segment. Two changes remove it, and neither narrows what matches:
    # the separator is now at least one character and never a `-`, so a flag body
    # cannot be re-entered as a new flag; and the body splits into alnum runs
    # joined by single dashes, which is disjoint from the separator on its first
    # character. `","` still separates (the python-quoted form), ` --stat` and
    # `--format=%h` still match.
    r"(?:[^\w\-]{1,3}--?[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*(?:=[^\s]*)?)*"
    r"[^\w]{1,8}"
    r"(HEAD|[0-9a-fA-F]{7,40})(?![0-9a-fA-F~^])"       # the sha it names
    r"(?::([^\s\"'`,;)]+))?",                          # the path, when it names one
    re.IGNORECASE,
)

WHOLE_TREE = ""  # the bucket for a declaration that names no path

# THE REVIEWER READS THE HEAD SIDE WITHOUT NAMING IT (PR #197 round 3, major).
# This script dispatches the model inside a detached worktree ALREADY at the head
# sha, so head-side files ARE the working tree: the model opens them with
# sed/cat/rg and has no reason to write `git show <head>:path` at all. One
# `git show <base>:path` to quote the pre-fix line then made that path
# off-head-only and the run refused, wedging the required check on a correct
# before/after review. So a plain read of a path is a head read.
#
# WHY THE DECLARATIONS ARE SCRUBBED FIRST, and not a matter of taste: round 2's
# off-head reads are written `python3 -c '...subprocess.run(["git","show",
# "0880859e:fleet-unblock.py"...'`. Measured, not reasoned -- that is the only
# shape in which the DEFECT fixture mentions its finding path near a read verb.
# A bare "a read command mentions this path" rule therefore reads the live defect
# as a head read and passes it. Blanking every declaration BEFORE looking for
# reads removes the sha-qualified occurrences and leaves only genuine worktree
# reads (round 3 opens `pathlib.Path("fleet-unblock.py")`, which survives).
#
# THE START CLASS AND THE WINDOW BOTH MISSED THE REAL REVIEWER (PR #197 round 5,
# major 1). Measured on 111 real posted review bodies (PRs 150-197), refusals and
# not declarations this time: the shipped form refused `pr188-c1` against every
# candidate head of its own PR. That body reads the head side as
# `/bin/zsh -lc "sed -n '560,625p' kipi-dispatch.sh"` -- codex wraps EVERY command
# that way, so the read verb is preceded by `"`, which was not in the start class,
# and the head-side read was invisible while one `git show <base>:...` made the
# path off-head-only. A correct before/after review, refused, required check never
# posted. `"` and `'` are therefore command starts too.
#
# The window used to stop at `|`, which truncates `rg -n 'A|B' <path>` before the
# path. That shape did NOT reproduce as a false refusal on the corpus (`pr191-c0`
# clears against its own base sha), so it is fixed as a real shape rather than
# claimed as a measured defect -- an alternation in an rg pattern is ordinary and
# the truncation is arbitrary. Dropping `|` from the window can only ADD reads,
# and every read is a head read, so the direction of the change is under-refusal.
READ_CMD = re.compile(
    r"(?:^|[$>|;`&\"'])\s*"
    r"(?:sudo\s+)?(?:sed|cat|rg|grep|egrep|awk|head|tail|nl|less|wc|diff|python3?|node|Read)\b"
    r"([^\n;`]{0,200})",
    re.MULTILINE,
)
scrubbed = DECLARATION.sub(" ", body)


# A QUOTE IS NOT A RUN (PR #197 round 4, major 3). The guard refused the round-4
# review OF THIS VERY PR, measured: that review cites `git show 0880859e:...` in
# a sentence about what this diff adds, so the guard read it as having opened
# that tree and posted nothing at all -- wedging the required check on every
# review of the files this change ships.
#
# The discriminator is MEASURED, not assumed, and the reviewer's own suggestion
# (exempt blockquotes and fenced diff hunks) does not hold: none of the four
# declarations in that review is in either. What separates them is markdown
# INLINE CODE inside prose. The defect payload is a tool transcript -- its reads
# sit at command position on their own lines (`git show ...`, `/bin/zsh -lc "..."`)
# or inside fenced blocks, never in backticks mid-sentence. A review that CITES a
# command writes it the way this comment's neighbours do: `like this`, inside a
# paragraph. Fenced blocks are NOT exempt: that is where a review shows what it
# ran.
#
# Direction of the error, stated because it is a required check: this is an
# UNDER-refusal. A review that genuinely ran a command and wrote it inline in
# prose is no longer caught. That is the cheap direction -- it costs one wrong
# review, where the false refusal it replaces costs every correct PR in the fleet.
INLINE_CODE = re.compile(r"`+[^`\n]*`+")
FENCE = re.compile(r"^\s*```")


def quoted_ranges():
    ranges, offset, in_fence = [], 0, False
    for line in body.splitlines(keepends=True):
        if FENCE.match(line):
            in_fence = not in_fence
        elif not in_fence:
            for m in INLINE_CODE.finditer(line):
                ranges.append((offset + m.start(), offset + m.end()))
        offset += len(line)
    return ranges


QUOTED = quoted_ranges()


def is_quoted(pos):
    return any(start <= pos < end for start, end in QUOTED)


def is_head(sha):
    # `git show HEAD:path` is the same claim as naming the sha (round 3, major).
    if sha == "head":
        return True
    return head.startswith(sha) or sha.startswith(head)


def norm(path):
    # `<head>:./f.py` and `<base>:f.py` are one path, not two (round 3, minor 3).
    p = path.strip().strip("`\"'")
    while p.startswith("./"):
        p = p[2:]
    # `\"0880859e:fleet-unblock.py\"` leaves a trailing escape on the path. Same
    # bucket as the unescaped form, or the re-escaped shape admitted above would
    # split into a second bucket and be excused on its own (round 4, major 2).
    return p.rstrip("\\")


DOT_SLASH = re.compile(r"(?<![\w])\./")


def read_from_worktree(path):
    # THE EXTRACTION TRAP (PR #197 round 4, major 1). This used to be `path in
    # window`, a SUBSTRING test -- and the canonical off-head idiom is
    # `git show <base>:f.py > "$tmp/f.py"` followed by a read of "$tmp/f.py".
    # That read mentions f.py, so a substring test cleared the very bucket the
    # extraction had just created: one `sed` line turned a refusal into
    # kipi/reviewer-approved=success on a tree the review never opened. The read
    # has to open THAT path, not a copy of it parked somewhere else, so the match
    # is anchored on a path boundary -- `/` before it means another directory.
    # `./f.py` is stripped on both sides (declaration in norm(), read here) so
    # the same path written two ways stays one bucket.
    pattern = re.compile(r"(?<![\w./-])" + re.escape(path) + r"(?!\w)")
    return any(
        pattern.search(DOT_SLASH.sub("", m.group(1)))
        for m in READ_CMD.finditer(scrubbed)
    )


shas_by_path = {}
for match in DECLARATION.finditer(body):
    if is_quoted(match.start()):
        continue  # cited in a sentence, not run
    sha = match.group(1).lower()
    path = norm(match.group(2)) if match.group(2) else WHOLE_TREE
    shas_by_path.setdefault(path, []).append(sha)

# A PATH THAT IS NOT IN THE TREE UNDER REVIEW CANNOT CARRY A FINDING ABOUT IT
# (PR #197 round 5, major 2). Round 4 separated a quote from a run by markdown
# position -- inline code is a citation, a fenced block is a transcript. That
# held for the round-4 review and broke on the round-5 one, which quotes the
# same commands inside a fence. Measured, not argued: on the 111-body corpus the
# shipped guard refuses `pr197-c1` and `pr197-c5` -- its own PR's reviews --
# against every candidate head, and the wedge gets permanent at merge, because
# the fixture files this change ships CONTAIN `git show 0880859e:fleet-unblock.py`.
# Any future review that cats or quotes them refuses.
#
# Markdown position was the wrong axis. THE FIRST REPLACEMENT I TRIED WAS ALSO
# WRONG, and it is recorded here because the measurement that killed it is the
# reason the real rule is trusted: "is the path in the tree at head" looks right
# and fails, because `fleet-unblock.py` is a real kipi-system file that exists at
# BOTH c87245b0 (the defect head) and at this branch's head. Existence cannot
# separate them.
#
#   $ git cat-file -e c87245b0:fleet-unblock.py -> EXISTS
#   $ git cat-file -e 78d19edc:fleet-unblock.py -> EXISTS
#
# What separates them is the PR's own CHANGED-FILE SET. A finding is about code
# this PR changed; a path outside the diff cannot be the subject of one. PR #165
# changed fleet-unblock.py -- that review's findings really were about it, so the
# refusal stands. PR #197 changes the reviewer, the fixtures, the test and the
# manifest, and merely QUOTES fixture text that names fleet-unblock.py, so the
# refusal is pure cost. Matching is by BASENAME on purpose: generous matching
# means fewer exemptions, and every exemption here is a refusal given up.
#
# Direction, stated because it gates a required check: UNDER-refusal. A review
# that genuinely read an off-head copy of a file OUTSIDE the diff is no longer
# caught -- its findings cannot be actioned against this PR anyway. Unknown is
# NOT treated as absent: an unreadable or empty list means no exemption and the
# old behaviour stands, so the guard cannot go inert by losing an argument.
# THE LIST IS VALIDATED HERE, WHERE EVERY SOURCE PASSES THROUGH. It was first
# validated in the shell, around the `gh` call only -- and case 21 immediately
# caught that the KIPI_PR_CHANGED_FILES override went straight past it. A list
# that is not a path list is worse than no list: it contains none of the review's
# paths, so it reads as "every path is outside the diff" and exempts EVERYTHING.
# One malformed line therefore voids the whole list back to unknown, and unknown
# means no exemption. The guard may under-refuse; it may never go silently off.
BAD_LINE = re.compile(r"[\s{}\"']|^/")
CHANGED = set()
if len(sys.argv) > 3 and sys.argv[3]:
    try:
        with open(sys.argv[3], encoding="utf-8", errors="replace") as fh:
            lines = [line.strip() for line in fh if line.strip()]
        if lines and not any(BAD_LINE.search(line) for line in lines):
            CHANGED = {line.rsplit("/", 1)[-1] for line in lines}
    except OSError:
        CHANGED = set()


def outside_the_diff(path):
    if not CHANGED or not path:
        return False  # unknown -> not an exemption
    return path.rsplit("/", 1)[-1] not in CHANGED


for path, shas in shas_by_path.items():
    if any(is_head(sha) for sha in shas):
        continue  # opened at the head; a second sha alongside it is a comparison
    # A whole-tree declaration is NOT excused by a worktree read: `git checkout
    # <sha>` moves the very worktree the read would be trusting.
    if path != WHOLE_TREE and read_from_worktree(path):
        continue
    if path != WHOLE_TREE and outside_the_diff(path):
        continue  # not a file this PR changed; no finding can be about it
    sys.stdout.write(shas[0])
    break
ANALYSED_TREE_PY
}

# The changed-file set the guard uses to tell a finding from a citation. Best
# effort by design: every failure path leaves the file empty, which the guard
# reads as "unknown" and therefore as NO exemption -- the pre-round-5 behaviour.
# An override exists so the test suite can supply a list without a network call.
CHANGED_FILES="${KIPI_PR_CHANGED_FILES:-}"
if [ -z "$CHANGED_FILES" ]; then
  CHANGED_FILES="$(mktemp "${TMPDIR:-/tmp}/kipi-changed.XXXXXX")"
  RAW_CHANGED="$(mktemp "${TMPDIR:-/tmp}/kipi-changed-raw.XXXXXX")"
  # THE LIST IS VALIDATED, NOT JUST CAPTURED. Caught by this PR's own case 1: a
  # `gh` that answers something other than a path list (a stub, an auth prompt, an
  # error object) yielded a non-empty set that contained none of the review's
  # paths -- which reads as "every path is outside the diff" and exempts
  # EVERYTHING, turning the guard off while looking healthy. Silent-off is the one
  # failure this guard must not have, so a line that is not shaped like a repo
  # path voids the whole list back to unknown, and unknown means no exemption.
  if gh pr view "$PR" --repo "$REVIEW_SLUG" --json files \
       --jq '.files[].path' >"$RAW_CHANGED" 2>/dev/null \
     && [ -s "$RAW_CHANGED" ] \
     && ! grep -qE '^\s*$|[[:space:]{}"]|^/' "$RAW_CHANGED"; then
    cp "$RAW_CHANGED" "$CHANGED_FILES"
  else
    : >"$CHANGED_FILES"
  fi
  rm -f "$RAW_CHANGED"
fi
FOREIGN_TREE="$(analysed_tree_conflict "$REVIEW" "$HEAD_SHA" "$CHANGED_FILES")"
if [ -n "$FOREIGN_TREE" ]; then
  # NOTHING IS POSTED -- not the status, not the comment. The findings are of
  # another commit, so putting them on the PR would spend the author's next round
  # on line numbers that do not exist in their diff, which is what round 2 did.
  # The refusal is LOUD and names both shas: the operator has to be able to tell
  # "not reviewed yet" from "reviewed the wrong thing", and an absent status alone
  # cannot say which. Non-zero exit, so a caller cannot read this as a pass.
  echo "REFUSING: the review of PR #$PR read tree ${FOREIGN_TREE} but the status would name ${HEAD_SHA:0:8}." >&2
  # Says what was SEEN, not what it means. The earlier wording asserted "its
  # findings are about a different commit" as fact; a text scan cannot know that,
  # and on a false positive it sends the operator hunting the wrong thing
  # (PR #197 round 4, major 3).
  echo "  A command at ${FOREIGN_TREE} opened a path this review never opened at ${HEAD_SHA:0:8}, so its findings may describe another commit." >&2
  echo "  No commit status and no PR comment posted. Re-run the review; the output is kept at: $REVIEW" >&2
  exit 1
fi

# Single writer for verdict state. The worker's rework gate reads THIS record,
# never the review prose. Keyed by PR number, latest round wins; history stays
# in the timestamped .md files.
#
# head_sha is the commit this review actually examined, captured before the
# reviewer ran (ASK-216). Without it the record binds an approval to a PR
# NUMBER, and the worker reuses one PR across rounds, so any later push inherits
# the approval. The key is ALWAYS written -- empty when `gh` could not answer --
# because rework_gate reads empty as "unknown, fall back and say so", and a
# key that sometimes vanishes is a shape the reader would have to guess at.
#
# The record lands in $VERDICT_DIR, NOT next to the review. Those are the same
# directory only for a non-primary engine; for the gating engine the reviews live
# in $OUT_DIR/codex (its own round counter) while the record must land in $OUT_DIR
# where converge.sh and linear-worker.sh actually read it.
# DID A REVIEW ACTUALLY HAPPEN, PERSISTED (sp-2a832233, ASK-352). The record used
# to store only a PATH to the review, and the review files rotate, so every
# consumer downstream had to re-derive usability from a file it does not own --
# or, in practice, guess from the verdict.
#
# THE VERDICT DOES NOT ANSWER IT. Measured across all 79 records on 2026-08-03:
# 13 were unusable and they carry the whole range of verdicts. `APPROVE` on 11 of
# them (all merged); `REQUEST CHANGES` on #80 and #83; empty on #89. The
# REQUEST CHANGES pair is the expensive one: the reviewer's `stated` verdict was
# read out of the PROMPT'S OWN echoed grading rule, so a record that says an
# objection was raised is indistinguishable from one where nobody read the code.
# Both post `state: failure`, and a selector that sees only `failure` sends a
# never-reviewed PR to REWORK with no findings to work from.
#
# ASKED HERE, NOT REUSED FROM $REVIEW_UNUSABLE. All three dispatch paths now set
# that flag (the `ENGINE != codex` path joined them in the review of PR #319; it
# previously never evaluated usability at all, which is what let a truncated
# claude stream green the required gate once claude became primary). It is still
# asked again here rather than reused, because $REVIEW_UNUSABLE is the flag the
# VERDICT was computed from and this key is a claim about the FILE -- deriving one
# from the other would make the record unable to disagree with the gate, and that
# disagreement is exactly the signal this key exists to preserve.
#
# RECORD-ONLY, DELIBERATELY. This changes no gate. $VERDICT is computed above and
# is not touched here, so no PR's outcome moves on this commit; the consumer that
# acts on the key is the selector (review-redrive.py), which is a separate change
# with its own cap. Widening a gate as a side effect of adding a field is how a
# fleet-wide refusal ships unannounced.
if review_is_usable "$REVIEW"; then REVIEW_USABLE=1; else REVIEW_USABLE=0; fi

# WHICH MODEL ACTUALLY WROTE THIS REVIEW (sp-8379cd52). `engine` is the FLAG the
# run was invoked with, not the author. On the DEGRADED path codex never answered
# and Opus wrote the review, yet the record still said `"engine": "codex"` -- so
# the human-facing surfaces told the truth (the status description and the Linear
# comment both say DEGRADED out loud) while the MACHINE-READABLE record that
# converge.sh:36 and linear-worker.sh:76 gate on claimed a second lab reviewed
# code that second lab never saw. Measured 2026-08-02 on PR #66 and #67 during a
# codex out-of-credits outage: both records read `engine: codex`, both reviews
# were Opus. That is the sp-a72a9567 false-provenance shape aimed at the gating
# reader instead of the human one, which is the worse direction.
#
# DERIVED, NEVER BRANCHED. This reads existing state and adds nothing to the
# control flow above -- deliberately. The fallback trigger is the one path in this
# script where a wrong edit posts an unearned green, so the provenance fix is not
# allowed to touch it. $DEGRADED is set at exactly one place (the outage branch),
# so deriving from it cannot disagree with what actually ran.
# REPLAY ENDS HERE: one result record beside the review, nothing else written.
if [ "$REPLAY" = "1" ]; then
  python3 - "$REVIEW" "$REPLAY_OUT.json" "$PR" "$HEAD_SHA" "${REVIEW_BASE:-}" "$ROUND" "${VERDICT:-}" "$CLAUDE_MODEL" <<'PYREPLAY'
import json, re, sys
review, out, pr, head, base, rnd, verdict, model = sys.argv[1:9]
text = open(review, encoding="utf-8", errors="replace").read()
m = re.search(r"^FINDINGS:\s*$(.*?)^END FINDINGS\s*$", text, re.M | re.S)
rows = [l.strip() for l in (m.group(1) if m else "").splitlines() if l.strip() and "|" in l]
counts = {}
for r in rows:
    sev = r.split("|", 1)[0].strip().lower()
    counts[sev] = counts.get(sev, 0) + 1
json.dump({"pr": int(pr), "head_sha": head, "review_base": base or None, "round": int(rnd),
           "verdict": verdict or None, "model": model, "counts": counts, "findings": rows,
           "findings_block_found": bool(m)}, open(out, "w"), indent=2)
PYREPLAY
  echo "  replay: wrote $REVIEW and $REPLAY_OUT.json; no status, no record, no round spent"
  exit 0
fi
REVIEWED_BY="$CODEX_MODEL"
[ "$ENGINE" = "claude" ] && REVIEWED_BY="$CLAUDE_MODEL"
[ "$DEGRADED" = "1" ] && REVIEWED_BY="$CLAUDE_MODEL"
# The route-seat Claude arm on an --engine codex run wrote this, not the
# primary's own Codex login.
[ "${REVIEW_SEAT:-}" = "claude" ] && [ -z "$CHAIN_BY" ] && REVIEWED_BY="$CLAUDE_MODEL"
[ "${CLAUDE_LINK:-0}" = "1" ] && REVIEWED_BY="$CLAUDE_MODEL"
# A chain link that reviewed is named as itself (ASK-7393), never as the Claude seat.
[ -n "$CHAIN_BY" ] && REVIEWED_BY="$CHAIN_BY"
# `set -e` IS OFF IN THIS SCRIPT (line 64 is `set -uo pipefail`) and these two
# lines depend on that. Under `set -e` a false `[ ... ] && assign` is an AND-list
# whose final status is 1, which exits the shell -- so turning on -e here would
# abort every healthy codex review right before its record is written. If -e is
# ever added, these become if/fi first.
#
# IT SITS BELOW review_is_usable ON PURPOSE. test-review-degraded-provenance.sh
# extracts this block by awk range, anchored `^REVIEWED_BY="\$CODEX_MODEL"$` ..
# `^PY$`, and executes it in a bare subshell to drive the SHIPPED writer instead
# of a copy. Moving this above the `if review_is_usable` line pulls that function
# call into the extracted range, where it is undefined -- the writer would die,
# no record would be written, and the suite would report a break in the test
# rather than the defect. Keep the derivation adjacent to the python3 call.

# The record path comes from the ONE resolver (repo-slug-lib.sh), passed in as
# argv 16 rather than rebuilt in python -- a second place that knows the naming
# rule is a second writer, which is the defect class this repo keeps finding.
# Whether this reviewer could run the code, asked once, for the record and the round's row (ASK-7844).
SEAT_TOOLS="$(python3 "${SCRIPT_DIR:-.}/review-rounds.py" tools --by "$REVIEWED_BY" --review "$REVIEW" 2>/dev/null || true)"
KIPI_SEAT_TOOLS="$SEAT_TOOLS" KIPI_USABLE_ROUND="$((PRIOR_ROUNDS + 1))" python3 - "$PR" "$ISSUE" "$VERDICT" "$REVIEW" "$(TS)" "$STATED_VERDICT" "$DERIVED_VERDICT" "$ROUND" "$HEAD_SHA" "$VERDICT_DIR" "$ENGINE" "$INVOKER" "$REVIEW_USABLE" "$REVIEWED_BY" "$DEGRADED" "$(verdict_record_write_path "$VERDICT_DIR" "$REVIEW_SLUG" "$PR")" "${REVIEW_BASE:-}" <<'PY'
import json, os, sys
(pr, issue, verdict, review, ts, stated, derived, rnd, head_sha, verdict_dir,
 engine, invoker, usable, reviewed_by, degraded) = sys.argv[1:16]
out = sys.argv[16]
review_base = sys.argv[17] if len(sys.argv) > 17 else ""
record = {"pr": int(pr), "issue": issue, "verdict": verdict,
           "stated": stated, "derived": derived,
           "source": "findings" if derived else "prose",
           "engine": engine,
           # reviewed_by is the model that produced the prose; engine is the flag
           # the run was asked for. On the fallback those disagree, and that
           # disagreement IS the record of the outage.
           "reviewed_by": reviewed_by,
           "degraded": degraded == "1",
           "invoker": invoker,
           # A real boolean, not "1"/"0". A JSON string "0" is TRUTHY in every
           # consumer language here, so a truthiness read of the wrong shape
           # would call every phantom review usable -- the exact inversion this
           # key exists to prevent.
           "usable": usable == "1",
           "round": int(rnd), "review": review, "head_sha": head_sha,
           "ts": ts}
# Written ONLY on a delta round (ASK-3884): absent means this round read the
# whole PR, so every record a full review writes keeps its exact old shape.
# RECORD-ONLY, DELIBERATELY: no gate reads it. Founder rule 11 makes a delta
# approval on the head the same gate as a full one, so a reader that treated the
# two differently would be the bug. It is the audit trail of what this round
# covered, next to the status description that says the same out loud.
if review_base:
    record["review_base"] = review_base
# THE ROUND THE CAP COUNTS (ASK-5788, PR #913 round 1, finding 1). `round` is
# review_round(), every .md on disk + 1, blips included; the cap counts usable
# rounds only (PRIOR_ROUNDS). cap-ladder.py reads this one, so two blips never
# make a first real review "round 3".
if usable == "1" and os.environ.get("KIPI_USABLE_ROUND", "").isdigit():
    record["usable_round"] = int(os.environ["KIPI_USABLE_ROUND"])
if os.environ.get("KIPI_SEAT_TOOLS") in ("0", "1"):
    record["tools"] = os.environ["KIPI_SEAT_TOOLS"] == "1"
if os.environ.get("KIPI_SEATS_FAILED", "").strip():
    record["seats_failed"] = os.environ["KIPI_SEATS_FAILED"].strip().splitlines()
json.dump(record, open(out, "w"), indent=2)
PY

# THE WORK-KEYED ROUND ROW (ASK-6627). One row per usable round, keyed by issue id and head
# branch, so a successor PR for the same work inherits the count at the cap check above.
# It sits AFTER the `PY` line on purpose: test-review-degraded-provenance.sh extracts the
# record writer by awk range ending at that line and runs it in a bare subshell, where
# review-rounds.py and these variables do not exist. Only a usable round counts, the same
# predicate as the per-PR count. A failed append is said, never fatal: the per-PR count
# still stands.
# A usable round spends the ladder's one-shot raise, if one was in play (a no-op otherwise).
[ "$REVIEW_USABLE" = 1 ] && python3 "$SCRIPT_DIR/review-rounds.py" consume --dir "$ENGINE_DIR" --slug "$REVIEW_SLUG" --pr "$PR" 2>/dev/null
if [ "$REVIEW_USABLE" = 1 ] && [ -n "$WORK_BRANCH$WORK_ISSUE" ]; then
  python3 "$SCRIPT_DIR/review-rounds.py" record --dir "$ENGINE_DIR" --slug "$REVIEW_SLUG" --pr "$PR" \
    --issue "$WORK_ISSUE" --branch "$WORK_BRANCH" --head "${HEAD_SHA:-}" --review "$REVIEW" --tools "${SEAT_TOOLS:-}" \
    || echo "  WARN: could not record this round against its work (issue $WORK_ISSUE, branch $WORK_BRANCH)" >&2
fi

# Severity floor, minors half: APPROVE WITH NITS is a TERMINAL state -- the loop
# stops reworking -- so a minor found here gets no second pass. On REQUEST CHANGES
# the minors ride along in the review, which is the spec for the next rework pass.
#
# THE LEDGER IS NOT THEIR ROUTE, AND THIS BLOCK USED TO PRETEND IT WAS (ASK-1921,
# claude review of PR #392, finding 1). It called `prd_runner.py spillover add`
# with no --severity. That call defaults to `minor`, and `minor` sits in
# SPILLOVER_REFUSED_SEVERITIES: "a minor is fixed in this change or rejected with a
# reason; it is never queued" (founder 2026-09-12). So it returned 2 on every run,
# the captured count was 0 BY CONSTRUCTION rather than by outage, and the alarm
# built on that zero fired on every approved PR carrying a nit. Measured: the exact
# argument list above, against the real runner, rc=2 with that refusal on stderr.
#
# Two consequences, and both are removals.
#
# 1. THE CAPTURE CALL IS GONE, not re-severitied. Filing a review minor at `medium`
#    to clear the door launders the severity the reviewer chose. no-orphan-findings.md
#    already names the only two legal ends for a NEW minor -- fixed in this change,
#    or rejected with a reason -- and the ledger is neither of them.
# 2. THE PAGE IS GONE WITH IT. An alert on a 100-percent policy refusal is the
#    cry-wolf shape: nothing is down, there is nothing to act on, and it fires on
#    every approved PR with a nit. founder-notifications.md asks for a state change,
#    once, never per-event noise. The real loss on this path already has its own page
#    further down: a review that never REACHED the issue, where the findings are
#    genuinely unreadable by anyone.
#
# WHAT IS LEFT IS THE TRUE STATEMENT. Each minor is NAMED -- claim and location --
# so the run log carries the findings and not just a tally. They also reach two
# durable places without this block's help: the review comment on the PR, and the
# FINDINGS block the reviewer posts onto the Linear issue.
#
# WHAT THIS STILL DOES NOT FIX: nobody is ASSIGNED the fix-or-reject decision that
# no-orphan-findings.md requires. Routing that is a change with real Linear inflow
# and its own blast radius, so it is captured rather than bundled here: sp-74e671a4,
# filed as ASK-1940.
# A NONBLOCKING MAJOR IS NOT A MINOR, AND THE TWO ROUTE DIFFERENTLY (ASK-2422,
# round 1 finding 2). The block above released a major from the gate and then
# handed it to the minors path, which files nothing BY POLICY and said so in a
# sentence about minors. So the one severity no-orphan-findings.md requires to be
# captured -- medium and up -- was the one severity that reached nobody, under a
# log line calling it a minor. The severity the reviewer chose decides the route:
#   minor -> named here, not queued (policy: fixed in this change or rejected)
#   major -> since ASK-6966: rejected on the PR with a reason, NOT filed, unless its
#            claim starts [security] or [data-loss]; only those get a ledger row +
#            Linear capture ticket for Sana, at their real severity
if [ "$VERDICT" = "APPROVE WITH NITS" ] && [ -n "$ISSUE" ]; then
  MINOR_COUNT=0
  NB_MAJOR_COUNT=0
  NB_MAJOR_CAPTURED=0
  NB_MAJOR_REJECTED=0
  NB_REJECT_LINES=""
  # THE HEAD THE REVIEWER READ GOES ON THE ROW (ASK-6627, sp-81a728c5). Only when the runner that
  # will run this call knows the flag: $SKEL is the shared checkout and is updated apart from this
  # script, so an unknown flag would fail the capture and page. Absent flag = the old row.
  _SHA_ARGS=()
  while IFS= read -r _a; do [ -n "$_a" ] && _SHA_ARGS+=("$_a"); done < <(reviewed_sha_args "$SKEL" "$HEAD_SHA")
  # findings_row_parts, not `IFS='|' read`: a claim may contain a literal pipe,
  # and the positional read puts its tail in $loc (pr-verdict-lib.sh row shape).
  while IFS= read -r row; do
    [ -n "$row" ] || continue
    { read -r sev; read -r claim; read -r loc; } < <(findings_row_parts "$row")
    [ -n "$claim" ] || continue
    if [ "$sev" = "major" ]; then
      NB_MAJOR_COUNT=$((NB_MAJOR_COUNT+1))
      echo "  nonblocking major $NB_MAJOR_COUNT: $claim ($loc)" >&2
      # AN APPROVED-PAST MAJOR FILES NOTHING (ASK-6966, RULE-2026-12-13-SPILLCAP). This
      # call used to file every one: 468 ledger rows in the ASK-148 census, 377 voided,
      # about 60 tickets in one evening. A major the reviewer believes in blocks (it is
      # not marked nonblocking, or fix_in_pr_apply already turned it into REQUEST
      # CHANGES); one it approved past is REJECTED with that reason on the PR. The one
      # route left: an out-of-PR security or data-loss risk, which the prompt has the
      # reviewer tag by starting the claim with [security] or [data-loss].
      _c="${claim#"${claim%%[![:space:]]*}"}"
      case "$(printf '%s' "$_c" | tr '[:upper:]' '[:lower:]')" in
        "[security]"*|"[data-loss]"*) : ;;
        *)
          NB_MAJOR_REJECTED=$((NB_MAJOR_REJECTED+1))
          NB_REJECT_LINES="${NB_REJECT_LINES}- $claim ($loc)"$'\n'
          echo "    rejected, not filed (ASK-6966): the reviewer approved past it, so it is not a reason to hold this merge; it stays on PR #$PR" >&2
          continue ;;
      esac
      # --severity major is the WHOLE POINT of this call and the lesson of
      # ASK-1921: the severity-less version defaulted to `minor`, which the
      # runner refuses by policy, so it returned 2 every time and the capture
      # count was zero by construction. `major` is accepted, so this call can
      # actually succeed -- and its rc means something.
      #
      # NO DoR IS PASSED ON PURPOSE. prd_runner's own note: the DoR is written by
      # the agent that CONFIRMED the finding, and a later one guesses. This
      # reviewer did not author the finding, so it files the capture ticket and
      # leaves the DoR to `spillover needs-dor`, which is Sana's drain.
      #
      # cd "$SKEL" because discover_repo_root() reads the CWD, and the reviewer's
      # CWD is the REVIEWED repo, which need not have a .prd-os/ at all.
      #
      # BEHIND THE POST GUARD, unlike everything else in this block. This call
      # files a real Linear issue, and a dry run that mutates the ledger is the
      # defect sp-8424aa32 already names against this very file. A dry run says
      # what it WOULD file and files nothing.
      if [ "$POST" != "1" ]; then
        echo "    WOULD CAPTURE (dry run): spillover add --severity major -- $claim ($loc)" >&2
      elif CAP_OUT="$( (cd "$SKEL" && python3 "$SKEL/plugins/prd-os/scripts/prd_runner.py" \
            spillover add --source "$ISSUE" --severity major ${_SHA_ARGS[@]+"${_SHA_ARGS[@]}"} \
            --desc "PR #$PR review, nonblocking major: $claim ($loc)") 2>&1 )"; then
        NB_MAJOR_CAPTURED=$((NB_MAJOR_CAPTURED+1))
        echo "    captured: $CAP_OUT" >&2
      else
        # A FAILED capture IS a state change worth paging: a released major that
        # reached no ledger and no issue is exactly the orphan the rule forbids.
        # This is not the ASK-1921 cry-wolf shape -- that alarm fired on a 100%
        # policy refusal with nothing down. This one fires only on a real failure.
        echo "    UNCAPTURED major: $claim ($loc) -- rc nonzero${CAP_OUT:+: $CAP_OUT}" >&2
        bash "$NOTIFY" "reviewer: PR #$PR released a nonblocking major on $ISSUE and the spillover capture FAILED${CAP_OUT:+ ($CAP_OUT)}. The finding is on the PR only; nothing queued it." 2>/dev/null || true
      fi
    else
      MINOR_COUNT=$((MINOR_COUNT+1))
      echo "  $sev $MINOR_COUNT: $claim ($loc)" >&2
    fi
  done <<EOF
$(extract_followup_findings "$REVIEW")
EOF
  echo "  ${MINOR_TAG}review minors on a terminal verdict: $MINOR_COUNT"
  if [ "$NB_MAJOR_COUNT" -gt 0 ]; then
    echo "  ${MINOR_TAG}nonblocking majors on a terminal verdict: $NB_MAJOR_COUNT (captured: $NB_MAJOR_CAPTURED, rejected: $NB_MAJOR_REJECTED)"
  fi
  # The rejection and its reason go INTO the review file, after END FINDINGS, so the
  # PR comment (review_comment_body renders the tail) carries them. Same place
  # fix_in_pr_apply writes its note. A log line alone reaches nobody.
  # NB_NOT_FILED_LINE is a FIXED sentence with only a count in it, so it can go on a
  # public PR (review_public_body posts counts only, ASK-2893) and on the Linear post,
  # which carries just the findings block. Without it a public repo kept the reason
  # only in the local review file (PR #1134 round 1, minor 1).
  if [ "$NB_MAJOR_REJECTED" -gt 0 ]; then
    NB_NOT_FILED_LINE="Not filed (ASK-6966): $NB_MAJOR_REJECTED nonblocking major(s) rejected as reasons to hold this merge. The reviewer approved past each one, so no ticket is filed."
  fi
  if [ "$NB_MAJOR_REJECTED" -gt 0 ] && [ -f "$REVIEW" ]; then
    printf '\nNOT FILED (ASK-6966): %s nonblocking major(s), rejected as reasons to hold this merge.\nReason: the reviewer approved past each one; a major it believed in would have blocked\n(REQUEST CHANGES). No ticket is filed. This PR comment is the record.\n%s' \
      "$NB_MAJOR_REJECTED" "$NB_REJECT_LINES" >> "$REVIEW" \
      || echo "  WARN: could not append the NOT FILED note to $REVIEW" >&2
  fi
  if [ "$MINOR_COUNT" -gt 0 ]; then
    echo "  UNROUTED: the $MINOR_COUNT minor(s) above got a terminal APPROVE WITH NITS, so the rework loop stops here. The spillover ledger refuses a minor by policy -- it is fixed in this change or rejected with a reason (no-orphan-findings.md) -- so nothing files them. They are on PR #$PR and in the FINDINGS block on $ISSUE. Owner for the fix-or-reject routing: ASK-1940." >&2
  fi
fi

if [ "$POST" = "1" ]; then
  COMMENT_URL=""
  # POST THE RENDERED REVIEW, NEVER THE RAW FILE (sp-48688b24). `--body-file
  # "$REVIEW"` sent the codex agent's entire stdout. Measured on disk 2026-07-30,
  # four real rounds: 435,280 / 519,377 / 278,439 / 197,279 bytes. Three were
  # rejected; only the 197,279-byte round landed (as a 197,208-character comment
  # on PR #46). So the old failure was SIZE-DEPENDENT, not universal -- worth
  # stating because the first two write-ups of this defect, mine included, both
  # claimed it failed every time and were wrong.
  #
  # THE CAP IS DELIBERATELY CONSERVATIVE, NOT TUNED. The observed ceiling sits
  # somewhere between 197,279 and 278,439 bytes, while a reproduced rejection
  # reported `Body is too long (maximum is 65536 characters) (addComment)`. Those
  # two facts do not agree, so the limit is path-dependent and I do not know which
  # path a future gh version takes. 60,000 is under BOTH, which makes the comment
  # succeed regardless of which limit applies. Tuning it upward would trade a
  # guaranteed delivery for a longer transcript nobody reads.
  # EXPLICIT XXXXXX TEMPLATE, because `mktemp -t name` is not portable. BSD
  # mktemp (macOS) appends the random suffix itself; GNU mktemp (the Linux CI
  # runner) rejects a template with fewer than three X's. My first cut used the
  # BSD form, passed 14/14 locally, and turned `validate` red on the PR -- the
  # body file was never created, so --body-file got an empty path. Nothing on
  # this machine could have caught it; the runner is the other OS.
  # NEVER FALL BACK TO $REVIEW ITSELF (codex round 4, minor). My first fallback was
  # `|| REVIEW_BODY="$REVIEW"`, which then ran
  # `review_comment_body "$REVIEW" > "$REVIEW_BODY"` -- the same path as input and
  # output. The `>` truncates the review before the renderer reads it, so a mktemp
  # failure would DESTROY the only copy of a review that cost 8-13 minutes of codex
  # time, and post a self-copy of the wreckage. A degraded path may post something
  # worse; it may never eat the artifact.
  REVIEW_BODY="$(mktemp "${TMPDIR:-/tmp}/pr-review-comment.XXXXXX" 2>/dev/null)" || REVIEW_BODY=""
  # A PUBLIC REPO GETS COUNTS, NEVER THE REVIEW (ASK-2893). The rendered review
  # below replays the diff, and on public kipi-system that put 188 term-carrying
  # comments on public PRs; a scrub PR leaked the terms it was removing. Asked
  # HERE, at post time, not once at the top of the run: a review takes minutes,
  # and a stale PRIVATE is the one answer that leaks. repo_visibility fails
  # closed, so a lookup that errors posts the summary. The commit status below
  # is untouched either way: the gate must not depend on what the comment may say.
  REPO_VISIBILITY="$(repo_visibility "$REVIEW_SLUG")"
  # POST_FILE is what gh sends; REVIEW_BODY is only ever a file WE created. Keeping
  # them separate is what makes the degraded path safe: with no temp file we post
  # the raw review unchanged and write nothing, instead of redirecting into the
  # artifact we are trying to read.
  if [ "$REPO_VISIBILITY" != "PRIVATE" ]; then
    # Never the raw-review fallback here: with no temp file a public repo gets no
    # comment at all, and the status still lands.
    POST_FILE=""
    if [ -n "$REVIEW_BODY" ]; then
      review_public_body "$REVIEW" "$VERDICT" "$ENGINE" "$DEGRADED" \
        "$SCRIPT_DIR/client-name-guard.py" >"$REVIEW_BODY"
      [ -z "${NB_NOT_FILED_LINE:-}" ] || printf '\n%s\n' "$NB_NOT_FILED_LINE" >>"$REVIEW_BODY"
      POST_FILE="$REVIEW_BODY"
      echo "  public repo (${REVIEW_SLUG:-slug unresolved}): posting the verdict and finding counts only; the review stays at $REVIEW"
    else
      echo "  WARN: public repo and no temp file for the summary; posting NO comment (the raw review never goes on a public PR)" >&2
    fi
  elif [ -n "$REVIEW_BODY" ]; then
    review_comment_body "$REVIEW" "$VERDICT" "$ENGINE" "$DEGRADED" >"$REVIEW_BODY"
    # A PRIVATE REPO STILL GETS NO CLIENT OR DEAL TERM (ASK-7002). The review
    # replays the diff, and on 2026-12-12 a private PR comment carried a deal
    # slug from a docstring. Masked, not refused: the review is the work. A guard
    # that fails leaves the body as it was, the behaviour before this line.
    if _redacted="$(python3 -I "$SCRIPT_DIR/client-name-guard.py" --redact <"$REVIEW_BODY")"; then
      printf '%s\n' "$_redacted" >"$REVIEW_BODY"
    else
      echo "  WARN: client-name-guard --redact failed; the private PR comment is unmasked" >&2
    fi
    POST_FILE="$REVIEW_BODY"
  else
    POST_FILE="$REVIEW"
    echo "  WARN: could not create a temp file; posting the RAW review, which GitHub may reject on size" >&2
  fi
  # A count only: no path text goes onto a PR comment, public or private.
  if [ "$EXCLUDED_COUNT" -gt 0 ] && [ -n "$REVIEW_BODY" ] && [ "$POST_FILE" = "$REVIEW_BODY" ]; then
    printf '\n\nNote: %s case-data paths were left out of the diff this review read (names in the review log, not posted).\n' \
      "$EXCLUDED_COUNT" >> "$REVIEW_BODY"
  fi
  # Keep the reason. A bare "could not comment" sent the maintainer to guess
  # between a size rejection, an auth failure and a closed PR -- the same
  # discard-the-reason defect PR #46 fixed one call lower down.
  COMMENT_ERR="$(mktemp "${TMPDIR:-/tmp}/pr-review-comment-err.XXXXXX" 2>/dev/null)" || COMMENT_ERR=/dev/null
  if [ -z "$POST_FILE" ]; then
    COMMENT_URL=""
  elif COMMENT_URL="$(gh pr comment "$PR" $KIPI_GH_REPO_ARGS --body-file "$POST_FILE" 2>"$COMMENT_ERR")"; then
    echo "  posted to PR #$PR ($(wc -c <"$POST_FILE" | tr -d ' ') bytes rendered from $(wc -c <"$REVIEW" | tr -d ' '))"
  else
    COMMENT_URL=""
    echo "  WARN: could not comment on PR #$PR: $(tr '\n' ' ' <"$COMMENT_ERR" | cut -c1-300)" >&2
    echo "  WARN: the review is on disk at $REVIEW but NO human-readable copy reached the PR" >&2
  fi
  rm -f "$REVIEW_BODY" "$COMMENT_ERR"
  # No sha, no status. A status on a guessed commit is worse than none because
  # it looks authoritative -- the same reason ASK-216 captured the sha before
  # dispatch instead of looking it up afterwards.
  if [ -n "$HEAD_SHA" ]; then
    post_reviewer_status "$HEAD_SHA" "$VERDICT" "$COMMENT_URL"
  else
    echo "  no head sha for PR #$PR: posting NO commit status (a status on a guessed sha looks authoritative)"
  fi
  # THE LAST ROUND ENDED WITHOUT AN APPROVAL: that is the cap (ASK-5788).
  # cap-ladder.py reads it from the verdict record; this only wakes it now.
  case "$VERDICT" in "APPROVE"|"APPROVE WITH NITS") ;; *)
    [ "$REVIEW_USABLE" = "1" ] && [ $((PRIOR_ROUNDS + 1)) -ge "$MAX_ROUNDS" ] && kick_cap_ladder ;;
  esac
  if [ -n "$ISSUE" ]; then
    # THE REVIEWER'S HALF OF THE CONVERSATION (ASK-221, founder directive
    # 2026-07-29: Sana and codex talk to each other in the issue's comments).
    #
    # This used to post a one-line summary, which is a NOTIFICATION, not a turn in
    # a conversation: Sana had nothing to answer because the findings themselves
    # only ever landed on the PR. Carrying the actual findings block onto the issue
    # is what makes a reply possible, and the issue is the one surface both agents
    # can see (the worker reads PR comments; the founder reads Linear).
    #
    # Attributed to "$ENGINE-reviewer", never a bare "reviewer": the whole point of
    # the flip is that the checker is not Claude, so a thread that cannot tell you
    # WHICH engine spoke loses the only fact that matters. It also gives Sana a
    # string to filter on (`linear-sync.py comments --agent codex-reviewer`).
    # Through the ONE reader (sp-c0a9dac3). Its own sed range here was the third
    # copy of that extraction, so the Linear comment could carry a DIFFERENT set of
    # findings than the verdict was derived from -- Sana would be answering findings
    # that never set the gate, on a review whose gate came from findings she never saw.
    REVIEW_FINDINGS="$(findings_block "$REVIEW")"
    [ -n "$REVIEW_FINDINGS" ] || REVIEW_FINDINGS="(no findings block parsed from this review)"
    [ -z "${NB_NOT_FILED_LINE:-}" ] || REVIEW_FINDINGS="$REVIEW_FINDINGS"$'\n\n'"$NB_NOT_FILED_LINE"
    # Same mask as the private PR comment (ASK-7002): the findings quote the diff.
    if _redacted="$(printf '%s' "$REVIEW_FINDINGS" | python3 -I "$SCRIPT_DIR/client-name-guard.py" --redact)"; then
      REVIEW_FINDINGS="$_redacted"
    else
      echo "  WARN: client-name-guard --redact failed; the Linear findings are unmasked" >&2
    fi
    # `|| true` HERE WAS A SILENT DROP (codex round 2 of PR #34, minor;
    # sp-583dc1a0). Every other failure on this path says so out loud -- the PR
    # comment warns, and a failed commit status warns that NO gate moved -- but a
    # failed Linear post printed nothing, discarded the reason down /dev/null, and
    # the run still exited 0 and printed `done`. Linear is the ONE surface Sana
    # reads, so losing it silently means she never answers findings she was never
    # shown, and the loop looks healthy while the conversation never happens. Not
    # hypothetical: the round-2 run on 2026-07-30 lost its PR comment
    # (`WARN: could not comment on PR`) and only the loud branch revealed it.
    #
    # STILL EXIT 0, deliberately. The gate above is already correctly set from a
    # review that really ran; making the run fail here would make the worker log
    # `codex reviewer failed` for a review that succeeded, which trades a silent
    # drop for a false alarm. Loud plus a page is the fix, not a non-zero exit.
    SYNC_ERR="$(python3 "$SYNC" progress "$ISSUE" \
      "Review of PR #$PR complete ($ENGINE engine$([ "$DEGRADED" = "1" ] && printf ', DEGRADED: codex down, Opus fallback')). Verdict: ${VERDICT:-unstated}. Reviewer: Meta senior-staff persona, fresh eyes, every finding required to ship an executed reproducer.

Sana: reply to this comment on THIS issue. For each finding, either the file:line that already handles it, or what you changed. Findings below." \
      --agent "$ENGINE-reviewer" --evidence "$REVIEW_FINDINGS" 2>&1 >/dev/null)"
    if [ $? -eq 0 ]; then
      echo "  review posted to $ISSUE as $ENGINE-reviewer (findings included)"
    else
      echo "  WARN: could not post the review to $ISSUE as $ENGINE-reviewer. The gate is set from a review nobody on the issue can see, so Sana has no findings to answer. Reason: ${SYNC_ERR:-(no output)}" >&2
      # THE PAGE IS BEST-EFFORT AND SAYS SO (codex round 1 of PR #46, major 2).
      # slack-notify.sh no-ops silently when no webhook is configured -- that is
      # deliberate per founder-notifications.md, so callers never break -- which
      # means a zero exit here does NOT prove delivery. Claiming "paged" would be
      # the same overclaim this commit is removing one layer down. So: attempt it,
      # record what came back, and leave the stderr WARN above as the one record
      # that is always written.
      NOTIFY_OUT="$(bash "$NOTIFY" "reviewer: PR #$PR review did NOT reach $ISSUE ($ENGINE engine, verdict ${VERDICT:-unstated}). The gate moved but the findings are not on the issue, so the rework conversation cannot start." 2>&1)"
      NOTIFY_RC=$?
      if [ "$NOTIFY_RC" -ne 0 ]; then
        echo "  WARN: the page about that loss ALSO failed (rc=$NOTIFY_RC${NOTIFY_OUT:+: $NOTIFY_OUT}). This loss is recorded ONLY in this log." >&2
      else
        echo "  page attempted for the lost review (delivery not confirmable: the notifier no-ops silently when unconfigured)" >&2
      fi
    fi
  fi
fi

echo "$(TS) done$DRY_NOTE"
exit 0
