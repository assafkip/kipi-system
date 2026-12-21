#!/usr/bin/env bash
# WHY A RUN ENDED WITH NO PR, IN ONE CLOSED VOCABULARY (ASK-7748).
#
# On 2026-12-21, 15 of 50 worker runs ended with
#   converge[ASK-n] STOP exit-7: no PR on sana/ask-n after round 1 (worker rc=0)
# and nothing else. The line named no cause, so the same tickets stopped the same
# way twice (ASK-7489, 7604, 7614) and the ticket it filed told Sana nothing she
# could act on. The worker knew the cause each time; it just never wrote it where
# converge reads. Sourced by linear-worker.sh (the writer, through the ledger's
# `why`) and converge.sh (the reader), so the two cannot disagree on a class.
#
# THE VOCABULARY IS CLOSED ON PURPOSE. The reason reaches a Linear ticket through
# slack-notify.sh, and agent output can be steered by an issue body (ASK-3980). So
# a reason is a fixed phrase plus, at most, lefthook check names and an exit code,
# each cut to a safe charset. The whole output stays in the worker log.

# refusing_checks <commit-output> -> the lefthook checks that refused, comma-joined
# lefthook ends a refused commit with one summary line per failed check:
#   🥊 pytest: Tests red. The owning tests are the floor ... (0.59 seconds)
#   🥊 linear-identity: Linear writes would be recorded as the founder ... (0.12 seconds)
# Its banner `│ 🥊 lefthook v2.1.6  hook: pre-commit │` starts with a box rule,
# so the anchor at column 0 leaves it out. Empty when no lefthook summary exists
# (a plain git hook); the caller then names the hook generically.
refusing_checks() {
  printf '%s\n' "${1:-}" \
    | sed -n 's/^🥊 \([A-Za-z0-9_.-]\{1,40\}\)[: (].*/\1/p' \
    | sort -u | paste -sd, - 2>/dev/null
}

# commit_refused_why <commit-output> -> the ledger reason for a refused commit
commit_refused_why() {
  local checks
  checks="$(refusing_checks "${1:-}")"
  if [ -n "$checks" ]; then
    printf 'commit refused by %s' "$checks"
  else
    printf 'commit refused by a pre-commit hook (no lefthook summary)'
  fi
}

# no_pr_route <why> -> "<class>\t<route>": what acts on this reason, and who.
# Every class names its consumer (no-idle-escalate-to-sana.md: there is no
# "someone"). A reason this table does not know is `unrecorded`, and that is the
# defect: the line says so instead of reading like a known stop.
no_pr_route() {
  case "${1:-}" in
    "refused by the worker:"*)
      printf 'refused-spec\tthe worker refused the spec; the ticket is held at its refusal label and linear-dor-drafter.py re-scopes needs-scope tickets' ;;
    *"commit refused by"*)
      printf 'commit-refused\tthe commit hook refused the runner edits; they wait in the tree, the next attempt reruns on them, and slack-notify files one Sana ticket per refusing check (fix the runner or the check)' ;;
    "claude run failed rc="*)
      printf 'run-failed\tthe runner exited non-zero before a PR; cap-ladder.py takes the ticket after 3 attempts, and a route-wide failure belongs in env-failure-lib.sh so it holds instead of charging' ;;
    *"opened no PR"*)
      printf 'no-diff\tthe run left no edits and no sentinel (already-done or needs-scope); cap-ladder.py rescopes the ticket after 3 attempts' ;;
    *)
      printf 'unrecorded\tthe worker recorded no reason for this stop; that is a worker defect, filed to Sana by slack-notify' ;;
  esac
}
