#!/bin/bash
set -euo pipefail
trap "" PIPE
# Never let GPG signing or a credential prompt hang the updater. Updater commits
# still run the instance's active hooks and fail closed when a hook rejects them.
export GIT_TERMINAL_PROMPT=0

# ASK-3621. The updater's commits run each TARGET's own pre-commit gates, and the
# consulting root's `linear-identity` gate goes red when KIPI_LINEAR_API_KEY is
# empty. launchd runs /bin/bash and never reads ~/.zshenv, so the weekly
# lessons-daily fan-out always had an empty one: measured 2026-10-31 16:13, the
# gate printed "Linear writes would be recorded as the founder" and the consulting
# config commit was refused and rolled back. This is the same declaration
# ~/.zshenv makes for interactive shells, not a bypass: it makes the gate TRUE
# (the Sana token is the identity) instead of switching it off. Never overrides a
# value already set, and never reaches for the founder key.
if [ -z "${KIPI_LINEAR_API_KEY:-}" ] && [ -s "$HOME/.config/kipi/linear-sana-token" ]; then
  KIPI_LINEAR_API_KEY="$(cat "$HOME/.config/kipi/linear-sana-token")"
  export KIPI_LINEAR_API_KEY
fi

# kipi-update.sh - Sync latest kipi-system skeleton into all registered instances
# Usage: ./kipi-update.sh [--dry-run]
#
# Uses git archive + rsync (not git subtree pull) for speed and reliability.
# Instance-specific directories (my-project/, canonical/, memory/, output/, bus/)
# are preserved. Everything else syncs from the skeleton.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REGISTRY="$SCRIPT_DIR/instance-registry.json"
# KIPI_SKELETON_REMOTE lets a fork point at itself (GitHub issue #2); default is upstream
SKELETON_REMOTE="${KIPI_SKELETON_REMOTE:-https://github.com/assafkip/kipi-system.git}"
# With no override, the provenance proof compares this checkout with ITS OWN origin, which is
# what it always did: a fork whose origin is itself, and a test fixture whose origin is a bare
# repo on disk, both prove against the remote they actually came from. The override wins when
# set. (Review round 2 of PR A: fetching the upstream URL by default broke the fixture that
# has no network and no override.)
if [ -z "${KIPI_SKELETON_REMOTE:-}" ]; then
  ORIGIN_URL="$(git -C "$SCRIPT_DIR" remote get-url origin 2>/dev/null || true)"
  [ -n "$ORIGIN_URL" ] && SKELETON_REMOTE="$ORIGIN_URL"
fi
SKELETON_BRANCH="main"
# Args in any order: --dry-run and/or --only <name>. Without --only there is no
# way to verify a risky change against ONE repo before the other 22, and a
# staged rollout is the only safe way to ship anything with this blast radius.
DRY_RUN=""
ONLY=""
# --refuse-instance-ahead: abandon an instance BEFORE its pre-sync commit when
# the run would overwrite a file whose instance copy the skeleton never shipped
# (see instance_ahead_scan). Off by default: fleet-wide the hit is usually
# hook churn, and a refusal that fires on 24 instances gets switched off. No
# caller passes it today (checked 2026-11-18: no script, plist or workflow does);
# the one path where "ahead" has meant real work every time (2026-09-06, three
# times in one day) is the voiceloop engine, which refuses with no flag, below.
REFUSE_INSTANCE_AHEAD=0
# --refuse-unlanded-sync: abandon an instance BEFORE its pre-sync commit while its
# checked-out branch still holds updater commits origin does not have (ASK-3655,
# ASK-3633). Scar: the updater commits to the LOCAL branch and nothing pushes it.
# consulting stacked 12 unpushed commits, another instance 88; the next origin edit to the
# same file (ASK-3528 on .claude/settings.json) then conflicted follow_main.sh and
# every later sync built on a base origin never saw. Reported always; refused only
# with the flag, because fleet-wide most instances are ahead on purpose (measured
# 2026-11-01: 12 of 13 with commits ahead) and a gate red on its population gets
# switched off. Only updater-authored commits count, so a human's own branch work
# is never judged. Reads the LAST FETCHED origin ref and never fetches.
REFUSE_UNLANDED_SYNC=0
UNLANDED_SYNC_COUNT=0
unlanded_sync_scan() {
  local path="$1" up
  UNLANDED_SYNC_COUNT=0
  up="$(git -C "$path" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null)" || return 0
  UNLANDED_SYNC_COUNT="$(git -C "$path" log --format=%s "$up..HEAD" 2>/dev/null \
    | grep -c '\[no-issue: fleet updater' || true)"
  [ "$UNLANDED_SYNC_COUNT" -gt 0 ] && echo "  unlanded sync: $UNLANDED_SYNC_COUNT updater commit(s) on HEAD are not on $up"
  return 0
}
# Carry the updater's own sync commits to origin through a PR (ASK-6783). The
# scan above only reports; nothing carried a sync, so origin/main, worktrees and
# CI kept the old plugin (consulting main on kipi-core 1.13.89 while the
# checkout ran 1.13.101; PR #843 carried one sync by hand). 2026-12-13: three
# syncs (0cab2f4d, d4e6ee3c, a722264e) landed only in consulting's checkout and
# broke every Stop there (ASK-7042); a PR would have run the reviewer and CI.
#
# What is carried: upstream plus HEAD's version of each path that a skeleton
# sync commit touched, inside the synced scopes (q-system prefix, .claude/,
# plugins/), MINUS every path any other commit in upstream..HEAD touched. Only
# the exact "[no-issue: fleet updater skeleton sync]" marker counts: the
# system-state and untrack commits share the "fleet updater" prefix but hold
# instance exhaust and removals (PR #1170 review round 1 measured consulting's
# weekly session memory riding along under the looser match). A path a founder
# or session commit also touched is left out, and so is any path under
# INSTANCE_OWNED_SUBTREES (round 2: the sync commit's `git add -u` can sweep a
# dirty owned file such as canonical/ into it), so nothing but skeleton bytes
# leaves the machine; that path waits for a hand carry, and the line says how
# many were left out. Cherry-picking the sync commits was the other option; it
# conflicts, because no earlier sync ever landed and each diffs on the last.
#
# Where: ONE branch per default branch, kipi-sync/<base>, so a daily run
# updates the open PR instead of opening another (round 1: a tree-named branch
# left one orphan PR per instance per day). The new commit has two parents, the
# branch's old tip and upstream, so the push is a fast-forward (no force) and
# the PR's merge base stays current. Never a push to the default branch. Once
# the PR merges the carry tree equals upstream and the carry is a no-op. It
# fetches only the carry branch; the upstream ref is the last fetched one.
# When gh cannot open the PR the branch is still pushed and SYNC_CARRY_HANDOFF
# names it; the consumer is the next kipi-update.sh run, which retries the PR.
SYNC_CARRY_HANDOFF=""
SYNC_CARRY_OPENED=""
carry_unlanded_sync() {
  local path="$1" name="$2" mode="$3" prefix="$4" cur remote merge base up tmp tree branch n
  local skipped edits sha url tip tip_tree rurl blob may=0
  local -a parents repo_arg
  cur="$(git -C "$path" symbolic-ref -q --short HEAD)" || return 0
  # A case branch that was never pushed has no upstream; its sync is carried too.
  remote="$(git -C "$path" config --get "branch.$cur.remote")" || remote=origin
  git -C "$path" remote get-url "$remote" >/dev/null 2>&1 || return 0
  merge="$(git -C "$path" config --get "branch.$cur.merge")" || merge=""
  # A case branch's sync PR still goes to main; otherwise main may never get one.
  base="$(git -C "$path" symbolic-ref -q --short "refs/remotes/$remote/HEAD" 2>/dev/null)" || base=""
  base="${base#"$remote"/}"
  [ -n "$base" ] || base="$(GIT_TERMINAL_PROMPT=0 git -C "$path" ls-remote --symref "$remote" HEAD 2>/dev/null |
    sed -n 's|^ref: refs/heads/\(.*\)[[:space:]]HEAD$|\1|p')" || base=""
  if [ -z "$base" ]; then
    base="${merge#refs/heads/}"
    echo "  WARN: sync carry: could not read the default branch of $remote for $name; next: ${base:-the next kipi-update.sh run retries}"
    [ -n "$base" ] || return 0
  fi
  up="$(git -C "$path" rev-parse -q --verify "refs/remotes/$remote/$base^{commit}")" || return 0
  tmp="$(mktemp -d)"
  git -C "$path" log --no-merges --fixed-strings --grep='[no-issue: fleet updater skeleton sync]' \
    --format= --name-only --no-renames -z "$up..HEAD" > "$tmp/sync" 2>/dev/null || true
  if [ ! -s "$tmp/sync" ]; then
    rm -r -- "$tmp"; return 0
  fi
  git -C "$path" log --no-merges --invert-grep --fixed-strings --grep='[no-issue: fleet updater skeleton sync]' \
    --format= --name-only --no-renames -z "$up..HEAD" > "$tmp/other" 2>/dev/null || true
  # A synced path that origin holds with content the skeleton never had is a worker's
  # merged edit (ASK-7575). The carry put the skeleton's version over it: on 2026-12-22,
  # 16 such files rode in consulting PR #1086 with no line saying so. Left out and named.
  # settings.json is exempt, as in reject_untracked_config_collisions: it is GENERATED per
  # instance from settings-template.json, so the skeleton never holds its bytes and it would
  # be left out and named on every run (PR #1488, second seat).
  # The raw diff gives each changed path's HEAD mode and blob, or 000000 for a
  # path HEAD deleted, which update-index --index-info reads as a removal. It is
  # filtered in python, not by pathspec: git diff has no --pathspec-from-file
  # (the first build died on it), and consulting's union is hundreds of paths.
  if ! { GIT_INDEX_FILE="$tmp/index" git -C "$path" read-tree "$up" &&
      git -C "$path" diff --raw -z --no-abbrev --no-renames "$up" HEAD > "$tmp/raw" &&
      python3 "$SCRIPT_DIR/q-system/.q-system/scripts/skeleton_bytes.py" edited --repo "$path" \
        --base "$up" --skeleton "$SCRIPT_DIR" < "$tmp/sync" > "$tmp/edited" &&
      python3 -c '
import sys
def paths(f):
    return set(open(f, "rb").read().split(b"\0")) - {b""}
pre = sys.argv[4].rstrip("/") + "/"
scopes = tuple(s.encode() for s in (pre, ".claude/", "plugins/"))
owned = tuple((pre + s.strip("/") + "/").encode() for s in sys.argv[7:])
sync = {p for p in paths(sys.argv[1]) if p.startswith(scopes)}
other = paths(sys.argv[2]) | {p for p in sync if p.startswith(owned)}
edited = (paths(sys.argv[6]) & sync) - other - {b".claude/settings.json"}
keep = sync - other - edited
open(sys.argv[6] + ".txt", "w").write(", ".join(sorted(p.decode("utf-8", "replace") for p in edited)))
open(sys.argv[5], "w").write(str(len(sync & other)))
f = open(sys.argv[3], "rb").read().split(b"\0")
out = sys.stdout.buffer
for meta, p in zip(f[0::2], f[1::2]):
    if p in keep:
        m = meta.split()
        out.write(m[1] + b" " + m[3] + b"\t" + p + b"\0")
' "$tmp/sync" "$tmp/other" "$tmp/raw" "$prefix" "$tmp/skipped" "$tmp/edited" "${INSTANCE_OWNED_SUBTREES[@]}" |
        GIT_INDEX_FILE="$tmp/index" git -C "$path" update-index -z --index-info &&
      # The checkout may stand on an old branch, and its merge has no hook that main got since. So it is made on main's file.
      { GIT_INDEX_FILE="$tmp/index" git -C "$path" diff --cached --quiet "$up" -- .claude/settings.json ||
        ! git -C "$path" show "$up:.claude/settings.json" > "$tmp/settings.json" 2>/dev/null || {
        git -C "$SCRIPT_DIR" show HEAD:settings-template.json > "$tmp/template.json" &&
        python3 "$SCRIPT_DIR/kipi-settings-merge.py" "$tmp/template.json" "$tmp/settings.json" >/dev/null &&
        blob="$(git -C "$path" hash-object -w "$tmp/settings.json")" &&
        GIT_INDEX_FILE="$tmp/index" git -C "$path" update-index --cacheinfo 100644 "$blob" .claude/settings.json
      }; } &&
      { ! git -C "$SCRIPT_DIR" show HEAD:q-system/.q-system/project-road.yml > "$tmp/road.yml" 2>/dev/null || {
        printf '.github/workflows/road.yml\0' |
          python3 "$SCRIPT_DIR/q-system/.q-system/scripts/skeleton_bytes.py" edited --repo "$path" \
            --base "$up" --skeleton "$SCRIPT_DIR" > "$tmp/road-edited" &&
        if ! git -C "$path" cat-file -e "$up:.github/workflows/road.yml" 2>/dev/null || [ ! -s "$tmp/road-edited" ]; then
          blob="$(git -C "$path" hash-object -w "$tmp/road.yml")" &&
          GIT_INDEX_FILE="$tmp/index" git -C "$path" update-index --add --cacheinfo 100644 "$blob" ".github/workflows/road.yml"
        else
          edits="$(cat "$tmp/edited.txt")"
          printf '%s' "${edits:+$edits, }.github/workflows/road.yml" > "$tmp/edited.txt"
        fi
      }; } &&
      tree="$(GIT_INDEX_FILE="$tmp/index" git -C "$path" write-tree)"; }; then
    rm -r -- "$tmp"
    echo "  WARN: sync carry: could not build the carry tree for $name"
    SYNC_CARRY_HANDOFF="$SYNC_CARRY_HANDOFF $name(tree-failed)"
    return 0
  fi
  skipped="$(cat "$tmp/skipped" 2>/dev/null || echo 0)"
  edits="$(cat "$tmp/edited.txt" 2>/dev/null || true)"
  rm -r -- "$tmp"
  if [ "$skipped" != "0" ]; then
    echo "  sync carry: left out $skipped synced path(s) that a non-sync commit also touched or that sit in an instance-owned subtree"
  fi
  if [ -n "$edits" ]; then
    echo "  sync carry: left out file(s) that $name's origin edited and the skeleton never held; port the edit to the skeleton: $edits"
  fi
  if [ "$tree" = "$(git -C "$path" rev-parse "$up^{tree}")" ]; then
    return 0
  fi
  n="$(git -C "$path" diff --name-only "$up" "$tree" | wc -l | tr -d ' ')" || n="?"
  branch="kipi-sync/$base"
  # A PUBLIC REPO GETS NO CARRY (ASK-7405), and one whose visibility cannot be read gets none
  # either. This is the only push in this script. The project itself is updated and counted as
  # before, so the run's result does not change. The next run asks again.
  python3 "$SCRIPT_DIR/q-system/.q-system/scripts/instance-mirror-push.py" --may-carry "$path" "$remote" \
    >/dev/null 2>&1 || may=$?
  if [ "$may" = "3" ]; then
    echo "  sync carry: held, $remote is a public repo; nothing pushed"
    return 0
  elif [ "$may" != "0" ]; then
    echo "  WARN: sync carry: held, could not read whether $remote is public; nothing pushed, the next kipi-update.sh run retries"
    SYNC_CARRY_HANDOFF="$SYNC_CARRY_HANDOFF $name(visibility-unknown)"
    return 0
  fi
  if [ "$mode" = "model" ]; then
    echo "  sync carry: would push $n synced file(s) to $remote $branch and open or update a PR to $base"
    return 0
  fi
  parents=(-p "$up")
  tip_tree=""
  # Guarded like the fetch below: under set -e an unreachable remote exited the
  # whole fleet run with 128, before the summary and the post-sync capability
  # gate, for every instance after this one (PR #1174 review round 1).
  if ! tip="$(GIT_TERMINAL_PROMPT=0 git -C "$path" ls-remote "$remote" "refs/heads/$branch" 2>/dev/null)"; then
    echo "  WARN: sync carry: could not reach $remote; the next kipi-update.sh run retries"
    SYNC_CARRY_HANDOFF="$SYNC_CARRY_HANDOFF $name(remote-unreachable)"
    return 0
  fi
  tip="${tip%%[[:space:]]*}"
  if [ -n "$tip" ]; then
    if ! GIT_TERMINAL_PROMPT=0 git -C "$path" fetch -q "$remote" "refs/heads/$branch" 2>/dev/null ||
        ! git -C "$path" cat-file -e "$tip^{commit}" 2>/dev/null; then
      echo "  WARN: sync carry: could not fetch $branch from $remote; the next kipi-update.sh run retries"
      SYNC_CARRY_HANDOFF="$SYNC_CARRY_HANDOFF $name(fetch-failed)"
      return 0
    fi
    # Round 2 minor: the carry tree is rebuilt from upstream, so a human commit
    # pushed onto the open PR would be dropped by the next run. Any commit on
    # the branch past upstream without the carry marker stops the carry.
    # Captured, never `| grep -q`: grep -q exits on the first hit, git log
    # takes EPIPE (this script traps PIPE to ""), and pipefail turned the hit
    # into a miss on about 1 run in 3 (PR #1170 review round 3).
    # The merge that GitHub itself commits for "update branch" is no human commit: pr-owner.py asks for it,
    # and two projects got no carry after one (ASK-8339). A merge somebody made by hand still stops the carry.
    local foreign
    foreign="$(git -C "$path" log --format='%cn|%s' "$up..$tip" 2>/dev/null |
      grep -v -F -e '[no-issue: fleet updater skeleton sync carry]' -e "GitHub|Merge branch '$base' into $branch" || true)"
    if [ -n "$foreign" ]; then
      echo "  WARN: sync carry: $branch on $remote holds a commit the carry did not write; not overwriting it. Land or close that PR, then the next kipi-update.sh run carries again"
      SYNC_CARRY_HANDOFF="$SYNC_CARRY_HANDOFF $name(branch-has-human-commit)"
      return 0
    fi
    tip_tree="$(git -C "$path" rev-parse "$tip^{tree}")"
    parents=(-p "$tip" -p "$up")
  fi
  if [ -n "$tip" ] && [ "$tip_tree" = "$tree" ]; then
    echo "  sync carry: $branch on $remote already holds this sync"
  else
    sha="$(printf 'chore: carry skeleton sync to %s [no-issue: fleet updater skeleton sync carry]\n\nkipi-update.sh carried %s synced file(s) from the running checkout (ASK-6783).\n' \
      "$base" "$n" | git -C "$path" commit-tree "$tree" "${parents[@]}")" &&
    GIT_TERMINAL_PROMPT=0 git -C "$path" push -q "$remote" "$sha:refs/heads/$branch" 2>&1 | sed -n '1,5s/^/    git: /p' || true
    if [ "$(git -C "$path" ls-remote "$remote" "refs/heads/$branch" 2>/dev/null | cut -f1)" != "${sha:-none}" ]; then
      echo "  WARN: sync carry: push of $branch to $remote failed; the next kipi-update.sh run retries"
      SYNC_CARRY_HANDOFF="$SYNC_CARRY_HANDOFF $name(push-failed)"
      return 0
    fi
  fi
  # --repo pins the PR to the push remote: gh otherwise prefers a remote named
  # "upstream", and brag-fork's upstream is a third-party repo (round 1 note).
  repo_arg=()
  rurl="$(git -C "$path" remote get-url "$remote" 2>/dev/null || true)"
  if [[ "$rurl" =~ github\.com[:/]([^/]+/[^/]+)$ ]]; then
    repo_arg=(--repo "${BASH_REMATCH[1]%.git}")
  fi
  if url="$(cd "$path" && gh pr list ${repo_arg[@]+"${repo_arg[@]}"} --head "$branch" --state open --json url -q '.[0].url' 2>/dev/null)" &&
      [ -n "$url" ]; then
    echo "  sync carry: updated the open PR for $branch: $url"
  elif url="$(cd "$path" && gh pr create ${repo_arg[@]+"${repo_arg[@]}"} --base "$base" --head "$branch" \
      --title "chore: carry skeleton sync to $base [no-issue: fleet updater skeleton sync carry]" \
      --body "kipi-update.sh carried $n synced file(s) from the running checkout of $name so origin, worktrees and CI run the synced plugin (ASK-6783). Only paths touched by skeleton sync commits, by no other commit, and outside instance-owned subtrees are included. One file comes on top, unless the project edited its own: .github/workflows/road.yml, the road judge. It runs the main of kipi-system and may write checks and commit statuses." \
      2>&1)"; then
    echo "  sync carry: opened PR for $n file(s): $(printf '%s\n' "$url" | tail -n 1)"
    SYNC_CARRY_OPENED="$SYNC_CARRY_OPENED $name"
  else
    echo "  WARN: sync carry: $branch pushed but no PR ($(printf '%s' "$url" | head -c 200)); the next kipi-update.sh run retries"
    SYNC_CARRY_HANDOFF="$SYNC_CARRY_HANDOFF $name($branch)"
  fi
  return 0
}
# --skip-reach-preflight: run without first asking fleet-reach-audit.py which
# instances would refuse. See reach_preflight. The hatch exists so a genuinely
# unblockable instance cannot wedge the whole fleet, and it says so out loud.
SKIP_REACH_PREFLIGHT=0
# The operator's own arguments, captured BEFORE the parse loop shifts them
# away. reach_preflight prints a "proceed anyway" line, and inside a function
# $* is the FUNCTION's arguments -- which are none -- so the printed remedy
# silently dropped --dry-run and --only and pasted as a full real fleet sync
# (PR #396 review, major). Never use $* for that line.
UPDATE_ARGV="$*"
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN="--dry-run"; shift ;;
    --refuse-instance-ahead) REFUSE_INSTANCE_AHEAD=1; shift ;;
    --refuse-unlanded-sync) REFUSE_UNLANDED_SYNC=1; shift ;;
    --skip-reach-preflight) SKIP_REACH_PREFLIGHT=1; shift ;;
    # WHICH FLEET, SAID OUT LOUD (ASK-7953). A pinned source tree holds origin's registry,
    # which lacks the machine-local rows (ASK-7012), so lessons-daily.sh names the primary's.
    # A FLAG, NOT KIPI_INSTANCE_REGISTRY: a pinned job that opts in exports that to every child, so a test
    # fixture running this script would have inherited it and synced into the live fleet.
    --registry)
      if [ -z "${2:-}" ] || [ "${2#-}" != "$2" ]; then
        echo "ERROR: --registry needs a path" >&2
        exit 1
      fi
      REGISTRY="$2"
      shift 2
      ;;
    --only)
      ONLY="${2:-}"
      # A dash value is a flag eaten as a name (ASK-6894): `--only --dry-run` made
      # the hook see a preview while this ran a real sync.
      if [ -z "$ONLY" ] || [ "${ONLY#-}" != "$ONLY" ]; then
        echo "ERROR: --only needs an instance name" >&2
        exit 1
      fi
      shift 2
      ;;
    *)
      echo "ERROR: unknown argument: $1" >&2
      echo "Usage: kipi-update.sh [--dry-run] [--only <instance-name>] [--refuse-instance-ahead] [--refuse-unlanded-sync] [--skip-reach-preflight] [--registry <path>]" >&2
      exit 1
      ;;
  esac
done

# THE SKELETON RUN MARKER (ASK-7106). One file in the skeleton's git common dir, held
# from here to exit, so com.kipi.checkout-follow treats this checkout as busy for the
# whole run. The per-instance marker further down is written only at the apply, AFTER
# the leak gate and the dry-run model. Measured 2026-12-16 00:51Z: checkout-follow
# fast-forwarded this checkout in the same second the leak gate validated the index,
# the gate raised ContainmentScopeBlocked, the run aborted, and the founder's
# single-use approval was spent. Its own name, not kipi-update.run: a run that applies
# the skeleton as an instance would refuse itself on a shared name.
# Defined here, above the later marker helpers, because it must exist before the first
# gate; bash needs a function defined before its first call.
SKELETON_MARKER=""
skeleton_marker_foreign_live() {
  local marker="$1" pid stamp age
  [ -f "$marker" ] || return 1
  read -r pid stamp < "$marker" || return 1
  [ -n "$pid" ] && [ "$pid" != "$$" ] && kill -0 "$pid" 2>/dev/null || return 1
  age="$(python3 -c '
import calendar, sys, time
try:
    print(int(time.time() - calendar.timegm(time.strptime(sys.argv[1], "%Y-%m-%dT%H:%M:%SZ"))))
except Exception:
    print(-1)' "${stamp:-}" 2>/dev/null)" || age=-1
  [ "$age" -ge 0 ] && [ "$age" -le "${KIPI_UPDATE_RUN_MARKER_MAX_AGE_S:-7200}" ]
}
write_skeleton_marker() {
  local common
  common="$(git -C "$SCRIPT_DIR" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" \
    || return 0
  if skeleton_marker_foreign_live "$common/kipi-update.skeleton.run"; then
    echo "ERROR: another kipi-update.sh run holds this skeleton checkout right now; refusing to run two at once" >&2
    return 1
  fi
  SKELETON_MARKER="$common/kipi-update.skeleton.run"
  printf '%s %s\n' "$$" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$SKELETON_MARKER"
}
# Only this run's own marker is removed: the first field is the writer's pid.
clear_skeleton_marker() {
  local owner
  if [ -n "${SKELETON_MARKER:-}" ] && [ -f "$SKELETON_MARKER" ]; then
    owner="$(cut -d' ' -f1 "$SKELETON_MARKER" 2>/dev/null || true)"
    if [ "$owner" = "$$" ]; then rm -- "$SKELETON_MARKER"; fi
  fi
  SKELETON_MARKER=""
}
trap clear_skeleton_marker EXIT
write_skeleton_marker || exit 1

# ASK-5855: KIPI_UPDATE_TIMING=1 prints one stderr line per phase mark:
# "TIMING <label> +<ms since last mark> @<ms since start>". stderr only, so the
# dry-run stdout stays byte-comparable with timing on or off. A fleet dry run took
# 10h on 2026-11-28 and nothing said which loop owned the time; guessing which
# per-file git call to batch is how #908 saved 25% instead of the 99% needed.
# bash 3.2 has no EPOCHREALTIME, so the clock is one python3 call per mark, paid
# only when the flag is set.
TIMING_T0=""
TIMING_LAST=""
timing_mark() {
  [ "${KIPI_UPDATE_TIMING:-}" = "1" ] || return 0
  local now
  now="$(python3 -c 'import time; print(int(time.time() * 1000))')"
  [ -n "$TIMING_T0" ] || { TIMING_T0="$now"; TIMING_LAST="$now"; }
  echo "TIMING $1 +$((now - TIMING_LAST))ms @$((now - TIMING_T0))ms" >&2
  TIMING_LAST="$now"
}
timing_mark start

if [ ! -f "$REGISTRY" ]; then
  echo "ERROR: instance-registry.json not found at $REGISTRY"
  exit 1
fi

# The instance's one declared post-sync command lives at its repo root. The
# rsyncs write only q-system/, .claude/ and plugins/, so this file is never
# synced over or deleted.
POST_SYNC_DECL=".kipi-post-sync"
POST_SYNC_FAILED_STEP=""
# The step's wall clock, in seconds. The override exists so the suite can prove
# the deadline in 3s instead of 600; it moves a timeout, never a check.
POST_SYNC_TIMEOUT="${KIPI_POST_SYNC_TIMEOUT:-600}"

# THE STEP IS THE INSTANCE'S OWN CODE AND NOTHING HERE LIMITS WHAT IT WRITES
# (PR #785 settled that). This protects the OTHER instances from it, which is a
# different question: one instance's step must not be able to stop the sweep
# that has not reached them yet.
#
#   NO DEADLINE. A step that hangs held the sweep forever, so every later
#   instance in the registry never synced, with no bound and no message.
#
#   A COMMAND SUBSTITUTION. `$(...)` waits for the write end of the pipe to
#   close, and a background child the step leaves behind holds it open after
#   the step itself has exited 0. Measured: 3s of work, 27s of waiting. A file
#   has no such wait, which is why the output goes to one.
#
# stdin stays closed for the reason PR #785 round 1 found: this loop reads the
# registry from stdin, so a step that read it ate the remaining instances.
#
# Only the direct child is signalled. This shell has no job control, so it has
# no process group of its own to kill; an orphaned grandchild is instead made
# harmless by the file redirection above, which is the half that actually
# unblocks the sweep.
ps_run_step() {  # $1 repo, $2 command, $3 seconds, $4 output file -> rc, 124 = timed out
  local repo="$1" cmd="$2" limit="$3" out="$4" pid waited rc
  ( cd "$repo" && exec bash -c "$cmd" ) </dev/null >"$out" 2>&1 &
  pid=$!
  waited=0
  while kill -0 "$pid" 2>/dev/null; do
    if [ "$waited" -ge "$limit" ]; then
      kill -TERM "$pid" 2>/dev/null || true
      sleep 2
      kill -KILL "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
      return 124
    fi
    sleep 1
    waited=$((waited + 1))
  done
  rc=0
  wait "$pid" || rc=$?
  return "$rc"
}

# Instance-owned subtrees: the skeleton never overwrites these, because each
# instance authors its own. This list was duplicated across four sites (the
# q-system rsync, the dry-run preview rsync, the untracked-collision scan, and
# the staging list) and drifted the moment a sixth entry was added -- the sync
# wrote files it then refused to stage, leaving the instance dirty with no
# commit. One list, four consumers.
# The single answer to "what does kipi update NEVER copy into an instance?".
# validate-separation.py's NON_PROPAGATED_PREFIXES mirrors this list and
# test-gate-13b-scope.py parses this array to block drift between them.
#
# `research` added 2026-07-27 (ASK-191): q-system/research/ held four notes
# written BY and ABOUT this instance (Claude Code workflow learnings, an RCA
# resource list, a SkillOpt paper + PDF) and shipped all four to every
# instance in the fleet, which has no use for them. That is a placement bug,
# and the honest fix is to call the directory instance-owned rather than to
# exclude the path from the gate that noticed.
INSTANCE_OWNED_SUBTREES=(
  my-project
  canonical
  memory
  output
  research
  .q-system/data
  .q-system/agent-pipeline/bus
)

# sp-a4a933ad. A dry run's output was TEXTUALLY IDENTICAL to a real one, because
# dry mode really does perform the update -- against a throwaway clone. It printed
# "OK (686 files updated)" and full commit diffs, and only a single banner 700
# lines earlier said it was a preview.
#
# The trap runs both ways, and the second direction is the dangerous one: a
# reader of a dry log reasonably concludes the instance was mutated, and a reader
# of a REAL log can mistake it for a dry one and believe nothing happened. That
# second reading is the one sp-46c73c76 needed a human to catch -- a guard let
# --dry-run genuinely commit into live instances, and the only defence was
# someone noticing. The log gave them nothing to notice with.
#
# say() tags the script's own lines. dry_filter tags the output of commands we
# shell out to (git prints its own "create mode ..." lines and does not know it
# is being previewed).
say() {
  if [ "${DRY_RUN:-}" = "--dry-run" ]; then
    printf 'DRY | %s\n' "$*"
  else
    printf '%s\n' "$*"
  fi
}

dry_filter() {
  if [ "${DRY_RUN:-}" = "--dry-run" ]; then
    sed 's/^/DRY | /'
  else
    cat
  fi
}

UPDATE_HOLDS=(); HELD_TOTAL=0
is_held_path() {
  local row
  for row in ${UPDATE_HOLDS[@]+"${UPDATE_HOLDS[@]}"}; do
    [ "${row%%$'\t'*}" = "$1" ] && return 0
  done
  return 1
}

# Remove openrsync's deletion records for files the plugin copy puts back.
held_preview_filter() {
  local scope="$1" line rel
  while IFS= read -r line; do
    case "$line" in
      # GNU rsync pads "*deleting" with three spaces, openrsync with one.
      '*deleting'*|'>f'*) rel="${line#* }"; rel="${rel#"${rel%%[! ]*}"}"; is_held_path "$scope/$rel" && continue ;;
    esac
    printf '%s\n' "$line"
  done
}

rsync_owned_excludes() {
  local sub row rel
  for sub in "${INSTANCE_OWNED_SUBTREES[@]}"; do printf -- '--exclude=/%s/\n' "$sub"; done
  for row in ${UPDATE_HOLDS[@]+"${UPDATE_HOLDS[@]}"}; do
    rel="${row%%$'\t'*}"
    case "$rel" in q-system/*) printf -- '--exclude=/%s\n' "${rel#q-system/}" ;; esac
  done
}

pathspec_owned_excludes() {
  local sub
  for sub in "${INSTANCE_OWNED_SUBTREES[@]}"; do printf -- ':(exclude)%s/%s/\n' "$1" "$sub"; done
}

is_instance_owned() {
  local relative="$1" sub
  for sub in "${INSTANCE_OWNED_SUBTREES[@]}"; do
    case "$relative" in "$sub"/*) return 0 ;; esac
  done
  return 1
}

# One answer to "what is a plugin?". Decided independently in four places
# before this: the staging enumeration walked plugins/ wholesale and filtered
# afterwards, the copy loop globbed plugins/*/, and two more sites re-derived
# the same [ -d ] test. The enumeration and the copy disagreeing is what
# produced `pathspec ... did not match any files` -- the stager handed git a
# skeleton entry the syncer had skipped, and that failed the whole config sync.
#
# Scar 2026-07-25: plugins/memory-lifecycle points at
# /Users/assafkip/projects/memory-lifecycle -- an old username, long gone -- so
# client_a and client_c both failed there while instances that
# received the plugin back when the link resolved passed. That asymmetry made a
# skeleton-wide defect look instance-specific.
SKELETON_PLUGIN_ROOT="$SCRIPT_DIR/plugins"

# The ONLY enumeration. `*/` resolves symlinks, so a dangling entry never
# appears here -- which is exactly why the stager can no longer name a path the
# syncer will not write. Both now iterate this.
#
# NUL-separated, not newline. A directory name may legally contain a newline,
# and both consumers read this back with `read -r`; newline framing split such
# a name into two nonexistent plugins, whose rsync then failed and abandoned
# the instance's whole config sync. The pre-consolidation code did not have
# that failure -- it carried names by `find -print0` and by the glob value
# directly -- so newline framing here would have been a real regression.
managed_plugin_names() {
  local plugin_dir
  for plugin_dir in "$SKELETON_PLUGIN_ROOT"/*/; do
    [ -d "$plugin_dir" ] || continue
    plugin_dir="${plugin_dir%/}"
    printf '%s\0' "${plugin_dir##*/}"
  done
}

# Membership in the enumeration above, not an independent `[ -d ]` test. Those
# two disagreed on DOT-named directories -- `*/` skips them, `[ -d ]` does not
# -- so plugins/.hidden/ counted as managed here while the stager and the copy
# loop both ignored it, and the collision guard refused the whole sync over an
# untracked file living there. Nothing ever rsyncs such a directory, so there
# was no collision to protect against: the refusal was a pure false positive,
# and it is the last place the "what is a plugin?" answer was still given twice.
is_managed_plugin_path() {
  local top="${1#plugins/}" name
  top="${top%%/*}"
  [ -n "$top" ] || return 1
  while IFS= read -r -d '' name; do
    [ "$name" = "$top" ] && return 0
  done < <(managed_plugin_names)
  return 1
}

