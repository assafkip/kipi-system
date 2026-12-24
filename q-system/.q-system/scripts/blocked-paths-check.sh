#!/usr/bin/env bash
# blocked-paths-check.sh -- refuse .env, keys, *.jsonl and AI-tooling caches in a change.
#
# Usage:
#   blocked-paths-check.sh --staged          the index (lefthook pre-commit)
#   blocked-paths-check.sh --range <base>    <base>...HEAD, from the merge base (CI)
#
# Exit 0 clean, 1 blocked paths found, 2 usage or git error.
#
# WHY ONE SCRIPT (ASK-6259). The pattern lived only inline in lefthook.yml, so a
# clone whose pre-commit hook was empty ran nothing: kipi-system's hook was a 0-byte
# file from 2026-09-30 to 2026-12-02 (shared by every worktree), and two .jsonl
# fixtures landed past the repo's own gate. lefthook and CI (verify.yml) now call
# this one copy, so they cannot drift and a missing hook no longer opens the door.
#
# What is blocked: .env, .envrc, .env.local, .env.<env>, *.pem/*.key (incl. rotations
# like key.pem.old), *.jsonl, .claude/{plans,sessions,skills,MEMORY}/, __pycache__/.
# .env.example / .env.sample / .env.template are allowed. Gitleaks is the deeper net.
# --diff-filter=ACMRT: adds, copies, modifies, renames, type-changes only. Deletions
# pass, so a cleanup commit that removes an accidentally-tracked .env is never blocked.
#
# THE .jsonl EXCEPTIONS, by exact path or exact writer-given name:
#   .prd-os/receipts.jsonl  the closure-evidence ledger. test-updater-issue-sequence.py
#     audits it against real commit ancestry, so untracked it could never pass in a
#     fresh clone. Structural ids and ISO timestamps only, safe for a public repo.
#   .prd-os/receipts.d/<UTC us>Z-receipt-<16 hex>.jsonl  the ledger's fragments
#     (ASK-3829): GitHub ignores merge=union, so each close writes one fragment.
#   .prd-os/gates.d/<UTC us>Z-gate-<16 hex>.jsonl  gate fragments (ASK-6961), tracked
#     so a worktree's gate reaches main only through its merged PR.
# The receipts-ledger hook checks the fragments' content.
#
# THE ONE SKILL EXCEPTION, by exact path: .claude/skills/verify/SKILL.md (ASK-7958). Each
# repo owns its verify skill, and a cloud session loads skills only from this folder. The
# folder rule is RULE-2026-12-23-VERIFYHOME in .claude/rules/folder-structure.md.
set -euo pipefail

BLOCKED_RE='(^|/)(\.env$|\.envrc$|\.env\.local$|\.env\.(production|staging|development|test)($|\..+)|.*\.pem(\..*)?$|.*\.key(\..*)?$|.*\.jsonl$|\.claude/(plans|sessions|skills|MEMORY)/|__pycache__/)'

usage() {
  echo "usage: blocked-paths-check.sh --staged | --range <base>" >&2
  exit 2
}

changed_paths() {
  case "${1:-}" in
    --staged) git diff --cached --name-only --diff-filter=ACMRT ;;
    --range)
      [ -n "${2:-}" ] || usage
      git rev-parse --verify -q "${2}^{commit}" >/dev/null \
        || { echo "blocked-paths-check: base '${2}' is not a commit" >&2; exit 2; }
      git diff --name-only --diff-filter=ACMRT "${2}...HEAD" ;;
    *) usage ;;
  esac
}

paths="$(changed_paths "$@")" || exit 2
blocked="$(printf '%s\n' "$paths" | grep -E "$BLOCKED_RE" \
  | grep -vxF '.prd-os/receipts.jsonl' \
  | grep -vxF '.claude/skills/verify/SKILL.md' \
  | grep -vE '^\.prd-os/receipts\.d/[0-9]{8}T[0-9]{12}Z-receipt-[0-9a-f]{16}\.jsonl$' \
  | grep -vE '^\.prd-os/gates\.d/[0-9]{8}T[0-9]{12}Z-gate-[0-9a-f]{16}\.jsonl$' || true)"

if [ -n "$blocked" ]; then
  echo "BLOCK: these paths should not be committed:"
  echo "$blocked"
  echo "Rename .env.example/.env.sample/.env.template if you meant to commit an example file."
  exit 1
fi
exit 0
