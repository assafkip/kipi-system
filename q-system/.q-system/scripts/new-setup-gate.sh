#!/usr/bin/env bash
# new-setup-gate.sh <surface> <path> -- refuse ticket work in a repo on the old setup (ASK-6893).
#
# WHY ONE FILE. Founder 2026-12-11: "Putting it in a memory note is a waste of
# time. Find a way to make sure this actually happens." Four surfaces refuse:
# the Agent hook, the worker pick, pr-review-agent.sh and verify.sh. Each calls
# this, so the decision and its single bypass live in one place.
#
# Exit 0 = go. Exit 2 = refused: the FAILing pieces are printed, and the one
# bypass, the founder's kipi-approve for THIS surface and repo, is named.
# A path in no fleet repo is not checked (new-setup-check.py says so, exit 0).
# A missing check script refuses: a gate that silently opens is not a gate.
set -uo pipefail
surface="${1:?usage: new-setup-gate.sh <surface> <path>}"
path="${2:?usage: new-setup-gate.sh <surface> <path>}"
# CI runners have no Claude install and no skeleton checkout; the setup is a
# property of a dev box that starts ticket work (PR #1098 review, major 1).
if [ -n "${CI:-}${GITHUB_ACTIONS:-}" ]; then exit 0; fi
here="$(cd "$(dirname "$0")" && pwd)"
check="$here/new-setup-check.py"
[ -f "$check" ] || { echo "new-setup-gate: $check missing; refusing $surface" >&2; exit 2; }
# --refresh: a patch-only plugin lag is brought up once before grading, so a merged
# patch bump no longer stops every agent and reviewer until a manual update (ASK-7010).
out="$(python3 "$check" --repo "$path" --refresh 2>&1)"; rc=$?
note="$(printf '%s\n' "$out" | grep -E '^plugin refresh' | head -1)"
if [ "$rc" = 0 ]; then
  [ -n "$note" ] && echo "new-setup-gate: $note" >&2
  exit 0
fi
# Exit 2 is the check failing to run (no registry, bad JSON), not a repo on the old
# setup: say the real cause, and offer no bypass that cannot apply (PR #1099 review).
if [ "$rc" != 1 ]; then
  { echo "REFUSED ($surface): new-setup-check.py could not run (exit $rc), so the setup is unknown (ASK-6893)."
    printf '%s\n' "$out" | tail -5; } >&2
  exit 2
fi
# The one bypass: a signed, single-use, command-scoped token the founder mints.
bypass="new-setup-bypass $surface"
tok="${KIPI_CAPABILITY_TOKEN:-$HOME/.claude/bin/capability-token.sh}"
repo="$(printf '%s\n' "$out" | sed -n 's/^FAIL [^(]*(\(.*\))$/\1/p' | head -1)"
if [ -x "$tok" ] && [ -n "$repo" ] && "$tok" check "$bypass" "$repo" >/dev/null 2>&1; then
  echo "new-setup-gate: $surface allowed once by kipi-approve in $repo" >&2
  exit 0
fi
{
  echo "REFUSED ($surface): this repo is not on the new setup (ASK-6893). No ticket work on the old setup."
  printf '%s\n' "$out" | grep -E '^(FAIL|  FAIL|  fix: )'
  [ -n "$note" ] && echo "$note"
  echo "Fix: bring the repo onto the new setup (kipi update for the repo files; each 'fix:' line above for a plugin, in the scope that loads)."
  if [ -x "$tok" ] && [ -n "$repo" ]; then
    echo "Founder-only bypass for one run: kipi-approve $("$tok" hash "$bypass" "$repo")"
  fi
} >&2
exit 2
