#!/bin/bash
# kipi-job-pinned.sh -- run one launchd job from ITS OWN checkout, advanced to origin/main (ASK-3966).
#
# Usage (written by install-plist.sh, never by hand):
#   /bin/bash <pinned>/q-system/.q-system/scripts/kipi-job-pinned.sh <job argv...>
# where <pinned> is <HOME>/.local/state/kipi/jobs/<label>/<repo ident>, a worktree of the
# skeleton that install-plist.sh created detached at origin/main and LOCKED.
#
# WHY. Founder, 2026-11-08: "ensure everyitng runs on separate work trees so things done
# conflict". 14 com.kipi.* jobs ran their code from the shared checkout
# ~/projects/kipi-system, where a human works and the orchestrator fast-forwards. A
# fast-forward could land in the middle of a job's run, and the job ran whatever the
# human had half-edited. kipi-dispatch-pinned.sh (ASK-812) fixed this for dispatch alone
# on 2026-08-06 after a 22.5-hour outage; this is the same move for every other job.
#
# ONE CHECKOUT PER JOB, NOT ONE FOR ALL. A shared job checkout would bring the race
# back: job A advancing it while job B runs. Each job advances only its own tree, at
# the start of its own run, and nothing else ever moves it.
#
# IT REFUSES, NEVER FORCES (the rule kipi-dispatch-pinned.sh carries). The advance is
# `checkout --detach origin/main`, attempted only on a tree with no tracked change, and
# never `reset --hard`, `-f` or `clean`. On a refusal the job still runs, on the head it
# has: a consistent old version beats no run, and the refusal is logged and filed once a
# day. A tree that is dirty is a bug in the job (it writes inside its checkout) and the
# filed ticket names it.
#
# THE WHOLE BODY IS ONE { } BLOCK, AND THAT IS LOAD-BEARING. This file lives inside the
# tree it advances, so the checkout below can rewrite it while it runs. bash reads a
# script as it executes it, so an edit landing mid-run would make it execute a mix of
# two versions. bash parses a compound command whole before running any of it, and the
# `exit` inside the block means nothing after it is ever read.
{
set -uo pipefail
TREE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
LABEL="$(basename "$(dirname "$TREE")")"
LOG="${KIPI_JOB_PIN_LOG:-$HOME/.config/kipi/job-pinned.log}"
NOTIFY="${KIPI_NOTIFY:-$TREE/q-system/.q-system/scripts/slack-notify.sh}"
PAGE_TTL="${KIPI_JOB_PIN_PAGE_TTL:-86400}"

REFUSE_STREAK="${KIPI_JOB_PIN_REFUSE_STREAK:-2}"

say() { printf '%s %s: %s\n' "$(date -u +%FT%TZ)" "$LABEL" "$*" >>"$LOG" 2>/dev/null || true; }

# A log line and a page carry ONE bounded line of git's own output: a tree with 200 dirty
# paths must not render a 200-line Linear ticket (ASK-7133).
oneline() { printf '%s' "$1" | tr '\n\t' '; ' | cut -c1-400; }

# Once a day per label, and only a delivered alert burns the window: the two rules
# kipi-dispatch-pinned.sh learned in PR #122 rounds 2 and 3. slack-notify.sh files a
# Linear ticket for Sana and pages nobody.
page_once() {
  local mark now last
  mark="$(dirname "$LOG")/job-pinned-paged-$LABEL"
  now="$(date -u +%s)"
  last="$(cat "$mark" 2>/dev/null || echo 0)"
  case "$last" in ''|*[!0-9]*) last=0 ;; esac
  [ $((now - last)) -lt "$PAGE_TTL" ] && return 0
  [ -f "$NOTIFY" ] || return 0
  if bash "$NOTIFY" "$1" >/dev/null 2>&1; then
    printf '%s' "$now" > "$mark" 2>/dev/null || true
  fi
}

