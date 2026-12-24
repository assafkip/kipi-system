#!/usr/bin/env bash
# A checkout that is not at main: the shared one does not matter, the job's own one does
# (ASK-7953). What runs, and why: pinned_sync_fixture.sh.
#   c   RED   3 commits behind main, held there by a local edit git will not overwrite
#             (plain "behind" was already fast-forwarded by the job; this is how the log's
#             "on main but not AT main" really happened, 2026-12-06 and 12-07)
#   negative  the job's OWN tree holds a tracked edit and is behind: still aborts
#   negative2 the job's OWN tree is detached at a commit main never had: still aborts
. "$(dirname "${BASH_SOURCE[0]}")/pinned_sync_fixture.sh"

case_c() {
  new_case; move_main 3
  echo mine > "$C/shared/q-system/held.md"
  run_job; expect_synced "c 3 commits behind"
  expect_kept c "$C/shared/q-system/held.md" mine
}
case_negative() {
  new_case
  [ -d "$JOBTREE" ] || { bad "negative: this code does not pin the job, so there is no pinned tree"; return; }
  move_main 2; echo dirt > "$JOBTREE/q-system/marker.md"
  run_job; expect_aborted "negative: pinned tree behind with a tracked edit" "not AT main"
}
case_negative2() {
  new_case
  [ -d "$JOBTREE" ] || { bad "negative2: this code does not pin the job, so there is no pinned tree"; return; }
  # The advance is what would repair this tree, so origin is made unreachable for it and
  # the updater is asked directly: a detached tree is trusted for its commit, not its shape.
  ( cd "$JOBTREE" && echo rogue > q-system/marker.md && git commit -qam rogue )
  LOGS="$(job_env bash "$JOBTREE/kipi-update.sh" 2>&1)"; RC=$?
  expect_aborted "negative2: detached at a commit main never had" "HEAD is detached"
}

run_cases "$@"