# One answer to "what does the disposable dry-run copy contain?".
#
# Two consumers must agree: the rsync that BUILDS the model, and the symlink
# walk that VETS it. A path the rsync skips can never be reached by a write, so
# refusing on a symlink inside it blocks the instance forever -- personal-brand's
# broken canonical links refused cole-gtm, its parent, for a sync that never
# touches personal-brand. A path the walk skips but the rsync copies is
# unvetted. They were kept in step on 2026-07-25 by passing one list into the
# other as argv, which is a wire between two lists, not one list.
#
# Copy only what this sync can write into. A directory holding its own .git
# below the root is a SEPARATE repository -- in the fleet, another registered
# instance with its own entry and its own update run -- and the sync never
# descends into one; it writes to the subtree prefix, .claude/ and plugins/.
# Scar 2026-07-25: ASK_AI_consultant is /Users/assafkipnis/projects/consulting,
# the parent of ten nested instances, so a faithful whole-tree model wanted
# 21GB of scratch for a sync that touches about 100MB. It ran the data volume
# down to 605MB free before it was killed.
#
# Cached per instance root so two callers cannot observe two different trees.
# PATHS THE SYSTEM ITSELF WRITES INTO AN INSTANCE.
# The dirty-tree guard below refuses ANY tracked modification, which is correct
# for founder work and wrong for the updater's own exhaust: measured 2026-08-04,
# 6 of 23 instances sat 2-6 prd-os versions behind and 4 were blocked SOLELY by
# files this system wrote (the monthly sycophancy stamp, hook state, and a
# plugins/ tree an EARLIER update staged and never committed). The fleet updater
# was blocked by itself, silently. This list is deliberately narrow and explicit:
# anything not named here is treated as founder work and still refuses.
# THE ONE plugin-copy exclusion set (ASK-772). Two consumers derive from it and
# they answer halves of a single question:
#
#   the per-plugin rsync         -- "never copy this into an instance"
#   the source-provenance preflight -- "never alarm about this, because it is
#                                       never copied"
#
# Writing the set down twice is how a secret shipped. `.gitignore:3` is `*.env`
# and kipi-design's cip/generate.py reads a plugin-root .env for API keys, so a
# gitignored plugins/<name>/.env was invisible to `git status` and copied happily
# by rsync into all 23 instances (Codex, PR #149 round 3).
#
# Adding it to ONE consumer swaps one failure for another: rsync-only leaves the
# preflight aborting the whole fleet over a file that can no longer leak (a
# denial of service on every update), preflight-only leaves the leak open and
# silent. Hence one list.
#
# Each entry is "<rsync --exclude pattern>::<regex matching the same paths>".
# Two representations, adjacent, because rsync globs and grep regexes are not
# interconvertible in bash without a converter more fragile than the duplication
# it removes. `::` is the delimiter, not `|`, because the regexes contain `|`.
# test-kipi-update-plugin-excludes.sh drives BOTH consumers off this list and
# fails if they disagree, so agreement is proven behaviourally rather than by
# the two strings having been typed the same.
PLUGIN_COPY_EXCLUDES=(
  "/.git/::(^|/)\.git/"
  "__pycache__/::(^|/)__pycache__/"
  "*.pyc::\.pyc\$"
  ".venv/::(^|/)\.venv/"
  ".pytest_cache/::(^|/)\.pytest_cache/"
  ".env::(^|/)\.env\$"
  ".env.*::(^|/)\.env\."
)

# Was this exact content EVER shipped by the skeleton for this path? (Codex
# review of #151 round 6, major.)
#
# Comparing only against the CURRENT skeleton attributes nothing on the real
# fleet. Instances hold what an earlier fanout wrote -- ASK-728 pushed prd-os
# 0.27.1 -- while the skeleton has since moved to 0.27.3. Measured on a live
# blocked instance 2026-08-14: both plugins/prd-os/.claude-plugin/plugin.json and
# plugins/prd-os/tests/test_judgment_compiler.py DIFFER from the current
# skeleton, so a current-only test calls both founder work and the instance stays
# blocked on every unattended update. The fix would have unblocked zero
# instances, which is the same trap that killed ASK-775's first theory.
#
# The honest question is not "is this the newest skeleton content" but "did this
# content come from the fleet at all". A blob the skeleton ever committed at this
# path did. A founder edit essentially never collides with a historical skeleton
# blob, because it would have to reproduce a shipped revision byte for byte.
#
# Bounded on purpose: only paths already known dirty reach here (a handful per
# instance), and the walk is limited to commits touching that one path.
# "SHIPPED" IS THE FAN-OUT BRANCH, NOT EVERY REF IN THE CLONE (Codex review of
# #151 round 7, major). The first version walked `rev-list --all`, which includes
# unmerged feature branches, other people's work, and anything else this clone
# happens to hold. A blob that only ever existed on a branch was never shipped to
# any instance, so accepting it lets an unattended update commit over founder
# work that merely resembles someone's WIP. The fleet fans out from
# $SKELETON_BRANCH and only from there, so that is the boundary.
#
# origin/<branch> is preferred over the local branch deliberately: the ASK-762
# preflight already refuses to run unless HEAD equals origin/$SKELETON_BRANCH, so
# the remote ref is the one with a proven meaning. The local fallbacks exist for
# fixtures and clones with no origin, where there is no remote to disagree with.
fleet_ship_ref() {
  local ref
  # Once skeleton-provenance.sh has proven HEAD equals the CONFIGURED remote's branch, HEAD
  # is the ref with the proven meaning; origin/<branch> is only that when origin happens to be
  # the configured remote, which a fork with KIPI_SKELETON_REMOTE set is not (issue #2, PR A).
  if [ "${PROVENANCE_OK:-}" = "1" ]; then
    printf 'HEAD\n'
    return 0
  fi
  for ref in "refs/remotes/origin/$SKELETON_BRANCH" "refs/heads/$SKELETON_BRANCH" HEAD; do
    if git -C "$SCRIPT_DIR" rev-parse --verify --quiet "$ref" >/dev/null 2>&1; then
      printf '%s\n' "$ref"
      return 0
    fi
  done
  return 1
}

# ASK-5851: ONE history pass per run, not one `git rev-list <ref> -- <path>` per file.
# The per-file walk ran 7.5h+ in lessons-daily on 2026-11-27 (282 lesson files, a
# rev-list a second, per instance). The map (path<TAB>blob for every blob ever
# committed) comes from kipi-update-shipped-blobs.py in ~0.3s and is looked up with
# grep.
#
# SET IN THE PARENT SHELL, NEVER INSIDE $(...) (Codex P2 on PR #908). The first cut
# assigned SHIPPED_BLOB_MAP inside a command substitution, so the assignment died with
# the subshell: cleanup never saw the path (a /tmp file per run left behind) and a
# pid-keyed name let a later run with a reused pid read a stale map. The file now comes
# from mktemp, so no name is ever reused, and the ref it was built for is remembered so
# a different ref rebuilds it.
SHIPPED_BLOB_MAP=""
SHIPPED_BLOB_REF=""
# A FAILED BUILD WARNS ONCE PER REF (PR #908 review, ASK-5855). Without this every
# lookup printed the same WARN again: one line per file per instance, thousands of
# identical lines burying the one that mattered. The WARN is cached, not the
# failure (PR #911 review): caching the result let one transient fault make every
# file in every later instance read as ahead. Each call still retries the build,
# which costs one git log pass per scan scope now that lookups are batched.
SHIPPED_BLOB_WARNED_REF=""
shipped_blob_map_ensure() {
  local ship_ref="$1"
  if [ -n "$SHIPPED_BLOB_MAP" ] && [ "$SHIPPED_BLOB_REF" = "$ship_ref" ] &&
      [ -s "$SHIPPED_BLOB_MAP" ]; then
    return 0
  fi
  [ -n "$SHIPPED_BLOB_MAP" ] && rm -f -- "$SHIPPED_BLOB_MAP"
  SHIPPED_BLOB_MAP="$(mktemp "${TMPDIR:-/tmp}/kipi-shipped-blobs.XXXXXX")" || return 1
  SHIPPED_BLOB_REF=""
  # NEVER SILENT (round 2 of PR #908, major). A map that cannot be built makes every
  # file read "not shipped", i.e. "instance ahead", which fires the no-flag voiceloop
  # abandon and blames the instance for a fault in the skeleton's own toolchain.
  # Say what failed on stderr before returning.
  if ! python3 "$SCRIPT_DIR/kipi-update-shipped-blobs.py" "$SCRIPT_DIR" "$ship_ref" \
      > "$SHIPPED_BLOB_MAP" 2>"$SHIPPED_BLOB_MAP.err" || [ ! -s "$SHIPPED_BLOB_MAP" ]; then
    if [ "$SHIPPED_BLOB_WARNED_REF" != "$ship_ref" ]; then
      echo "  WARN: shipped-blob map unavailable for $ship_ref ($(head -c 300 "$SHIPPED_BLOB_MAP.err" 2>/dev/null)); files will read as instance-ahead, which is a skeleton toolchain fault, not instance work" >&2
      SHIPPED_BLOB_WARNED_REF="$ship_ref"
    fi
    rm -f -- "$SHIPPED_BLOB_MAP.err"
    return 1
  fi
  rm -f -- "$SHIPPED_BLOB_MAP.err"
  SHIPPED_BLOB_REF="$ship_ref"
  # A recovery re-arms the WARN, so a fail-recover-fail run says so twice (PR #911 round 2).
  SHIPPED_BLOB_WARNED_REF=""
}

fleet_authored_blob() {
  local rel="$1" file="$2" blob ship_ref
  ship_ref="$(fleet_ship_ref)" || return 1
  blob="$(git -C "$SCRIPT_DIR" hash-object -- "$file" 2>/dev/null || true)"
  [ -n "$blob" ] || return 1
  shipped_blob_map_ensure "$ship_ref" || return 1
  grep -Fxq -- "$rel	$blob" "$SHIPPED_BLOB_MAP"
}