if [ $# -eq 0 ]; then
  say "no job command given; nothing to run"
  exit 2
fi

# A worktree shares the skeleton's object store, so this fetch also updates origin/main
# for every other worktree. Offline is not fatal: the job runs on the head it has.
git -C "$TREE" fetch --quiet origin main 2>/dev/null || say "fetch failed; running the head this checkout has"

before="$(git -C "$TREE" rev-parse --short HEAD 2>/dev/null || echo '?')"
# THREE CAUSES, NOT ONE SENTENCE (ASK-7133). This used to report every non-advance as
# "dirty or diverged" and tell the ticket to run `git status` later. Measured 2026-12-16:
# com.kipi.checkout-follow refused ONCE in 35 runs and the next 5-minute tick advanced
# the tree, so the tree was clean again long before anyone read the ticket and the ticket
# carried no evidence of which cause fired. Each cause now names itself and carries what
# was measured at the time.
# ANY TRACKED CHANGE REFUSES, NOT ONLY ONE THAT CONFLICTS (PR #632 review, minor).
# `git checkout` itself refuses only when the modified file also changes upstream;
# a file the job rewrote that origin/main does not touch would ride along silently,
# forever. A job must not write inside its checkout, so any tracked change is the
# finding. Untracked files are left out: a job's own caches (__pycache__) are
# ignored, and a stray untracked file cannot change what the tracked code does.
refusal=''
dirty=''
if ! dirty="$(git -C "$TREE" status --porcelain --untracked-files=no 2>&1)"; then
  # Was `2>/dev/null` with no return-code check, so a status that FAILED read as a clean
  # tree and the advance was attempted on a tree nothing had graded (ASK-7133).
  refusal="status-failed: git status could not grade this checkout, so dirt was never ruled out: $(oneline "$dirty")"
elif [ -n "$dirty" ]; then
  refusal="dirty: something writes inside this checkout; tracked changes: $(oneline "$dirty")"
elif ! err="$(git -C "$TREE" checkout --detach --quiet origin/main 2>&1)"; then
  # Nothing tracked changed here, so no job wrote in this tree: a held lock, a ref that
  # does not resolve, or the disk. Saying "a job must not write inside its checkout" here
  # sent Sana hunting for a write that never happened.
  refusal="checkout-refused: the tree is clean, so nothing in this job wrote here; git said: $(oneline "$err")"
fi

STREAK_F="$(dirname "$LOG")/job-pinned-refused-$LABEL"
if [ -z "$refusal" ]; then
  after="$(git -C "$TREE" rev-parse --short HEAD 2>/dev/null || echo '?')"
  [ "$before" = "$after" ] || say "advanced $before -> $after"
  rm -f "$(dirname "$LOG")/job-pinned-paged-$LABEL" "$STREAK_F" 2>/dev/null || true
else
  say "could not advance $TREE to origin/main; running $before. $refusal"
  # LOUD IN THE JOB'S OWN LOG TOO (ASK-7133). launchd points StandardErrorPath at the
  # job's own err log; before this, a refusal lived only in job-pinned.log, so the log a
  # reader opens first said nothing about the job running old code.
  printf '%s %s: could not advance to origin/main; running old code %s. %s\n' \
    "$(date -u +%FT%TZ)" "$LABEL" "$before" "$refusal" >&2
  # A PAGE ONLY ONCE IT PERSISTS. One refusal that the next tick clears has nothing for
  # its consumer to do (ticket-needs-consumer.md), and that is exactly the ticket this
  # change comes from. Dirt does not clear itself, so a real finding costs one interval.
  streak="$(cat "$STREAK_F" 2>/dev/null || echo 0)"
  case "$streak" in ''|*[!0-9]*) streak=0 ;; esac
  streak=$((streak + 1))
  printf '%s' "$streak" > "$STREAK_F" 2>/dev/null || true
  if [ "$streak" -ge "$REFUSE_STREAK" ]; then
    page_once "kipi job $LABEL: its pinned checkout $TREE could not advance to origin/main on $streak consecutive runs, so it is running old code ($before). $refusal"
  fi
fi

# THE REGISTRY IS READ FROM THE PRIMARY CHECKOUT, THE CODE IS NOT (ASK-7062). The primary's
# instance-registry.json holds machine-local rows that the public origin must never carry
# (ASK-7012 redacted them). A pinned job reading its own tree's copy skipped an active
# instance and left its tickets unowned with exit 0 (PR #654 review, major), which is why
# five registry readers stayed on the shared checkout. A template opts in with
# KIPI_JOB_READS_PRIMARY=1. The primary is resolved here from git-common-dir, never
# rendered into the plist: a render that names the shared checkout is what
# test-job-checkouts.py refuses. KIPI_SKELETON is new-setup-check.py's seam: it grades the
# copy sessions load, not this tree. An explicit value in the environment wins.
if [ "${KIPI_JOB_READS_PRIMARY:-}" = 1 ]; then
  primary="$(git -C "$TREE" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
  primary="${primary%/.git}"
  if [ -n "$primary" ] && [ -f "$primary/instance-registry.json" ]; then
    export KIPI_INSTANCE_REGISTRY="${KIPI_INSTANCE_REGISTRY:-$primary/instance-registry.json}"
    export KIPI_SKELETON="${KIPI_SKELETON:-$primary}"
  else
    say "no instance-registry.json in the primary checkout (${primary:-unresolved}); reading this tree's copy, which lacks machine-local rows"
  fi
fi

# EVERY gh UNDER A JOB GOES THROUGH gh_read.py (ASK-7444), as under a dispatcher tick, so a job GitHub
# never started is no red check that costs an approved PR a rung. Set inside the job's own command:
# a login shell runs the profile, and that puts Homebrew's gh first again. Not by CAP_LADDER_GH: with
# that set, cap-ladder.py takes the gh for a test's stand-in and arms no PR (PR #1648 round 1).
if [ -x "$TREE/q-system/.q-system/scripts/ghbin/gh" ] && [ "${2:-}" = "-lc" ] && [ $# -ge 3 ]; then
  export CAP_LADDER_GH=gh KIPI_GHBIN="$TREE/q-system/.q-system/scripts/ghbin"
  set -- "$1" "$2" 'command -v gh >/dev/null 2>&1 && PATH="$KIPI_GHBIN:$PATH"; '"$3" "${@:4}"
fi

cd "$TREE" || { say "cannot cd into $TREE"; exit 1; }
# -e is deliberately off in this block: a failed fetch or a refused advance must
# still run the job, on the head it has. exec does not return; if it cannot start the
# program, a non-interactive bash exits 126 or 127 here. The exit below only makes it
# certain that nothing after this block is ever read from a file the advance rewrote.
exec "$@"
exit $?
}
