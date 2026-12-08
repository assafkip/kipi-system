#!/bin/bash
# create_worktree: the worker's call site for worktree-clone.py (ASK-6653), sourced by
# linear-worker.sh. Its own file so a test can source it with a stub helper.
#
# Needs: TARGET_REPO TREE BASE BRANCH LOG SCRIPT_DIR, and the worker's `say`.
# WT_CLONE_HELPER overrides the helper path (tests only).
# Returns 0 = proceed to the claim step, 1 = skip this issue (INFRA, never claim).
#
# Helper exit codes (see worktree-clone.py):
#   0  cloned tree published at $TREE: use it.
#   3  clone not used, nothing at $TREE or registered for it: run the ORIGINAL plain
#      `git worktree add` below, byte for byte what the worker ran before this PR. The
#      helper never owns the plain path, so a state the helper added cannot break it.
#   1  INFRA: a directory the helper owns is stuck at $TREE. Never claim inside it.
# rc is captured on its own line: under `if ! cmd`, $? is the NEGATION and reads 0.
# The worker defines its own `say` (later, so it wins); this only keeps a bare source safe.
declare -F say >/dev/null 2>&1 || say() { echo "$*" >&2; }

create_worktree() {
  local helper="${WT_CLONE_HELPER:-$SCRIPT_DIR/worktree-clone.py}" rc
  if [ -n "${WT_CLONE_HELPER:-}" ]; then
    "$helper" --repo "$TARGET_REPO" --tree "$TREE" --base "$BASE" --branch "$BRANCH" >>"$LOG" 2>&1; rc=$?
  else
    python3 "$helper" --repo "$TARGET_REPO" --tree "$TREE" --base "$BASE" --branch "$BRANCH" >>"$LOG" 2>&1; rc=$?
  fi
  [ "$rc" -eq 0 ] && return 0
  if [ "$rc" -eq 1 ]; then
    say "INFRA: worktree $TREE is unusable for $ISSUE (not counted against the issue)"
    return 1
  fi
  if ! git -C "$TARGET_REPO" worktree add -q -B "$BRANCH" "$TREE" "$BASE" 2>>"$LOG"; then
    # A concurrent worker on the SAME issue can create this tree between the
    # test above and this line. That is the collision the claim below exists to
    # adjudicate, not an infra failure -- but only if $TREE is a REGISTERED
    # worktree. A plain directory there is not (#1050 round 3): INFRA, every cycle.
    if git -C "$TARGET_REPO" worktree list --porcelain 2>/dev/null | grep -qxF "worktree $TREE"; then
      return 0
    fi
    say "INFRA: could not create worktree for $ISSUE (not counted against the issue)"
    return 1
  fi
  return 0
}