# One reviewed list per project; a parse failure is never an empty list. This repository is
# public, so rows of a project it may not name stand in the same file under ~/.config/kipi.
load_update_holds() {
  local name="$1" root="$2" file
  local parsed="" row rel reason rc=0
  UPDATE_HOLDS=()
  for file in "$SCRIPT_DIR/kipi-update-holds.json" "$HOME/.config/kipi/kipi-update-holds.json"; do
  row="$(python3 - "$file" "$name" <<'PY'
import json, re, sys
def bad(message):
    print("invalid kipi-update-holds.json: " + message, file=sys.stderr)
    raise SystemExit(1)
try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        data = json.load(handle)
except FileNotFoundError:
    raise SystemExit(0)
except (OSError, ValueError) as exc:
    bad(str(exc))
if type(data) is not dict or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
    bad("schema_version must be 1")
if type(data.get("holds")) is not list:
    bad("holds must be a list")
for number, row in enumerate(data["holds"], 1):
    if type(row) is not dict: bad(f"hold {number} is not an object")
    missing = [key for key in ("project", "path", "reason", "since") if key not in row]
    if missing: bad(f"hold {number} missing {', '.join(missing)}")
    if any(type(row[key]) is not str or not row[key].strip() for key in ("project", "path", "reason", "since")):
        bad(f"hold {number} has an empty or non-string value")
    path = row["path"]
    if (path.startswith("/") or path.endswith("/") or ".." in path.split("/")
            or any(char in path for char in "*?[]\t\r\n") or path in ("", ".")):
        bad(f"hold {number} has an unsafe path")
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", row["since"]): bad(f"hold {number} has a non-YYYY-MM-DD since")
    if any(char in row["reason"] for char in "\t\r\n"):
        bad(f"hold {number} has a multiline reason")
    if row["project"] == sys.argv[2]:
        print(path + "\t" + row["reason"])
PY
)" || rc=$?
  [ "$rc" -eq 0 ] || return "$rc"
  parsed="$parsed$row"$'\n'
  done
  while IFS= read -r row; do
    [ -n "$row" ] || continue
    rel="${row%%$'\t'*}"; reason="${row#*$'\t'}"
    if [ ! -f "$root/$rel" ] || fleet_authored_blob "$rel" "$root/$rel" </dev/null; then
      say "  hold not needed: $rel"; continue
    fi
    # The sync commits and pushes what it stages, so a hold covers committed bytes only (review of PR 1974);
    # without one the older guards decide. The .claude copy step reads no holds.
    if [[ "$rel" != q-system/* && "$rel" != plugins/* ]] ||
        ! git -C "$root" cat-file -e "HEAD:$rel" 2>/dev/null || ! git -C "$root" diff --quiet HEAD -- "$rel"; then
      say "  hold not applied: $rel is not committed as it stands, or is outside q-system/ and plugins/"; continue
    fi
    UPDATE_HOLDS+=("$row"); HELD_TOTAL=$((HELD_TOTAL + 1))
    say "  held: $rel ($reason)"
  done <<< "$parsed"
}

# THE ENGINE HAS ONE MORE PROOF: A MERGED PULL REQUEST (ASK-8119). An instance that got the
# voiceloop engine from a branch holds blobs the squash merge left off the fan-out ref, and
# the no-flag refusal then blocked its sync. Only pull requests merged into the fan-out ref
# count, never every ref in the clone: see "SHIPPED" IS THE FAN-OUT BRANCH above. A clone
# without the pull request heads proves nothing more and refuses as before.
MERGED_ENGINE_MAP=""
MERGED_ENGINE_WARNED=0
merged_engine_map_ensure() {
  local ship_ref map
  [ -z "$MERGED_ENGINE_MAP" ] || return 0
  ship_ref="$(fleet_ship_ref)" || return 1
  map="$(mktemp "${TMPDIR:-/tmp}/kipi-merged-engine.XXXXXX")" || return 1
  if ! python3 "$SCRIPT_DIR/kipi-update-shipped-blobs.py" merged "$SCRIPT_DIR" "$ship_ref" \
      plugins/kipi-core/voiceloop > "$map" </dev/null; then
    rm -- "$map"
    [ "$MERGED_ENGINE_WARNED" = "1" ] ||
      echo "  WARN: the merged pull requests could not be read; engine files from them will read as instance-ahead" >&2
    MERGED_ENGINE_WARNED=1
    return 1
  fi
  MERGED_ENGINE_MAP="$map"
}

engine_blob_merged() {
  local rel="$1" file="$2" blob
  blob="$(git -C "$SCRIPT_DIR" hash-object -- "$file" 2>/dev/null </dev/null || true)"
  [ -n "$blob" ] || return 1
  merged_engine_map_ensure || return 1
  grep -Fxq -- "$rel	$blob" "$MERGED_ENGINE_MAP"
}

# INSTALL THE VENDORED HOOKS INTO THE TREE THAT RUNS THEM (ASK-1144).
#
# The fleet updater is the one deterministic, founder-invoked path that already
# exists for "make this machine match the skeleton", so the hook install belongs
# here rather than in a habit somebody has to remember. Before this, a corrected
# destructive-op-deny.sh could be reviewed and merged while ~/.claude/hooks kept
# the stale copy, and nothing reported the gap.
#
# NEVER FATAL TO THE UPDATE. The installer refuses a source that would weaken a
# hook and refuses a short write, and either refusal is worth reading -- but an
# update that aborts 23 instances because one hook did not install is a denial
# of service where a loud warning is the right answer. Same reasoning the
# source-provenance preflight above records for itself.
install_vendored_hooks() {
  local installer="$SCRIPT_DIR/q-system/.q-system/scripts/install-claude-hooks.py"
  [ -f "$installer" ] || return 0
  echo "==> installing vendored hooks into ~/.claude/hooks"
  # REPORT WHAT HAPPENED, NOT A GUESS AT WHY (PR #279 minor).
  #
  # This said "a vendored hook did not install, the guard may be older than the
  # reviewed one" on EVERY non-zero exit -- including a deliberate ratchet
  # refusal, where the installed copy is intact and the SOURCE was rejected.
  # Naming a cause the run has not established is the same defect as the
  # "dead consumer" liveness message fixed in ASK-1146: a confident diagnosis
  # attached to a signal that does not support it.
  #
  # The installer already prints one precise line per hook. Showing that line is
  # both shorter and true.
  # `|| _rc=$?`, NEVER `; _rc=$?`. This file runs under `set -euo pipefail`, so
  # a bare `_out="$(...)"` whose installer exits non-zero kills the whole update
  # right there: no installer line, no WARNING below, exit 1. The "never fatal"
  # contract above was dead code. Found 2026-10-21 when a scratch HOME with no
  # settings.json made the updater die silently before arming any job (ASK-1130).
  local _out _rc=0
  _out="$(python3 "$installer" 2>&1)" || _rc=$?
  printf '%s\n' "$_out"
  if [ "$_rc" -ne 0 ]; then
    echo "WARNING: the hook install reported a problem above (exit $_rc). The guard" >&2
    echo "         running on this machine may not match the reviewed copy. Check with:" >&2
    echo "         python3 $installer --check" >&2
  fi
}

# WIRE THE USER-LEVEL HOOKS EVERY REPO NEEDS (ASK-4948).
#
# A hook wired only in a project's .claude/settings.json never reaches a repo with
# no kipi project settings. chief has none, so its builders read untrimmed Bash
# output and ran 206k to 242k median context. These proposals add a hook block to
# ~/.claude/settings.json through the same applier every .claude/ write goes
# through (additive only, census ratchet, gate suite, revert on a regression), so
# this step cannot weaken a gate. install-claude-hooks.py stays check-only on
# settings.json; the applier is the writer, as for the gmail-trash proposal.
# Re-running is a no-op ("already-applied"). Never fatal, same as the hook install.
USER_LEVEL_PROPOSALS=(
  "wire-tool-output-trim-user.json"
)
apply_user_level_proposals() {
  local applier="$SCRIPT_DIR/q-system/.q-system/scripts/apply-claude-changes.sh"
  [ -f "$applier" ] || return 0
  [ -f "$HOME/.claude/settings.json" ] || { echo "==> no ~/.claude/settings.json, user-level hooks skipped"; return 0; }
  local name proposal _out _rc
  for name in "${USER_LEVEL_PROPOSALS[@]}"; do
    proposal="$SCRIPT_DIR/q-system/.q-system/proposals/$name"
    [ -f "$proposal" ] || continue
    _rc=0
    _out="$(bash "$applier" "$proposal" --root "$HOME" 2>&1)" || _rc=$?
    printf '%s\n' "$_out"
    if [ "$_rc" -ne 0 ]; then
      echo "WARNING: user-level proposal $name did not apply (exit $_rc, line above)." >&2
    fi
  done
}

# LAND THE REVIEWED BACKGROUND WAIT GUARD (ASK-7634).
#
# ~/.claude/settings.json runs it from ~/.config/kipi, and until 2026-12-24 that copy was
# the only one, so a change to it was read by no reviewer. The source is now in gates/.
# Only a machine that already runs the guard gets it: this step wires nothing. The guard's
# own tests decide first, because a broken one could hold or free every agent here. The
# file it replaces stays beside it as .previous.
#
# Never fatal, and not in the exit code either: that is the propagation verdict (see
# JOBS_NOT_ARMED). A warning alone has no reader in the daily run (PR #1680 round 1), so
# an install that did not land goes to Sana's triage through slack-notify.sh, one ticket
# for all repeats, and to the summary. The next install that lands closes the ticket.
WAIT_GUARD_NOT_INSTALLED=""
install_wait_guard() {
  local notify="${KIPI_NOTIFY:-$SCRIPT_DIR/q-system/.q-system/scripts/slack-notify.sh}"
  local alert="kipi-update: the reviewed background wait guard is not installed, this machine still runs the previous one"
  local dir="$SCRIPT_DIR/gates/subagent-bg-wait-guard" name="subagent_bg_wait_guard.py"
  local dst="$HOME/.config/kipi/subagent-bg-wait-guard/hooks/$name"
  [ -f "$dir/$name" ] && [ -f "$dst" ] || return 0
  if cmp -s "$dir/$name" "$dst"; then echo "==> background wait guard: installed copy is the reviewed one"; return 0; fi
  if ! python3 "$dir/test_$name" Guard >/dev/null 2>&1; then
    WAIT_GUARD_NOT_INSTALLED="its tests fail here: python3 $dir/test_$name Guard"
  elif cp -p "$dst" "$dst.previous" && cp "$dir/$name" "$dst.new" && mv -f "$dst.new" "$dst" && cmp -s "$dir/$name" "$dst"; then
    echo "==> background wait guard: installed the reviewed copy"
    bash "$notify" --recovered "$alert" "installed by kipi-update.sh" >/dev/null 2>&1 || true
    return 0
  else
    WAIT_GUARD_NOT_INSTALLED="the copy did not land: compare $dir/$name with $dst"
  fi
  echo "WARNING: background wait guard NOT installed, $WAIT_GUARD_NOT_INSTALLED" >&2
  bash "$notify" "$alert" >/dev/null 2>&1 || echo "WARNING: the alert for it was not filed either" >&2
}

plugin_copy_rsync_flags() {
  local entry row rel
  for entry in "${PLUGIN_COPY_EXCLUDES[@]}"; do
    printf -- '--exclude=%s\n' "${entry%%::*}"
  done
  # openrsync deletes excluded files here; the real copy saves and restores them.
  for row in ${UPDATE_HOLDS[@]+"${UPDATE_HOLDS[@]}"}; do
    rel="${row%%$'\t'*}"
    case "$rel" in
      "plugins/${plugin_name:-}/"*) printf -- '--exclude=/%s\n' "${rel#plugins/${plugin_name:-}/}" ;;
    esac
  done
}

plugin_holds_copy() { # save|restore, instance root, plugin, snapshot root
  local direction="$1" root="$2" plugin="$3" saved="$4" row path rel src dst
  for row in ${UPDATE_HOLDS[@]+"${UPDATE_HOLDS[@]}"}; do
    path="${row%%$'\t'*}"
    case "$path" in "plugins/$plugin/"*) rel="${path#plugins/$plugin/}" ;; *) continue ;; esac
    if [ "$direction" = save ]; then src="$root/$path"; dst="$saved/$plugin/$rel"
    else src="$saved/$plugin/$rel"; dst="$root/$path"
    fi
    mkdir -p "$(dirname "$dst")" && cp -p "$src" "$dst" || return 1
    [ "$direction" = save ] || cmp -s "$src" "$dst" || return 1
  done
}

# "Instance ahead of the skeleton" (sp-1ad08728): a file this run would
# OVERWRITE whose instance copy is content the skeleton never shipped for that
# path. Three times on 2026-09-06 the sync replaced exactly that and the
# instance's own gates went red only after the rsync had landed: the voiceloop
# engine (extra modules), voice-stop-gate.py (five extra defs, founder_typed_text
# among them, port still on an open PR) and voice-lint's BANNED_WORDS (two
# entries removed after measuring the founder's own corpus). Nothing in the
# updater said so beforehand; the dry run listed the files as changes like any
# other and the refusal came from a downstream gate with the damage done.
#
# The question is answered by fleet_authored_blob, the shipped-blob check the
# updater already uses for authorship: bytes equal to ANY skeleton version of
# the path are never "ahead" (a stale instance is behind, not ahead; a hook
# that committed the updater's own bytes is neither). Only content the skeleton
# never shipped counts, which is what makes this language-agnostic: a list, a
# rule, a script all read the same way. The candidate set comes from the same
# itemized rsync previews the real run uses, with the same excludes, so it
# cannot drift from what the run would change.
#
# Report by default, one line per file, and again in the run summary next to
# Updated/Failed, because a 1,100-line dry log hid rewritten=8 for a morning.
# --refuse-instance-ahead turns a hit into an abandon BEFORE the pre-sync
# commit: nothing staged, nothing deleted.
INSTANCE_AHEAD_REPORT=""
INSTANCE_AHEAD_TOTAL=0
INSTANCE_AHEAD_HITS=0
# ASK-2901 (engine parity). The subset of INSTANCE_AHEAD_HITS that sits under
# plugins/kipi-core/voiceloop/. Unlike every other ahead file this one REFUSES
# with no flag: the fleet jobs run without --refuse-instance-ahead, so a report
# alone let the sync overwrite an engine edit made in consulting (the exporter
# reads consulting's copy; the skeleton is the writer, consulting only carries).
# Instance content there that the skeleton never shipped is lost work, never a
# local tuning, so the refusal needs no opt-in.
VOICELOOP_AHEAD_HITS=0

# $1 skeleton source dir for one scope, $2 the instance dir it lands in,
# $3 the scope's skeleton-relative prefix (for fleet_authored_blob),
# $4 the scope's instance-relative prefix ("" at the instance root),
# $5 the instance root (for git ls-files), $6 the instance name,
# $7.. the rsync flags the real run uses for this scope.
# ASK-5855: the scan below COLLECTS candidates first, then asks one batch filter
# (kipi-update-shipped-blobs.py filter: one ls-files, one hash-object
# --stdin-paths, one map read) which of them the old per-file checks would have
# reported. Measured 2026-11-28: rsync -ain itemizes every file whose mtime differs,
# which in the fresh dry-run model is all ~3,000 q-system files, and each one paid
# an ls-files, a hash-object subshell and a grep, serially, per instance.
# Records are kind<TAB>shown<TAB>blob_rel<TAB>file<TAB>skel_file.
instance_ahead_scan() {
  local src="$1" dest="$2" skel_rel="$3" inst_rel="$4" root="$5" name="$6"
  shift 6
  [ -d "$src" ] && [ -d "$dest" ] || return 0
  # NO TEMP FILES HERE (PR #911 review, major). A first cut staged candidates in
  # mktemp files and returned 0 when mktemp failed, which reads exactly like
  # "nothing ahead": a full TMPDIR switched off the voiceloop no-flag refusal.
  # Variables and /dev/fd process substitution need no disk.
  local candidates survivors ship_ref map=""
  candidates="$(instance_ahead_candidates "$src" "$dest" "$skel_rel" "$inst_rel" "$@")"
  [ -n "$candidates" ] || return 0
  # The map is built in THIS shell (never in $(...), PR #908 P2), and only when
  # there is something to look up, as fleet_authored_blob did.
  if ship_ref="$(fleet_ship_ref)" && shipped_blob_map_ensure "$ship_ref"; then
    map="$SHIPPED_BLOB_MAP"
  fi
  if ! survivors="$(printf '%s\n' "$candidates" | instance_ahead_batch_filter "$root" "$map")"; then
    # Never a silent drop: a filter that could not answer falls back to the
    # per-file checks, which are slow but were the shipped behaviour. The
    # fallback runs in this shell so fleet_authored_blob's map stays here too.
    echo "  WARN: batch instance-ahead filter failed; checking file by file" >&2
    instance_ahead_filter_per_file "$root" < <(printf '%s\n' "$candidates")
    survivors="$AHEAD_KEPT"
  fi
  [ -n "$survivors" ] || return 0
  instance_ahead_report "$name" < <(printf '%s\n' "$survivors")
}

instance_ahead_batch_filter() {
  python3 "$SCRIPT_DIR/kipi-update-shipped-blobs.py" filter "$SCRIPT_DIR" "$1" "$2"
}

# Sets AHEAD_KEPT (a global, so the caller needs no subshell) to the records the
# old per-file loop would have reported.
AHEAD_KEPT=""
instance_ahead_filter_per_file() {
  local root="$1" kind shown blob_rel file skel_file
  AHEAD_KEPT=""
  while IFS=$'\t' read -r kind shown blob_rel file skel_file; do
    [ -n "$kind" ] || continue
    git -C "$root" ls-files --error-unmatch -- "$shown" >/dev/null 2>&1 || continue
    fleet_authored_blob "$blob_rel" "$file" </dev/null && continue
    AHEAD_KEPT="$AHEAD_KEPT$kind	$shown	$blob_rel	$file	$skel_file
"
  done
}

instance_ahead_report() {
  local name="$1" kind shown blob_rel file skel_file detail
  while IFS=$'\t' read -r kind shown blob_rel file skel_file; do
    # A blank line is no record: the fallback's AHEAD_KEPT ends in a newline.
    [ -n "$kind" ] || continue
    if [ "$kind" = "del" ]; then
      echo "  instance ahead: $shown (instance-only file; the sync would delete it)"
      INSTANCE_AHEAD_HITS=$((INSTANCE_AHEAD_HITS + 1))
      INSTANCE_AHEAD_TOTAL=$((INSTANCE_AHEAD_TOTAL + 1))
      VOICELOOP_AHEAD_HITS=$((VOICELOOP_AHEAD_HITS + 1))
      INSTANCE_AHEAD_REPORT="$INSTANCE_AHEAD_REPORT
    - $name: $shown (instance-only file; the sync would delete it)"
      continue
    fi
    # Below the deletion branch on purpose: a deletion takes the only copy.
    case "$blob_rel" in
      plugins/kipi-core/voiceloop/*) if engine_blob_merged "$blob_rel" "$file"; then continue; fi ;;
    esac
    detail="$(python3 "$SCRIPT_DIR/kipi-update-instance-ahead.py" "$file" "$skel_file" 2>/dev/null </dev/null)" \
      || detail="differs"
    echo "  instance ahead: $shown ($detail)"
    INSTANCE_AHEAD_HITS=$((INSTANCE_AHEAD_HITS + 1))
    INSTANCE_AHEAD_TOTAL=$((INSTANCE_AHEAD_TOTAL + 1))
    case "$shown" in
      plugins/kipi-core/voiceloop/*) VOICELOOP_AHEAD_HITS=$((VOICELOOP_AHEAD_HITS + 1)) ;;
    esac
    INSTANCE_AHEAD_REPORT="$INSTANCE_AHEAD_REPORT
    - $name: $shown ($detail)"
  done
}

# Prints one record per rsync line the old loop would have checked, in rsync order.
instance_ahead_candidates() {
  local src="$1" dest="$2" skel_rel="$3" inst_rel="$4"
  shift 4
  local line rel inst_file skel_file shown
  while IFS= read -r line; do
    case "$line" in
      '*deleting'*)
        # Codex P1 on PR 836: an instance-only engine file (a rules file, a
        # fixture) is a DELETION record, not a '>f' one, so the counter never
        # saw it and the real run's --delete removed it silently. Only the engine
        # path refuses on a deletion; every other plugin's deletions stay quiet.
        rel="${line#*deleting}"
        rel="${rel#"${rel%%[! ]*}"}"
        shown="$rel"
        [ -n "$inst_rel" ] && shown="$inst_rel/$rel"
        is_held_path "$shown" && continue
        case "$shown" in
          */) continue ;;
          plugins/kipi-core/voiceloop/*) ;;
          *) continue ;;
        esac
        # Tracked only, and round 2 of PR 836: a file the skeleton SHIPPED and
        # later removed is a skeleton-intended deletion, byte-equal to a shipped
        # blob, and must propagate. Only instance-authored content is ahead (same
        # question as the '>f' branch below). Both checks run in the batch filter.
        printf 'del\t%s\t%s\t%s\t\n' "$shown" "$skel_rel/$rel" "$dest/$rel"
        continue ;;
      '>f+++++++++'*) continue ;;
      '>f'*) ;;
      *) continue ;;
    esac
    rel="${line#* }"
    inst_file="$dest/$rel"
    skel_file="$src/$rel"
    [ -f "$inst_file" ] && [ -f "$skel_file" ] || continue
    shown="$rel"
    [ -n "$inst_rel" ] && shown="$inst_rel/$rel"
    is_held_path "$shown" && continue
    # Tracked only: an untracked or unstaged local edit is the dirty guard's
    # business further down, and it refuses the whole instance. The tracked and
    # shipped-blob checks run in the batch filter.
    printf 'mod\t%s\t%s\t%s\t%s\n' "$shown" "$skel_rel/$rel" "$inst_file" "$skel_file"
  done < <(rsync -ain "$src/" "$dest/" "$@" 2>/dev/null || true)
}

# The skeleton's committed q-system/, unpacked into the empty folder $1.
#
# THROUGH A FILE, NEVER `git archive | tar` (ASK-7854). tar stops at the archive's end
# marker while git may still be writing the padding behind it; git then takes SIGPIPE and
# pipefail reports a COMPLETE export as failed. Measured 2026-12-23 on a busy machine:
# 14 of 1600 exports, git 141, tar 0, every file there. The instance was then counted as
# Failed and kept its old version, and the instance-ahead scan was skipped.
export_q_system() {
  local dest="$1" tarball rc=0
  tarball="$(mktemp)" || return 1
  { git -C "$SCRIPT_DIR" archive --format=tar -o "$tarball" HEAD -- q-system/ \
      && tar -x -f "$tarball" -C "$dest"; } || rc=1
  rm -- "$tarball"
  return "$rc"
}

# Every scope the run writes, from the same sources: the skeleton's committed
# q-system/ (git archive HEAD, as the real sync uses), each managed plugin from
# the working tree (as the plugins rsync uses), and the three .claude/ md dirs
# (copied per file). $1 instance path, $2 subtree prefix, $3 instance name.
instance_ahead_preflight() {
  local path="$1" prefix="$2" name="$3" src_tmp dest kind
  INSTANCE_AHEAD_HITS=0
  VOICELOOP_AHEAD_HITS=0
  src_tmp="$(mktemp -d)"
  if export_q_system "$src_tmp"; then
    dest="$path"
    [ -n "$prefix" ] && dest="$path/$prefix"
    # shellcheck disable=SC2046
    instance_ahead_scan "$src_tmp/q-system" "$dest" "q-system" "$prefix" "$path" "$name" \
      $(rsync_owned_excludes)
  else
    echo "  WARN: instance-ahead scan skipped for q-system (archive export failed)"
  fi
  rm -r -- "$src_tmp"
  if [ -d "$SKELETON_PLUGIN_ROOT" ]; then
    while IFS= read -r -d '' plugin_name; do
      # shellcheck disable=SC2046
      instance_ahead_scan "$SKELETON_PLUGIN_ROOT/$plugin_name" "$path/plugins/$plugin_name" \
        "plugins/$plugin_name" "plugins/$plugin_name" "$path" "$name" --delete $(plugin_copy_rsync_flags)
    done < <(managed_plugin_names)
  fi
  for kind in agents output-styles rules; do
    instance_ahead_scan "$SCRIPT_DIR/.claude/$kind" "$path/.claude/$kind" ".claude/$kind" \
      ".claude/$kind" "$path" "$name" --include='*.md' --exclude='*'
  done
}

plugin_copy_filter_regex() {
  local entry out=""
  for entry in "${PLUGIN_COPY_EXCLUDES[@]}"; do
    out="${out:+$out|}${entry#*::}"
  done
  printf '%s\n' "$out"
}

SYSTEM_OWNED_PATHS=(
  "q-system/memory/.sycophancy-monthly-stamp"
  "q-system/.q-system/claude-integrity-baseline.json"
  ".claude/state/stop-gate-firings.json"
)

# INSTANCE-LOCAL, AND COMMITTING IT IS WHAT DESTROYS IT (measured 2026-08-14, 6 instances).
#
# Measured 2026-08-14: 6 instances lost their integrity baseline to `kipi update`
# and the tripwire then refused EVERY tool call on them
# (claude-integrity-tripwire.py: "BASELINE MISSING on an armed tree", exit 2).
# The chain is a loop this file closes on itself:
#
#   1. the block below COMMITS the baseline, so it becomes tracked;
#   2. the skeleton's `git archive HEAD` does not contain it (.gitignore:116 --
#      it is instance-local by ASK-282, and a shared baseline can never match a
#      per-instance .claude/settings.json);
#   3. kipi-update-preserve-scan.py rule 3 protects only paths the skeleton NEVER
#      tracked. The skeleton DID track this one (e25734cb / 629d01b2) and then
#      deleted it, so the scan reads a deliberate skeleton deletion and correctly
#      lets `rsync --delete` propagate it.
#
# Step 3 is not the bug and must not be "fixed": a never-delete exemption there
# would make preserve-scan lie about its own rule, which exists so real skeleton
# deletions reach the fleet. The two instances that escaped did so only because
# their baseline was still untracked, which is the state this list restores.
#
# It is a SEPARATE list applied AFTER both feeders, not an edit to the array
# above, and that is the whole point. Two independent things append to
# sys_owned_dirty: this hand list, and auto-commit.py --system-state, which
# classifies the entire tree. Removing the path from the array alone leaves the
# classifier free to re-add it -- and the classifier demonstrably does exactly
# that, having committed .claude-integrity-armed (a path this array never named)
# during the same 2026-08-14 sweep. One filter, past both, or it is not a fix.
SYSTEM_NEVER_COMMIT=(
  "q-system/.q-system/claude-integrity-baseline.json"
  "q-system/.q-system/claude-integrity-baseline.json.lock"
  # THE COMMENT ABOVE NAMED THIS PATH AND THE ARRAY DID NOT, AND THAT GAP COST
  # 13 OF 22 INSTANCES (measured 2026-08-14 by fleet-reach-audit.py, ASK-797).
  #
  # The marker's one line is a TIMESTAMP -- "armed 2026-08-14T20:13:59Z" -- that
  # claude-integrity-tripwire.py rewrites every time it arms. So committing it is
  # not merely untidy, it is self-poisoning, and the run that does it is the run
  # that blocks the next one:
  #
  #   13:10  this updater commits the marker as system state
  #   20:13  the tripwire arms and rewrites the timestamp
  #   next run: tracked, dirty, inside the synced prefix -> the dirty-tree guard
  #             refuses, forever, and the instance never receives another update
  #
  # Verified in two registered instances (commits bdcf7a2 and 50040a6): the sole
  # commit that ever added the path is this updater's own "commit system-written
  # state before skeleton sync". Nothing founder-authored is in the loop at all.
  #
  # The skeleton has gitignored this path since .gitignore:123 and has never
  # tracked it. Instances only carry it tracked because auto-commit.py classifies
  # it as `chore` exhaust and no filter stopped the commit -- which is exactly the
  # "one filter, past both" the comment above demands. Naming it here puts it past
  # both: the classifier can still propose it, and the chokepoint now declines.
  "q-system/.q-system/.claude-integrity-armed"
)
# Skeleton-managed plugin dirs are appended at run time from the SAME
# enumeration the sync itself uses (managed_plugin_names), never as a blanket
# "plugins" entry. The blanket version classified the WHOLE tree as system-owned
# and would have committed founder edits inside an instance-LOCAL plugin, which
# the sync does not manage (Codex review, PR #98 round 2). One enumeration, one
# meaning of "managed".
#
# Consequence, accepted deliberately: an ORPHANED plugin dir -- one an older
# skeleton shipped and a newer one dropped, e.g. plugins/memory-lifecycle -- is
# no longer covered, so it still blocks that instance. That is the right answer.
# An orphan is genuinely ambiguous (is it founder-adopted or dead weight?) and
# now gets NAMED in the run summary instead of silently skipped.
system_owned_paths_for_run() {
  local plugin_name
  printf '%s\n' "${SYSTEM_OWNED_PATHS[@]}"
  while IFS= read -r -d '' plugin_name; do
    printf 'plugins/%s\n' "$plugin_name"
  done < <(managed_plugin_names)
}
FAILED_NAMES=""
INSTANCE_FAIL_NOTE=""
FAILED_IDS=""

MODEL_SKIPPED_ROOT=""
MODEL_SKIPPED_PATHS=()

model_skip_scan() {
  local instance_root="$1" nested_git nested_rel
  [ "$MODEL_SKIPPED_ROOT" = "$instance_root" ] && return 0
  MODEL_SKIPPED_PATHS=()
  while IFS= read -r nested_git; do
    nested_rel="${nested_git#"$instance_root"/}"
    nested_rel="${nested_rel%/.git}"
    [ -n "$nested_rel" ] || continue
    [ "$nested_rel" != "$nested_git" ] || continue
    # Tracked-ness is the line, not nested-ness. A SUBMODULE is a gitlink in
    # this repo's index (mode 160000), so dropping it from the model makes git
    # report it DELETED and the dirty-tree guard refuses -- the instance can
    # never update. A separate project that merely lives under this path is
    # untracked, and skipping it is the whole point.
    #
    # Scar 2026-07-25: the exclusion shipped without this check and bricked
    # client_d, which carries three submodules under q-investigate/tools/.
    if git -C "$instance_root" ls-files --error-unmatch -- "$nested_rel" \
        >/dev/null 2>&1; then
      continue
    fi
    MODEL_SKIPPED_PATHS+=("$nested_rel")
  done < <(find "$instance_root" -mindepth 2 -maxdepth 5 -name .git -print 2>/dev/null)
  MODEL_SKIPPED_ROOT="$instance_root"
}

# Projection A of that one scan. It carries `.git` and the walk's projection
# does NOT, on purpose: the model receives .git by `cp -a` on the has-a-.git
# branch only, so the rsync must never copy it while the walk must still vet
# the instance's own .git -- a dangling link at .git/hooks/* is refused today
# and must stay refused. Collapsing the two into one list would either delete
# that refusal or leave them divergent, which is the defect this replaces.
# Projection B is MODEL_SKIPPED_PATHS itself, read directly by the walk.
model_rsync_excludes() {
  local instance_root="$1" nested_rel
  # Re-enters the one scan rather than trusting the caller to have run it, so
  # the projection cannot be built against a stale or unpopulated list. The
  # scan is cached per root, so this costs nothing on the second call.
  model_skip_scan "$instance_root"
  # BUILD CACHES ARE NOT STATE. The model exists to preview what the skeleton
  # sync would do, and the sync never touches these -- copying them is pure
  # cost. Measured 2026-08-04: the accountant instance carried an 8.7G
  # src-tauri/target tree, the copy hit "No space left on device" at 92% disk,
  # and the instance reported FAILED in --dry while the real run had updated it
  # fine. So --dry manufactured a false failure out of disk pressure alone.
  # Every path here is regenerable by its own toolchain and gitignored.
  MODEL_EXCLUDES=(--exclude=".git")
  # sp-f6733ee3. The comment above says "every path here is regenerable by its
  # own toolchain and gitignored". That is false for some instances, and the
  # exclusion list is the only thing that believed it. Measured 2026-08-10:
  # gtm-partner TRACKS 28 files under these names (build/index.html,
  # build/styles.css, a design-room template's build/art/, a released
  # dist/ tarball) and interview-coach tracks 1. Stripping a TRACKED file from
  # the model makes the model's git see it as deleted, so --dry reports a
  # deletion that the real sync would never perform.
  #
  # A fix that relocated its own bug: sp-b2f16971 (the model copied 8.7G of
  # caches) was closed by ADDING this list, and the list is what manufactures
  # the false deletions. So the test is not the name, it is whether git tracks
  # anything there. Untracked caches -- the 8.7G that motivated the list -- are
  # still stripped, which is the whole point of keeping the list at all.
  local instance_tracked tracked_nl cache_dir
  instance_tracked="$(git -C "$1" ls-files 2>/dev/null || true)"
  # Leading newline so a first-line match and a mid-path match use one pattern.
  # A `case` glob rather than `printf | grep -q`: grep -q closes the pipe on its
  # first match, the writer takes SIGPIPE, and pipefail reports 141 for the
  # whole pipeline -- which would silently invert this test.
  tracked_nl=$'\n'"$instance_tracked"
  for cache_dir in target node_modules .venv venv __pycache__ .next dist build .pytest_cache .mypy_cache .ruff_cache; do
    case "$tracked_nl" in
      *$'\n'"$cache_dir"/*|*"/$cache_dir"/*)
        # Tracked content lives here. Excluding it would fake a deletion.
        continue
        ;;
    esac
    MODEL_EXCLUDES+=(--exclude="$cache_dir/")
  done
  for nested_rel in ${MODEL_SKIPPED_PATHS[@]+"${MODEL_SKIPPED_PATHS[@]}"}; do
    MODEL_EXCLUDES+=(--exclude="/$nested_rel/")
  done
}

timing_mark skeleton-preflights-begin
echo "=== Kipi System Update ==="
echo "Remote: $SKELETON_REMOTE"
echo "Branch: $SKELETON_BRANCH"
[ "$DRY_RUN" = "--dry-run" ] && echo "MODE: DRY RUN (no changes)"
echo ""

# The DRY RUN half runs here because it only READS. The install itself is
# deliberately further down, after the source-provenance preflight -- see the
# call site below.
if [ "$DRY_RUN" = "--dry-run" ]; then
  _hook_installer="$SCRIPT_DIR/q-system/.q-system/scripts/install-claude-hooks.py"
  [ -f "$_hook_installer" ] && python3 "$_hook_installer" --check || true
  echo ""
fi

# Preflight: refuse to propagate if an enforcement hook is wired in the skeleton's
# runtime .claude/settings.json but missing from settings-template.json -- it would
# ship its SCRIPT to the fleet while the SWITCH never propagates (instances rebuild
# settings from the template only). Scar 2026-06-30: 8 hooks ran dead in 18/18
# instances exactly this way (lessons-validator, wiring-check, +6).
SYNC_CHECK="$SCRIPT_DIR/q-system/.q-system/scripts/settings-template-sync-check.py"
if [ -f "$SYNC_CHECK" ]; then
  if ! CLAUDE_PROJECT_DIR="$SCRIPT_DIR" python3 "$SYNC_CHECK" --check; then
    echo ""
    echo "ABORT: .claude/settings.json and settings-template.json are out of sync (above)."
    echo "Add the stranded hook(s) to settings-template.json before propagating,"
    echo "or kipi update would ship dead enforcement to every instance."
    exit 1
  fi
fi

# Preflight: refuse to fan a leaked instance fact out to every instance.
#
# NOT wrapped in `[ -f "$LEAK_GATE" ]`, unlike the settings check directly
# above. That guard turns a DELETED script into a green run, which is the exact
# failure this gate exists to prevent, one level up: the gate's own absence
# must stop the fleet, not wave it through. A leak caught after the fan-out is
# a post-mortem -- 23 repos already hold the fact, each in a commit.
LEAK_GATE="$SCRIPT_DIR/q-system/.q-system/scripts/propagation-leak-gate.py"
if [ ! -f "$LEAK_GATE" ]; then
  echo ""
  echo "ABORT: propagation leak gate missing at $LEAK_GATE"
  echo "It is fail-closed on purpose. Restore it or revert; do not proceed"
  echo "with 23 instances unchecked."
  exit 1
fi

# The model helpers sit BELOW the leak gate's first mention on purpose:
# test-propagation-entrypoints.py reads top-level source order as execution
# order, and a copy primitive above the gate reads as a copy before the gate.
# LARGE FILES ARE CLONED, NOT BYTE-COPIED (ASK-5898). Scar 2026-11-28:
# one client instance is 20 GB, 14.8 GB of it in 2,746 files over 1 MB (case
# evidence captures), plus a 2.4 GB .git. The model byte-copied all of it, took
# the disk from 9 GB free to 0.6 GB, rsync died with "No space left on device",
# and a review in another lane hit the 5 GB worktree floor while the disk was
# full. Leaving untracked bulk out would change what the model's git and its
# digest see, so MODELED_FINAL_TREE could drift; an APFS clone keeps the model
# byte-identical at near-zero disk cost and a write into it never reaches the
# source (copy-on-write, unlike a hardlink, which the sync's writes would follow
# straight into production). Off APFS, or across volumes, cp falls back to a byte
# copy, so the preflight below counts those bytes instead of pretending.
MODEL_CLONE_MIN_BYTES=1048576
# The same 5 GB the worktree floor (refuse_worktree_below_gb) holds: the model
# must never be the thing that pushes another lane under it.
MODEL_FREE_FLOOR_KB=$((5 * 1024 * 1024))
# GNU cp has no -c, so the clone flag exists on Darwin only (CI runs Ubuntu).
MODEL_CP_CLONE=()
if [ "$(uname -s)" = "Darwin" ]; then MODEL_CP_CLONE=(-c); fi

# 0 when a cp -c from $1 into $2 is a real clone: macOS, same device, APFS.
model_can_clone() {
  [ "$(uname -s)" = "Darwin" ] || return 1
  [ "$(stat -f %d "$1" 2>/dev/null)" = "$(stat -f %d "$2" 2>/dev/null)" ] || return 1  # portability-lint-skip: Darwin-only branch, uname checked above
  [ -n "$(df -T apfs "$2" 2>/dev/null | tail -n +2)" ]
}

# ASK-5863: the three awks that read rsync's file list run under LC_ALL=C (the df awk
# in model_space_preflight reads no names and is left alone). In a UTF-8 locale macOS
# awk dies with "multibyte conversion failure" on rsync's partly escaped rendering of
# a valid 4-byte name (a venv's U+1D70B "pi-thon" alias), model_plan_copy returned 1,
# and three of 13 instances printed "could not list the tree" and got no
# MODELED_FINAL_TREE in the 2026-12-05 fleet dry run. The lists only split on the first
# space and test a trailing slash, so bytes are enough.
# One listing pass over what the model rsync would copy, with the same
# MODEL_EXCLUDES, so the estimate and the copy cannot disagree about the tree.
# Sets MODEL_SMALL_KB (byte-copied by rsync), MODEL_LARGE_KB and
# MODEL_LARGE_COUNT (handed to cp -c), and writes the large names to $2/large-files.
model_plan_copy() {
  local src="$1" scratch="$2" plan
  mkdir -p "$scratch/plan-empty" || return 1
  rsync -a -n --out-format='%l %n' "${MODEL_EXCLUDES[@]}" "$src/" \
    "$scratch/plan-empty/" > "$scratch/plan-list" || return 1
  : > "$scratch/large-files" || return 1
  plan="$(LC_ALL=C awk -v t="$MODEL_CLONE_MIN_BYTES" -v out="$scratch/large-files" '
    { size = $1 + 0; name = substr($0, index($0, " ") + 1)
      if (name ~ /\/$/) next
      # Small files count by the 4 KB block they occupy, not apparent size:
      # 20,000 one-byte files estimated 20 KB and used 87 MB (PR #931 review, finding 3).
      if (size > t) { large += size; n++; print name > out } else small += int((size + 4095) / 4096) * 4096 }
    END { printf "%d %d %d\n", (small + 1023) / 1024, (large + 1023) / 1024, n }
  ' "$scratch/plan-list")" || return 1
  read -r MODEL_SMALL_KB MODEL_LARGE_KB MODEL_LARGE_COUNT <<< "$plan"
}

# Copy $1 into $2 the way the model needs: rsync for small files, a clone for
# the large ones model_plan_copy listed in $3. Prints the bytes rsync really
# wrote, so the "byte-copied" line is measured, not restated from the plan.
model_copy_tree() {
  local src="$1" dst="$2" large="$3" rel copied cloned=0
  rsync -a --delete --max-size="$MODEL_CLONE_MIN_BYTES" --out-format='%l %n' \
    "${MODEL_EXCLUDES[@]}" "$src/" "$dst/" > "$dst.copied" || return 1
  copied="$(LC_ALL=C awk '{ n = substr($0, index($0, " ") + 1); if (n !~ /\/$/) s += $1 }
    END { printf "%d", (s + 1023) / 1024 }' "$dst.copied")"
  while IFS= read -r rel; do
    [ -n "$rel" ] || continue
    # Only regular files: rsync already carried links and anything else.
    [ -f "$src/$rel" ] && [ ! -L "$src/$rel" ] || continue
    cloned=$((cloned + 1))
    mkdir -p "$(dirname "$dst/$rel")" || return 1
    # Clone to a side name, then rename: cp -c onto an existing checked-out file
    # would write its bytes into that file instead of cloning.
    cp ${MODEL_CP_CLONE[@]+"${MODEL_CP_CLONE[@]}"} -p "$src/$rel" "$dst/$rel.kipi-clone" || return 1
    mv -f "$dst/$rel.kipi-clone" "$dst/$rel" || return 1
  done < "$large"
  # Catch-up pass with no size filter (PR #931 review, finding 2 and the nit):
  # a file that grew past 1 MB after the listing was skipped by --max-size and
  # was in no clone list, and a small "<name>.kipi-clone" beside a large <name>
  # was overwritten by the side name. rsync's quick check skips every file
  # already in place (clones keep size and mtime), so this copies only those.
  rsync -a --delete --out-format='%l %n' "${MODEL_EXCLUDES[@]}" "$src/" "$dst/" \
    > "$dst.copied2" || return 1
  copied=$((copied + $(LC_ALL=C awk '{ n = substr($0, index($0, " ") + 1); if (n !~ /\/$/) s += $1 }
    END { printf "%d", (s + 1023) / 1024 }' "$dst.copied2")))
  # A name the line-based list could not carry (a newline in it) would be left
  # out of the model silently and read as a deletion. Fail loudly instead.
  if [ "$cloned" != "$MODEL_LARGE_COUNT" ]; then
    echo "  dry-run model: cloned $cloned of $MODEL_LARGE_COUNT large file(s); a listed file vanished during the copy, or its name has a newline the list cannot carry" >&2
    return 1
  fi
  echo "  dry-run model: byte-copied ${copied} KB, cloned $MODEL_LARGE_COUNT file(s) over 1 MB ($MODEL_LARGE_KB KB)"
}

# Refuse BEFORE copying when the model would push free space under the floor.
# $1 source tree, $2 scratch root, $3 extra KB the .git copy will byte-write.
# KIPI_DRY_MODEL_FREE_KB lets the fixture test fake a fuller disk. It can only
# LOWER the measured value (PR #931 review, minor 1): a stray large value in the
# environment must never switch the refusal off.
model_space_preflight() {
  local src="$1" scratch="$2" git_kb="$3" need free fake
  need=$((MODEL_SMALL_KB + git_kb))
  model_can_clone "$src" "$scratch" || need=$((need + MODEL_LARGE_KB))
  free="$(df -k "$scratch" 2>/dev/null | awk 'NR == 2 { print $4 }' || true)"
  case "$free" in ''|*[!0-9]*)
    MODEL_SPACE_REASON="could not measure free disk space under $scratch"; return 1 ;;
  esac
  fake="${KIPI_DRY_MODEL_FREE_KB:-}"
  case "$fake" in ''|*[!0-9]*) ;; *) [ "$fake" -lt "$free" ] && free="$fake" ;; esac
  echo "  dry-run model: needs ~${need} KB of disk, ${free} KB free, floor ${MODEL_FREE_FLOOR_KB} KB"
  if [ $((need + MODEL_FREE_FLOOR_KB)) -gt "$free" ]; then
    MODEL_SPACE_REASON="model needs ~${need} KB but only ${free} KB is free and ${MODEL_FREE_FLOOR_KB} KB must stay free (the 5 GB floor); refusing instead of filling the disk"
    return 1
  fi
}

# The gate reads the INDEX; this sync copies HEAD via `git archive`. Staging a
# fix without committing it decouples the two and HEAD wins, so the gate clears
# bytes nobody is propagating while the leak ships. Worse, a `git rm --cached`
# file has NO index entry at all and is never even enumerated. Refuse the
# divergence rather than scan the wrong tree.
if ! git -C "$SCRIPT_DIR" diff --cached --quiet HEAD -- q-system/ 2>/dev/null; then
  echo ""
  echo "ABORT: q-system/ is staged but not committed."
  echo "The leak gate scans the index and this sync copies HEAD, so they must"
  echo "agree. Commit or reset q-system/ before propagating."
  exit 1
fi

# Proof of EXECUTION, not proof of existence. `[ ! -f ]` above only closes the
# deleted case: a zero-byte .py is a valid program that exits 0, so a truncated
# or comment-only gate would pass with no output at all -- quieter, and likelier
# (interrupted write, bad merge, full disk), than deletion. Require the gate to
# state its own verdict before its exit code is believed.
# `if` form, not a bare assignment: under `set -e` a failing command
# substitution kills the script AT the assignment, so the gate's own abort
# message would never print and the run would die silent.
if LEAK_OUT="$(python3 "$LEAK_GATE" --check --repo-root "$SCRIPT_DIR" 2>&1)"; then
  LEAK_RC=0
else
  LEAK_RC=$?
fi
printf '%s\n' "$LEAK_OUT"
if ! grep -q "^propagation leak gate: " <<<"$LEAK_OUT"; then
  echo ""
  echo "ABORT: the propagation leak gate did not report a verdict."
  echo "It exists but did not run as a gate. Restore it or revert; do not"
  echo "proceed with 23 instances unchecked."
  exit 1
fi
if [ "$LEAK_RC" -ne 0 ]; then
  echo ""
  echo "ABORT: a fact absent from the propagation baseline would be copied into"
  echo "every instance (named above). Remove it, replace it with a placeholder,"
  echo "or re-baseline explicitly after a human reads each new entry."
  exit 1
fi

# Preflight: the bytes fanned out must be the bytes that were reviewed.
#
# q-system/ is copied with `git archive` from HEAD, and the two checks above
# refuse when the index and HEAD disagree. `.claude/` and `plugins/` get no
# such protection: they rsync from $SCRIPT_DIR -- the WORKING TREE, on whatever
# branch it is checked out on. Nothing asked which branch that was.
#
# Scar 2026-08-14 (sp-ea9c1628): kipi-system sat on sana/ask-728-plugin-parity
# holding an uncommitted partial forward-port of voiceloop/selector.py -- the
# nearest-length ranking without the anchor-survives fix Codex caught in #147
# and main already carried. A run from that state writes code strictly OLDER
# than main into every config-sync instance and prints PASS. Silent, plausible,
# and 23 repos wide; hence a preflight rather than a habit.
#
# Two halves, deliberately different in what they need:
#
#   DIRTY runs always. Staleness against HEAD needs no remote to be wrong, and
#   an untracked file under plugins/ rsyncs just as happily as a tracked one --
#   `git diff` is blind to it, so it is asked for by name.
#
#   BRANCH arms only when an `origin` remote exists. SKELETON_BRANCH names a
#   branch ON origin; a repo with no origin has no main to be stale against,
#   and every kipi-update fixture in q-system/.q-system/scripts/test/ is
#   exactly that repo. It announces the disarm rather than going quiet, because
#   a silent guard is indistinguishable from one that passed.
#
# Pinned by test-kipi-update-source-provenance.sh.
# SCOPED TO WHAT ACTUALLY RSYNCS, not to `.claude/` wholesale. The config sync
# copies .claude/{agents,output-styles,rules}/*.md and .claude/settings.json --
# nothing else under .claude/ ever reaches an instance. A wholesale check would
# abort on .claude/worktrees/ and settings.local.json, which protect nothing and
# would get the guard switched off. (The worktrees dir is ignored only in this
# clone's .git/info/exclude, so on a fresh clone the wholesale form fires on the
# repo's own worktree convention.) plugins/ stays whole: the syncer walks each
# managed plugin with `find`, so an untracked file inside one is copied too.
# IGNORED IS NOT ABSENT (Codex review of #149 round 3, major). `git status` hides
# ignored files by default, but rsync does not: the plugin copy excludes only
# .git/, __pycache__/, *.pyc, .venv/ and .pytest_cache/, so a gitignored
# plugins/<name>/.env goes to all 23 instances. That is not hypothetical --
# `.gitignore:3` is `*.env` and kipi-design's cip/generate.py reads a plugin-root
# .env for API keys. A guard that claims to cover what rsyncs has to look where
# rsync looks, so plugins/ is scanned with --ignored=matching and then filtered
# by the SAME five exclusions the rsync uses. Measured on this repo the day it
# was written: 0 such files, so the guard arrives green and fires on the next one.
#
# The .claude half is the mirror-image mistake, caught as a minor in the same
# round: it was recursive where the copy is a flat `*.md` glob, so a nested or
# non-md file raised an alarm nothing could act on. `:(glob)` makes `*` stop at
# the directory separator; a bare pathspec would let it match subdirectories and
# re-widen the very scope this narrows.
SYNC_SCOPE_DIRTY="$(
  {
    git -C "$SCRIPT_DIR" status --porcelain -- \
      ':(glob).claude/agents/*.md' \
      ':(glob).claude/output-styles/*.md' \
      ':(glob).claude/rules/*.md' \
      .claude/settings.json 2>/dev/null || true
    git -C "$SCRIPT_DIR" status --porcelain --ignored=matching -- plugins \
      2>/dev/null || true
  } | sed 's/^...//' \
    | grep -vE "$(plugin_copy_filter_regex)" || true
)"
if [ -n "$SYNC_SCOPE_DIRTY" ]; then
  echo ""
  echo "ABORT: the skeleton's .claude/ or plugins/ is not committed."
  echo "These rsync from the working tree, so every line below would reach all"
  echo "registered instances without ever having passed a review:"
  printf '%s\n' "$SYNC_SCOPE_DIRTY" | sed 's/^/  /'
  echo "Commit them, or restore them from ${SKELETON_BRANCH}, before propagating."
  exit 1
fi

# ARMED BY THE OVERRIDE TOO, NOT ONLY BY `origin` (ASK-2935, Codex P1 on PR #555). The
# override names a remote to prove against, so "nothing to be stale against" is false
# whenever it is set. Gated on origin alone, a checkout with the override and no origin
# printed DISARMED and fanned an unproven HEAD to every instance.
if [ -n "${KIPI_SKELETON_REMOTE:-}" ] || git -C "$SCRIPT_DIR" remote get-url origin >/dev/null 2>&1; then
  SKELETON_HEAD_BRANCH="$(git -C "$SCRIPT_DIR" symbolic-ref --short -q HEAD || true)"
  # A DETACHED HEAD GOES TO THE PROOF, NOT TO A REFUSAL (ASK-7953). A checkout pinned to
  # origin/main is detached by construction, and refusing its shape is what kept this job in
  # the checkout people edit: 19 aborts in its log, the last over a single untracked file. A
  # detached HEAD has no branch name to be wrong about. What matters is the commit, and
  # skeleton-provenance.sh below refuses any commit that is not the tip of the branch.
  if [ -n "$SKELETON_HEAD_BRANCH" ] && [ "$SKELETON_HEAD_BRANCH" != "$SKELETON_BRANCH" ]; then
    echo ""
    echo "ABORT: the skeleton is not on $SKELETON_BRANCH."
    echo "  HEAD is on $SKELETON_HEAD_BRANCH."
    echo ".claude/ and plugins/ rsync from this working tree, so a feature"
    echo "branch fans its unmerged -- or merely older -- copy to every instance."
    echo "Check out $SKELETON_BRANCH and pull before propagating."
    exit 1
  fi

  # THE NAME IS NOT THE COMMIT (Codex review of #149, major). Being ON main says
  # nothing about being AT main: a local main 15 commits behind origin passes a
  # name check and fans a reviewed-months-ago copy to 23 instances, which is the
  # exact failure this preflight exists to stop, one level up. It also catches
  # the mirror case -- local commits that were never pushed, so the bytes going
  # out were never reviewed by anyone.
  #
  # Measured 2026-08-14 on this very repo: the ask-728 checkout was 2 ahead and
  # 15 behind origin, carrying an unattended auto-commit that never left the
  # machine (rescued as PR #150).
  #
  # Fail closed when the comparison cannot be made. GIT_TERMINAL_PROMPT=0 is
  # exported at the top of this script, so an unreachable origin errors out
  # rather than hanging on credentials. Fanning to 23 repos on an unproven
  # source is worse than not fanning at all.
  # The proof itself lives in skeleton-provenance.sh so a test can drive it with two bare
  # repositories. It fetches the CONFIGURED remote ($SKELETON_REMOTE, overridable through
  # KIPI_SKELETON_REMOTE) and compares HEAD with FETCH_HEAD, never with origin/<branch>:
  # a fork with the override set used to be compared against whatever `origin` was, so the
  # override was printed above and ignored here (GitHub issue #2, PR A, review round 1).
  PROVENANCE="$SCRIPT_DIR/q-system/.q-system/scripts/skeleton-provenance.sh"
  if [ ! -f "$PROVENANCE" ]; then
    echo ""
    echo "ABORT: skeleton-provenance.sh is missing at $PROVENANCE; nothing can prove this"
    echo "working tree matches what was reviewed."
    exit 1
  fi
  if ! bash "$PROVENANCE" "$SCRIPT_DIR" "$SKELETON_REMOTE" "$SKELETON_BRANCH"; then
    [ -n "$SKELETON_HEAD_BRANCH" ] || echo "  HEAD is detached."
    exit 1
  fi
  PROVENANCE_OK=1     # fleet_ship_ref ships HEAD from here on: it is the proven ref
else
  echo "skeleton branch check: DISARMED (no origin remote and no KIPI_SKELETON_REMOTE; nothing to be stale against)"
fi

# Preflight: refuse to overwrite a replica that has drifted AHEAD of the skeleton.
#
# The three preflights above ask whether the SOURCE is trustworthy. None of them
# looks at the destinations. plugins/ rsyncs with `--delete`, so a line that
# exists only in an instance's copy is not "inconsistent", it is scheduled for
# deletion -- no diff, no conflict, no prompt, and the loss is silent because
# rsync's job IS to make the destination match.
#
# Live when this was armed (2026-09-02): prd_runner.py is identical across 25
# roots and different in consulting, and the difference is `_reject_unrunnable_gate`
# -- the ONLY copy of it in 29 roots. An update run today deletes the fleet's
# sole enforcer of a-gate-that-cannot-run-must-not-pass. That is not a
# hypothetical this gate was built to imagine; it is what it found.
#
# BLOCKING, and only over the REPLICA half. The claim half (--claim) measures
# something real -- 26 roots hold that lesson, 1 holds its enforcer -- but 25
# roots is a backlog, not a fixable red, and a gate that is red on its own
# population for months gets switched off (voice-loop-anywhere, plan-lint
# grandfathering). Replica drift is one root with a named cause, so it can be
# resolved instead of tolerated. Add --claim here when the enforcer count
# reaches the claim count, not before.
#
# NOT wrapped in `[ -f ]`, for the reason spelled out at the leak gate above: a
# guard that turns a DELETED script into a green run reproduces, one level up,
# the exact failure it exists to prevent.
timing_mark replica-gate-begin
REPLICA_GATE="$SCRIPT_DIR/q-system/.q-system/scripts/fleet-replica-divergence.py"
if [ ! -f "$REPLICA_GATE" ]; then
  echo ""
  echo "ABORT: fleet replica divergence gate missing at $REPLICA_GATE"
  echo "It is fail-closed on purpose. Restore it or revert; do not rsync"
  echo "--delete over 23 instances unchecked."
  exit 1
fi
# `if` form, not a bare assignment: under `set -e` a failing command substitution
# kills the script AT the assignment, so this gate's own abort message would
# never print and the run would die silent.
#
# SCOPED TO --only, like the reach preflight below it (PR #460 review, major).
# A staged single-instance rollout was aborting on drift in a root the run never
# writes. The gate keeps the skeleton in its population either way: that is the
# source being compared against, not a destination being protected.
REPLICA_SCOPE=()
if [ -n "$ONLY" ]; then
  REPLICA_SCOPE=(--only "$ONLY")
fi
# --skeleton "$SCRIPT_DIR", not the registry's skeleton key (PR #460 review round
# 2, minor). THIS tree is the one about to be rsynced out, so it is the one
# direction has to be answered against. The gate defaulted to the registry key,
# which this script never reads, so a run from any other checkout compared the
# fleet against a tree it was not going to copy from -- reproduced against a
# 137-commit unmerged branch. One reader of "which tree is the source", and it is
# the script doing the copying.
if REPLICA_OUT="$(python3 "$REPLICA_GATE" --registry "$REGISTRY" --skeleton "$SCRIPT_DIR" "${REPLICA_SCOPE[@]+"${REPLICA_SCOPE[@]}"}" 2>&1)"; then
  REPLICA_RC=0
else
  REPLICA_RC=$?
fi
printf '%s\n' "$REPLICA_OUT"
# Proof of EXECUTION, not of existence. A zero-byte or comment-only .py is a
# valid program that exits 0 with no output, and a truncated write is likelier
# than a deletion. The verdict line is printed on every outcome INCLUDING the
# refusals, so its absence means the gate did not run at all.
if ! grep -q "^fleet replica divergence: " <<<"$REPLICA_OUT"; then
  echo ""
  echo "ABORT: the fleet replica divergence gate did not report a verdict."
  echo "It exists but did not run as a gate. Restore it or revert; do not"
  echo "rsync --delete over 23 instances unchecked."
  exit 1
fi
if [ "$REPLICA_RC" -ne 0 ]; then
  echo ""
  if [ "$REPLICA_RC" -eq 3 ]; then
    # Distinct code, distinct repair. 3 means the gate was asked to check
    # something it cannot evaluate -- a declared path that resolves in no root.
    # Its green would have been decoration, so it refuses to give one.
    echo "ABORT: the divergence gate could not evaluate what it was asked to check"
    echo "(named above). Fix the declared path; a check that resolves nowhere"
    echo "reports green over coverage it never had."
  elif [ "$REPLICA_RC" -eq 2 ]; then
    # 2 is an EMPTY POPULATION: the registry named no roots, so nothing was
    # compared. The drifted-ahead text below describes a comparison that ran and
    # found something, which is the opposite fact, and it sends an operator
    # hunting for an instance to reconcile when the file to fix is the registry
    # (PR #460 review, minor).
    echo "ABORT: the divergence gate resolved NO instance roots (named above)."
    echo "Nothing was compared, so this is not a drift report. Fix"
    echo "$REGISTRY; a gate with an empty population"
    echo "cannot report on a fleet it never read."
  else
    echo "ABORT: a replica has drifted ahead of the skeleton (named above)."
    echo "plugins/ rsyncs with --delete, so every line that exists only in the"
    echo "instance copy is destroyed by this run. Reconcile the direction first;"
    echo "do not resolve this by running an update."
  fi
  exit 1
fi

PASS=0
FAIL=0
SKIP=0
PLANNED_SKIP=0   # the skips the registry declares; any other skip makes the run PARTIAL
GATE_FAIL=""
UNDECLARED=""
MODEL_RUN=0
DRY_MODEL_ROOT=""
ARCHIVE_TMP=""
DRY_TMP=""

# INSTALL ONLY ONCE THE SOURCE IS PROVEN (PR #279 major).
#
# This ran near the top, before the source-provenance preflight had shown the
# working tree clean and equal to origin/$SKELETON_BRANCH. So an update that
# ABORTED on an unverified source had already replaced the machine's live
# destructive-op guard with whatever was in that tree -- an unreviewed gate
# installed by a run that then refused to do anything else, which is the worst
# possible order.
#
# Everything above this line either reads or refuses. Reaching here means the
# source is the reviewed one, and only then is it allowed to become the guard.
if [ "$DRY_RUN" != "--dry-run" ]; then
  install_vendored_hooks
  apply_user_level_proposals
  install_wait_guard
  echo ""
fi

# The sync guard's helpers sit BELOW the leak gate on purpose (ASK-3821).
# test-propagation-entrypoints.py reads source order: no cp, rsync or git
# archive line may come before the propagation-leak-gate.py call. Scar: #609
# defined these above it and validate went red at line 531. They are called
# only inside the per-instance loop, so where they are defined changes nothing.

# WHAT THE Q-SYSTEM SYNC PUTS BACK, IN ONE PLACE (ASK-3821).
# $1 instance path, $2 subtree prefix, $3 dir holding the extracted
# `git archive HEAD -- q-system/`, $4 snapshot dir. Writes, NUL-separated and
# instance-relative: $4/untracked (untracked files under the prefix), and $4/list
# (those plus the tracked instance-only files preserve-scan proves the skeleton
# never had). $4/warn holds preserve-scan's warning for the caller to print.
# The q-system sync snapshots $4/list before its rsync --delete and restores
# every entry the rsync removed, and sync_guard_stream sends the guard this same
# list. Scar: #609 review round 2. The guard re-derived "lost" from the raw rsync
# preview, never saw this list, and refused a whole instance over a test file
# the sync puts back. Non-zero = no list; the rsync --delete must not start.
q_system_restore_list() {
  local path="$1" prefix="$2" archive="$3" snap="$4" preserve_scan tf
  # Excluded from preservation: bytecode junk (regenerable) and the forbidden
  # nested $prefix/q-system/ shadow tree (a stale skeleton copy from the old
  # `git subtree add` creation path -- folder-structure.md bans it; restoring
  # it made the shadow tree immortal across updates).
  if ! ( cd "$path" && git ls-files -z --others -- "$prefix/" \
      $(pathspec_owned_excludes "$prefix") \
      ":(exclude)$prefix/q-system/" \
      ":(exclude)*.pyc" ":(exclude)*__pycache__*" 2>/dev/null ) > "$snap/untracked"; then
    echo "  ERROR: preservation snapshot inventory failed; rsync not started"
    return 1
  fi
  cp "$snap/untracked" "$snap/list" || return 1
  # Also preserve TRACKED instance-only files the --delete would remove. The
  # ls-files --others snapshot above only covers UNTRACKED files; a script the
  # instance COMMITTED inside the synced tree was deleted with no protection
  # (scar 2026-06-24: fractional-cxo income scanners died this way for 6 days).
  # The helper flags only files the skeleton NEVER tracked (genuinely instance-
  # added), so skeleton-intended deletions still propagate. It is a hard
  # precondition: missing or incomplete proof stops before rsync --delete.
  preserve_scan="$SCRIPT_DIR/kipi-update-preserve-scan.py"
  if [ ! -f "$preserve_scan" ]; then
    echo "  ERROR: preservation helper missing; rsync not started"
    return 1
  fi
  if ! python3 "$preserve_scan" --skeleton-archive "$archive" \
      --instance "$path" --prefix "$prefix" --skeleton-git "$SCRIPT_DIR" \
      --receipt "$snap/preservation-receipt.json" \
      > "$snap/tracked" 2>"$snap/warn"; then
    [ -s "$snap/warn" ] && cat "$snap/warn"
    echo "  ERROR: preservation helper failed; rsync not started"
    return 1
  fi
  if ! python3 - "$snap/preservation-receipt.json" "$snap/tracked" <<'PY'
import hashlib
import json
import pathlib
import sys

receipt_path = pathlib.Path(sys.argv[1])
output_path = pathlib.Path(sys.argv[2])
try:
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    output = output_path.read_bytes()
except (OSError, UnicodeError, json.JSONDecodeError):
    raise SystemExit(1)
expected_keys = {
    "candidate_count",
    "complete",
    "schema_version",
    "stdout_sha256",
}
if set(receipt) != expected_keys:
    raise SystemExit(1)
if receipt["schema_version"] != 1 or receipt["complete"] is not True:
    raise SystemExit(1)
if output and not output.endswith(b"\n"):
    raise SystemExit(1)
if receipt["candidate_count"] != len(output.splitlines()):
    raise SystemExit(1)
if receipt["stdout_sha256"] != hashlib.sha256(output).hexdigest():
    raise SystemExit(1)
PY
  then
    echo "  ERROR: preservation receipt incomplete or invalid; rsync not started"
    return 1
  fi
  if [ -s "$snap/tracked" ]; then
    while IFS= read -r tf; do [ -n "$tf" ] && printf '%s\0' "$tf"; done \
      < "$snap/tracked" >> "$snap/list"
  fi
}

# RECENT INSTANCE WORK THE SYNC WOULD DELETE (ASK-3821). Refuses on every run,
# no flag. The scar: kipi-investigations f00ee9d7 added _deferral_tracking_gate
# and 5 tests; the next morning the plugin sync (1d2568c5) wrote the skeleton's
# older prd_runner.py back byte for byte and deleted the test file. consulting
# lost the ASK-1040 guard and 7 tests the same way (restored by #333).
#
# instance_ahead_scan above sees that file but only reports it, because "differs
# from the skeleton" is true of hook churn on most of the fleet. This asks the
# narrow question that has meant lost work every time: would the sync remove a
# def, class or test file that an instance commit in the last 30 days added, at a
# path the skeleton never had it? Answered by update-preservation-manifest.py
# from rsync's own itemized preview with the REAL run's flags, so it cannot
# drift from what the run writes, plus the list q_system_restore_list gives the
# real sync, so a deletion that sync puts back is not counted as lost. plugins/
# has no restore, so all of it is judged. Only scopes this run rsyncs are
# streamed: q-system/ is merged by git on a direct-clone, and plugins/ is synced
# only where .claude/ exists (the config block below).
#
# The one way past it is a reviewed entry in kipi-update-preservation-overrides.json
# naming the commit, path, symbol and reason.
SYNC_GUARD="$SCRIPT_DIR/q-system/.q-system/scripts/update-preservation-manifest.py"
SYNC_GUARD_OVERRIDES="$SCRIPT_DIR/kipi-update-preservation-overrides.json"
SYNC_GUARD_REFUSED=""

# $1 instance path, $2 subtree prefix, $3 instance type, $4 empty temp dir.
sync_guard_stream() {
  local path="$1" prefix="$2" itype="$3" src_tmp="$4" plugin_name kept
  if [ "$itype" != "direct-clone" ] && [ -d "$path/$prefix" ]; then
    export_q_system "$src_tmp" || return 1
    # Same function, same archive shape as the real sync, so the guard judges
    # against the list that sync restores. stdout here is the guard's stdin.
    mkdir -p "$src_tmp/.snap" &&
      q_system_restore_list "$path" "$prefix" "$src_tmp" "$src_tmp/.snap" >&2 || return 1
    printf '@@scope\t%s\t%s\t%s\t%s\n' "$src_tmp/q-system" "$path/$prefix" "$prefix" "q-system"
    while IFS= read -r -d '' kept; do
      printf '@@restore\t%s\n' "$kept"
    done < "$src_tmp/.snap/list"
    # shellcheck disable=SC2046
    rsync -ain --delete "$src_tmp/q-system/" "$path/$prefix/" $(rsync_owned_excludes) 2>/dev/null || return 1
  fi
  if [ -d "$path/.claude" ] && [ -d "$SKELETON_PLUGIN_ROOT" ]; then
    while IFS= read -r -d '' plugin_name; do
      [ -d "$path/plugins/$plugin_name" ] || continue
      printf '@@scope\t%s\t%s\t%s\t%s\n' "$SKELETON_PLUGIN_ROOT/$plugin_name" \
        "$path/plugins/$plugin_name" "plugins/$plugin_name" "plugins/$plugin_name"
      # shellcheck disable=SC2046
      rsync -ain --delete --delete-excluded $(plugin_copy_rsync_flags) \
        "$SKELETON_PLUGIN_ROOT/$plugin_name/" "$path/plugins/$plugin_name/" 2>/dev/null \
        | held_preview_filter "plugins/$plugin_name" || return 1
    done < <(managed_plugin_names)
  fi
  # The guard requires this line, so a producer that died halfway is a refusal,
  # not a short list that reads as clean.
  printf '@@end\n'
}

# $1 instance path, $2 subtree prefix, $3 instance type. Non-zero = do not sync.
sync_guard_preflight() {
  local path="$1" prefix="$2" itype="$3" src_tmp ship_ref rc=0
  # DISARMED only where this skeleton never shipped the guard: the partial
  # skeletons the kipi-update fixtures build. Measured 2026-11-06: 13 of 30
  # fixture tests went red when a guard missing from their copy list read as a
  # refusal, which is a gate red on its own population. A skeleton whose HEAD
  # tracks the guard but whose working tree lost it is a damaged checkout, and
  # that still refuses (python3 cannot open the file). kipi check's probe is the
  # second account: it reads NOT WIRED for a home without the guard.
  if [ ! -f "$SYNC_GUARD" ] &&
      ! git -C "$SCRIPT_DIR" cat-file -e "HEAD:q-system/.q-system/scripts/update-preservation-manifest.py" 2>/dev/null; then
    echo "  sync guard: DISARMED (this skeleton never shipped update-preservation-manifest.py)"
    return 0
  fi
  src_tmp="$(mktemp -d)" || return 1
  ship_ref="$(fleet_ship_ref)" || ship_ref="HEAD"
  sync_guard_stream "$path" "$prefix" "$itype" "$src_tmp" \
    | python3 "$SYNC_GUARD" check --instance-root "$path" --skeleton-root "$SCRIPT_DIR" \
        --skeleton-ref "$ship_ref" --overrides "$SYNC_GUARD_OVERRIDES" || rc=$?
  rm -r -- "$src_tmp"
  return "$rc"
}

cleanup_dry_model() {
  if [ "${MODEL_RUN:-0}" = "1" ] && [ -n "${DRY_MODEL_ROOT:-}" ]; then
    cd "$SCRIPT_DIR"
    rm -r -- "$DRY_MODEL_ROOT"
    DRY_MODEL_ROOT=""
    MODEL_RUN=0
    # The isolated hooksPath pointed into the model that just went away.
    unset GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0
  fi
}

cleanup_updater_temps() {
  if [ -n "${ARCHIVE_TMP:-}" ] && [ -d "$ARCHIVE_TMP" ]; then
    rm -r -- "$ARCHIVE_TMP"
    ARCHIVE_TMP=""
  fi
  if [ -n "${DRY_TMP:-}" ] && [ -d "$DRY_TMP" ]; then
    rm -r -- "$DRY_TMP"
    DRY_TMP=""
  fi
  if [ -n "${CHECKPOINT_DIR:-}" ] && [ -d "$CHECKPOINT_DIR" ]; then
    rm -r -- "$CHECKPOINT_DIR"
    CHECKPOINT_DIR=""
  fi
  if [ -n "${SHIPPED_BLOB_MAP:-}" ]; then
    rm -f -- "$SHIPPED_BLOB_MAP"
    SHIPPED_BLOB_MAP=""
  fi
  if [ -n "${MERGED_ENGINE_MAP:-}" ]; then
    rm -- "$MERGED_ENGINE_MAP"
    MERGED_ENGINE_MAP=""
  fi
  if [ -n "${PRESTAGED_FILE:-}" ]; then
    rm -f -- "$PRESTAGED_FILE"
    PRESTAGED_FILE=""
  fi
  clear_run_marker
  clear_skeleton_marker
  cleanup_dry_model
}

# Checkpoint and restore: a failed run must leave the instance as it found it.
#
# 24 places give up on an instance, and none of them recorded its state first,
# so any failure after the first write left debris that a human had to dig out
# by hand -- and, worse, that the dirty-tree guard then read as founder work,
# so EVERY later run refused too. One failure took the instance out of the
# fleet permanently. Scars: sp-5f2d2a63 (a failed staging left 43 files
# staged) and sp-e244e821 (a failed sync left tracked skeleton files modified).
#
# Restoring is exact, not lossy, because the dirty-tree guard has already
# proved the tree clean at checkpoint time: everything discarded here is
# something THIS run wrote. No hard reset and no clean subcommand is used.
CHECKPOINT_DIR=""
CHECKPOINT_TARGET=""
CHECKPOINT_PREFIX=""

# Is a rebase in flight in this instance?
#
# `--path-format=absolute` is not decoration: the plain `--git-path` form
# returns a RELATIVE path, which `[ -d ]` would then resolve against the
# SHELL's cwd instead of the instance -- correct only by accident, and only
# while the caller happens to have cd'd there.
instance_rebase_in_flight() {
  local target="$1" state resolved
  for state in rebase-merge rebase-apply; do
    resolved="$(
      git -C "$target" rev-parse --path-format=absolute --git-path "$state" \
        2>/dev/null || true
    )"
    if [ -n "$resolved" ] && [ -d "$resolved" ]; then
      return 0
    fi
  done
  return 1
}

# The untracked inventory, SCOPED to what this sync is allowed to write.
# Checkpoint and restore both call it, so their lists are comparable -- and,
# far more importantly, restore can never even propose deleting a path the
# sync was never permitted to touch. An unscoped inventory made restore delete
# files written into memory/ and output/ DURING the run (an instance
# pre-commit hook emitting a report is enough), which is unrecoverable: they
# are untracked, so git has no copy, and $SNAP only holds what existed before
# the rsync.
#
# `--others` without `--exclude-standard` on purpose: a gitignored file under
# the synced tree is still real state that rsync --delete would remove.
checkpoint_untracked_list() {
  local target="$1"
  [ -n "${CHECKPOINT_PREFIX:-}" ] || return 0
  ( cd "$target" && git ls-files -z --others -- \
      "$CHECKPOINT_PREFIX/" .claude/ plugins/ \
      $(pathspec_owned_excludes "$CHECKPOINT_PREFIX") 2>/dev/null )
}

checkpoint_instance() {
  local target="$1"
  CHECKPOINT_TARGET=""
  CHECKPOINT_PREFIX="$2"
  # Drop the previous instance's dir now rather than at EXIT; cleanup only ever
  # removed the last one, so a 23-instance run orphaned 22.
  if [ -n "${CHECKPOINT_DIR:-}" ] && [ -d "$CHECKPOINT_DIR" ]; then
    rm -r -- "$CHECKPOINT_DIR"
  fi
  CHECKPOINT_DIR="$(mktemp -d)" || return 1
  checkpoint_untracked_list "$target" > "$CHECKPOINT_DIR/untracked" || return 1
  # Whether a rebase was ALREADY in flight before this run touched anything.
  #
  # It is not enough to assume the zombie-rebase cleanup above already dealt
  # with it. That cleanup tests "$path/.git/rebase-merge" as a directory, which
  # is ENOTDIR when .git is a FILE -- a linked worktree -- so it silently does
  # nothing there. Meanwhile a `rebase -i` paused at `edit` or `break` leaves a
  # CLEAN index and worktree, so the dirty-tree guard passes and the run
  # proceeds with the founder's rebase still open. Aborting that would destroy
  # their work AND rewind this run's own landed commit. Restore clears only
  # what this run created.
  : > "$CHECKPOINT_DIR/inflight"
  if instance_rebase_in_flight "$target"; then
    printf 'rebase\n' > "$CHECKPOINT_DIR/inflight"
  fi
  CHECKPOINT_TARGET="$target"
}

restore_instance() {
  local target="${CHECKPOINT_TARGET:-}" uf
  local spec
  local -a restore_specs=()
  [ -n "$target" ] || return 0
  [ -d "$CHECKPOINT_DIR" ] || return 0
  # An interrupted rebase, first, because aborting one restores HEAD and the
  # worktree wholesale and everything below should run on that result.
  #
  # The mixed reset further down already clears MERGE_HEAD, CHERRY_PICK_HEAD
  # and REVERT_HEAD -- measured on git 2.54 across every conflicted state -- so
  # none of those need handling. A rebase directory is the one that SURVIVES a
  # reset.
  #
  # ONLY a rebase this run started. The checkpoint recorded whether one was
  # already open, and if it was, it is the founder's and it stays. Assuming
  # otherwise destroyed real work: the zombie-rebase cleanup above cannot see a
  # rebase in a linked worktree (it tests "$path/.git/rebase-merge" as a
  # directory, and there .git is a FILE), while a `rebase -i` paused at `edit`
  # leaves a clean tree that the dirty-tree guard passes -- so the founder's
  # open rebase reached this line untouched, and aborting it both discarded
  # their work and rewound the sync commit this run had just landed.
  #
  # If the abort cannot run, say so and leave it. Deleting git's own state by
  # hand is how a repo gets wrecked, and a human can finish what git could not.
  if instance_rebase_in_flight "$target" &&
      ! grep -qxF rebase "$CHECKPOINT_DIR/inflight" 2>/dev/null; then
    git -C "$target" rebase --abort 2>/dev/null ||
      echo "  WARN: a rebase this run started could not be aborted; the instance is left mid-rebase"
  fi
  # Untracked files the rsync --delete removed. No git verb can bring one back,
  # and the ONLY copy is the preservation snapshot under $SNAP -- which lives
  # inside ARCHIVE_TMP, so this has to happen before that is torn down. That
  # ordering is why abandon_instance owns both steps.
  if [ -n "${SNAP:-}" ] && [ -d "$SNAP/f" ] && [ -f "$SNAP/list" ]; then
    ( cd "$target" && while IFS= read -r -d '' uf; do
        if ! { [ -e "$uf" ] || [ -L "$uf" ]; } &&
            { [ -e "$SNAP/f/$uf" ] || [ -L "$SNAP/f/$uf" ]; }; then
          mkdir -p "$(dirname "$uf")" && cp -a "$SNAP/f/$uf" "$uf"
        fi
      done < "$SNAP/list" ) || true
  fi
  # Leave the instance CLEAN at whatever commit it reached -- do NOT rewind a
  # commit that landed. A landed commit is not damage: the tree is clean and
  # the next run proceeds normally. What actually took instances out of the
  # fleet was UNCOMMITTED debris -- a half-staged index (sp-5f2d2a63) or
  # modified tracked files (sp-e244e821) -- because the dirty-tree guard then
  # read it as founder work and refused forever.
  #
  # Rewinding was tried and is wrong: test-kipi-update-hook-contract.sh sets
  # HOOK_FAIL_ON=2 so the q-system commit lands and the CONFIG commit fails,
  # and it asserts the first commit survives. Undoing it also strands the
  # index against a HEAD it no longer matches, which manufactures the exact
  # dirty tree this function exists to prevent.
  # SCOPED to the sync's own write set (ASK-609), and this is load-bearing.
  # `checkout -- .` discards every unstaged tracked modification in the repo.
  # That was safe ONLY because the dirty-tree guard had just proved the whole
  # tree clean, so there was nothing of the founder's to discard. Once that
  # guard is scoped, an instance with founder edits outside the sync's reach
  # passes it legitimately -- and an unscoped checkout here would then delete
  # exactly the work the scoping was meant to stop blocking on. The two must
  # move together; the pathspec below is the same one the guard uses.
  # The restore itself takes index.lock (reset, checkout). An abandon caused
  # by a lock held past the bound would otherwise run these two silently into
  # the same lock, restore nothing, and leave this run's writes uncommitted:
  # dirty forever, refused by every later run (PR #314 review, round 1).
  # Wait the same bound again; if the writer is still there, say exactly what
  # was left behind instead of pretending the checkpoint was restored.
  if ! wait_for_index_lock "$target" "restore"; then
    echo "  ERROR: restore could NOT run: index.lock still held after ${LOCK_WAIT_S}s;" \
      "this instance keeps this run's uncommitted writes under $CHECKPOINT_PREFIX/, .claude/ and plugins/" \
      "until the lock clears and the tree is restored by hand" >&2
    return 1
  fi
  git -C "$target" reset -q HEAD -- "$CHECKPOINT_PREFIX/" .claude/ plugins/ \
    $(pathspec_owned_excludes "$CHECKPOINT_PREFIX") 2>/dev/null || true
  # `git checkout -- A B C` is ALL-OR-NOTHING. If ANY pathspec matches nothing
  # in the index it errors ("pathspec '.claude/' did not match any file(s)
  # known to git") and restores NONE of them -- while `git reset` above accepts
  # the same unmatched pathspec and returns 0. An instance that tracks no
  # .claude/ or plugins/ (a subtree instance that has never had a config sync
  # land is exactly that) therefore had its ENTIRE worktree restore silently
  # no-op: `2>/dev/null || true` hid the message and the exit code both, so the
  # index looked restored while the worktree kept the run's writes.
  #
  # That is what stranded instances: a failed run left `M q-system/tracked.md`
  # behind and every later run refused at the dirty-tree guard, reading the
  # updater's own debris as founder work. Measured 2026-08-13 (ASK-740): with
  # the unmatched specs passed, checkout rc=1 and the file stays modified; with
  # them dropped, rc=0 and the file is restored.
  #
  # Filtering by `ls-files` rather than by a directory test on purpose: what
  # checkout requires is a match in the INDEX, not a directory on disk.
  for spec in "$CHECKPOINT_PREFIX/" .claude/ plugins/; do
    if [ -n "$(git -C "$target" ls-files -- "$spec" 2>/dev/null)" ]; then
      restore_specs+=("$spec")
    fi
  done
  if [ "${#restore_specs[@]}" -gt 0 ]; then
    git -C "$target" checkout -q -- "${restore_specs[@]}" \
      $(pathspec_owned_excludes "$CHECKPOINT_PREFIX") 2>/dev/null || true
  fi
  # Finally, remove files this run created: untracked NOW, absent from the
  # checkpoint, and inside the sync's own scope. Never a recursive delete of a
  # directory this run was not observed to create.
  #
  # The set difference is computed once in python rather than by forking a grep
  # per file. The fork-per-file form was quadratic -- measured 83s on a 20k-file
  # instance against 1s before -- and it also could not match a path containing
  # a newline, because `grep -F` splits the PATTERN on newlines, so such a file
  # was deleted despite being IN the checkpoint. Splitting on NUL fixes both.
  checkpoint_untracked_list "$target" > "$CHECKPOINT_DIR/now" 2>/dev/null || true
  python3 - "$CHECKPOINT_DIR/untracked" "$CHECKPOINT_DIR/now" "$target" <<'PY' || true
import os
import sys

before = set(open(sys.argv[1], "rb").read().split(b"\0"))
root = sys.argv[3]
for record in open(sys.argv[2], "rb").read().split(b"\0"):
    if not record or record in before:
        continue
    candidate = os.path.join(root, os.fsdecode(record))
    try:
        if os.path.islink(candidate) or os.path.isfile(candidate):
            os.unlink(candidate)
    except OSError:
        pass
PY
}

# The single give-up path. Every one of the 24 sites routes through here, so
# restore-before-teardown is structural rather than 24 chances to forget it.
# Two sites record a failure and deliberately FALL THROUGH: a direct-clone
# whose merge needs manual resolve, and a failed archive export. Both still let
# the .claude/ and plugins/ config sync run, so the instance keeps receiving
# config updates even though its repo pull did not land. They must NOT abandon
# the instance -- doing so also tears down the dry-run model the config sync is
# still using. They get the counter alone, which is also what keeps the
# increment itself in exactly one place.
count_instance_failure() {
  FAIL=$((FAIL + 1))
  # NAME the instance, do not just count it. The summary reported "Failed: 6"
  # with no names, so nobody could see WHICH instances were drifting -- they sat
  # 2-6 prd-os versions behind for weeks and each run skipped a different subset
  # (measured 2026-08-04). A count is not a report.
  FAILED_NAMES="$FAILED_NAMES
    - ${name:-<unnamed>} (${path:-unknown path})${POST_SYNC_FAILED_STEP:+ [post-sync step failed: $POST_SYNC_FAILED_STEP]}${INSTANCE_FAIL_NOTE:+ [$INSTANCE_FAIL_NOTE]}"
  POST_SYNC_FAILED_STEP=""
  INSTANCE_FAIL_NOTE=""
  # Names only, one per line, for the sweep-history row (ASK-776). Paths stay
  # out: the row is a fleet record, and a name is all a reader needs.
  FAILED_IDS="${FAILED_IDS}${name:-<unnamed>}
"
}

abandon_instance() {
  local message="${1:-}"
  [ -n "$message" ] && echo "$message"
  restore_instance
  clear_run_marker
  if [ -n "${ARCHIVE_TMP:-}" ] && [ -d "$ARCHIVE_TMP" ]; then
    rm -r -- "$ARCHIVE_TMP"
    ARCHIVE_TMP=""
  fi
  cleanup_dry_model
  count_instance_failure
  echo ""
  return 0
}

# Stand-ins for tracked escaping links in the dry-run model (ASK-4969).
# standin_apply repoints each listed link at a scratch directory beside the
# model, so a sync write through it never reaches what the link points at in
# production. It records each link's ORIGINAL text in standin-map, for two
# readers (PR #881 review round 1):
#   - worktree_digest hashes the original text, so the modeled final state is
#     the same run to run and equals the real one (finding 2: a per-run scratch
#     path in the digest made every dry run of the instance differ);
#   - standin_restore puts the original back around the model's git history
#     ops (finding 3: --assume-unchanged hides the repoint from git status but
#     not from checkout, so the direct-clone rebase refused on every run). Git
#     replaces a link, never writes through one, so the original is safe there.
# "initial" requires every listed path to still be a link; a re-apply after the
# history ops skips a path git has turned into something else.
standin_apply() {
  local model="$1" mode="${2:-again}" rel link orig n=0
  : > "$DRY_MODEL_ROOT/standin-map" || return 1
  while IFS= read -r rel; do
    [ -n "$rel" ] || continue
    link="$model/$rel"
    if [ ! -L "$link" ]; then
      [ "$mode" = "initial" ] && return 1
      continue
    fi
    n=$((n + 1))
    orig="$(readlink "$link")" || return 1
    printf '%s\t%s\n' "$rel" "$orig" >> "$DRY_MODEL_ROOT/standin-map" || return 1
    mkdir -p "$DRY_MODEL_ROOT/standins/$n" || return 1
    rm -f -- "$link" || return 1
    ln -s "$DRY_MODEL_ROOT/standins/$n" "$link" || return 1
    git -C "$model" update-index --assume-unchanged -- "$rel" || return 1
  done < "$DRY_MODEL_ROOT/standin-links"
  MODEL_STANDIN_LINKS=$n
}

standin_restore() {
  local model="$1" rel orig
  [ -s "$DRY_MODEL_ROOT/standin-map" ] || return 0
  while IFS=$'\t' read -r rel orig; do
    [ -n "$rel" ] && [ -L "$model/$rel" ] || continue
    git -C "$model" update-index --no-assume-unchanged -- "$rel" || return 1
    rm -f -- "$model/$rel" || return 1
    ln -s "$orig" "$model/$rel" || return 1
  done < "$DRY_MODEL_ROOT/standin-map"
}

# RUN EXHAUST IS NOT STATE (ASK-5866). Measured 2026-11-28: two dry runs of the
# same code on frozen inputs gave 5 of 5 different digests while every
# MODELED_FINAL_TREE matched. Dumping the per-path inputs of two brag runs found
# exactly three differing paths: .claude-integrity-armed (a timestamp the
# tripwire rewrites on every arm), claude-integrity-baseline.json (re-baselined
# each run), and a __pycache__ .pyc written by the run's own imports. So the
# SYSTEM_NEVER_COMMIT files hash by path and mode only, and bytecode is skipped
# outright: its presence depends on what the run happened to import.
worktree_digest() {
  python3 - "$1" ${SYSTEM_NEVER_COMMIT[@]+"${SYSTEM_NEVER_COMMIT[@]}"} <<'PY'
import hashlib
import os
import pathlib
import stat
import sys

root = pathlib.Path(sys.argv[1])
volatile = set(sys.argv[2:])
digest = hashlib.sha256()
# Dry-run stand-ins hash as the link text production holds (ASK-4969).
original_link = {}
standin_map = os.environ.get("KIPI_STANDIN_MAP", "")
if standin_map and os.path.isfile(standin_map):
    with open(standin_map, encoding="utf-8", errors="surrogateescape") as stream:
        for line in stream:
            rel, _, orig = line.rstrip("\n").partition("\t")
            if rel:
                original_link[rel] = orig
for current, directories, files in os.walk(root, followlinks=False):
    directories[:] = sorted(name for name in directories if name not in (".git", "__pycache__"))
    for name in sorted(directories + [f for f in files if not f.endswith(".pyc")]):
        candidate = pathlib.Path(current, name)
        if candidate == root / ".git":
            continue
        relative = candidate.relative_to(root).as_posix()
        metadata = candidate.lstat()
        digest.update(relative.encode("utf-8", "surrogateescape") + b"\0")
        digest.update(f"{stat.S_IFMT(metadata.st_mode):o}:{stat.S_IMODE(metadata.st_mode):o}".encode() + b"\0")
        if stat.S_ISLNK(metadata.st_mode):
            digest.update(original_link.get(relative, os.readlink(candidate)).encode("utf-8", "surrogateescape"))
        elif relative in volatile:
            pass
        elif stat.S_ISREG(metadata.st_mode):
            with candidate.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        digest.update(b"\0")
print(digest.hexdigest())
PY
}

stage_q_system_sync() {
  local target="$1"
  local managed_prefix="$2"
  git -C "$target" add -u -- "$managed_prefix/" || return 1
  git -C "$SCRIPT_DIR" ls-tree -r --name-only -z HEAD -- q-system/ |
    python3 -c '
import os
import sys

prefix = sys.argv[1]
owned = sys.argv[2:]
for source in sys.stdin.buffer.read().split(b"\0"):
    if not source:
        continue
    relative = source.removeprefix(b"q-system/")
    # Skeleton paths under an instance-owned subtree are NOT synced, so adding
    # them stages a path that does not exist and the whole stage fails -- which
    # left the instance written-to but uncommitted.
    if any(relative.startswith(os.fsencode(o) + b"/") for o in owned):
        continue
    target = os.fsencode(prefix) + b"/" + relative
    sys.stdout.buffer.write(target + b"\0")
' "$managed_prefix" "${INSTANCE_OWNED_SUBTREES[@]}" |
    # -f: the skeleton tracks files an instance may gitignore (#951 shipped
    # run_type_baseline *.jsonl fixtures; every instance ignores *.jsonl), and a
    # plain add exits 1 on them, which abandoned all 14 instances (ASK-6192).
    # The force is safe ONLY because every pathspec here is one exact file from
    # the skeleton ls-tree; --literal-pathspecs keeps a name with * or ? from
    # globbing onto instance-only ignored files.
    git --literal-pathspecs -C "$target" add -f --pathspec-from-file=- --pathspec-file-nul
}

# Staging is not atomic: `git add -u` then a second add that can fail leaves the
# first one's work in the index. The updater then aborts, and EVERY later run
# aborts at the dirty-tree guard, because that guard reads `git diff --cached`.
# One interrupted run made an instance permanently un-updatable and a working
# tree checkout did not clear it, which made it easy to misdiagnose. Any staging
# failure unstages what it staged.
unstage_scope() {
  local target="$1"
  shift
  git -C "$target" reset -q -- "$@" 2>/dev/null || true
}

stage_config_sync() {
  local target="$1"
  local scope source relative plugin_name ignored_paths
  local -a plugin_paths=() stage_paths=()
  for scope in .claude plugins; do
    if [ -n "$(git -C "$target" ls-files -- "$scope/")" ]; then
      git -C "$target" add -u -- "$scope/" || return 1
    fi
  done
  if [ -f "$target/.claude/settings.json" ]; then
    git -C "$target" add -- .claude/settings.json || return 1
  fi
  for scope in agents rules output-styles; do
    if [ -d "$SCRIPT_DIR/.claude/$scope" ]; then
      while IFS= read -r -d '' source; do
        relative="${source#"$SCRIPT_DIR/"}"
        git -C "$target" add -- "$relative" || return 1
      done < <(
        find "$SCRIPT_DIR/.claude/$scope" -maxdepth 1 -type f \
          -name '*.md' -print0
      )
    fi
  done
  if [ -d "$SKELETON_PLUGIN_ROOT" ]; then
    # Rooted PER MANAGED PLUGIN, not at plugins/ wholesale. The stager and the
    # syncer now walk the same list, so the stager can no longer name a path
    # the syncer will not write -- which is what the old post-hoc [ -d ] filter
    # was patching around. See managed_plugin_names for the scar.
    # THE THIRD CONSUMER of PLUGIN_COPY_EXCLUDES, and the one that made the
    # duplication expensive rather than merely untidy (ASK-772). This walk had
    # its OWN hardcoded prune list -- .git, __pycache__, .pytest_cache, .venv,
    # *.pyc -- a third copy of the same value. Excluding `.env` from the rsync
    # without teaching the stager left it naming a path the syncer no longer
    # writes, and `git add` on a missing path is fatal:
    #
    #     fatal: pathspec 'plugins/demo/.env.local' did not match any files
    #     ERROR: config sync did not reach a complete committed state
    #
    # which is the exact class the comment above already warns about, arriving
    # from the one direction it did not cover. The find still prunes cheaply so
    # it never descends into a .venv; the shared regex is what decides.
    plugin_excl_re="$(plugin_copy_filter_regex)"
    while IFS= read -r -d '' plugin_name; do
      while IFS= read -r -d '' source; do
        relative="${source#"$SCRIPT_DIR/"}"
        # Matched on the path RELATIVE to the plugin dir, the same thing rsync
        # matches its --exclude patterns against. Matching the repo-relative path
        # would let a `.env` anywhere above the plugin root change the answer.
        case "${source#"$SKELETON_PLUGIN_ROOT/$plugin_name/"}" in
          *) grep -qE "$plugin_excl_re" <<<"${source#"$SKELETON_PLUGIN_ROOT/$plugin_name/"}" && continue ;;
        esac
        plugin_paths+=("$relative")
      done < <(
        find "$SKELETON_PLUGIN_ROOT/$plugin_name" \
          \( -type d -name .git -o -type d -name __pycache__ \
             -o -type d -name .pytest_cache -o -type d -name .venv \) -prune -o \
          \( -type f -o -type l \) -print0
      )
    done < <(managed_plugin_names)
    # A path the INSTANCE ignores cannot be staged, and `git add` treats that
    # as an error, so ONE stray file in the skeleton fails the entire config
    # sync on every instance whose .gitignore covers its extension. Skip those
    # instead: a file the instance ignores was never going to be committed
    # there, and aborting the sync over it helps nobody.
    #
    # Scar 2026-07-25: the skeleton tracks
    # plugins/prd-os/scripts/export-fable-mirror.sh.remediation.bak -- a backup
    # committed by accident -- and ASK_AI_consultant's .gitignore line 62 is
    # `*.bak`. One file, whole fleet. check-ignore runs once over the batch
    # rather than per file.
    if [ "${#plugin_paths[@]}" -gt 0 ]; then
      ignored_paths="$(
        printf '%s\n' "${plugin_paths[@]}" |
          git -C "$target" check-ignore --stdin 2>/dev/null || true
      )"
      stage_paths=()
      for relative in "${plugin_paths[@]}"; do
        if [ -n "$ignored_paths" ] &&
            grep -Fxq -- "$relative" <<<"$ignored_paths"; then
          continue
        fi
        stage_paths+=("$relative")
      done
      if [ "${#stage_paths[@]}" -gt 0 ]; then
        git -C "$target" add -- "${stage_paths[@]}" || return 1
      fi
    fi
  fi
}

guarded_commit() {
  local target="$1"
  local message="$2"
  local guard_dir original_hooks configured hook index_path rc
  guard_dir="$(mktemp -d)"
  index_path="$(git -C "$target" rev-parse --git-path index)"
  cp "$index_path" "$guard_dir/index.before" || {
    rm -r -- "$guard_dir"
    return 1
  }
  # Park what was staged before this run (ASK-7491), so the commit and the
  # instance's pre-commit see only the updater's own staging. A failed commit
  # puts index.before back, which still holds the parked entries.
  if ! park_prestaged "$target" "$guard_dir"; then
    cp "$guard_dir/index.before" "$index_path" || true
    rm -r -- "$guard_dir"
    return 1
  fi
  if [ -s "$guard_dir/park.info" ] && git -C "$target" diff --cached --quiet; then
    echo "  only work staged before this run is in the index; no updater commit needed"
    unpark_prestaged "$target" "$guard_dir"
    rc=$?
    rm -r -- "$guard_dir"
    return "$rc"
  fi
  git -C "$target" diff --cached --name-only -z > "$guard_dir/allowed"

  original_hooks=""
  if [ "$MODEL_RUN" != "1" ]; then
    configured="$(git -C "$target" config --path --get core.hooksPath || true)"
    if [ -n "$configured" ]; then
      case "$configured" in
        /*) original_hooks="$configured" ;;
        *) original_hooks="$target/$configured" ;;
      esac
    else
      original_hooks="$(
        git -C "$target" rev-parse --path-format=absolute --git-path hooks
      )"
    fi
  fi
  cat > "$guard_dir/hook-guard" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
hook_name="$(basename "$0")"
# Invoke the instance's hook by its REAL path. Running it through a renamed
# symlink (original-pre-commit) changed `basename "$0"` and pointed
# `dirname "$0"` at the guard dir, so dispatch-on-$0 hooks (lefthook, husky) and
# hooks that source a sibling (`. "$(dirname "$0")/common.sh"`) either
# misbehaved or hard-failed -- the active hook lost authority either way.
original="${GUARDED_ORIGINAL_HOOKS:-}"
if [ -n "$original" ] && [ -x "$original/$hook_name" ]; then
  "$original/$hook_name" "$@"
fi
case "$hook_name" in
  pre-commit|prepare-commit-msg|commit-msg)
    git diff --cached --name-only -z > "$GUARDED_HOOK_DIR/after"
    if ! cmp -s "$GUARDED_HOOK_DIR/allowed" "$GUARDED_HOOK_DIR/after"; then
      echo "ERROR: $hook_name changed the updater commit path set" >&2
      exit 1
    fi
    ;;
esac
SH
  chmod +x "$guard_dir/hook-guard"
  for hook in pre-commit prepare-commit-msg commit-msg post-commit post-rewrite; do
    ln -s hook-guard "$guard_dir/$hook" || {
      rm -r -- "$guard_dir"
      return 1
    }
  done

  # No background gc after a MODELED commit. The model's sync commit is ~1900
  # files, which trips git's auto maintenance; its detached repack was still
  # writing .git/objects/bitmap-ref-tips_* when cleanup_dry_model removed the
  # tree, the removal failed, and set -e ended the run after the FIRST instance.
  # Pristine origin/main does it too with two clean instances (ASK-5795). The env
  # route cannot carry this: this call strips GIT_CONFIG_COUNT on purpose.
  local gc_off=()
  [ "${MODEL_RUN:-0}" = "1" ] && gc_off=(-c gc.auto=0 -c maintenance.auto=false -c gc.autoDetach=false)
  set +e
  env -u GIT_CONFIG_PARAMETERS -u GIT_CONFIG_COUNT \
    GUARDED_HOOK_DIR="$guard_dir" \
    GUARDED_ORIGINAL_HOOKS="$original_hooks" \
    git -C "$target" -c core.hooksPath="$guard_dir" ${gc_off[@]+"${gc_off[@]}"} \
      commit --no-gpg-sign -m "$message" </dev/null | dry_filter
  # PIPESTATUS[0], not $?: with dry_filter on the end of the pipe, $? is sed's
  # status and a FAILED commit would read as success. sp-a4a933ad's tagging must
  # not cost the exit code it is printed next to.
  rc=${PIPESTATUS[0]}
  set -e
  if [ "$rc" -ne 0 ]; then
    cp "$guard_dir/index.before" "$index_path" || true
  elif ! unpark_prestaged "$target" "$guard_dir"; then
    echo "  ERROR: the commit landed but the index entries staged before this run were not put back; copies of their blobs are in the object store (ASK-7491)" >&2
    rc=1
  fi
  rm -r -- "$guard_dir"
  return "$rc"
}

# WORK STAGED BEFORE THE RUN (ASK-7491). guarded_commit used to commit the WHOLE
# index. 2026-12-17 19:55 PT one file of a four-file origin commit was staged in
# the consulting main checkout, outside the sync scope; every sync commit then
# carried that half-commit into the instance's own pre-commit, whose tests failed
# on it, and the instance missed four daily syncs (12-18 to 12-21). The dirty
# guard reads only the sync scope, so it let the entry through, and refusing the
# instance would have left it unsynced until a person noticed. So the entry is
# recorded before this run writes the index, kept out of the commit, and put back
# byte-identical afterwards. The person's staging is untouched; it is never ours.
PRESTAGED_FILE=""
prestaged_snapshot() {
  local target="$1"
  if [ -z "$PRESTAGED_FILE" ]; then
    PRESTAGED_FILE="$(mktemp)" || return 1
  fi
  python3 - "$target" "$PRESTAGED_FILE" <<'PY'
import subprocess, sys
target, out = sys.argv[1], sys.argv[2]
def git(*a):
    return subprocess.run(["git", "-C", target, *a], capture_output=True, check=True).stdout
names = [n for n in git("diff", "--cached", "--name-only", "-z", "--no-renames").split(b"\0") if n]
entries = {}
for rec in git("ls-files", "-s", "-z", "--", *[b":(literal)" + n for n in names]).split(b"\0") if names else []:
    if rec:
        meta, path = rec.split(b"\t", 1)
        entries.setdefault(path, []).append(meta)
with open(out, "wb") as fh:
    for name in names:
        metas = entries.get(name, [])
        if any(not m.endswith(b" 0") for m in metas):
            continue  # a conflicted path is not parked; the commit refuses it as before
        meta = metas[0] if metas else b"0 " + b"0" * 40 + b" 0"
        fh.write(meta + b"\t" + name + b"\0")
PY
}

# Writes <guard>/park.info (records to restore) and parks each recorded path
# whose index entry is still the one recorded; a path the updater re-staged is
# the updater's and stays in the commit.
park_prestaged() {
  local target="$1" guard="$2"
  : > "$guard/park.info" || return 1
  [ -s "${PRESTAGED_FILE:-}" ] || return 0
  python3 - "$target" "$PRESTAGED_FILE" "$guard/park.info" "$guard/park.paths" <<'PY' || return 1
import subprocess, sys
target, snap, info, paths = sys.argv[1:5]
def current(path):
    out = subprocess.run(["git", "-C", target, "ls-files", "-s", "-z", "--", b":(literal)" + path],
                         capture_output=True, check=True).stdout
    recs = [r for r in out.split(b"\0") if r]
    return recs[0].split(b"\t", 1)[0] if len(recs) == 1 else (b"0 " + b"0" * 40 + b" 0" if not recs else None)
keep = []
for rec in open(snap, "rb").read().split(b"\0"):
    if rec:
        meta, path = rec.split(b"\t", 1)
        if current(path) == meta:
            keep.append((meta, path))
with open(info, "wb") as fi, open(paths, "wb") as fp:
    for meta, path in keep:
        mode, sha, _stage = meta.split(b" ")
        fi.write(mode + b" " + sha + b"\t" + path + b"\0")
        fp.write(path + b"\0")
PY
  [ -s "$guard/park.info" ] || return 0
  GIT_LITERAL_PATHSPECS=1 git -C "$target" reset -q HEAD \
    --pathspec-from-file="$guard/park.paths" --pathspec-file-nul
}

unpark_prestaged() {
  local target="$1" guard="$2"
  [ -s "$guard/park.info" ] || return 0
  git -C "$target" update-index -z --index-info < "$guard/park.info"
}

# A LIVE index.lock is another writer, not debris, and the answer is to wait.
#
# 2026-09-06 14:30, consulting: the q-system commit landed, then the config
# commit died seconds later on "Unable to create '.git/index.lock': File
# exists" and the whole instance was abandoned half-delivered (q-system
# committed, .claude/ written but uncommitted, plugins/ copied but never
# added or deleted). The holder was a peer session's `git status`, which
# refreshes the index under that lock for a fraction of a second. The stale
# lock deletion at the top of the instance loop covers a crashed writer that
# left a lock behind; it cannot cover a writer that is alive right now, and
# deleting THAT lock is how two writers corrupt one index. Captured as
# sp-523c1a25. So: every git command this run makes that takes the index
# lock (add, commit) first waits for the lock to be absent, bounded, and a
# commit that still dies on that exact error is retried a bounded number of
# times. Any other failure is returned unchanged on the first attempt.
# The default has to outlast the LONGEST known instance hold, not a typical
# one. On the same 2026-09-06 run the consulting instance's own Stop-hook
# auto-commit held the index lock through its 445 s pre-commit verify. A 120 s
# bound refuses that instance and leaves its tree half-delivered for manual
# repair, which is the failure this whole change exists to remove. 600 s
# clears 445 s with room. The tests set their own bound through the env var.
LOCK_WAIT_S="${KIPI_UPDATE_LOCK_WAIT_S:-600}"


# A LOCK OR A REBASE IS DEBRIS ONLY WHEN IT IS PROVABLY STALE (ASK-6951, ASK-6906).
#
# The instance loop used to delete HEAD.lock, index.lock and AUTO_MERGE.lock
# whenever they existed, and abort any rebase or merge it found. In consulting
# the lock is routinely LIVE: the Stop-hook auto-commit's `git commit` holds
# index.lock for 5 to 19 minutes while its pre-commit verify runs (pid 59788,
# 2026-12-04; the 2026-09-06 11:41 apply log shows the updater removing one).
# Deleting a live lock lets two writers into one index. Existence proves
# nothing; age alone proves nothing either, because a 19-minute hold is normal.
#
# Stale now means BOTH: no git process has its cwd inside the instance, AND the
# lock (or rebase dir) is older than STALE_LOCK_S. Anything else is waited on
# for LOCK_WAIT_S and then the instance is refused, which is what this script
# already does for a dirty tree. A refused instance is retried next run; a
# deleted live lock is a corrupted index.
STALE_LOCK_S="${KIPI_UPDATE_STALE_LOCK_S:-1800}"

# Seconds since $1 was modified. python3, not stat: BSD and GNU stat disagree
# (-f vs -c). An unreadable path reads as 0, i.e. young, so it is never deleted.
path_age_s() {
  python3 -c 'import os,sys,time; print(max(0, int(time.time() - os.stat(sys.argv[1]).st_mtime)))' \
    "$1" 2>/dev/null || echo 0
}

# 0 when a git process has its cwd inside instance $1. A commit blocked on its
# pre-commit hook is still a `git` process sitting in the instance, and it is
# the holder this exists to see. /proc on Linux, lsof on macOS. When neither
# pgrep nor a cwd reader exists, it answers "live": unknown is not stale.
git_process_in_instance() {
  local target="$1"
  local real
  local pid
  local cwd
  real="$(cd "$target" 2>/dev/null && pwd -P)" || return 0
  command -v pgrep >/dev/null 2>&1 || return 0
  for pid in $(pgrep -x git 2>/dev/null); do
    cwd=""
    if [ -e "/proc/$pid/cwd" ]; then
      cwd="$(readlink "/proc/$pid/cwd" 2>/dev/null || true)"
    elif command -v lsof >/dev/null 2>&1; then
      cwd="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1)"
    else
      return 0
    fi
    case "$cwd" in "$real"|"$real"/*) return 0 ;; esac
  done
  return 1
}

# $1 = instance, $2 = a lock file or rebase dir. 0 = provably stale.
# A dry run works on a `cp -a` copy in a fresh mktemp dir: no git process can
# sit there, and the copied lock keeps the live writer's young mtime. Judging
# it waited LOCK_WAIT_S, refused the preview and filed a false "stopped
# receiving fleet updates" (PR #1117 review r1, major). Debris in the copy is
# always removable; the real instance is never touched by a dry run.
git_debris_is_stale() {
  if [ "${MODEL_RUN:-0}" = "1" ] && [ -n "${DRY_MODEL_ROOT:-}" ]; then
    case "$1" in "$DRY_MODEL_ROOT"/*) return 0 ;; esac
  fi
  [ "$(path_age_s "$2")" -ge "$STALE_LOCK_S" ] && ! git_process_in_instance "$1"
}

# $1 = instance, $2 = lock path. Removes the lock only when it is stale; waits
# for a live or young one up to LOCK_WAIT_S. Returns 1 to refuse the instance.
settle_git_lock() {
  local target="$1"
  local lock="$2"
  local waited=0
  while [ -e "$lock" ]; do
    if git_debris_is_stale "$target" "$lock"; then
      echo "  Removing stale lock: $(basename "$lock") ($(path_age_s "$lock")s old, no git process in the instance)"
      rm -f -- "$lock"
      return 0
    fi
    if [ "$waited" -ge "$LOCK_WAIT_S" ]; then
      echo "  ERROR: live git lock: $(basename "$lock") is held by a git process in this instance or is younger than ${STALE_LOCK_S}s; refusing the instance instead of deleting another writer's lock" >&2
      return 1
    fi
    if [ "$waited" -eq 0 ] || [ $((waited % 10)) -eq 0 ]; then
      echo "  waiting for $(basename "$lock") (${waited}s of ${LOCK_WAIT_S}s)"
    fi
    sleep 1
    waited=$((waited + 1))
  done
  return 0
}
LOCK_RETRY_MAX=3

index_lock_path() {
  local target="$1" lock
  lock="$(git -C "$target" rev-parse --path-format=absolute --git-path index.lock 2>/dev/null)" \
    || lock="$target/.git/index.lock"
  printf '%s\n' "$lock"
}

# $1 = instance path, $2 = the step name the log and the failure carry.
# Returns 1 only when the lock outlived the bound; a missing lock returns 0
# at once, so calling this before every index write costs nothing when the
# checkout is quiet.
wait_for_index_lock() {
  local target="$1" step="$2" lock waited=0
  lock="$(index_lock_path "$target")"
  while [ -e "$lock" ]; do
    if [ "$waited" -ge "$LOCK_WAIT_S" ]; then
      echo "  ERROR: index.lock held past ${LOCK_WAIT_S}s at $step; another git writer owns this checkout" >&2
      return 1
    fi
    if [ "$waited" -eq 0 ] || [ $((waited % 10)) -eq 0 ]; then
      echo "  waiting for index.lock at $step (${waited}s of ${LOCK_WAIT_S}s)"
    fi
    sleep 1
    waited=$((waited + 1))
  done
  return 0
}

# $1 = instance path, $2 = step name, $3.. = the commit command to run.
# Retries ONLY on the live-lock error text; every other failure returns on
# attempt 1 with its stderr intact, because a pre-commit refusal or a bad
# pathspec is not something waiting fixes (self-healing-retry.md rule 5).
retry_on_index_lock() {
  local target="$1" step="$2"
  shift 2
  local attempt=1 rc errf
  errf="$(mktemp)"
  while :; do
    if ! wait_for_index_lock "$target" "$step"; then
      rm -- "$errf"
      return 1
    fi
    if "$@" 2>"$errf"; then
      rc=0
    else
      rc=$?
    fi
    if [ "$rc" -eq 0 ]; then
      cat "$errf" >&2
      rm -- "$errf"
      return 0
    fi
    if [ "$attempt" -lt "$LOCK_RETRY_MAX" ] &&
        grep -qE "index\.lock': File exists|Unable to create .*index\.lock" "$errf"; then
      echo "  commit at $step hit a live index.lock (attempt $attempt of $LOCK_RETRY_MAX); waiting and retrying"
      attempt=$((attempt + 1))
      sleep 1
      continue
    fi
    cat "$errf" >&2
    rm -- "$errf"
    return "$rc"
  done
}

# The run marker: while one instance apply is in flight, <git-common-dir>/
# kipi-update.run holds this pid and the start time. The instance's own
# Stop-hook auto-commit (q-system/hooks/auto-commit.py) refuses to commit
# while a LIVE marker exists, so the updater's half-delivered files are not
# swept into the hook's generic commits mid-run (2026-09-06 14:33, consulting:
# "chore: update rules (10 files)" was the skeleton's rules, committed by the
# hook under its own name while the updater was still delivering; sp-9306036e).
# The common dir, not the worktree's git dir, so a linked worktree of the
# same checkout reads the same marker. Cleared on every exit path.
RUN_MARKER=""
RUN_MARKER_MAX_AGE_S="${KIPI_UPDATE_RUN_MARKER_MAX_AGE_S:-7200}"

# The marker is also the one-run-per-instance lock. A marker whose pid is
# alive and whose stamp is younger than the bound belongs to ANOTHER updater
# still applying this instance; writing over it would let two runs interleave
# on one index and let the first run's clear_run_marker strip the second's
# protection (PR #314 review, round 1). Returns 1 in that case; the caller
# abandons the instance. A dead pid or an old stamp is a crashed run's
# leftover and is replaced.
run_marker_is_live_foreign() {
  local marker="$1" pid stamp age
  [ -f "$marker" ] || return 1
  read -r pid stamp < "$marker" || return 1
  case "$pid" in ''|*[!0-9]*) return 1 ;; esac
  [ "$pid" != "$$" ] || return 1
  kill -0 "$pid" 2>/dev/null || return 1
  age="$(python3 -c 'import calendar,sys,time
try:
    print(int(time.time() - calendar.timegm(time.strptime(sys.argv[1], "%Y-%m-%dT%H:%M:%SZ"))))
except Exception:
    print(-1)' "${stamp:-}" 2>/dev/null)" || age=-1
  [ "$age" -ge 0 ] && [ "$age" -le "$RUN_MARKER_MAX_AGE_S" ]
}
write_run_marker() {
  local target="$1" common
  common="$(git -C "$target" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" \
    || return 0
  if run_marker_is_live_foreign "$common/kipi-update.run"; then
    echo "  ERROR: another fleet update is applying this instance right now (pid $(cut -d' ' -f1 "$common/kipi-update.run")); refusing to run two at once" >&2
    return 1
  fi
  RUN_MARKER="$common/kipi-update.run"
  printf '%s %s\n' "$$" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$RUN_MARKER"
}
# Only this run's own marker is ever removed: the first field is the pid that
# wrote it, and a marker carrying any other pid is left for its owner.
clear_run_marker() {
  local owner
  if [ -n "${RUN_MARKER:-}" ] && [ -f "$RUN_MARKER" ]; then
    owner="$(cut -d' ' -f1 "$RUN_MARKER" 2>/dev/null || true)"
    if [ "$owner" = "$$" ]; then
      rm -- "$RUN_MARKER"
    fi
  fi
  RUN_MARKER=""
}

# One answer to "is this untracked file the founder's work, or this sync's own
# debris?". Two guards ask it -- the .claude/+plugins/ collision scan and the
# q-system collision scan -- and each used to answer with its own carve-out,
# neither knowing about the other's.
#
#   $1 = the file's path in the instance
#   $2 = the file the skeleton would write there, or "" when the caller has none
#   $3 = non-empty when the CALLER's own rsync clears build artifacts anyway
#
# Each argument is a piece of evidence the caller has and the predicate does
# not. Debris takes two forms and they do NOT apply to both callers equally:
# whether a build artifact is debris depends on what that caller's sync is
# about to do to it, so the caller says.
#
# NOT used by the tracked-tree guard further down. That one is
# `git diff --cached --quiet || git diff --quiet` over the WHOLE tree: it takes
# no path and no counterpart, so there is nothing to pass it. And excusing
# debris there would let a modified TRACKED .pyc reach `git add -u`, landing a
# founder edit inside the updater's own commit -- precisely what that guard
# exists to prevent. Measured, not assumed.
is_instance_wip() {
  local instance_file="$1" skeleton_file="$2" caller_clears_artifacts="$3"
  # A regenerable build artifact is not work -- but ONLY for a caller whose own
  # sync clears it regardless. The plugins rsync runs --delete-excluded with
  # exactly these filters, so refusing over one there would block the sync over
  # the very thing the sync is for. Scar 2026-07-25: this matched whenever the
  # plugin DIRECTORY existed in the skeleton, and the scan enumerates
  # gitignored files, so a single __pycache__ entry aborted the config sync on
  # 23 of 23 instances -- and with it .claude/, plugins/, and the 98MB .venv
  # deletion.
  #
  # The q-system rsync has NO --delete-excluded and none of these filters, so
  # there the same path is ordinary content. Excusing it would let the
  # skeleton's copy silently overwrite the instance's, and the post-rsync
  # restore only recovers files the rsync DELETED -- an overwritten one is
  # gone. Latent rather than live today only because the skeleton tracks
  # nothing under q-system/**/.venv/ or .pytest_cache/; that is not a property
  # to depend on.
  if [ -n "$caller_clears_artifacts" ]; then
    case "$instance_file" in
      */.git/*|*/__pycache__/*|*.pyc|*/.venv/*|*/.pytest_cache/*) return 1 ;;
    esac
  fi
  # Byte-identical is not work in progress: it is THIS sync's own output from a
  # run that died after the rsync and before the commit. Treating it as WIP
  # made one interrupted sync brick an instance permanently -- every later run
  # refused, and the only recovery was deleting files by hand. Observed on a
  # real run 2026-07-25: 40 residue files, all identical to the skeleton.
  # A caller that cannot name a counterpart passes "" and skips this test.
  if [ -n "$skeleton_file" ] && [ -f "$skeleton_file" ] &&
      [ -f "$instance_file" ] && cmp -s "$instance_file" "$skeleton_file"; then
    return 1
  fi
  # AN OLDER SKELETON BLOB IS ALSO NOT WORK (sp-940bcf47, measured 2026-08-14 PT).
  #
  # The byte-identical test above only recognises THIS sync's own output. An
  # untracked file written by an EARLIER sync, differing from the current
  # skeleton copy, looked like work-in-progress and refused the instance on
  # every run afterwards. one registered instance sat exactly there with an untracked
  # q-system/.q-system/scripts/merge-bypass-gate.py, and fleet-reach-audit.py
  # reported WOULD-SYNC for it the whole time because the audit does not model
  # this check. Real reach was 21 of 22 while the number on screen said 22.
  #
  # The exemption is EXACTLY as narrow as fleet-unblock's `commit` proof, and
  # for the same reason: a founder hand-edit does not produce bytes that collide
  # with a blob the skeleton itself once held at the same path. Anything the
  # skeleton never wrote there is still work and still refuses.
  #
  # Fail closed. The helper exits 2 when it cannot decide, and only exit 0 --
  # "the skeleton demonstrably shipped this blob here" -- excuses the file. A
  # missing helper therefore refuses, which is the behaviour before this change.
  local skeleton_repo_path="${4:-}"
  if [ -n "$skeleton_repo_path" ] && [ -f "$instance_file" ] &&
      [ -f "$SCRIPT_DIR/kipi-update-wip-check.py" ] &&
      python3 "$SCRIPT_DIR/kipi-update-wip-check.py" \
        --skeleton "$SCRIPT_DIR" --skeleton-path "$skeleton_repo_path" \
        --file "$instance_file" 2>/dev/null; then
    return 1
  fi
  return 0
}

config_source_manages() {
  local relative="$1"
  case "$relative" in
    .claude/settings.json)
      return 0
      ;;
    .claude/agents/*.md|.claude/rules/*.md|.claude/output-styles/*.md)
      [ -f "$SCRIPT_DIR/$relative" ]
      return
      ;;
    plugins/*/*)
      # Anything under a managed plugin dir is a candidate collision: the rsync
      # is --delete, so it removes instance files the skeleton does not carry.
      # Whether a given one is WIP or this sync's own debris is is_instance_wip's
      # call; this function answers only "does the skeleton manage this path?".
      is_managed_plugin_path "$relative"
      return
      ;;
  esac
  return 1
}

