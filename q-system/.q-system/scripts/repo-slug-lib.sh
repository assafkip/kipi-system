#!/usr/bin/env bash
# THE ONE PLACE a GitHub owner/repo slug is derived, and the one place a review
# artifact path is built (ASK-738).
#
# WHY THIS FILE EXISTS
# --------------------
# `gh` resolves its repository from the PROCESS WORKING DIRECTORY and ignores
# every path variable this fleet carries. Measured 2026-08-13:
#
#   cwd = kipi-system checkout, TARGET_REPO=<other>  ->  assafkip/kipi-system
#   cwd = <other>                                    ->  assafkip/<other>
#
# kipi-dispatch.sh:205 does `cd "$REPO"` and never leaves, so an unqualified `gh`
# anywhere in the dispatched chain answers about the HOME repo while `git -C`
# does the work in the target. Three call sites did exactly that, and the worst
# of them (pr-review-agent.sh) would review the wrong repository's code and post
# a verdict and a commit status on it.
#
# The fix is `-R <owner>/<repo>` on every call. The reason it lives in a lib
# rather than at each call site: sp-421fa27d already records ONE duplicated
# derivation in this codebase (project-name, split between linear-worker.sh and
# spillover-promote.py). A second copy of a rule about which repository an
# unattended self-merging agent may act on is not a style problem. Every caller
# reads the answer from here.
#
# ORDER OF AUTHORITY, and why it is this order:
#   1. the registry row's dispatch.expected_remote -- the PIN. repo-preflight.sh
#      already refuses to enter any repo whose row does not carry it, so for
#      every cross-repo target this is always the answer. Deriving from the pin
#      rather than from the repo's own origin means a re-pointed or spoofed local
#      origin cannot aim an agent at a repository the registry never named.
#   2. the repo's own configured origin -- the FALLBACK, and it exists for
#      exactly one case: the dispatcher's OWN checkout, which fleet_candidates
#      emits with an empty expected_remote and which carries no registry row.
#      Refusing there would break the only repo this loop runs in today.
#      It is still derived from the TARGET PATH, never from cwd, so it does not
#      reintroduce the defect.
#
# `git config --get remote.origin.url`, NOT `git remote get-url origin`:
# get-url APPLIES url.<base>.insteadOf rewriting, so on a box that rewrites
# github.com to a mirror it returns the mirror path and no slug forms. Measured
# in this repo's own test fixture, which uses insteadOf for local transport.

# slug_from_remote <remote-url> -> owner/repo, or empty
# Handles the two forms git remotes actually take here. Empty output means "no
# slug", and every caller must treat that as "do not scope", never as a default.
slug_from_remote() {
  local u="${1:-}" s=""
  case "$u" in
    git@*:*)            s="${u#*:}" ;;
    ssh://*|https://*|http://*)
                        s="${u#*://}"; s="${s#*@}"; s="${s#*/}" ;;
    *)                  s="" ;;
  esac
  s="${s%.git}"
  s="${s%/}"
  # An owner/repo has exactly one slash. Anything else is a path or a malformed
  # URL, and guessing at it is how a query lands on the wrong repository.
  case "$s" in
    */*/*) s="" ;;
    */*)   : ;;
    *)     s="" ;;
  esac
  printf '%s' "$s"
}

# _registry_remote_for <repo-path> <registry-path> -> the pinned expected_remote
# Quoted heredoc + argv, never `python3 -c "..."` inside $( ): the inline form
# broke bash parsing at RUNTIME ONLY elsewhere in this tree (repo-preflight.sh
# carries the same scar), and a path with an apostrophe in it is enough to do it.
_registry_remote_for() {
  [ -f "${2:-}" ] || return 0
  python3 - "$1" "$2" <<'PY' 2>/dev/null
import json, os, sys
want = os.path.realpath(sys.argv[1])
try:
    data = json.load(open(sys.argv[2]))
except Exception:
    raise SystemExit(0)          # unreadable registry means "no pin", never a guess
entries = data.get("instances", data) if isinstance(data, dict) else data
for e in entries if isinstance(entries, list) else []:
    if not isinstance(e, dict):
        continue
    p = e.get("path")
    if not p:
        continue
    try:
        if os.path.realpath(p) != want:
            continue
    except Exception:
        continue
    d = e.get("dispatch")
    if isinstance(d, dict) and d.get("expected_remote"):
        print(d["expected_remote"])
    break
PY
}

