#!/usr/bin/env bash
# What main lists syncs, and a run that did less than all of its work says so (ASK-7953).
# What runs, and why: pinned_sync_fixture.sh.
#   d   RED   the shared checkout's registry is not JSON: what main lists syncs, the run fails
#   e         main moves, and changes lessons-daily.sh itself, while the job is distilling
#   f         new jobs cannot be armed from the shared checkout: the fleet syncs, the run fails
. "$(dirname "${BASH_SOURCE[0]}")/pinned_sync_fixture.sh"

case_d() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  # A conflict marker in the file, and one instance that only this copy lists.
  printf '<<<<<<< HEAD\n{"instances": [{"name": "local-only", "path": "/nowhere"}]}\n' > "$C/shared/instance-registry.json"
  echo '{"streak": 2, "previous": 1}' > "$C/streak"
  export KIPI_STREAK_FILE="$C/streak"; run_job; unset KIPI_STREAK_FILE
  # What main lists still syncs, and the run is NOT a success (PR #1554 review, round 1): it
  # exited 0 with "propagated to fleet" while an instance had been skipped.
  local got; got="$(cat "$C/inst/q-system/marker.md" 2>/dev/null)"
  [ "$got" = "$WANT" ] && ok "d unreadable shared registry: the instance main lists still synced" \
    || { bad "d: instance has '$got', want '$WANT'"; why; }
  [ "$RC" -ne 0 ] && ! grep -q "propagated to fleet\|fleet updated from main\|fleet already current" <<<"$LOGS" \
    && ok "d: the partial run is not a success" || bad "d: the partial run reads as a success (rc $RC)"
  grep "PARTIAL" "$C/home/notes" 2>/dev/null | grep -q "local-only" \
    && ok "d: the alert says PARTIAL and names the skipped instance" || bad "d: the alert does not name what was skipped"
  grep -q '"streak": 2' "$C/streak" \
    && ok "d: the streak is neither reset nor bumped" || bad "d: the streak moved: $(cat "$C/streak")"
}
case_e() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  DISTILL_FIRST="( cd '$C/pusher' && echo '# changed mid-run' >> q-system/.q-system/scripts/lessons-daily.sh && echo 'main 2' > q-system/marker.md && git commit -qam mid && git push -q origin HEAD:main ) >/dev/null 2>&1"
  WANT="main 2"; run_job; DISTILL_FIRST=""
  expect_synced "e main moved mid-run"
}
case_f() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  rm "$C/shared/q-system/.q-system/scripts/install-plist.sh"
  run_job
  [ "$(cat "$C/inst/q-system/marker.md" 2>/dev/null)" = "$WANT" ] && [ "$RC" -ne 0 ] && grep -q "arming" "$C/home/notes" 2>/dev/null \
    && ok "f jobs could not be armed: the fleet synced, the run failed and the alert says so" \
    || bad "f: arming never ran and the run ended rc $RC with alert '$(cat "$C/home/notes" 2>/dev/null)'"
}

run_cases "$@"