reject_untracked_config_collisions() {
  local target="$1"
  local relative counterpart
  while IFS= read -r -d '' relative; do
    # Byte-identical residue is this sync's own half-finished output, not the
    # founder's work -- the same carve-out the q-system guard already had. A
    # run that died after writing .claude/ and before committing left identical
    # untracked files here, and every later run then refused on them. That is
    # exactly how sp-5f2d2a63 bricked an instance at the other guard; this one
    # simply had not been given the carve-out yet.
    #
    # settings.json is the one managed path with no byte source: it is
    # GENERATED by kipi-settings-merge.py from settings-template.json, so the
    # skeleton's own copy is not what gets written there and comparing against
    # it would excuse a file this sync never produced.
    # THE HISTORICAL-BLOB EXEMPTION BELONGS HERE TOO (PR #185 review, major).
    #
    # sp-940bcf47 wired it into the q-system collision path only, so updater
    # residue under .claude/ or plugins/ from an EARLIER sync -- differing from
    # the current skeleton copy, so the byte-identical carve-out above misses it
    # -- still aborted the instance on every run. Same defect, same blast
    # radius, one call site further down. Wiring one and not the other is how a
    # carve-out gets a reputation for not working.
    #
    # The mapping is IDENTITY here: .claude/ and plugins/ live at the skeleton
    # root, so the instance's spelling of the path is the skeleton repo's too.
    # That is why the argument is passed per call site instead of derived inside
    # the helper -- the q-system path needs a q-system/ prefix and this one
    # must not have one.
    #
    # settings.json keeps its carve-out for BOTH checks. It is GENERATED by
    # kipi-settings-merge.py from settings-template.json, so no blob in skeleton
    # history is what belongs in an instance; excusing a file because the
    # skeleton once shipped that content would excuse a copy this sync never
    # produced and would never produce.
    case "$relative" in
      .claude/settings.json) counterpart=""; skeleton_rel="" ;;
      *) counterpart="$SCRIPT_DIR/$relative"; skeleton_rel="$relative" ;;
    esac
    if config_source_manages "$relative" &&
        is_instance_wip "$target/$relative" "$counterpart" clears-build-artifacts \
          "$skeleton_rel"; then
      echo "  ERROR: untracked WIP collides with managed config: $relative"
      return 1
    fi
  done < <(
    # UNTRACKED only, not --ignored. This guard exists to protect WORK from a
    # sync that would overwrite or --delete it. A file the instance itself
    # gitignores is, by its own declaration, not work; one real instance
    # returns 2569 ignored entries under these two dirs and the first of them
    # aborted the whole config block. Genuinely precious untracked state lives
    # under q-system/, which has its own snapshot-and-restore path.
    git -C "$target" ls-files -z --others --exclude-standard -- \
      .claude/ plugins/
  )
}