# slug_for_repo <repo-path> [registry-path] -> owner/repo, or empty
slug_for_repo() {
  local repo="${1:-}" reg="${2:-${KIPI_SLUG_REGISTRY:-}}" remote="" slug=""
  [ -n "$repo" ] || return 0
  [ -d "$repo" ] || return 0
  remote="$(_registry_remote_for "$repo" "$reg")"
  # The private overlay pins client remotes outside this public repo (ASK-3526,
  # see KIPI_DISPATCH_TARGETS in kipi-dispatch.sh). Still a PIN, still ahead of
  # the origin fallback. Unset means no overlay, which keeps tests hermetic.
  [ -n "$remote" ] || remote="$(_registry_remote_for "$repo" "${KIPI_DISPATCH_TARGETS:-}")"
  slug="$(slug_from_remote "$remote")"
  # FALL BACK ON A PIN THAT YIELDS NO SLUG, not merely on an absent pin. A row
  # whose expected_remote is malformed -- or a registry read that returned
  # something that is not a remote at all -- would otherwise leave the slug empty,
  # and an empty slug means every gh call silently reverts to cwd binding. That
  # is the exact defect this lib exists to close, reappearing as a quiet
  # degradation instead of a loud one. Caught by this repo's own worker
  # reproducer, where a stubbed python3 made the registry read return JSON.
  if [ -z "$slug" ]; then
    remote="$(git -C "$repo" config --get remote.origin.url 2>/dev/null)"
    slug="$(slug_from_remote "$remote")"
  fi
  printf '%s' "$slug"
}

# gh_repo_args <slug> -> the argv fragment to splice into a gh call
#
# UNQUOTED WORD-SPLITTING IS THE POINT and it is why this returns a string rather
# than an array: bash 3.2 (what /bin/bash is on macOS) treats an EMPTY array's
# "${a[@]}" as unbound under `set -u`, so an array-based helper dies on exactly
# the no-slug path. Callers splice $(gh_repo_args "$SLUG") unquoted. A slug is
# [-.\w]+/[-.\w]+ by construction above, so it can never contain whitespace or a
# glob character.
gh_repo_args() {
  [ -n "${1:-}" ] || return 0
  printf -- '-R %s' "$1"
}

# --- artifact keying --------------------------------------------------------
# Review artifacts used to be keyed `pr-<number>` in ONE shared state dir, so
# PR #42 in kipi-system and PR #42 in a client repo were the same three paths:
# the verdict record the gates read, the review prose the round counter globs,
# and the detached worktree the reviewer reads files from. The second review
# overwrote the first, and a gate could read an APPROVE earned by a different
# repository's code.
#
# `/` -> `__` because these are path SEGMENTS. Keeping the slash would make the
# owner a directory level, which silently changes what every `find` and glob in
# the suite matches.

# artifact_key <slug> <pr> -> the basename stem for this repo's PR
artifact_key() {
  local slug="${1:-}" pr="${2:-}"
  if [ -z "$slug" ]; then
    printf 'pr-%s' "$pr"          # no slug: legacy shape, and it is the home repo
    return 0
  fi
  printf '%s__pr-%s' "$(printf '%s' "$slug" | tr '/' '_' | tr -c 'A-Za-z0-9._-' '_')" "$pr"
}

# verdict_record_path <dir> <slug> <pr> -> the path to READ
#
# WRITES ALWAYS USE THE REPO-KEYED PATH (verdict_record_write_path). Reads fall
# back to the legacy `pr-<N>.verdict.json` when the repo-keyed file does not
# exist, for one bounded reason: ~90 records under ~/.config/kipi/pr-reviews/
# predate this change and all belong to the home repo. Dropping them would make
# every open PR look unreviewed and trigger a re-review round on each. The
# fallback is read-only and lives HERE, in the single resolver, so there is still
# exactly one writer and one reader of this path shape.
#
# THE FALLBACK IS THE HOME REPO'S ONLY (ASK-5298). The premise above ("all belong
# to the home repo") was stated and never checked: on 2026-11-15 a product instance repo
# PR #31 had no keyed record, fell through to the legacy pr-31.verdict.json
# (kipi-system's PR #31, ASK-189), and the worker reported that verdict against
# ASK-4901. Only the head-sha guard, built for a different failure, kept it from
# counting. No writer creates legacy files any more, so their owner is a fixed
# fact: KIPI_LEGACY_VERDICT_SLUG, default assafkip/kipi-system. Scope it too tight
# and the home repo's ~90 records vanish, every open PR reads unreviewed and
# reviewer-floor turns them red at once; test-verdict-legacy-scope.sh pins both.
# legacy_owner_is <slug> -> 0 when the unkeyed legacy files (records AND review
# prose) are this repo's. The one test for it, so the record resolver and the
# prose readers cannot disagree (PR #1158 round 1: scoping only the record made
# the worker's unscoped pr-<N>-*.md fallback fire for foreign repos instead).
# Compared with '/' and '_' folded: callers pass owner/repo, keys hold owner_repo.
legacy_owner_is() {
  local slug="${1:-}" home="${KIPI_LEGACY_VERDICT_SLUG:-assafkip/kipi-system}"
  [ -n "$slug" ] && [ "${slug//\//_}" = "${home//\//_}" ]
}

