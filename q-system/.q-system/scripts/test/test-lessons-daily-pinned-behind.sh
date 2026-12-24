#!/usr/bin/env bash
# A checkout that is not at main: the shared one does not matter, the job's own one does
# (ASK-7953). What runs, and why: pinned_sync_fixture.sh.
#   c   RED   3 commits behind main, held there by a local edit git will not overwrite
#             (plain "behind" was already fast-forwarded by the job; this is how the log's
#             "on main but not AT main" really happened, 2026-12-06 and 12-07)
#   negative  the job's OWN tree holds a tracked edit and is behind: still aborts
#   negative2 the job's OWN tree is detached at a commit main never had: still aborts
# And what the next run makes of the last one's history row:
#   h   RED   the list breaks half-way, and the job runs again: the second run is no quiet success
#   i         control for h: after a run that reached everyone, the second run skips the sync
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
case_h() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  # Passes the job's own check of the list, and ends the updater's loop after the first instance.
  add_row '{"name": "'"$SECRET"'", "path": "'"$C"'/inst", "type": "subtree", "status": null}'
  export KIPI_FLEET_SWEEP_HISTORY="$C/history.jsonl"
  run_job; local first=$RC; run_job; unset KIPI_FLEET_SWEEP_HISTORY
  [ "$first" -ne 0 ] && [ "$RC" -ne 0 ] && [ "$(grep -c '"outcome": 3' "$C/history.jsonl")" = 2 ] \
    && ! grep -q "fan-out skipped" <<<"$LOGS" \
    && ok "h: the run after a partial one syncs again" \
    || { bad "h: the second run took a half run for a full one (rc $first, then $RC)"; why; }
}
case_i() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  export KIPI_FLEET_SWEEP_HISTORY="$C/history.jsonl"
  run_job; local first=$RC; run_job; unset KIPI_FLEET_SWEEP_HISTORY
  [ "$first" -eq 0 ] && [ "$RC" -eq 0 ] && [ "$(grep -c . "$C/history.jsonl")" = 1 ] \
    && grep -q "fan-out skipped" <<<"$LOGS" \
    && ok "i control: the run after a whole one has nothing to sync" \
    || { bad "i: a whole run was not taken as one (rc $first, then $RC)"; why; }
}

run_cases "$@"