trap cleanup_updater_temps EXIT

# THE 2026-09-20 SCAR, and the reason this runs before a single instance is
# touched rather than being a line in a runbook.
#
# A full run costs 20-25 minutes and reports only the FIRST refusal per
# instance. So an operator diagnosing "why will the fleet not sync" by running
# it learns exactly one blocker per 25 minutes. Measured: FIVE runs across two
# days (2026-09-19 and 2026-09-20), each surfacing one new blocker -- a dirty
# tree, then a skeleton one commit behind origin/main, then four dangling
# symlinks -- and the fleet was not synced at the end of either day.
#
# fleet-reach-audit.py answers the same question for every instance at once,
# read-only, in about a second. It existed the whole time. It was written on
# 2026-08-14 (ASK-797/ASK-803) after the same pattern burned that rollout, and
# neither 2026-09 session opened it.
#
# A memory file, a rule, or a comment would not have changed that: the previous
# sessions had all three and still reached for the 25-minute tool. So the audit
# is not documented here, it is INVOKED here, and the long path cannot start
# without the short answer being printed first.
#
# Three deliberate choices:
#
#   IT PRINTS EVERY TIME, including on a clean fleet. "REACH: 24 of 24" costs
#   one line and is the liveness signal -- a preflight that only speaks when
#   unhappy is indistinguishable from one that did not run (the zero-vs-never
#   rule this repo already applies to its counters).
#
#   IT REFUSES WHEN BLOCKERS EXIST, in BOTH modes. A run that proceeds past a
#   known blocker spends 25 minutes to re-report what was just printed. The
#   hatch is --skip-reach-preflight, named in the refusal, because a single
#   permanently-stuck instance must not be able to wedge the other 24.
#
#   A MISSING OR MUTE AUDIT ABORTS, matching the propagation leak gate above.
#   A preflight that silently passes when its own tool is broken is the
#   "gate that cannot run must not pass" defect, and this file already refuses
#   that way for the leak gate. The ONE exception is a skeleton with no
#   instance-registry.json -- every kipi-update test fixture is exactly that --
#   and the disarm is announced rather than silent.
#
# Pinned by test-kipi-update-reach-preflight.sh.
# Busy guard. Returns 0 when no process matching the target's guard regex is
# running (or it has none), 1 after KIPI_BUSY_WAIT_SECS (default 600). Polls every
# KIPI_BUSY_POLL_SECS (default 15). The sleep is the updater's own wait loop, run
# as the founder's launchd/shell job, never inside an agent tool call.
KIPI_BUSY_GUARDS_DEFAULT='ASK_AI_consultant=follow_main\.sh|content-engine-runner\.sh|pipeline\.daily|problems-run\.sh'
# The processes that ARE the job, not processes that merely mention it. `pgrep -f`
# matched the whole command line, so a wait loop whose text contains
# "pipeline.daily" (consulting-72's heartbeat wait, pid 28423, 2026-11-01) held the
# approved consulting apply at "busy, nothing written" forever. A process counts
# only when its argv0 or its first non-flag argument has a basename equal to a
# guard name (with an optional .py/.sh), so `bash job.sh` and `python3 -u job.py`
# match and `bash -c 'until ...; # job.sh'` does not (argv1 is -c, and its text
# is not an argument we read). The updater's own pid and its ancestors are
# excluded: they carry this script's name and arguments.
busy_processes() {
  local re="$1" skip=" $$ " p
  p=$$
  while [ "${p:-0}" -gt 1 ] 2>/dev/null; do
    p="$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')"
    [ -n "$p" ] && skip="$skip$p "
  done
  ps -axo pid=,command= | awk -v re="^(${re})(\\.py|\\.sh)?$" -v skip="$skip" '
    function base(s,   n, a) { n = split(s, a, "/"); return a[n] }
    {
      pid = $1
      if (index(skip, " " pid " ")) next
      hit = (base($2) ~ re)
      for (i = 3; i <= NF && !hit; i++) {
        if ($i ~ /^-/) continue
        hit = (base($i) ~ re)
        break
      }
      if (hit) print pid ":" base($2)
    }'
}

wait_for_quiet_target() {
  local target="$1" guards="${KIPI_BUSY_GUARDS-$KIPI_BUSY_GUARDS_DEFAULT}" g re waited=0
  re=""
  while IFS= read -r g; do
    [ "${g%%=*}" = "$target" ] && re="${g#*=}"
  done <<< "$(printf '%s\n' "$guards" | tr ';' '\n')"
  [ -n "$re" ] || return 0
  while [ -n "$(busy_processes "$re")" ]; do
    if [ "$waited" -ge "${KIPI_BUSY_WAIT_SECS:-600}" ]; then
      echo "  $target busy after ${waited}s; still running: $(busy_processes "$re" | head -3 | tr '\n' ' ')"
      return 1
    fi
    [ "$waited" -eq 0 ] && echo "  $target is busy; waiting for: $(busy_processes "$re" | head -3 | tr '\n' ' ')"
    sleep "${KIPI_BUSY_POLL_SECS:-15}"
    waited=$((waited + ${KIPI_BUSY_POLL_SECS:-15}))
  done
  return 0
}