verdict_record_path() {
  local dir="${1:-}" slug="${2:-}" pr="${3:-}" keyed=""
  keyed="$dir/$(artifact_key "$slug" "$pr").verdict.json"
  if [ -f "$keyed" ]; then printf '%s' "$keyed"; return 0; fi
  if legacy_owner_is "$slug"; then
    local legacy="$dir/pr-$pr.verdict.json"
    if [ -f "$legacy" ]; then printf '%s' "$legacy"; return 0; fi
  fi
  printf '%s' "$keyed"
}

# review_mds_newest_first <dir> <slug> <pr> -> review prose paths, newest first,
# one per line: the repo-keyed `<key>-*.md`, plus the legacy `pr-<N>-*.md` only
# when legacy_owner_is the slug. The worker's three "newest review .md" readers
# each spelled both globs for any slug; a foreign PR #31 then read kipi-system's
# #31 review and gated off it (PR #1158 round 1, major).
review_mds_newest_first() {
  local dir="${1:-}" slug="${2:-}" pr="${3:-}"
  if legacy_owner_is "$slug"; then
    ls -t "$dir/$(artifact_key "$slug" "$pr")-"*.md "$dir/pr-$pr-"*.md 2>/dev/null
  else
    ls -t "$dir/$(artifact_key "$slug" "$pr")-"*.md 2>/dev/null
  fi
  return 0
}

verdict_record_write_path() {
  printf '%s/%s.verdict.json' "${1:-}" "$(artifact_key "${2:-}" "${3:-}")"
}

# review_tree_path <state-dir> <slug> <pr>
# One detached worktree per (repo, PR). Sharing one path across repos meant a
# tree re-checked out to whichever repo asked last, which is a review reading the
# wrong repository's files with the right-looking provenance.
review_tree_path() {
  printf '%s/review-trees/%s' "${1:-}" "$(artifact_key "${2:-}" "${3:-}")"
}

# --- the review-prose filename, and the pattern that counts it (ASK-1957) ----
# ONE definition of the shape `<artifact key>-<stamp>.md`, because there are two
# readers of it and they had already drifted. This block re-keyed every review
# artifact by repo; the writer (pr-review-agent.sh) followed, and the round
# counter (pr-verdict-lib.sh review_round) did not -- it went on globbing the
# legacy `pr-<N>-*.md`. A slug resolves for EVERY repo, the home one included
# (slug_for_repo falls back to the target's own origin url), so that glob matched
# nothing on every run. review_round returned 1 forever and ROUND_RULE, which is
# gated on ROUND > 1, never armed once: every repeat review was told it was round
# 1 and was free to re-litigate findings the author had already answered. That is
# the exact grind the rule was written to stop (fleet-sync RCA 2026-09-20, T5).
#
# So the counter no longer spells the shape. It asks for the same path with `*`
# where the writer puts its timestamp, which is why the glob is DERIVED from the
# path builder rather than written next to it: a second copy agrees on the day it
# is typed and stops describing the system the moment the shape moves.

# review_md_name <slug> <pr> <stamp> -> the basename the reviewer writes.
# THE convention. Everything else here is a view of this line.
review_md_name() {
  printf '%s-%s.md' "$(artifact_key "${1:-}" "${2:-}")" "${3:-}"
}

# review_md_path <dir> <slug> <pr> <stamp> -> the full path the writer writes.
review_md_path() {
  printf '%s/%s' "${1:-}" "$(review_md_name "${2:-}" "${3:-}" "${4:-}")"
}

# review_md_name_glob <slug> <pr> -> the basename pattern matching every round of
# this repo's PR. For a caller that already holds the directory (`find -name`),
# which is quote-safe and does not care whether the directory has a trailing
# slash -- both of which a full-path `-path` match gets wrong.
review_md_name_glob() {
  review_md_name "${1:-}" "${2:-}" '*'
}

# review_md_glob <dir> <slug> <pr> -> the same pattern, rooted at a directory.
review_md_glob() {
  review_md_path "${1:-}" "${2:-}" "${3:-}" '*'
}