reach_preflight() {
  local audit="$SCRIPT_DIR/fleet-reach-audit.py" out rc
  if [ "$SKIP_REACH_PREFLIGHT" = "1" ]; then
    echo "reach preflight: SKIPPED (--skip-reach-preflight); blockers will be"
    echo "  discovered one instance at a time, which is what this flag costs."
    return 0
  fi
  # DISARMED, not aborted, when the skeleton carries no registry OR no audit.
  # Every kipi-update fixture builds a partial skeleton: a registry but no
  # fleet-*.py. Aborting there made three separation tests red (PR #396 review),
  # which is this gate going red on its own population -- the shape that gets a
  # gate switched off. A PRESENT-BUT-BROKEN audit still aborts below; that is
  # the "cannot run must not pass" case. Absent in a synthetic skeleton is not.
  if [ ! -f "$SCRIPT_DIR/instance-registry.json" ]; then
    echo "reach preflight: disarmed (no instance-registry.json at $SCRIPT_DIR)"
    return 0
  fi
  if [ ! -f "$audit" ]; then
    echo "reach preflight: disarmed (no fleet-reach-audit.py at $SCRIPT_DIR)"
    return 0
  fi
  # stderr is NOT redirected (ASK-1965). The audit raises a RuntimeError written
  # for exactly the case where it cannot build the guard's pathspec; the old
  # 2>/dev/null deleted it and left an ABORT naming only an exit code.
  # A non-zero exit aborts even with stdout present: a raising audit is no verdict.
  # --gates: run each target's own pre-commit gates in a scratch worktree BEFORE
  # any write (ASK-3621). Scoped to --only so a red gate in one instance cannot
  # stop a run aimed at another. A dry run probes too: the probe is read-only.
  local audit_args=(--json --gates --registry "$REGISTRY")
  [ -n "${ONLY:-}" ] && audit_args+=(--only "$ONLY")
  out="$(python3 "$audit" "${audit_args[@]}")" && rc=0 || rc=$?
  if [ -z "$out" ] || [ "$rc" -ne 0 ]; then
    echo ""
    echo "ABORT: the reach preflight produced no verdict (exit $rc)."
    echo "The audit's own error, if it wrote one, is printed directly above."
    echo "A preflight that cannot run must not pass. Fix it, or pass"
    echo "--skip-reach-preflight to proceed without it."
    exit 1
  fi
  # SCOPED TO WHAT THIS RUN WOULD TOUCH, and refusing only on FLEET-caused
  # blockers. Both halves are the same review finding (PR #396, major):
  #
  #   * counting every instance meant one repo holding founder work refused a
  #     run scoped to a DIFFERENT, clean instance. On the live fleet that is
  #     every invocation, and the only escape is --skip-reach-preflight, i.e.
  #     the gate off.
  #   * BLOCKED-FOUNDER is a CORRECT refusal that stands until the founder
  #     commits. It is theirs to clear, it is not a defect, and it must never
  #     stop an unrelated instance from syncing. It prints as information.
  #
  # BLOCKED-FLEET is the updater's own exhaust, `fleet-unblock.py --apply`
  # clears it with a proof per path, and THAT is worth refusing over.
  # `|| rc=$?`, and neither a bare call nor `if !`. Two traps, both hit:
  #   * this file runs under `set -e` (line 2), so a BARE python3 exiting
  #     non-zero kills the script before rc is read and the remedy never prints;
  #   * `if ! python3 ...; then rc=$?; fi` looks like the fix and is not -- `!`
  #     inverts the status, so $? inside the branch is 0 and the refusal is
  #     skipped entirely, which let the run ENTER a blocked instance.
  # Only `|| rc=$?` both suppresses set -e and preserves python's real status.
  rc=0
  GATED_FILE="$(mktemp)"
  python3 - "$out" "${ONLY:-}" "$GATED_FILE" <<'PYEOF' || rc=$?
import json, sys
rows = json.loads(sys.argv[1])
only = sys.argv[2]
if only:
    rows = [r for r in rows if r.get("name") == only]
fleet = [r for r in rows if r.get("verdict") == "BLOCKED-FLEET"]
# `never-commit` paths are untracked INSIDE the instance loop (ASK-605), so an
# instance blocked by nothing else must not abort the run before that loop. The
# first version of that fix aborted the whole fleet here (PR #430 review). A
# MIXED instance aborts a run scoped to it with --only; in a fleet run it is
# skipped and reported (ASK-5795), and fleet-unblock clears its other paths so
# the next run sees it never-commit-only.
def _in_loop_only(r):
    kinds = {b.get("kind") for b in (r.get("blocked_by") or [])}
    return bool(kinds) and kinds <= {"never-commit"}
in_loop = [r for r in fleet if _in_loop_only(r)]
fleet = [r for r in fleet if not _in_loop_only(r)]
founder = [r for r in rows if r.get("verdict") == "BLOCKED-FOUNDER"]
gated = [r for r in rows if r.get("verdict") == "BLOCKED-GATE"]
ok = [r for r in rows if r.get("verdict") == "WOULD-SYNC"]
# MISSING and NOT-A-REPO count against the denominator, so they are NAMED.
# Unnamed, they read as an unexplained shortfall -- "23 of 24" with nothing
# accounting for the 24th (PR #396 review round 2, minor).
other = [r for r in rows
         if r.get("verdict") not in ("WOULD-SYNC", "BLOCKED-FLEET", "BLOCKED-FOUNDER", "BLOCKED-GATE")]
scope = f" (scoped to --only {only})" if only else ""
# The headline says what the audit MEASURED (a dirty tree inside the synced
# pathspec), never "would sync now": a stale skeleton or a dangling symlink
# still fails the run after this line prints (PR #396 review, ASK-1965). The
# unsyncable verdicts are counted IN the headline so the shortfall is explained
# on the line an operator actually reads.
counts = {}
for r in other:
    counts[r.get("verdict")] = counts.get(r.get("verdict"), 0) + 1
unsyncable = "".join(f"; {n} {v}" for v, n in sorted(counts.items()))
print(f"reach preflight: {len(ok)} of {len(rows)} clear of dirty-tree blockers"
      f"{unsyncable}{scope} (stale skeleton and symlinks are separate gates)")
for r in other:
    print(f"  {r['name']}: {r.get('verdict')} (counted in the total, not syncable)")
for r in founder:
    print(f"  {r['name']}: founder work, correctly refused until committed "
          f"(not a fleet blocker, not counted against this run)")
    for b in (r.get("blocked_by") or [])[:5]:
        print(f"      {b.get('status','?')}  {b.get('path')}")
for r in in_loop:
    print(f"  {r['name']}: tracked never-commit state, untracked in the loop below")
    for b in (r.get("blocked_by") or [])[:5]:
        print(f"      {b.get('status','?')}  {b.get('path')}")
for r in fleet:
    print(f"  {r['name']}: BLOCKED by updater exhaust")
    for b in (r.get("blocked_by") or [])[:5]:
        print(f"      {b.get('status','?')}  {b.get('path')}")
for r in gated:
    print(f"  {r['name']}: BLOCKED by its own pre-commit gate(s): "
          f"{', '.join(r.get('gates_red') or [])}")
# Scoped to ONE instance (--only), a red gate aborts: there is nothing else to
# run. In a fleet run it must NOT abort the others -- PR #396's lesson, one
# instance's refusal stopping every sync. The names go to a file the loop reads,
# and each is skipped UNWRITTEN there.
open(sys.argv[3], "w").write("".join(r["name"] + "\n" for r in gated + (fleet if not only else [])))
# One "name<TAB>reason" line per instance the loop must skip. The loop prints it
# on stdout AND stderr and carries it into the summary, so a skip is never silent.
# (ASK-5795, 2026-11-27: one instance's token-guard.py edit aborted the
# unattended 08:00 run for all 15 instances; fleet-unblock cannot attribute it,
# so the abort could never clear itself and 7 instances stayed stale 9 days.)
# Scoped to --only, a blocked target still aborts: there is nothing else to run.
with open(sys.argv[3] + ".why", "w") as fh:
    for r in gated:
        fh.write("%s\tblocked by its own pre-commit gate(s): %s\n" % (r["name"], ", ".join(r.get("gates_red") or [])))
    if not only:
        for r in fleet:
            paths = ", ".join(str(b.get("path")) for b in (r.get("blocked_by") or [])[:3])
            fh.write("%s\tblocked by updater exhaust: %s (fleet-unblock.py --apply, or commit it)\n" % (r["name"], paths))
sys.exit(3 if (gated and only) else (2 if (fleet and only) else 0))
PYEOF
  if [ "$rc" -eq 3 ]; then
    echo ""
    echo "ABORT: the target's own pre-commit gate is red on its current HEAD."
    echo "Nothing was written to it. The gate is named above; fix the"
    echo "cause (environment or the target), do not skip the gate."
    exit 1
  fi
  if [ "$rc" -eq 2 ]; then
    echo ""
    echo "ABORT: the instance this run is scoped to carries the updater's own exhaust."
    echo "This is what the audit CAN see -- a dirty tree inside the synced"
    echo "pathspec. It does NOT cover a stale skeleton or a dangling symlink;"
    echo "those are separate gates, above and inside the loop."
    echo ""
    echo "  clear what is attributable:  python3 $SCRIPT_DIR/fleet-unblock.py --apply --registry $REGISTRY"
    echo "  re-measure:                  python3 $audit"
    echo "  proceed anyway:              $0 $UPDATE_ARGV --skip-reach-preflight"
    echo ""
    echo "  fleet-unblock clears only what it can ATTRIBUTE, and it exits 0 even"
    echo "  when it refuses a path -- so a clean-looking run can change nothing."
    echo "  Read its 'refused' count. If the re-measure above still names the same"
    echo "  instance, that path needs a decision, not another --apply: commit it,"
    echo "  or scope this run with --only, or proceed with --skip-reach-preflight."
    exit 1
  fi
  if [ "$rc" -ne 0 ]; then
    echo ""
    echo "ABORT: could not read the reach verdict (exit $rc)."
    exit 1
  fi
}
timing_mark reach-preflight-begin
reach_preflight

while IFS='|' read -r name path prefix itype declared; do
  # Filter INSIDE the loop, not in the feed, so an --only name that matches
  # nothing is caught by the post-loop check rather than reading as an empty
  # registry.
  if [ -n "$ONLY" ] && [ "$name" != "$ONLY" ]; then
    continue
  fi
  echo "--- $name ($itype) ---"
  if [ -n "${GATED_FILE:-}" ] && grep -qxF -- "$name" "$GATED_FILE" 2>/dev/null; then
    SKIP_WHY="$(awk -F'\t' -v n="$name" '$1 == n { print $2; exit }' "$GATED_FILE.why" 2>/dev/null || true)"
    SKIP_WHY="${SKIP_WHY:-blocked by its own pre-commit gate (named in the reach preflight above)}"
    echo "  SKIPPED UNWRITTEN: $SKIP_WHY"
    echo "kipi-update: $name SKIPPED UNWRITTEN: $SKIP_WHY" >&2
    INSTANCE_FAIL_NOTE="skipped: $SKIP_WHY"
    count_instance_failure
    echo ""
    continue
  fi
  # ASK-3621 / consulting-72 ruling 2026-10-31: the consulting root runs launchd
  # jobs that write into the same tree the rsync rewrites. Wait while one is up,
  # then abandon the target UNWRITTEN rather than race it. The pattern list is
  # data (KIPI_BUSY_GUARDS, "name=regex"), and the updater does the check itself
  # so no operator has to remember to run pgrep first.
  if [ "$DRY_RUN" != "--dry-run" ] && ! wait_for_quiet_target "$name"; then
    echo "  ERROR: $name is busy (jobs matching its busy guard still running); nothing written"
    count_instance_failure
    echo ""
    continue
  fi

  if [ ! -d "$path" ]; then
    echo "  SKIP: path $path does not exist"
    SKIP=$((SKIP + 1))
    # A row declared not managed gets nothing either way, so its missing folder is no news.
    [ "$declared" != "declared" ] || PLANNED_SKIP=$((PLANNED_SKIP + 1))
    echo ""
    continue
  fi

  # Standalone repos have no skeleton subtree; nothing to sync and the updater
  # must not auto-commit or rsync into them. (A null subtree_prefix used to
  # crash the registry parser below -- keep this guard before any mutation.)
  #
  # Receiving nothing is legitimate. Receiving nothing SILENTLY is not: this
  # branch printed one identical line either way, so `reddit-build-radar` sat in
  # the fleet's 24 governed instances with 0 skeleton capabilities -- no
  # token-guard, no .claude/rules/, no capability gate -- and every fleet-wide
  # claim about gates holding had an exception nobody could see (ASK-117). The
  # declaration is what separates a decision from an oversight, so an entry
  # without one is a run failure, not a skip.
  if [ "$itype" = "standalone" ] || [ -z "$prefix" ]; then
    if [ "$declared" = "declared" ]; then
      echo "  SKIP: declared not skeleton-managed (skeleton_managed=false)"
      SKIP=$((SKIP + 1))
      PLANNED_SKIP=$((PLANNED_SKIP + 1))
    else
      echo "  UNDECLARED NON-PROPAGATING: registered as an instance but receives"
      echo "    no skeleton propagation, and nothing on record says that is intended."
      echo "    Add \"skeleton_managed\": false to its instance-registry.json entry"
      echo "    with a note, or give it a subtree_prefix so it actually syncs."
      UNDECLARED="$UNDECLARED $name"
      # Through the helper, not a bare FAIL+1: the sweep-history row read this
      # as failed=1 with no name, so the one class where the name is the whole
      # value could never raise a regression (PR #439 review, major 2).
      count_instance_failure
    fi
    echo ""
    continue
  fi

  MODEL_RUN=0
  DRY_MODEL_ROOT=""
  # Per-instance, not per-run. A stale CHECKPOINT_TARGET would let an early
  # bail on instance B restore against instance A's recorded state; a stale
  # SNAP would point restore at a torn-down directory.
  CHECKPOINT_TARGET=""
  CHECKPOINT_PREFIX=""
  # The checkpoint DIRECTORY too, not only the target. restore_instance returns
  # early on an empty target, so a bail before this instance's checkpoint
  # already restored nothing; clearing the directory as well makes that
  # structural rather than dependent on one guard line, and stops the
  # previous instance's snapshot outliving its iteration (PR #314 round 3).
  if [ -n "${CHECKPOINT_DIR:-}" ] && [ -d "$CHECKPOINT_DIR" ]; then
    rm -r -- "$CHECKPOINT_DIR"
  fi
  CHECKPOINT_DIR=""
  SNAP=""
  ORIGINAL_PATH="$path"
  ORIGINAL_HEAD=""
  if [ "$DRY_RUN" = "--dry-run" ]; then
    DRY_MODEL_ROOT="$(mktemp -d)"
    MODEL_RUN=1
    # Neutralize hooks for the WHOLE modeled iteration, not just the commit. A
    # direct-clone dry run runs fetch/pull/rebase/merge inside the model, which
    # fires pre-rebase, post-rewrite, post-merge and post-checkout out of the
    # COPIED .git (or an absolute core.hooksPath) -- production side effects
    # escaping a run that is supposed to change nothing. GIT_CONFIG_* env beats
    # local and worktree config, so it is the only scope the modeled repo cannot
    # override from inside; `git -c` still beats it, which is what keeps
    # guarded_commit authoritative.
    DRY_HOOKS_DIR="$DRY_MODEL_ROOT/no-hooks"
    if ! mkdir -p "$DRY_HOOKS_DIR"; then
      abandon_instance "  ERROR: could not create the isolated dry-run hooks directory" && continue
    fi
    unset GIT_CONFIG_PARAMETERS
    case "${GIT_CONFIG_COUNT:-}" in
      ''|*[!0-9]*) ;;
      *)
        if [ "$GIT_CONFIG_COUNT" -le 4096 ]; then
          INHERITED_CONFIG=0
          while [ "$INHERITED_CONFIG" -lt "$GIT_CONFIG_COUNT" ]; do
            unset "GIT_CONFIG_KEY_$INHERITED_CONFIG" \
              "GIT_CONFIG_VALUE_$INHERITED_CONFIG"
            INHERITED_CONFIG=$((INHERITED_CONFIG + 1))
          done
        fi
        ;;
    esac
    export GIT_CONFIG_COUNT=1
    export GIT_CONFIG_KEY_0=core.hooksPath
    export GIT_CONFIG_VALUE_0="$DRY_HOOKS_DIR"
    ORIGINAL_HEAD="$(git -C "$path" rev-parse HEAD 2>/dev/null || true)"
    if [ -z "$ORIGINAL_HEAD" ]; then
      abandon_instance "  ERROR: could not resolve production HEAD for dry-run model" && continue
    fi
    # Projection A. It re-enters the one scan itself, which also populates
    # MODEL_SKIPPED_PATHS -- projection B, read directly by the symlink walk
    # below and by the count on the next line.
    model_rsync_excludes "$path"
    if [ "${#MODEL_SKIPPED_PATHS[@]}" -gt 0 ]; then
      echo "  dry-run model: skipped ${#MODEL_SKIPPED_PATHS[@]} nested repositories (separate repos, not synced)"
    fi
    if ! MODEL_IGNORED_LINKS_FILE="$DRY_MODEL_ROOT/ignored-links" \
        MODEL_STANDIN_LINKS_FILE="$DRY_MODEL_ROOT/standin-links" \
        python3 - "$path" ${MODEL_SKIPPED_PATHS[@]+"${MODEL_SKIPPED_PATHS[@]}"} <<'PY'
import os
import pathlib
import subprocess
import sys

# An escaping symlink is allowed ONLY when it resolves to an existing regular
# file. Such a link cannot leak a write: rsync and git replace the link itself
# rather than writing through it, which test-kipi-update-safety.sh asserts by
# checking the outside target is byte-identical after a dry run.
#
# Everything else that escapes is refused, for two different reasons:
#   - a DIRECTORY is a live path prefix a write can descend into
#   - a DANGLING target is worse, not better: nothing exists to replace, so a
#     mkdir -p or a redirect under it materialises the path OUTSIDE the model
#     (test-kipi-update-dry-final-state.sh plants exactly that shape)
#
# Scar 2026-07-25 (ASK_AI_consultant, fleet rollout): this walked the whole
# instance and refused on ANY escaping target, so every instance carrying a
# kipi-mcp virtualenv was unmodelable -- `.venv/bin/python -> /abs/python3.12`
# plus a relative `python3 -> python` that inherits the escape through the
# chain. That is the normal shape of every venv on disk and says nothing about
# update safety.
root = pathlib.Path(sys.argv[1]).resolve()
# Paths the model will not copy. A link inside one can never reach the model,
# so it cannot leak a write, and refusing on it would let rot in a SEPARATE
# repo block this instance forever. Scar 2026-07-25: personal-brand's broken
# canonical links refused cole-gtm, its parent, for a sync that never touches
# personal-brand at all.
skipped = {(root / arg).resolve(strict=False) for arg in sys.argv[2:]}
# Links the model leaves out, one relative path per line, for the rsync excludes.
ignored_out = open(os.environ["MODEL_IGNORED_LINKS_FILE"], "w")
# Tracked links the model holds as a stand-in, one relative path per line.
standin_out = open(os.environ["MODEL_STANDIN_LINKS_FILE"], "w")


def left_out(candidate):
    """True for a link git IGNORES and does not track, which the model can leave
    out: a path the model does not contain cannot be written through.

    Scar ASK-3887 (measured 2026-11-06): a client instance carries a
    gitignored link from one of its folders to another repo on purpose, and this
    walk refused every dry run of it. `git check-ignore` exits 0 only for an ignored path that
    is not tracked; a tracked link (even one a .gitignore line names) and a path
    under .git/ exit 1 and keep the refusal, as does any git error. A name that
    rsync would read as a pattern is not left out, so the exclude cannot match
    more than this one path.
    """
    rel = str(candidate.relative_to(root))
    if any(ch in rel for ch in "*?[\\\n"):
        return False
    try:
        result = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "--", rel],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    if result.returncode != 0:
        return False
    ignored_out.write(rel + "\n")
    return True


def stood_in(candidate):
    """True for a TRACKED link, which the model keeps at its path but repoints at
    a scratch directory beside the model, so a write through it stays there.

    Scar ASK-4969 (measured 2026-11-25): a client instance tracks a case
    folder's link into a cloud drive, so it is repo content the model cannot
    leave out (left_out above), and refusing it blocked every dry run of the
    instance. An untracked, unignored escaping link still refuses: it is a stray
    the instance should commit or ignore, not content the sync has to model.
    Same pattern-character rule as left_out, plus --literal-pathspecs so a name
    like ":(icase)a" asks about itself, not a pathspec match (PR #881 finding 4).
    """
    rel = str(candidate.relative_to(root))
    # A tab too: standin-map is tab-delimited (PR #881 round 2, minor 2). And
    # a newline in the TARGET, which the map stores unescaped (round 3).
    if any(ch in rel for ch in "*?[\\\n\t") or "\n" in os.readlink(candidate):
        return False
    try:
        result = subprocess.run(
            ["git", "--literal-pathspecs", "-C", str(root), "ls-files", "--error-unmatch", "--", rel],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    if result.returncode != 0:
        return False
    standin_out.write(rel + "\n")
    return True


for current, directories, files in os.walk(root, followlinks=False):
    directories[:] = [
        name for name in directories
        if pathlib.Path(current, name).resolve(strict=False) not in skipped
    ]
    for name in directories + files:
        candidate = pathlib.Path(current, name)
        if not candidate.is_symlink():
            continue
        target = os.readlink(candidate)
        # is_file() follows the whole chain and is False for both a directory
        # and a dangling target, which is the line that matters. A link to a
        # real file is safe everywhere: rsync and git replace the link rather
        # than writing through it, so it cannot mutate what it points at.
        if candidate.is_file():
            continue
        # Not a file, so a write can descend into it or materialise it. It is
        # only safe if the whole chain is relative AND stays inside the
        # instance: relative hops follow the copy into the model, an absolute
        # hop keeps pointing at PRODUCTION even when it names a path inside
        # the instance -- which is the isolation break, not the escape.
        hop = candidate
        internal = True
        for _ in range(40):
            if not hop.is_symlink():
                break
            hop_target = os.readlink(hop)
            if os.path.isabs(hop_target):
                internal = False
                break
            hop = hop.parent / hop_target
            try:
                hop.resolve(strict=False).relative_to(root)
            except ValueError:
                internal = False
                break
        else:
            internal = False
        if internal or left_out(candidate):
            continue
        if stood_in(candidate):
            continue
        reason = "directory" if candidate.is_dir() else "dangling"
        print(f"unsafe {reason} symlink escapes the disposable model: {candidate.relative_to(root)} -> {target}", file=sys.stderr)
        raise SystemExit(1)
PY
    then
      abandon_instance "  ERROR: unsafe symlink prevents isolated dry-run modeling" && continue
    fi
    # The walk's left-out links become rsync excludes, so the model never holds
    # them (ASK-3887). Anchored with a leading slash: the walk refused any name
    # rsync would read as a pattern.
    MODEL_IGNORED_LINKS=0
    if [ -s "$DRY_MODEL_ROOT/ignored-links" ]; then
      while IFS= read -r ignored_rel; do
        [ -n "$ignored_rel" ] || continue
        MODEL_EXCLUDES+=(--exclude="/$ignored_rel")
        MODEL_IGNORED_LINKS=$((MODEL_IGNORED_LINKS + 1))
      done < "$DRY_MODEL_ROOT/ignored-links"
      echo "  dry-run model: left out $MODEL_IGNORED_LINKS gitignored symlink(s) that leave the instance (not modeled)"
    fi
    SOURCE_GIT_DIR="$(
      git -C "$path" rev-parse --path-format=absolute --git-common-dir \
        2>/dev/null || true
    )"
    SOURCE_WORKTREE_GIT_DIR="$(
      git -C "$path" rev-parse --path-format=absolute --git-dir \
        2>/dev/null || true
    )"
    if [ -n "$SOURCE_WORKTREE_GIT_DIR" ] &&
        { [ -f "$SOURCE_WORKTREE_GIT_DIR/MERGE_HEAD" ] ||
          [ -d "$SOURCE_WORKTREE_GIT_DIR/rebase-merge" ] ||
          [ -d "$SOURCE_WORKTREE_GIT_DIR/rebase-apply" ]; }; then
      abandon_instance "  ERROR: active merge or rebase cannot be modeled safely" && continue
    fi
    ORIGINAL_BRANCH="$(git -C "$path" symbolic-ref --short -q HEAD || true)"
    MODEL_SETUP_FAILED=0
    # What the .git copy byte-writes: nothing when cp -a -c clones it, the whole
    # directory otherwise, and (an upper bound) the object store on the fetch path.
    MODEL_GIT_KB=0
    if [ -d "$path/.git" ]; then
      model_can_clone "$path" "$DRY_MODEL_ROOT" ||
        MODEL_GIT_KB="$(du -sk "$path/.git" 2>/dev/null | awk '{ print $1 }' || true)"
    elif [ -n "$SOURCE_GIT_DIR" ]; then
      # || true: under set -e a du that hits one unreadable entry (a concurrent
      # git removing a temp object) killed the whole fleet run with no line in
      # the log (PR #931 review, finding 1). A short count only lowers the estimate.
      MODEL_GIT_KB="$(du -sk "$SOURCE_GIT_DIR/objects" 2>/dev/null | awk '{ print $1 }' || true)"
    fi
    if ! model_plan_copy "$path" "$DRY_MODEL_ROOT"; then
      abandon_instance "  ERROR: could not list the tree for the dry-run model" && continue
    fi
    # A SKIP, not a failure (PR #931 review, finding 1). Counted as a failure,
    # one dry sweep under the floor became a sweep-history row that
    # fleet-health-daily.py files as "<instance> stopped receiving fleet
    # updates", once per instance, with nothing in it about disk.
    if ! model_space_preflight "$path" "$DRY_MODEL_ROOT" "${MODEL_GIT_KB:-0}"; then
      echo "  SKIP: dry-run model refused: $MODEL_SPACE_REASON"
      restore_instance
      clear_run_marker
      cleanup_dry_model
      SKIP=$((SKIP + 1))
      echo ""
      continue
    fi
    if [ -d "$path/.git" ]; then
      if ! mkdir -p "$DRY_MODEL_ROOT/instance" ||
          ! model_copy_tree "$path" "$DRY_MODEL_ROOT/instance" \
            "$DRY_MODEL_ROOT/large-files" ||
          ! cp -a ${MODEL_CP_CLONE[@]+"${MODEL_CP_CLONE[@]}"} "$path/.git" \
            "$DRY_MODEL_ROOT/instance/.git"; then
        MODEL_SETUP_FAILED=1
      fi
    else
      if [ -z "$SOURCE_GIT_DIR" ] ||
          [ -z "$SOURCE_WORKTREE_GIT_DIR" ] ||
          ! git init --quiet "$DRY_MODEL_ROOT/instance" ||
          ! git -C "$DRY_MODEL_ROOT/instance" fetch --quiet --no-tags \
            "$SOURCE_GIT_DIR" "$ORIGINAL_HEAD"; then
        MODEL_SETUP_FAILED=1
      elif [ -n "$ORIGINAL_BRANCH" ]; then
        git -C "$DRY_MODEL_ROOT/instance" checkout --quiet \
          -B "$ORIGINAL_BRANCH" "$ORIGINAL_HEAD" ||
          MODEL_SETUP_FAILED=1
      else
        git -C "$DRY_MODEL_ROOT/instance" checkout --quiet \
          --detach "$ORIGINAL_HEAD" ||
          MODEL_SETUP_FAILED=1
      fi
      if [ "$MODEL_SETUP_FAILED" = "0" ] &&
          { ! cp "$SOURCE_GIT_DIR/config" \
              "$DRY_MODEL_ROOT/instance/.git/config" ||
            ! git -C "$DRY_MODEL_ROOT/instance" config --local \
              core.bare false ||
            ! model_copy_tree "$path" "$DRY_MODEL_ROOT/instance" \
              "$DRY_MODEL_ROOT/large-files"; }; then
        MODEL_SETUP_FAILED=1
      fi
      if [ "$MODEL_SETUP_FAILED" = "0" ] &&
          [ -f "$SOURCE_WORKTREE_GIT_DIR/index" ] &&
          ! cp "$SOURCE_WORKTREE_GIT_DIR/index" \
            "$DRY_MODEL_ROOT/instance/.git/index"; then
        MODEL_SETUP_FAILED=1
      fi
      if [ "$MODEL_SETUP_FAILED" = "0" ] &&
          [ -f "$SOURCE_WORKTREE_GIT_DIR/config.worktree" ] &&
          ! cp "$SOURCE_WORKTREE_GIT_DIR/config.worktree" \
            "$DRY_MODEL_ROOT/instance/.git/config.worktree"; then
        MODEL_SETUP_FAILED=1
      fi
      if [ "$MODEL_SETUP_FAILED" = "0" ] &&
          [ -f "$SOURCE_WORKTREE_GIT_DIR/info/sparse-checkout" ]; then
        mkdir -p "$DRY_MODEL_ROOT/instance/.git/info"
        cp "$SOURCE_WORKTREE_GIT_DIR/info/sparse-checkout" \
          "$DRY_MODEL_ROOT/instance/.git/info/sparse-checkout" ||
          MODEL_SETUP_FAILED=1
      fi
    fi
    if [ "$MODEL_SETUP_FAILED" != "0" ]; then
      abandon_instance "  ERROR: could not create disposable dry-run model" && continue
    fi
    if git -C "$DRY_MODEL_ROOT/instance" config --local \
        --get-all core.worktree >/dev/null 2>&1; then
      if ! git -C "$DRY_MODEL_ROOT/instance" config --local \
          --replace-all core.worktree "$DRY_MODEL_ROOT/instance"; then
        abandon_instance "  ERROR: could not isolate repository worktree config" && continue
      fi
    fi
    if [ -f "$DRY_MODEL_ROOT/instance/.git/config.worktree" ] &&
        git -C "$DRY_MODEL_ROOT/instance" config --worktree \
          --get-all core.worktree >/dev/null 2>&1; then
      if ! git -C "$DRY_MODEL_ROOT/instance" config --worktree \
          --replace-all core.worktree "$DRY_MODEL_ROOT/instance"; then
        abandon_instance "  ERROR: could not isolate linked-worktree config" && continue
      fi
    fi
    # Stand-ins for tracked escaping links (ASK-4969). The copy above holds the
    # link as a link, still pointing at PRODUCTION; standin_apply repoints it
    # before any sync step runs. See standin_apply for why the map exists.
    if [ -s "$DRY_MODEL_ROOT/standin-links" ]; then
      if ! standin_apply "$DRY_MODEL_ROOT/instance" initial; then
        abandon_instance "  ERROR: could not stand in for a tracked symlink in the dry-run model" && continue
      fi
      echo "  dry-run model: stood in for $MODEL_STANDIN_LINKS tracked symlink(s) that leave the instance (writes behind them land in a scratch directory and are not previewed)"
    fi
    path="$DRY_MODEL_ROOT/instance"
    if [ "$itype" = "direct-clone" ]; then
      ORIGINAL_ORIGIN="$(git -C "$ORIGINAL_PATH" remote get-url origin 2>/dev/null || true)"
      case "$ORIGINAL_ORIGIN" in
        /*|*://*|*@*:*) ;;
        *)
          ORIGINAL_ORIGIN="$(
            python3 - "$ORIGINAL_PATH" "$ORIGINAL_ORIGIN" <<'PY'
import os
import sys
print(os.path.abspath(os.path.join(sys.argv[1], os.path.expanduser(sys.argv[2]))))
PY
          )"
          ;;
      esac
      if [ -z "$ORIGINAL_ORIGIN" ] ||
          ! git -C "$path" remote set-url origin "$ORIGINAL_ORIGIN"; then
        abandon_instance "  ERROR: could not configure isolated direct-clone origin" && continue
      fi
    fi
  fi

  if ! load_update_holds "$name" "$path"; then
    abandon_instance "  ERROR: invalid kipi-update-holds.json; refusing, nothing staged, nothing written" && continue
  fi

  if [ "$DRY_RUN" != "--dry-run" ] || [ "$MODEL_RUN" = "1" ]; then
    timing_mark "$name:model-built"
    cd "$path"

    # Clean up git lock files a crashed process left, and only those
    # (ASK-6951, ASK-6906): see settle_git_lock.
    lock_refused=0
    for lockfile in "$path/.git/HEAD.lock" "$path/.git/index.lock" "$path/.git/AUTO_MERGE.lock"; do
      if ! settle_git_lock "$path" "$lockfile"; then
        lock_refused=1
        break
      fi
    done
    if [ "$lock_refused" = 1 ]; then
      abandon_instance "  ERROR: refusing this instance: a live git lock is held (ASK-6951)" && continue
    fi
    if ! write_run_marker "$path"; then
      abandon_instance "  ERROR: refusing to overlap another fleet update on this instance" && continue
    fi

    # Abort a zombie rebase or merge, never a live one (ASK-6951). A rebase
    # stopped on a conflict has no git process running while a session
    # resolves it, so the age bound is what keeps that work from being reset.
    git_state_refused=""
    for state in "$path/.git/rebase-merge" "$path/.git/rebase-apply" "$path/.git/MERGE_HEAD"; do
      if [ -e "$state" ] && ! git_debris_is_stale "$path" "$state"; then
        git_state_refused="$(basename "$state")"
        break
      fi
    done
    if [ -n "$git_state_refused" ]; then
      abandon_instance "  ERROR: refusing this instance: $git_state_refused is in progress and not provably stale (a git process is in the instance, or it is younger than ${STALE_LOCK_S}s) (ASK-6951)" && continue
    fi
    if [ -d "$path/.git/rebase-merge" ] || [ -d "$path/.git/rebase-apply" ]; then
      echo "  Aborting zombie rebase..."
      git rebase --abort 2>/dev/null || true
    fi
    if [ -f "$path/.git/MERGE_HEAD" ]; then
      echo "  Aborting zombie merge..."
      git merge --abort 2>/dev/null || true
    fi
    # Before this run writes the index, record what someone else already
    # staged; guarded_commit keeps it out of the updater's commits (ASK-7491).
    if ! prestaged_snapshot "$path"; then
      abandon_instance "  ERROR: could not record the index's pre-staged entries (ASK-7491)" && continue
    fi

    # THE OTHER HALF OF THE UNTRACK BELOW, and it must run FIRST (sp-097d2e23).
    #
    # `git rm --cached` leaves the file on disk, UNTRACKED. In the skeleton that
    # is invisible, because root .gitignore has covered these paths since
    # .gitignore:123. No instance has ever had those lines: root .gitignore is
    # not in this script's sync set (q-system/, .claude/{agents,output-styles,
    # rules}/*.md, .claude/settings.json, plugins/). So on an instance the
    # untracked marker is REPORTED by git status, auto-commit.py classifies
    # q-system/.q-system/ as `chore` exhaust, and the next ordinary session
    # commits it straight back. The migration below would then have to run
    # again, and again, forever.
    #
    # That is not a prediction. SYSTEM_NEVER_COMMIT closes this script's own
    # commit path; the commit that re-added the marker to an instance at
    # 2026-08-14 14:22 carried auto-commit.py's subject ("chore: update system
    # infrastructure"), not this script's ("...before skeleton sync"). Two
    # writers, and the array only ever guarded one of them.
    #
    # Ignoring the path guards every writer at once -- this script, the Stop
    # hook, a stray `git add -A`, the founder's own commit -- because it works
    # at the layer all of them read. The stanza is PARSED from the skeleton's
    # own .gitignore, so adding a fourth never-commit path there reaches all 22
    # instances without touching this file.
    #
    # ADVISORY FOR THE UPDATE, A HARD PRECONDITION FOR THE UNTRACK
    # (PR #165 review round 6, major -- a defect in this block's first version).
    #
    # That version said: "an instance that cannot take the block is not a reason
    # to abandon an otherwise good update, and the untrack below still runs."
    # The first half is right and the second half is the bug. `git rm --cached`
    # leaves the marker on disk UNTRACKED; if the ignore rules are not in place
    # at that moment, git reports it and the next ordinary session's auto-commit
    # puts it straight back. So a failed block turned the untrack from a repair
    # into the exact regression the ordering exists to prevent -- and it would do
    # it again on every run, because the marker's one line is a timestamp the
    # tripwire rewrites on every arm.
    #
    # Leaving the marker TRACKED is the stable state. It is where 5 instances
    # already sit, the sync still works, and the next run can retry. Untracking
    # without ignoring is strictly worse than not untracking at all.
    #
    # So: the sync continues (advisory), the untrack does not (gated).
    GITIGNORE_BLOCK="$SCRIPT_DIR/kipi-update-gitignore-block.py"
    GITIGNORE_BLOCK_OK=0
    if [ -f "$GITIGNORE_BLOCK" ]; then
      if python3 "$GITIGNORE_BLOCK" --skeleton "$SCRIPT_DIR" --instance "$path"; then
        GITIGNORE_BLOCK_OK=1
      else
        echo "    WARN: could not write the .gitignore managed block; skipping the never-commit untrack so the marker is not left untracked AND unignored"
      fi
    else
      echo "    WARN: .gitignore block writer missing; skipping the never-commit untrack so the marker is not left untracked AND unignored"
    fi

    # ONE-TIME MIGRATION, and it must run BEFORE the block below (measured 2026-08-14, 6 instances).
    #
    # The chokepoint stops the baseline from BECOMING tracked. It does nothing for
    # the 6 instances where it already is: on those, preserve-scan rule 3 still
    # hands the committed copy to `rsync --delete` on the very next run. Untracking
    # is the only thing that moves them into the state the two healthy instances
    # are already in.
    #
    # Idempotent by construction: `ls-files --error-unmatch` is the test, so once
    # the path is untracked every later run skips it and this costs one git call.
    #
    # NEVER a working-tree delete. `git rm --cached` unstages the file and leaves
    # the instance's real baseline on disk, which is the whole point -- deleting it
    # would cause by hand the exact outage this is repairing.
    #
    # THE PATHSPEC TRAP, and it is the reason for the assert. `git commit -- <path>`
    # commits WORKTREE content and disregards the index, so the obvious
    #
    #     git rm --cached X && git commit -- X
    #
    # silently RE-ADDS X and undoes the untrack. The commit here therefore takes no
    # pathspec -- which is only safe because the index was proved to hold nothing
    # else, first by refusing outright when the founder has staged work (not ours to
    # package, same rule as the dirty guard below), then by asserting the staged set
    # is exactly this one path before committing.
    for sys_path in "${SYSTEM_NEVER_COMMIT[@]}"; do
      # Gated on the managed block being in place -- see the WARN above. A first
      # attempt at this guard used ${GITIGNORE_BLOCK_OK:+...} on the array, which
      # is wrong: the flag is 0 or 1 and "0" is non-empty, so it expanded on
      # failure exactly as before. Plain and readable beats clever here.
      [ "$GITIGNORE_BLOCK_OK" = "1" ] || continue
      git ls-files --error-unmatch -- "$sys_path" >/dev/null 2>&1 || continue
      if [ -n "$(git diff --cached --name-only 2>/dev/null)" ]; then
        say "  WARNING: $sys_path is tracked, but the index already holds staged work."
        say "           Leaving it. It will be deleted by this sync until it is untracked."
        continue
      fi
      # This untrack and its reset backouts are index writes too (PR #314
      # round 3); a lock held past the bound skips this path, with the error
      # printed, rather than failing the whole instance.
      wait_for_index_lock "$path" "untrack $sys_path" || continue
      if ! git rm --cached --quiet -- "$sys_path" 2>/dev/null; then
        say "  WARNING: could not untrack $sys_path"
        continue
      fi
      sys_staged="$(git diff --cached --name-only 2>/dev/null)"
      if [ "$sys_staged" != "$sys_path" ]; then
        say "  WARNING: staging $sys_path produced an unexpected index; backing out"
        git reset --quiet -q -- "$sys_path" >/dev/null 2>&1 || true
        continue
      fi
      if wait_for_index_lock "$path" "untrack commit" && git commit -q -m "chore: untrack instance-local $sys_path [no-issue: fleet updater instance-local untrack]

This file is instance-local (ASK-282) and gitignored by policy. While it was
tracked, the skeleton sync deleted it -- the skeleton once tracked the path and
then removed it, so preserve-scan correctly treats it as a propagating deletion.
The file itself is untouched on disk." 2>/dev/null; then
        say "  untracking instance-local file: $sys_path"
      else
        say "  WARNING: could not commit the untrack of $sys_path; backing out"
        git reset --quiet -q -- "$sys_path" >/dev/null 2>&1 || true
      fi
    done

    # ASK-605: TRACKED files the never-commit stanza ignores (measured 2026-09-23).
    #
    # fleet-reach-audit.py that day: REACH 21 of 24. All three refusals were hook
    # state under .claude/state/, TRACKED and modified -- kb-graph-guard.json in
    # two instances, stop-gate-firings.json in the third. They were committed
    # before any ignore rule reached them, and an ignore rule cannot untrack a
    # file. A hook rewrites them every session, so they are dirty on every run
    # and the guard below refused every run. Committing them (the carve-out
    # below) clears ONE run and re-blocks the next; untracking ends it.
    #
    # The list is the SHIPPED STANZA, printed by the same script that writes the
    # managed ignore block, never a third hand list: whatever the block ignores
    # is what gets untracked, so the two cannot drift -- WITHIN the guard's own
    # pathspec. That pathspec excludes INSTANCE_OWNED_SUBTREES, so stanza paths
    # under $prefix/output/ (.update-check-*, claude-integrity/) are ignored by the
    # block but never untracked here. Harmless for the guard, which skips those
    # subtrees too; not a promise that they leave the index (PR #430 review nit).
    # Same three rules as the loop above, for the same reasons: only once the
    # block is in place (untracked AND unignored is worse than tracked), never
    # with founder work staged (the commit takes no pathspec -- see THE
    # PATHSPEC TRAP), and the staged set must equal exactly what we untracked.
    # `git rm --cached` never touches the worktree: the bytes stay on disk.
    if [ "$GITIGNORE_BLOCK_OK" = "1" ]; then
      stanza_file="$(mktemp)"
      stanza_tracked=()
      if python3 "$GITIGNORE_BLOCK" --skeleton "$SCRIPT_DIR" --print-stanza \
          >"$stanza_file" 2>/dev/null; then
        while IFS= read -r st_path; do
          [ -n "$st_path" ] && stanza_tracked+=("$st_path")
        done < <(git ls-files -c -i --exclude-from="$stanza_file" -- \
                   "$prefix/" .claude/ plugins/ $(pathspec_owned_excludes "$prefix") \
                   2>/dev/null)
      else
        say "  WARNING: could not read the never-commit stanza; tracked exhaust under it is left tracked"
      fi
      rm -- "$stanza_file"
      if [ "${#stanza_tracked[@]}" -gt 0 ]; then
        if [ -n "$(git diff --cached --name-only 2>/dev/null)" ]; then
          say "  WARNING: ${#stanza_tracked[@]} never-commit path(s) are tracked, but the index already holds staged work. Leaving them."
        elif ! wait_for_index_lock "$path" "untrack never-commit paths" ||
            ! git rm --cached --quiet -- "${stanza_tracked[@]}" 2>/dev/null; then
          say "  WARNING: could not untrack ${#stanza_tracked[@]} never-commit path(s)"
        else
          st_want="$(printf '%s\n' "${stanza_tracked[@]}" | LC_ALL=C sort)"
          st_got="$(git diff --cached --name-only 2>/dev/null | LC_ALL=C sort)"
          if [ "$st_got" != "$st_want" ]; then
            say "  WARNING: untracking never-commit paths produced an unexpected index; backing out"
            git reset --quiet -q -- "${stanza_tracked[@]}" >/dev/null 2>&1 || true
          elif wait_for_index_lock "$path" "untrack never-commit commit" &&
              git commit -q -m "chore: untrack never-commit exhaust [no-issue: fleet updater never-commit untrack]

These paths are listed in the skeleton's never-commit stanza (the managed
.gitignore block). While tracked, a hook rewrote them every session and the
dirty-tree guard refused every fleet sync (ASK-605). The files are untouched on
disk; the managed ignore block keeps them untracked." 2>/dev/null; then
            say "  untracking ${#stanza_tracked[@]} never-commit path(s) (kept on disk):"
            for st_path in "${stanza_tracked[@]}"; do say "    $st_path"; done
          else
            say "  WARNING: could not commit the never-commit untrack; backing out"
            git reset --quiet -q -- "${stanza_tracked[@]}" >/dev/null 2>&1 || true
          fi
        fi
      fi
    fi

    # Clear the system's OWN artifacts first, so the guard below judges founder
    # work only. Each path is committed individually and only if it is actually
    # dirty; nothing outside SYSTEM_OWNED_PATHS is ever touched here.
    sys_owned_dirty=()
    while IFS= read -r sys_path; do
      [ -n "$sys_path" ] || continue
      if ! git diff --quiet -- "$sys_path" 2>/dev/null ||
          ! git diff --cached --quiet -- "$sys_path" 2>/dev/null; then
        sys_owned_dirty+=("$sys_path")
      fi
    done < <(system_owned_paths_for_run)

    # Before anything is committed or written: which files this run would
    # overwrite carry content the skeleton never shipped (sp-1ad08728). Runs in
    # every mode, so the plain dry run, the fleet dry sweep's model run and the
    # apply all print the same lines.
    timing_mark "$name:instance-ahead-begin"
    instance_ahead_preflight "$path" "$prefix" "$name"
    if [ "$REFUSE_INSTANCE_AHEAD" = "1" ] && [ "$INSTANCE_AHEAD_HITS" -gt 0 ]; then
      abandon_instance "  ERROR: instance is ahead of the skeleton on $INSTANCE_AHEAD_HITS file(s); refusing (--refuse-instance-ahead), nothing staged, nothing written" && continue
    fi

    if [ "$VOICELOOP_AHEAD_HITS" -gt 0 ]; then
      abandon_instance "  ERROR: the voiceloop engine in this instance is ahead of the skeleton on $VOICELOOP_AHEAD_HITS file(s); refusing with no flag (ASK-2901), nothing staged, nothing written. Land the change in the skeleton first, then sync" && continue
    fi

    # Same point, same reason: before anything is committed or written, in every
    # mode. Unlike the report above this one has no flag (ASK-3821).
    timing_mark "$name:instance-ahead-done"
    if ! sync_guard_preflight "$path" "$prefix" "$itype"; then
      SYNC_GUARD_REFUSED="$SYNC_GUARD_REFUSED $name"
      abandon_instance "  ERROR: the sync would delete recent instance work, or the guard could not prove it would not (named above); refusing, nothing staged, nothing written" && continue
    fi

    unlanded_sync_scan "$path"
    if [ "$REFUSE_UNLANDED_SYNC" = "1" ] && [ "$UNLANDED_SYNC_COUNT" -gt 0 ]; then
      abandon_instance "  ERROR: $UNLANDED_SYNC_COUNT earlier updater commit(s) never reached origin; refusing (--refuse-unlanded-sync), nothing staged, nothing written. Land them first: a worktree off origin, merge, PR (ASK-3655)" && continue
    fi

    # ASK-605. The list above is hand-maintained and names 3 paths. auto-commit.py's
    # classifier answers the SAME question -- "is this the system's own exhaust?" --
    # for the whole tree, and the two disagreed. `q-system/memory/open-loops.json`
    # is written by a background heartbeat, is `chore` to the classifier, was absent
    # from the list, and on 2026-08-10 left 4 of 7 instances permanently unsyncable:
    # dirty forever, so never synced, so never given the fix that would help.
    #
    # We shell the SKELETON's copy, never the instance's. A blocked instance is by
    # definition running stale code -- client_d's own pre-ASK-498 copy still had the
    # `chore: update project files` catch-all and swept 162 files of investigation
    # evidence when run there. The instance most in need of sweeping is the one whose
    # sweeper cannot be trusted, and this is how that circle breaks.
    #
    # `chore` only: content/feat are founder-authored and not the updater's to take.
    sys_classifier="$SCRIPT_DIR/q-system/hooks/auto-commit.py"
    if [ -f "$sys_classifier" ]; then
      while IFS= read -r sys_path; do
        [ -n "$sys_path" ] || continue
        # `:-` is not decoration. /bin/bash on macOS is 3.2.57, where `arr[*]`
        # on an EMPTY array is an unbound-variable error under `set -u` (bash
        # 4.4+ made it expand to nothing). The array is empty exactly when none
        # of the three hand-listed paths are dirty -- which is the case this
        # whole block was added to handle -- so the code written to unblock a
        # stuck instance aborted its sync instead. ASK-607, measured 2026-08-10.
        case " ${sys_owned_dirty[*]:-} " in *" $sys_path "*) continue ;; esac
        sys_owned_dirty+=("$sys_path")
      # -uall, not the default: plain --porcelain collapses untracked content into
      # the DIRECTORY ("q-system/"), which matches no classifier prefix, so every
      # untracked system file silently classified as nothing. Caught by running it
      # against a scratch repo rather than by reading it.
      done < <(git status --porcelain -uall 2>/dev/null | cut -c4- \
                 | python3 "$sys_classifier" --system-state 2>/dev/null)
    fi

    # THE CHOKEPOINT (measured 2026-08-14, 6 instances). Both feeders have now run; this is the only place
    # that can see everything either of them produced. See SYSTEM_NEVER_COMMIT for
    # why committing these paths is what gets them deleted.
    #
    # `${arr[@]+"${arr[@]}"}` and the explicit empty branch are not style. This is
    # /bin/bash 3.2 on macOS under `set -u`, where expanding an EMPTY array errors
    # out (ASK-607 aborted a sync exactly this way), and where
    # `arr=("${maybe_empty[@]:-}")` silently builds a ONE-element array holding the
    # empty string -- which would then be printed as a committed file and handed to
    # `git add ""`.
    if [ "${#sys_owned_dirty[@]}" -gt 0 ]; then
      sys_kept=()
      for sys_path in ${sys_owned_dirty[@]+"${sys_owned_dirty[@]}"}; do
        case " ${SYSTEM_NEVER_COMMIT[*]} " in
          *" $sys_path "*)
            say "  Leaving instance-local file uncommitted: $sys_path"
            ;;
          *) sys_kept+=("$sys_path") ;;
        esac
      done
      if [ "${#sys_kept[@]}" -eq 0 ]; then
        sys_owned_dirty=()
      else
        sys_owned_dirty=("${sys_kept[@]}")
      fi
    fi

    # sp-46c73c76. This read `[ "$DRY_RUN" != "1" ]`, and DRY_RUN is only ever ""
    # or the literal "--dry-run" (set at :22/:26) -- so the guard was ALWAYS true
    # and a --dry-run really did commit into live instances. Every other site in
    # this file already compares against "--dry-run" plus the MODEL_RUN escape
    # (a dry run operates on a throwaway clone, where writing is the point).
    # Found while extending this very block for ASK-605, which would have made a
    # "dry" run commit MORE.
    if [ "${#sys_owned_dirty[@]}" -gt 0 ] &&
        { [ "$DRY_RUN" != "--dry-run" ] || [ "$MODEL_RUN" = "1" ]; }; then
      say "  Committing ${#sys_owned_dirty[@]} system-written file(s) so they do not block the sync:"
      printf '    %s\n' "${sys_owned_dirty[@]}"
      # PATHSPEC-limited commit. `git commit` with no pathspec commits everything
      # ALREADY STAGED, so a founder with staged work would have had it swept into
      # this infra commit -- the exact thing the guard below exists to prevent,
      # reintroduced by the fix for it (Codex review, PR #98). With a pathspec,
      # only these paths are committed no matter what else sits in the index.
      #
      # THE ADD IS REQUIRED, AND IT IS SAFE (ASK-775). This block used to carry
      # "NO `git add`" as a rule, which quietly broke the whole carve-out: the
      # list MIXES tracked and untracked paths -- the classifier above pulls in
      # untracked machine exhaust on purpose -- and
      #
      #     git commit -- <tracked> <untracked>
      #     error: pathspec '<untracked>' did not match any file(s) known to git
      #
      # commits NOTHING. One untracked artifact therefore left the TRACKED
      # skeleton-owned dirt uncommitted too, and the guard below then refused the
      # instance over the very files this block had just announced it handled.
      # With `2>/dev/null || true` the failure was invisible while the
      # "Committing N system-written file(s)" line printed either way.
      #
      # Measured 2026-08-14, full dry sweep of 23 instances: 11 refusals, 10 of
      # them preceded by that announcement. One instance named 3 files, 2 of
      # them untracked, and refused with all 3 still dirty. (Instance NAMED in
      # the sweep log, not here: the skeleton ships to every instance, so an
      # instance name in a skeleton script is a propagation leak, which Gate 1
      # refuses. Learned the hard way on this very commit.)
      #
      # FILES, NEVER DIRECTORIES (Codex review of #151, major). "Pathspec-limited"
      # was not the safety I claimed it was: sys_owned_dirty carries DIRECTORY
      # entries -- `plugins/<name>` for every managed plugin, from
      # system_owned_paths_for_run -- and `git add <dir>` recursively stages every
      # untracked file beneath it. That includes untracked SOURCE a founder is
      # mid-edit on inside a managed plugin. Measured on this repo: 91 such paths
      # under plugins/kipi-core, 47 under plugins/prd-os.
      #
      # auto-commit.py:170 refuses source by extension precisely so the fleet
      # never commits founder code (ASK-712). Handing `git add` a directory walks
      # straight past that file-level decision. The fix for a silent commit
      # failure must not become a silent commit of the wrong thing.
      #
      # So each entry is expanded to the paths that are ACTUALLY dirty under it,
      # and every one of those is re-classified by the same auto-commit.py the
      # untracked loop above uses. A path the classifier will not call system
      # state is dropped here even though its parent directory is system-owned.
      # Without the classifier present we add nothing new -- the tracked entries
      # still stage, which is what unblocks the sync, and unclassifiable
      # untracked content is left for the guard below to refuse honestly.
      # TRACKED EDITS NEED A DIFFERENT TEST THAN UNTRACKED ONES (Codex review of
      # #151 round 2, major). `git add -u -- plugins/<name>` stages every tracked
      # modification under the directory, so a founder editing a .py inside a
      # managed plugin had it committed under a chore message.
      #
      # But the obvious fix -- run tracked files through auto-commit.py too --
      # breaks the thing this PR exists to fix. That classifier refuses source by
      # extension, and the file blocking 7 of the 11 instances is
      # plugins/prd-os/tests/test_judgment_compiler.py. Classify it and it is
      # refused, never committed, and the instance stays blocked forever.
      #
      # The distinguisher is not the extension, it is AUTHORSHIP, and the skeleton
      # can answer that directly: if the instance's working-tree content for a
      # managed-plugin file is byte-identical to the SKELETON's current content,
      # that content came from the fleet -- an earlier fanout wrote it and failed
      # to commit (ASK-728 did exactly this). Committing it records what is
      # already there. If it differs from the skeleton, someone local wrote it,
      # and it is not ours to take at any extension; it is left dirty so the guard
      # below refuses this instance and protects it.
      #
      # Fail-closed both ways: a file we cannot read on either side is treated as
      # founder work and left alone.
      sys_add_paths=()
      for sys_path in "${sys_owned_dirty[@]}"; do
        if [ -d "$path/$sys_path" ]; then
          # Tracked modifications: skeleton-content equality decides.
          while IFS= read -r dirty_rel; do
            [ -n "$dirty_rel" ] || continue
            # DELETIONS ARE AUTHORED TOO (Codex review of #151 round 3, major).
            # `cmp` needs both sides to exist, so a file the fleet DELETED read as
            # a local edit and blocked the instance permanently -- the very
            # deadlock this PR exists to break, reintroduced for the one case the
            # equality test could not express. The skeleton answers deletion the
            # same way it answers content: if the skeleton no longer ships the
            # file AND the instance no longer has it, the copy removed it and the
            # deletion is the fleet's to record. A file the skeleton still ships
            # is NOT this case -- someone local deleted it, and the sync will put
            # it back, so it stays a local edit.
            # THE INDEX IS A THIRD VERSION, AND `git add` DESTROYS IT (Codex
            # review of #151 round 4, major). Comparing only worktree-to-skeleton
            # misses this sequence: a founder STAGES an edit, a later fanout
            # overwrites the working tree with the skeleton's copy, the equality
            # test then says "fleet-written", and `git add` replaces the staged
            # blob with the skeleton content. The founder's staged work is gone,
            # with no diff left to show it ever existed.
            #
            # Every path here therefore has to clear the index before content is
            # even considered. NOT "index == skeleton", which would break the
            # whole fix: in the ordinary fanout case the index equals HEAD, the
            # instance is behind, so index != skeleton and every legitimate path
            # would be refused. The question is narrower -- is there a staged
            # CHANGE, and if so is that staged content itself the skeleton's?
            #
            #   no staged change          -> index is just HEAD, nothing to lose
            #   staged change == skeleton -> the fleet staged its own write
            #   staged change != skeleton -> founder work in the index. Leave it.
            # ONE index question, asked BEFORE any content or deletion reasoning
            # (Codex review of #151 round 5, blocker). Round 5 put the deletion
            # test first so a staged deletion by the fleet would not be misread --
            # and that ordering made deletion skip the index check entirely. A
            # founder stages an edit, the skeleton drops the file, the copy
            # removes it, and "absent from both" committed a deletion straight
            # over the staged blob. I introduced that hole while fixing round 4's.
            #
            # Ordering cannot resolve this, because the two cases need different
            # index facts. So the index is consulted once, up front, and the
            # question is precise:
            #
            #   no staged change            -> index is HEAD, nothing to lose
            #   staged change, NO index entry -> the fleet staged its own deletion
            #   staged change, entry == skeleton -> the fleet staged its own write
            #   staged change, entry != skeleton -> founder work. Stop here.
            staged_is_founders=0
            if ! git diff --cached --quiet -- "$dirty_rel" 2>/dev/null; then
              if git show ":$dirty_rel" >/dev/null 2>&1 &&
                  ! git show ":$dirty_rel" 2>/dev/null \
                      | cmp -s - "$SCRIPT_DIR/$dirty_rel" 2>/dev/null; then
                staged_is_founders=1
              fi
            fi
            if [ "$staged_is_founders" = "1" ]; then
              say "  keeping STAGED local edit, not the fleet's to commit: $dirty_rel"
            elif [ ! -e "$SCRIPT_DIR/$dirty_rel" ] && [ ! -e "$path/$dirty_rel" ]; then
              sys_add_paths+=("$dirty_rel")
            elif [ -f "$path/$dirty_rel" ] &&
                { { [ -f "$SCRIPT_DIR/$dirty_rel" ] &&
                    cmp -s "$SCRIPT_DIR/$dirty_rel" "$path/$dirty_rel"; } ||
                  fleet_authored_blob "$dirty_rel" "$path/$dirty_rel"; }; then
              # Current-skeleton equality first as the cheap path; the history
              # walk only runs when that fails, which on the real fleet is the
              # common case (instances hold an older fanout's bytes).
              sys_add_paths+=("$dirty_rel")
            else
              say "  keeping local edit, not the fleet's to commit: $dirty_rel"
            fi
          done < <(git diff --name-only -- "$sys_path" 2>/dev/null
                   git diff --cached --name-only -- "$sys_path" 2>/dev/null)
          # Untracked content: the classifier decides, as before.
          while IFS= read -r dirty_rel; do
            [ -n "$dirty_rel" ] || continue
            sys_add_paths+=("$dirty_rel")
          done < <(
            git status --porcelain -uall -- "$sys_path" 2>/dev/null \
              | grep '^??' | cut -c4- \
              | { if [ -f "$sys_classifier" ]; then
                    python3 "$sys_classifier" --system-state 2>/dev/null
                  else
                    # No classifier, no new untracked staging. `true` consumes
                    # stdin and emits nothing, which is the fail-closed answer.
                    true
                  fi; }
          )
          # The directory is deliberately NOT added to sys_add_paths. It was, in
          # round 2, "so tracked modifications are not dropped" -- and that single
          # line put the directory back into the commit pathspec, which is how the
          # founder-edit path survived the first fix. The expansion above is now
          # the ONLY way a path under a managed plugin reaches the commit.
          :
        else
          sys_add_paths+=("$sys_path")
        fi
      done
      if [ "${#sys_add_paths[@]}" -gt 0 ]; then
        git add -- "${sys_add_paths[@]}" 2>/dev/null || true
      fi
      # NO `git add -u -- "${sys_owned_dirty[@]}"` here. Round 2 had one, to catch
      # tracked-but-unstaged content, and `-u` scoped to a DIRECTORY stages every
      # tracked modification under it -- founder edits to a managed plugin
      # included. sys_add_paths already carries the tracked files that passed the
      # skeleton-equality test, and `git add` stages them whether or not they were
      # staged before, so nothing is lost by dropping this line.
      # `[no-issue: ...]` rather than --no-verify: the instance's commit-msg
      # gate wants a Linear id, and this is the sanctioned hatch that gets
      # LOGGED to linear-bypass.jsonl. Bypassing an instance's hooks wholesale
      # to land a commit in their repo is not ours to do.
      #
      # NOT SILENT ANY MORE. The old `2>/dev/null || true` is what let this run
      # for months: a carve-out that cannot fail loudly cannot be noticed when it
      # does. The run still continues on failure -- the guard below is the real
      # decision and it fails closed -- but it says what happened first.
      #
      # GUARDED ON NON-EMPTY, and this is not defensive padding. `git commit --`
      # with an EMPTY pathspec is not a no-op: it commits everything already
      # staged, which is precisely the founder-sweeping behaviour the PR #98 rule
      # exists to stop. sys_add_paths is empty exactly when every dirty path was
      # judged a local edit, i.e. the case where sweeping would be worst.
      if [ "${#sys_add_paths[@]}" -eq 0 ]; then
        say "  nothing to commit: every dirty system-owned path is a local edit"
      else
        # No command substitution around the commit. Inside one, the lock
        # wait's progress lines (the first wait AND every retry's) were
        # captured with the commit's stderr and printed only on failure, so a
        # two-minute wait was silent (PR #314 rounds 2 and 3). stdout reaches
        # the terminal as it happens; only stderr is kept for the warning.
        sys_errf="$(mktemp)"
        if ! retry_on_index_lock "$path" "system-state commit" git commit -q -m "chore: commit system-written state before skeleton sync [no-issue: fleet updater system-state commit]

These files are written by the fleet itself (sycophancy stamp, integrity
baseline, hook state, skeleton-shipped plugins). Committing them here keeps the
updater from being blocked by its own exhaust; founder work is never included
because this commit is pathspec-limited." -- "${sys_add_paths[@]}" 2>"$sys_errf"; then
          echo "  WARNING: the system-state commit FAILED; this instance will very"
          echo "  likely be refused below over dirt that is not founder work:"
          sed 's/^/    /' "$sys_errf"
        fi
        rm -- "$sys_errf"
      fi
    fi

    # Refuse tracked work in progress. The updater owns only its scoped sync
    # commits and must never package unrelated founder edits into an infra commit.
    #
    # SCOPED, not repo-wide (ASK-609). The sync writes exactly three things:
    # $prefix/ minus the instance-owned subtrees, .claude/, and plugins/. A
    # dirty file anywhere else is in a path this run is not permitted to write,
    # so it cannot be packaged into an infra commit and cannot be damaged.
    # Measured 2026-08-10: 182 dirty files across the four blocked instances,
    # ZERO of them reachable by the sync. client_d's 162 are investigation
    # evidence under q-investigate/. The guard was protecting an empty set and
    # charging four instances every future fix for it -- including the ASK-607
    # fix written to unblock stuck instances.
    #
    # Same pathspec as checkpoint_untracked_list, deliberately: that function
    # already carries the rule ("restore can never even propose deleting a path
    # the sync was never permitted to touch"). One scope, and the BLOCK
    # decision and the RESTORE decision must not be allowed to drift apart --
    # see restore_instance, which reduces its reset and checkout to this same
    # set. If they diverge, restore discards founder work the guard let past.
    if ! git diff --cached --quiet -- "$prefix/" .claude/ plugins/ \
          $(pathspec_owned_excludes "$prefix") 2>/dev/null ||
        ! git diff --quiet -- "$prefix/" .claude/ plugins/ \
          $(pathspec_owned_excludes "$prefix") 2>/dev/null; then
      if [ "$MODEL_RUN" = "1" ]; then
        echo "  Changes vs skeleton: blocked by dirty working tree"
      fi
      git status --short 2>/dev/null | sed 's/^/    /' || true
      abandon_instance "  ERROR: dirty working tree; refusing to commit unrelated work" && continue
    fi

    # Checkpoint HERE, not earlier, and the placement is the whole safety
    # argument: the guard directly above has just proved the tree clean, so
    # everything a later restore discards is something THIS run wrote. Against
    # a DIRTY checkpoint the restore's `git checkout -- .` would throw away the
    # founder's unstaged edits, which is the opposite of the point.
    timing_mark "$name:checkpoint-begin"
    if ! checkpoint_instance "$path" "$prefix"; then
      abandon_instance "  ERROR: could not checkpoint the instance; refusing to write" && continue
    fi
  fi

  # voicekit -> voiceloop, BEFORE the rsync that would strand the imports.
  #
  # sp-8d55455a. The skeleton renamed the voice package in cf6acdb4. plugins/
  # rsyncs with --delete, so the sync alone lands voiceloop/, removes voicekit/,
  # and cannot touch the code that imports it -- that code is instance-owned and
  # lives OUTSIDE plugins/ (consulting's q-consult/pipeline/voice.py puts
  # <repo>/plugins/kipi-core on sys.path and imports the package by name).
  # Measured 2026-08-30: 24 of 25 registered instances still carried the old
  # name, so this sync was armed to break the voice pipeline in every one.
  #
  # It runs HERE and the placement is the safety argument, the same one
  # checkpoint_instance makes directly above:
  #   * AFTER the dirty-tree guard, so the tree is proven clean and every change
  #     below is one THIS run made;
  #   * AFTER the checkpoint, so a later failure restores through the normal path;
  #   * BEFORE the rsync, so the package already answers to the new name when the
  #     skeleton's copy lands on top of it and --delete has nothing to strand.
  #
  # A migration is not a one-time script somebody remembers to run. An instance
  # that syncs next month without this step breaks in exactly the same way, so
  # it belongs in the update path or it does not exist.
  #
  # The helper commits its own work: it writes outside $prefix/, which the sync
  # commit below is pathspec-limited away from, and an uncommitted rewrite would
  # leave the instance permanently dirty and refused at this very guard forever.
  # Non-zero means it could not finish; abandoning is correct, because the
  # alternative is running the --delete rsync against imports it did not fix.
  VOICELOOP_MIGRATE="$SCRIPT_DIR/kipi-update-voiceloop-migrate.py"
  if [ -f "$VOICELOOP_MIGRATE" ] && [ -d "$path/plugins/kipi-core" ]; then
    if [ "$DRY_RUN" != "--dry-run" ] || [ "$MODEL_RUN" = "1" ]; then
      if ! python3 "$VOICELOOP_MIGRATE" --repo "$path" --apply; then
        abandon_instance "  ERROR: voiceloop migration failed; rsync not started" && continue
      fi
    else
      python3 "$VOICELOOP_MIGRATE" --repo "$path" | sed 's/^/  voiceloop: /' || true
    fi
  fi

  if [ "$itype" = "direct-clone" ]; then
    echo "  Direct clone - pulling from origin..."
    if [ "$DRY_RUN" != "--dry-run" ] || [ "$MODEL_RUN" = "1" ]; then
      if ! git fetch origin "$SKELETON_BRANCH" --quiet 2>/dev/null; then
        abandon_instance "  ERROR: fetch failed" && continue
      fi
      if [ "$MODEL_RUN" = "1" ] && ! standin_restore "$path"; then
        abandon_instance "  ERROR: could not restore stand-in symlinks for the model's history ops" && continue
      fi
      if git pull --rebase origin "$SKELETON_BRANCH" 2>&1; then
        echo "  OK"
        PASS=$((PASS + 1))
      else
        echo "  WARN: rebase failed, trying merge..."
        git rebase --abort 2>/dev/null || true
        if git merge origin/"$SKELETON_BRANCH" --no-edit 2>&1; then
          say "  OK (merged)"
          PASS=$((PASS + 1))
        else
          echo "  WARN: merge failed and was aborted; the next kipi update run retries it"
          git merge --abort 2>/dev/null || true
          # No abandon: fall through so the config sync still runs.
          count_instance_failure
        fi
      fi
      if [ "$MODEL_RUN" = "1" ] && [ -s "$DRY_MODEL_ROOT/standin-map" ] &&
          ! standin_apply "$path" again; then
        abandon_instance "  ERROR: could not re-apply stand-in symlinks after the model's history ops" && continue
      fi
    fi
  else
    # Archive + rsync: fast, reliable, no history walking
    echo "  Syncing $prefix/ from skeleton..."
    if [ "$DRY_RUN" != "--dry-run" ] || [ "$MODEL_RUN" = "1" ]; then
      ARCHIVE_TMP=$(mktemp -d)
      if export_q_system "$ARCHIVE_TMP"; then
        # Snapshot untracked instance files before the destructive --delete.
        # `git ls-files --others` lists untracked files INCLUDING gitignored ones
        # (so it covers q-system/sources/ etc. that `git stash -u` would miss).
        # Lives inside ARCHIVE_TMP so the existing rm -rf cleans it -- no stash stack,
        # no extra cleanup, collision-safe.
        SNAP="$ARCHIVE_TMP/.snap"; mkdir -p "$SNAP/f"
        if ! q_system_restore_list "$path" "$prefix" "$ARCHIVE_TMP" "$SNAP"; then
          abandon_instance && continue
        fi
        COLLISION=0
        while IFS= read -r -d '' uf; do
          is_held_path "$uf" && continue
          relative="${uf#"$prefix/"}"
          if [ "$relative" = "$uf" ]; then
            continue
          fi
          source_path="$ARCHIVE_TMP/q-system/$relative"
          # No third argument: this rsync is a plain --delete with no filters,
          # so a build artifact here is content, not debris.
          # 4th arg: the path as the SKELETON REPO spells it. The archive is
          # `git archive HEAD` extracted with q-system/ inside, so a file the
          # instance keeps at <prefix>/<relative> is q-system/<relative> in the
          # skeleton. Passed per call site rather than derived inside the
          # helper, because the plugins call site maps differently.
          if { [ -e "$source_path" ] || [ -L "$source_path" ]; } &&
              is_instance_wip "$uf" "$source_path" "" "q-system/$relative"; then
            echo "  ERROR: untracked WIP collides with skeleton path: $uf"
            COLLISION=1
          fi
        done < "$SNAP/untracked"
        if [ "$COLLISION" != "0" ]; then
          abandon_instance && continue
        fi
        [ -s "$SNAP/warn" ] && cat "$SNAP/warn"
        if ! ( cd "$path" && while IFS= read -r -d '' uf; do
            mkdir -p "$SNAP/f/$(dirname "$uf")" &&
              cp -a "$uf" "$SNAP/f/$uf" 2>/dev/null || exit 1
          done < "$SNAP/list" ); then
          abandon_instance "  ERROR: preservation snapshot copy failed; rsync not started" && continue
        fi
        # Excludes are ANCHORED (leading /) to the transfer root. Unanchored
        # patterns also matched inside the nested q-system/q-system/ shadow copy
        # (protecting ITS memory/, canonical/, ...), so rsync could never delete
        # the shadow tree -- "not empty, cannot delete" on every update.
        # FAIL-CLOSED BACKSTOP (sp-737ce1ae, sp-10cf4f76). The excludes above
        # are ANCHORED to the transfer root, so they only protect the instance
        # when the destination IS its q-system dir. Reproduced 2026-08-05: with
        # a null `subtree_prefix` the destination is the instance ROOT, and an
        # instance still keeping its data under q-system/ has that data one
        # level below where the excludes point -- the dry run itemizes
        # `*deleting q-system/my-project/...` and nothing stops it.
        #
        # Re-anchoring the excludes fixes that variant; this catches the CLASS.
        # Any future layout, prefix, or registry drift that moves the
        # destination re-opens the same hole, and the failure mode is deleted
        # founder data with no error. So: ask rsync what it plans to delete,
        # and refuse if any of it is instance-owned at any depth.
        if ! rsync -ain --delete "$ARCHIVE_TMP/q-system/" "$path/$prefix/" \
            $(rsync_owned_excludes) 2>/dev/null \
            | python3 "$SCRIPT_DIR/kipi-update-deletion-guard.py"; then
          abandon_instance "  ERROR: q-system sync would delete instance-owned data; refusing" && continue
        fi
        if ! rsync -a --delete "$ARCHIVE_TMP/q-system/" "$path/$prefix/" \
            $(rsync_owned_excludes) 2>/dev/null; then
          abandon_instance "  ERROR: q-system sync failed" && continue
        fi
        # Restore any untracked file the rsync --delete removed (skeleton doesn't manage it).
        if ! ( cd "$path" && while IFS= read -r -d '' uf; do
            if ! { [ -e "$uf" ] || [ -L "$uf" ]; } && { [ -e "$SNAP/f/$uf" ] || [ -L "$SNAP/f/$uf" ]; }; then
              mkdir -p "$(dirname "$uf")" && cp -a "$SNAP/f/$uf" "$uf" && say "  restored untracked: $uf"
            fi
          done < "$SNAP/list" ); then
          abandon_instance "  ERROR: preserved-file restore failed" && continue
        fi
        rm -r -- "$ARCHIVE_TMP"
        ARCHIVE_TMP=""
        cd "$path"
        # git's stderr is kept and printed on failure. It was sent to /dev/null,
        # so "could not stage q-system sync" hid "paths are ignored" for days
        # across 14 instances (ASK-6192, PR #978 review minor 2).
        stage_err=""
        if ! wait_for_index_lock "$path" "q-system sync staging" ||
            ! stage_err="$(stage_q_system_sync "$path" "$prefix" 2>&1 >/dev/null)"; then
          # No pipe: `printf | head` took SIGPIPE under pipefail on a large
          # stderr and exited before the unstage below (PR #978 round 2,
          # reproduced rc=141). sed reads a here-string and prints 20 lines.
          if [ -n "$stage_err" ]; then
            sed -n '1,20s/^/    git: /p' <<<"$stage_err"
          fi
          unstage_scope "$path" "$prefix/"
          abandon_instance "  ERROR: could not stage q-system sync" && continue
        fi
        CHANGES=$(git diff --cached --name-only 2>/dev/null | wc -l | tr -d ' ')
        if [ "$CHANGES" != "0" ]; then
          if ! retry_on_index_lock "$path" "q-system sync commit" guarded_commit "$path" \
              "chore: sync q-system from skeleton $(date +%Y-%m-%d) [no-issue: fleet updater skeleton sync]"; then
            abandon_instance "  ERROR: could not commit q-system sync" && continue
          fi
          say "  OK ($CHANGES files updated)"
        else
          say "  OK (already up to date)"
        fi
        PASS=$((PASS + 1))
      else
        rm -r -- "$ARCHIVE_TMP"
        ARCHIVE_TMP=""
        echo "  WARN: archive export failed"
        # No abandon: fall through so the config sync still runs.
        count_instance_failure
      fi
    else
      cd "$path"
      # Real itemized preview: rsync -ain --delete from the SAME `git archive HEAD`
      # source AND the same excludes the real run uses, so --dry cannot drift from
      # what a real run would change/delete.
      DRY_TMP=$(mktemp -d)
      if export_q_system "$DRY_TMP"; then
        CHANGED=$(rsync -ain --delete "$DRY_TMP/q-system/" "$path/$prefix/" \
          $(rsync_owned_excludes) 2>/dev/null)
        if [ -n "$CHANGED" ]; then
          echo "  Changes vs skeleton (run without --dry to apply):"
          echo "$CHANGED" | sed 's/^/    /'
        else
          echo "  Up to date"
        fi
        rm -r -- "$DRY_TMP"
        DRY_TMP=""
      else
        rm -r -- "$DRY_TMP"
        DRY_TMP=""
        echo "  WARN: archive export failed (dry)"
      fi
      PASS=$((PASS + 1))
    fi
  fi

  # Sync settings, agents, rules, output styles, and plugins
  if { [ "$DRY_RUN" != "--dry-run" ] || [ "$MODEL_RUN" = "1" ]; } &&
      [ -d "$path/.claude" ]; then
    echo "  Syncing .claude/ config..."
    CONFIG_FAILED=0
    timing_mark "$name:copy-begin"
    if ! reject_untracked_config_collisions "$path"; then
      abandon_instance && continue
    fi

    # Rebuild settings.json from template (preserves instance customizations)
    if [ -f "$path/.claude/settings.json" ]; then
      # Merge lives in kipi-settings-merge.py (extracted 2026-07-02 so it is
      # testable: test-settings-merge.sh). Scar: the former inline heredoc
      # deduped hooks by exact command string, so a template command-form
      # change left BOTH forms in every instance — token-guard ran twice per
      # tool call and its counters doubled. The script dedupes by invoked
      # script basename; template form wins, instance-added hooks survive.
      if ! python3 "$SCRIPT_DIR/kipi-settings-merge.py" \
          "$SCRIPT_DIR/settings-template.json" \
          "$path/.claude/settings.json" 2>/dev/null; then
        echo "    ERROR: settings.json sync failed"
        CONFIG_FAILED=1
      fi

      # Path rewriting: previously this section doubled $CLAUDE_PROJECT_DIR/q-system/
      # to $CLAUDE_PROJECT_DIR/q-system/q-system/ for "subtree" instances. That logic
      # was wrong: the rsync above copies skeleton/q-system/* into instance/q-system/*,
      # so template paths like q-system/.q-system/scripts/X.py already point to the
      # correct file at instance/q-system/.q-system/scripts/X.py.
      # The doubled paths were silently no-ops via the `test -f ... || true` wrappers
      # in the hook commands, which is why this went undetected for a long time.
      # If you're reading this and considering re-adding sed rewriting, verify the
      # actual on-disk file structure of a subtree instance first.
    fi

    # Sync agents, output styles, rules
    if ! mkdir -p "$path/.claude/agents" "$path/.claude/output-styles" \
        "$path/.claude/rules"; then
      CONFIG_FAILED=1
    fi
    for config_kind in agents output-styles rules; do
      if compgen -G "$SCRIPT_DIR/.claude/$config_kind/*.md" >/dev/null &&
          ! cp "$SCRIPT_DIR"/.claude/"$config_kind"/*.md \
            "$path/.claude/$config_kind/" 2>/dev/null; then
        CONFIG_FAILED=1
      fi
    done

    # Sanction the .claude/ writes THIS update just made (ASK-291).
    #
    # SCAR, measured before rollout by probe_update_interaction.sh: Layer 2
    # (claude-integrity-tripwire.py --enforce) is wired PostToolUse on every
    # instance and AUTO-REVERTS unsanctioned .claude/ content. Everything above
    # this line rewrites .claude/ -- settings.json from the template, then
    # rules/, agents/, output-styles/. Without this call the next tool call in
    # the updated instance sees all of it as drift, quarantines it, and rolls the
    # update BACK. The updater already printed OK. Silent, and on 23 machines.
    #
    # A sanction and not an exclusion: `kipi update` propagates the skeleton's
    # git HEAD, which is the same reviewed provenance the tripwire's own
    # attributable() already treats as sanctioned. Excluding settings.json from
    # the watch set would hand back the whole hole. Phase 3 of the probe holds
    # the other end: a tamper AFTER this call is still caught.
    #
    # --register, NOT a blanket --baseline (review finding, PR #85). A blanket
    # re-baseline re-measures the WHOLE watch set, so any unrelated tamper that
    # happened to be sitting in .claude/ at that moment became sanctioned
    # content, fleet-wide, on every update. The applier's own docstring already
    # named that "the blinding version of this fix"; the updater was doing it.
    # The path list below is exactly what this run writes -- settings.json, every
    # .md copied above, and the two guard scripts the q-system rsync replaced --
    # so an unrelated file cannot ride along.
    #
    # THE WATCH SET IS NOT ONLY .claude/ (review finding, PR #85 round 14, MAJOR).
    # The list was written from the .claude/ half of it while the tripwire's
    # EXTRA_WATCHED has always held two files OUTSIDE .claude/: both guard
    # scripts, which the rsync at the top of this block rewrites on every update.
    # A fresh local commit is in no remote default branch, so head_is_reviewed()
    # is False and nothing absorbed them. Measured on a stand-in instance
    # (probe_round14_findings.sh phase 1): every tool call after a routine update
    # printed `SECURITY: unsanctioned .claude/ change -- 2 modified`, forever, on
    # 23 machines, until a human ran --baseline on each. An alarm nobody reads is
    # the same as no alarm, which is the failure mode both scripts' headers exist
    # to avoid.
    #
    # DERIVED FROM THE TRIPWIRE, NOT TRANSCRIBED: the paths come out of the
    # instance's own EXTRA_WATCHED, so adding a third watched file outside
    # .claude/ cannot leave this list behind.
    #
    # Best-effort by design: an instance that has not adopted the tripwire has no
    # script here, and a sanction failure must never abandon a good update.
    if [ -f "$path/q-system/.q-system/scripts/claude-integrity-tripwire.py" ]; then
      TRIPWIRE_WROTE=()
      [ -f "$path/.claude/settings.json" ] && TRIPWIRE_WROTE+=(".claude/settings.json")
      for config_kind in agents output-styles rules; do
        if compgen -G "$SCRIPT_DIR/.claude/$config_kind/*.md" >/dev/null; then
          for src in "$SCRIPT_DIR"/.claude/"$config_kind"/*.md; do
            TRIPWIRE_WROTE+=(".claude/$config_kind/$(basename "$src")")
          done
        fi
      done
      while IFS= read -r extra_rel; do
        [ -n "$extra_rel" ] || continue
        [ -f "$path/$extra_rel" ] && TRIPWIRE_WROTE+=("$extra_rel")
      done < <(python3 -c '
import importlib.util, sys
spec = importlib.util.spec_from_file_location("t", sys.argv[1])
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
print("\n".join(mod.EXTRA_WATCHED))
' "$path/q-system/.q-system/scripts/claude-integrity-tripwire.py" 2>/dev/null)
      KIPI_NOTIFY=/usr/bin/true python3 \
        "$path/q-system/.q-system/scripts/claude-integrity-tripwire.py" \
        --root "$path" --quiet \
        --register ${TRIPWIRE_WROTE[@]+"${TRIPWIRE_WROTE[@]}"} >/dev/null 2>&1 ||
        echo "    WARN: could not sanction .claude/ tripwire writes (next tool call may revert this update)"
    fi

    # Sync plugins (copy contents, not directory, to avoid plugins/plugins/ nesting).
    # rsync instead of rm -rf + cp -R: --delete-excluded strips embedded .git dirs
    # and bytecode from the instance copy. A symlinked skeleton plugin (e.g.
    # memory-lifecycle -> standalone repo) used to materialize WITH its .git,
    # leaving every instance permanently dirty on plugins/<name> in git status.
    if [ -d "$SKELETON_PLUGIN_ROOT" ]; then
      mkdir -p "$path/plugins"
      PLUGIN_HOLD_SAVE="$(mktemp -d)" || { PLUGIN_HOLD_SAVE=""; CONFIG_FAILED=1; }
      while IFS= read -r -d '' plugin_name; do
        PLUGIN_HOLD_OK=1
        if [ -z "$PLUGIN_HOLD_SAVE" ] || ! plugin_holds_copy save "$path" "$plugin_name" "$PLUGIN_HOLD_SAVE"; then
          PLUGIN_HOLD_OK=0; CONFIG_FAILED=1
        fi
        # .venv/ is a uv-built virtualenv, not source: uv writes a
        # `.gitignore` of `*` inside it, pyvenv.cfg pins it to ONE machine's
        # Python (home = /Users/<name>/... macos-aarch64), and nothing
        # launches it -- plugins/kipi-core/.mcp.json runs `uv run`, which
        # rebuilds it from the tracked uv.lock (measured: 52 packages, 37ms).
        # It was 107MB of the 112MB plugin tree, copied into 23 instances
        # where it could never work. --delete-excluded also clears the stale
        # copies already there. Pairs with test-kipi-update-build-artifacts.sh.
        # Flags derived from PLUGIN_COPY_EXCLUDES, never hand-listed here: this
        # site and the preflight filter are the two consumers that must agree,
        # and a hand-listed copy is how a plugin-root .env shipped fleet-wide
        # (ASK-772). Word-splitting the generator output is intended -- every
        # pattern is a shell-safe token by construction.
        if [ "$PLUGIN_HOLD_OK" = "1" ]; then
          # shellcheck disable=SC2046
          if ! rsync -a --delete --delete-excluded \
              $(plugin_copy_rsync_flags) \
              "$SKELETON_PLUGIN_ROOT/$plugin_name/" \
              "$path/plugins/$plugin_name/" 2>/dev/null; then
            CONFIG_FAILED=1
          fi
          # --delete-excluded removes the excluded hold: put back bytes and mode.
          plugin_holds_copy restore "$path" "$plugin_name" "$PLUGIN_HOLD_SAVE" || CONFIG_FAILED=1
        fi
      done < <(managed_plugin_names)
      [ -z "$PLUGIN_HOLD_SAVE" ] || rm -r -- "$PLUGIN_HOLD_SAVE"
    fi

    # An instance's declared post-sync step (ASK-4726), run AFTER the rsyncs and
    # BEFORE the config half is staged and committed. Scar: an instance's own
    # pre-commit check refused the config commit whenever the sync delivered an
    # engine file its public mirror lacked, and the mirror can only be exported
    # once the engine is on disk. The sync rolled back four times, each
    # unblocked by hand. The step is the instance's own code, the same trust as
    # its pre-commit hook. NOTHING here limits or undoes what it writes: PR #780
    # and #784 each spent three rounds on code that did, and each round found a
    # new gap in it. A file the step writes outside .claude/ and plugins/ is not
    # in the sync's commit, because stage_config_sync stages only those paths
    # (test case 7 pins that). Dry run only PRINTS the command.
    if [ "$CONFIG_FAILED" = "0" ] && [ -f "$path/$POST_SYNC_DECL" ]; then
      POST_SYNC_STEP="$(grep -vE '^[[:space:]]*(#|$)' "$path/$POST_SYNC_DECL" || true)"
      if [ -z "$POST_SYNC_STEP" ] || [ "$(printf '%s\n' "$POST_SYNC_STEP" | wc -l)" -ne 1 ]; then
        echo "    ERROR: $POST_SYNC_DECL must hold exactly one command line"
        POST_SYNC_FAILED_STEP="$POST_SYNC_DECL (not exactly one command)"
        CONFIG_FAILED=1
      elif [ "$DRY_RUN" = "--dry-run" ]; then
        echo "    post-sync step (dry run, NOT run): $POST_SYNC_STEP"
      else
        echo "    Running post-sync step: $POST_SYNC_STEP"
        # Own stdout and stderr both shown: the step's message is the diagnosis.
        # Under a deadline, with stdin closed, and into a FILE: see ps_run_step
        # for what each of those three protects.
        PS_OUT="$(mktemp)"
        ps_rc=0
        ps_run_step "$path" "$POST_SYNC_STEP" "$POST_SYNC_TIMEOUT" "$PS_OUT" || ps_rc=$?
        sed 's/^/      /' "$PS_OUT"
        rm -f -- "$PS_OUT"
        if [ "$ps_rc" != "0" ]; then
          if [ "$ps_rc" = "124" ]; then
            echo "    ERROR: post-sync step exceeded ${POST_SYNC_TIMEOUT}s and was killed: $POST_SYNC_STEP"
            POST_SYNC_FAILED_STEP="$POST_SYNC_STEP (exceeded ${POST_SYNC_TIMEOUT}s)"
          else
            echo "    ERROR: post-sync step failed: $POST_SYNC_STEP"
            POST_SYNC_FAILED_STEP="$POST_SYNC_STEP"
          fi
          CONFIG_FAILED=1
        fi
      fi
    fi

    # A failed step skips the commit: the rollback does not rewind a commit that
    # landed, so committing first would leave a config half the step never
    # blessed on the instance's branch.
    if [ -z "$POST_SYNC_FAILED_STEP" ] &&
        git -C "$path" rev-parse --git-dir >/dev/null 2>&1; then
      if ! ( cd "$path" &&
        # The untrack below is this block's FIRST index write, so the wait sits
        # before it, not before the staging that follows (PR #314 round 2).
        wait_for_index_lock "$path" "config sync staging" &&
        if git ls-files --error-unmatch plugins/memory-lifecycle \
            >/dev/null 2>&1; then
          git rm -r -q --cached plugins/memory-lifecycle
        fi &&
        { stage_config_sync "$path" ||
            { unstage_scope "$path" .claude/ plugins/; false; }; } &&
        # THE COMMIT HALF NEEDS THE SAME UNWIND AS THE STAGING HALF (ASK-797).
        # unstage_scope was wired to stage_config_sync's failure only, so a
        # staging error unwound cleanly and a COMMIT error did not -- it left the
        # index fully staged and abandoned the instance. The comment on
        # unstage_scope already describes what that costs ("EVERY later run
        # aborts at the dirty-tree guard, because that guard reads `git diff
        # --cached`"); it just did not cover this exit.
        #
        # Measured 2026-08-14: 2 instances were carrying 10 staged additions each
        # under a plugin the skeleton had already dropped, byte-identical across
        # both repos, with clean worktrees. Nothing but this path produces that
        # shape, and no later run could clear it -- a worktree checkout does not
        # touch the index, so it looked like founder work forever.
        { if ! git diff --cached --quiet 2>/dev/null; then
            retry_on_index_lock "$path" "config sync commit" guarded_commit "$path" \
              "chore: sync .claude config + plugins from skeleton $(date +%Y-%m-%d) [no-issue: fleet updater skeleton sync]" ||
              { unstage_scope "$path" .claude/ plugins/; false; }
          fi; }
      ); then
        CONFIG_FAILED=1
      fi
    else
      CONFIG_FAILED=1
    fi

    if [ "$CONFIG_FAILED" != "0" ]; then
      abandon_instance "  ERROR: config sync did not reach a complete committed state" && continue
    fi

    echo "  Config synced"
    clear_run_marker
  fi

  # ASK-6783: after both sync commits, so one carry holds the whole sync.
  if [ "$MODEL_RUN" = "1" ]; then
    carry_unlanded_sync "$path" "$name" model "${prefix:-q-system}"
  elif [ -z "${DRY_RUN:-}" ]; then
    carry_unlanded_sync "$path" "$name" real "${prefix:-q-system}"
  fi

  # Post-sync capability gate (structure/wiring/data diff, no test execution —
  # the FULL per-instance run is fleet-capability-verify.py's job). This is the
  # deterministic instance-side call site: a skeleton-only artifact or missing
  # declared file goes loud HERE, at the moment it ships, not months later
  # (finding-2, prd-silent-absence-capability-gate-2026-07-23). Failures are
  # collected, not fatal per-instance, so one red instance cannot block the
  # fix from reaching the other 23; the run still exits non-zero at the end.
  GATE_SCRIPT="$path/q-system/.q-system/scripts/capability-gate.py"
  if [ -z "${DRY_RUN:-}" ]; then
    if [ -f "$GATE_SCRIPT" ]; then
      if python3 "$GATE_SCRIPT" --repo-root "$path" --check-only >"/tmp/kipi-gate-$$.log" 2>&1; then
        echo "  capability gate: GREEN"
      else
        echo "  capability gate: RED"
        tail -8 "/tmp/kipi-gate-$$.log" | sed 's/^/    /'
        GATE_FAIL="$GATE_FAIL $name"
      fi
      rm -f "/tmp/kipi-gate-$$.log"
    else
      # Post-sync and STILL no gate script = the sync itself failed to deliver
      # the fix. Silent skip here would be the disease this gate treats.
      echo "  capability gate: MISSING after sync"
      GATE_FAIL="$GATE_FAIL $name(missing-gate)"
    fi
  fi
  if [ "$MODEL_RUN" = "1" ]; then
    timing_mark "$name:modeled-digest-begin"
    MODELED_DIFF="$(git -C "$path" diff --name-status "$ORIGINAL_HEAD" HEAD --)"
    MODELED_TREE="$(git -C "$path" rev-parse 'HEAD^{tree}')"
    MODELED_STATE="$(KIPI_STANDIN_MAP="$DRY_MODEL_ROOT/standin-map" worktree_digest "$path")"
    if [ -n "$MODELED_DIFF" ]; then
      echo "  Changes vs skeleton (modeled final state):"
    else
      echo "  Up to date"
    fi
    echo "  MODELED_FINAL_DIFF_BEGIN $name"
    if [ -n "$MODELED_DIFF" ]; then
      printf '%s\n' "$MODELED_DIFF"
    fi
    echo "  MODELED_FINAL_DIFF_END $name"
    echo "  MODELED_FINAL_TREE $name $MODELED_TREE"
    echo "  MODELED_FINAL_STATE_SHA256 $name $MODELED_STATE"
    cleanup_dry_model
    path="$ORIGINAL_PATH"
  fi
  echo ""
done < <(python3 -c "
import json
d = json.load(open('$REGISTRY'))
for i in d['instances']:
    if 'status' in i and i['status'].startswith('merged'):
        continue
    t = i.get('type', 'subtree')
    prefix = i.get('subtree_prefix') or ''
    # Only an explicit false counts as a declaration. A missing key is the
    # reddit-build-radar state -- registered, receiving nothing, nobody on the
    # record for it -- and must not read the same as a deliberate opt-out.
    declared = 'declared' if i.get('skeleton_managed') is False else 'undeclared'
    print(i['name'] + '|' + i['path'] + '|' + prefix + '|' + t + '|' + declared)
")

if [ -n "$ONLY" ] && [ "$((PASS+FAIL+SKIP))" -eq 0 ]; then
  echo "ERROR: no registered instance named '$ONLY'" >&2
  exit 1
fi

# ARM NEWLY COMMITTED LAUNCHD JOBS (ASK-1130). Nothing called `kipi install-jobs`,
# so a merged com.kipi.*.plist ran nowhere until somebody knew to type it: the
# same shape ASK-729 closed at the installer and left open here. This is the call.
#
# It runs `install-plist.sh --missing`, which installs only a template with no job
# yet and never rewrites or boots out an installed one (see that mode's header),
# and it runs ONLY when this checkout is the registry's skeleton. That check is the
# chokepoint, not a nicety: ~15 updater tests run this script from a scratch
# `git init` tree with the real HOME, and a scratch tree passes install-plist's
# worktree refusal. Their registries carry no skeleton entry, so they cannot arm a
# real job pointing at a directory that is deleted a second later. A worktree or a
# second clone is not the registry's skeleton either, so it cannot rebind a job to
# itself. Dry runs arm nothing.
JOBS_NOT_ARMED=""
arm_new_jobs() {
  local skeleton here out rc=0
  # An absent path prints NOTHING, never realpath(""): that is the cwd, which is
  # this checkout, so a registry with no skeleton entry read as "this is the
  # skeleton" and armed 15 jobs from a scratch tree (caught by case 5 of the test).
  skeleton="$(python3 -c 'import json,os,sys; p=(json.load(open(sys.argv[1])).get("skeleton") or {}).get("path") or ""; print(os.path.realpath(p) if p else "")' "$REGISTRY" 2>/dev/null || true)"
  here="$(cd "$SCRIPT_DIR" && pwd -P)"
  if [ -z "$skeleton" ] || [ "$here" != "$skeleton" ]; then
    echo "  jobs: not armed; $here is not the registry skeleton"
    return 0
  fi
  if [ -n "${DRY_RUN:-}" ]; then
    say "  jobs: not armed (dry run)"
    return 0
  fi
  out="$(bash "$SCRIPT_DIR/q-system/.q-system/scripts/install-plist.sh" --missing 2>&1)" || rc=$?
  printf '%s\n' "$out" | sed 's/^/  /'
  if [ "$rc" -ne 0 ]; then
    JOBS_NOT_ARMED="$(printf '%s\n' "$out" | sed -n 's/^install-jobs: could not install://p')"
    JOBS_NOT_ARMED="${JOBS_NOT_ARMED:- (install-plist.sh --missing exited $rc)}"
  fi
}
timing_mark instance-loop-done
echo "=== Launchd jobs ==="
arm_new_jobs

# ASK-4617. A repo without the door makes the run a 3, not a 1: lessons-daily.sh counts a 1 as a failed propagation.
DOOR_LINE="not set: a dry run, or a skeleton without it" DOOR_RC=0
if [ -z "$DRY_RUN" ] && [ -f "$SCRIPT_DIR/q-system/.q-system/scripts/size-push-door.py" ]; then
  echo "=== Push size door ==="
  DOOR_OUT="$(python3 "$SCRIPT_DIR/q-system/.q-system/scripts/size-push-door.py" install --fleet "$REGISTRY" "${ONLY:-}" 2>&1)" || DOOR_RC=$?
  DOOR_LINE="$(printf '%s\n' "$DOOR_OUT" | tail -1)"; printf '%s\n' "$DOOR_OUT" | sed 's/^/  /'
fi
# WHO SHOULD HAVE GOT IT, AGAINST WHO DID (ASK-7953, rca-ask7953-pr1554-review-rounds). The
# one place a run's outcome is decided. Exit 0 used to mean "no failure was counted", so each
# way of missing an instance needed its own flag, and one without a flag was a success: a
# registered path that was gone, a list that broke half-way. EXPECTED is read from the registry
# and not counted in the loop, which cannot count a row it never reached. An unreadable list is
# "unknown", which equals no number.
#   0 everyone   1 something failed   3 nothing failed, and still not everyone
#   4 everyone, and a project's own list check is red (ASK-8224): 13 of 13 updated was told as a failed sync
# 3 is its own code because lessons-daily.sh counts a 1 as a failed propagation.
# Decided before the history row is written, and the row carries it: a half run whose row said
# nothing read as a full one, so the next daily run skipped the sync (PR #1554 review).
EXPECTED="$(python3 -c '
import json, sys
print(sum(1 for i in json.load(open(sys.argv[1], encoding="utf-8"))["instances"]
          if not str(i.get("status", "")).startswith("merged") and sys.argv[2] in ("", i.get("name"))))
' "$REGISTRY" "${ONLY:-}" 2>/dev/null || echo unknown)"
REACHED=$((PASS + PLANNED_SKIP))
RUN_OUTCOME=0
if [ "$FAIL" -ne 0 ] || [[ "${GATE_FAIL:-}" == *"(missing-gate)"* ]]; then RUN_OUTCOME=1
elif [ "$REACHED" != "$EXPECTED" ] || [ "$DOOR_RC" -ne 0 ]; then RUN_OUTCOME=3
elif [ -n "${GATE_FAIL:-}" ]; then RUN_OUTCOME=4; fi

# ASK-776. The summary below went to stdout and nothing else: no history, no
# alert. On 2026-09-23 a read-only audit found 21 of 24 instances syncing and
# nothing had ever said so. One row per run, appended; this function is the only
# writer and fleet-health-daily.py's detect_sweep_degraded is the reader.
#
# A skeleton running from a temp dir is a TEST FIXTURE (every kipi-update test
# copies this script into mktemp), and it must never append to the live file.
# Such a run records only when KIPI_FLEET_SWEEP_HISTORY names a path on purpose.
# A write failure warns and never changes the run's exit code.
record_sweep_history() {
  local hist="${KIPI_FLEET_SWEEP_HISTORY:-}" mode="real" sha
  if [ -z "$hist" ]; then
    case "$SCRIPT_DIR" in
      /tmp/*|/private/tmp/*|/var/folders/*|/private/var/folders/*) return 0 ;;
    esac
    case "$SCRIPT_DIR/" in "${TMPDIR:-/nonexistent-tmpdir}"*) return 0 ;; esac
    hist="$HOME/.config/kipi/fleet-sweep-history.jsonl"
  fi
  [ "$DRY_RUN" = "--dry-run" ] && mode="dry"
  sha="$(git -C "$SCRIPT_DIR" rev-parse HEAD 2>/dev/null || echo unknown)"
  python3 - "$hist" "$mode" "$sha" "$PASS" "$FAIL" "$SKIP" "${ONLY:-}" "$FAILED_IDS" "${GATE_FAIL:-}" "$REGISTRY" "$RUN_OUTCOME" <<'PYEOF' ||
import json, os, sys
from datetime import datetime, timezone
hist, mode, sha, updated, failed, skipped, only, ids, gates, registry, outcome = sys.argv[1:12]
# Who this run covered (ASK-7953): with --registry, two runs at one SHA can cover different
# fleets, and fleet_sweep_current.py must not read the smaller one as "every instance".
with open(registry, encoding="utf-8") as handle:
    population = sorted(i["name"] for i in json.load(handle)["instances"])
row = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "mode": mode,
       "skeleton_sha": sha, "updated": int(updated), "failed": int(failed),
       "skipped": int(skipped), "only": only,
       "failed_names": [n for n in ids.splitlines() if n],
       "gate_failed": gates.split(), "population": population, "outcome": int(outcome)}
os.makedirs(os.path.dirname(hist) or ".", exist_ok=True)
with open(hist, "a", encoding="utf-8") as handle:
    handle.write(json.dumps(row) + "\n")
PYEOF
    echo "  WARN: could not append the sweep-history row to $hist"
}
record_sweep_history

# ASK-3689: Claude Code loads every ancestor's rules, so a client repo nested in
# another instance loaded the parent's rules AND its own byte-identical copy. A
# sync is exactly when rules files change, so the user-scope excludes that keep
# one copy are recomputed here, after every instance synced. A copy that differs
# from its parent is never excluded, so a failed parent sync cannot leave a stale
# rule as the only one loaded. Reported, never folded into the exit code: this
# script's exit is the PROPAGATION verdict (see JOBS_NOT_ARMED below).
CHARS_AUDIT="$SCRIPT_DIR/q-system/.q-system/scripts/instruction-chars-audit.py"
CHARS_LINE=""
if [ -z "$DRY_RUN" ] && [ -f "$CHARS_AUDIT" ]; then
  CHARS_LINE="$(python3 "$CHARS_AUDIT" --apply --registry "$REGISTRY" 2>&1 | tail -1)" || true
fi

timing_mark summary
echo "=== Summary ==="
[ -n "$CHARS_LINE" ] && echo "  Instruction excludes: $CHARS_LINE"
echo "  Push size door: $DOOR_LINE"
echo "  Updated: $PASS"
echo "  Failed:  $FAIL"
if [ -n "$FAILED_NAMES" ]; then
  echo "  NOT UPDATED (still on their previous skeleton version):$FAILED_NAMES"
fi
echo "  Skipped: $SKIP"
[ "$HELD_TOTAL" -eq 0 ] || echo "  HELD: $HELD_TOTAL file(s) kept as the project has them (kipi-update-holds.json)"
if [ -n "${GATE_FAIL:-}" ]; then
  echo "  CAPABILITY GATE RED in:$GATE_FAIL"
fi
# Repeated here on purpose: the per-instance line sits inside a section a
# reader scrolls past, and the summary is what gets read.
if [ "$INSTANCE_AHEAD_TOTAL" -gt 0 ]; then
  echo "  INSTANCE AHEAD OF SKELETON ($INSTANCE_AHEAD_TOTAL file(s) whose instance content the skeleton never shipped; a sync overwrites them):$INSTANCE_AHEAD_REPORT"
fi
if [ -n "$SYNC_CARRY_OPENED" ]; then
  echo "  SYNC CARRY PR OPENED (updater commits on their way to origin):$SYNC_CARRY_OPENED"
fi
if [ -n "$SYNC_CARRY_HANDOFF" ]; then
  echo "  SYNC CARRY NOT OPENED (next kipi-update.sh run retries):$SYNC_CARRY_HANDOFF"
fi
if [ -n "$SYNC_GUARD_REFUSED" ]; then
  echo "  SYNC GUARD REFUSED (recent instance work the sync would delete):$SYNC_GUARD_REFUSED"
fi
# In the summary, not only inline: a real run prints ~40 lines per instance and
# the summary is what gets read. An ungoverned instance that only appears on
# line 300 of 900 is still, in practice, silent.
if [ -n "${UNDECLARED:-}" ]; then
  echo "  UNDECLARED NON-PROPAGATING:$UNDECLARED"
fi

# REPORTED, NEVER FOLDED INTO THE EXIT CODE (ASK-1130 round 3). This script's exit
# code is the PROPAGATION verdict and its callers read it as exactly that:
# lessons-daily.sh:124 turns any non-zero into `propagate FAILED`, which bumps the
# propagation streak, appends a row to the escalations ledger, alerts, and exits 1.
# A single job whose launchctl bootstrap fails therefore filed a DAILY false alarm
# about a fleet sync that had succeeded -- and the rollback in install-plist's
# --missing branch makes that job retry (correctly) on every run, so the false
# alarm renews itself forever. Arming is a separate concern with its own reporting:
# the line below names every job, and lessons-daily's own --missing call logs the
# failure non-fatally on its own channel. UNDECLARED above is reported the same way
# for the same reason.
if [ -n "$JOBS_NOT_ARMED" ]; then
  echo "  LAUNCHD JOBS NOT ARMED:$JOBS_NOT_ARMED"
fi
if [ -n "$WAIT_GUARD_NOT_INSTALLED" ]; then
  echo "  BACKGROUND WAIT GUARD NOT INSTALLED: $WAIT_GUARD_NOT_INSTALLED"
fi

if [ "$RUN_OUTCOME" = 3 ]; then
  echo "  PARTIAL: $REACHED of $EXPECTED instance(s) on the fleet list are accounted for; see the SKIP lines and the push size door above"
fi
exit "$RUN_OUTCOME"
