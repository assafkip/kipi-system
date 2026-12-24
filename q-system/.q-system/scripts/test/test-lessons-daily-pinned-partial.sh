#!/usr/bin/env bash
# What main lists syncs, and a run that did less than all of its work says so (ASK-7953).
# What runs, and why: pinned_sync_fixture.sh.
#   d   RED   the shared checkout's registry is not JSON: what main lists syncs, the run fails
#   e         main moves, and changes lessons-daily.sh itself, while the job is distilling
#   f         new jobs cannot be armed from the shared checkout: the fleet syncs, the run fails
#   g   RED   a listed instance's folder is gone: everyone else syncs, the run is PARTIAL
#   h         control: the only skip is one the registry declares, so the run is a quiet success
# d and g hold one private instance name each, which must be in the log and not in the alert.
. "$(dirname "${BASH_SOURCE[0]}")/pinned_sync_fixture.sh"

SECRET=Quartz_Heron   # invented; stands for a row only this machine's registry has
notes() { cat "$C/home/notes" 2>/dev/null; }

# $1 case. The instance main lists has main's commit, and the run says it did not reach everyone.
expect_partial() {
  local got; got="$(cat "$C/inst/q-system/marker.md" 2>/dev/null)"
  [ "$got" = "$WANT" ] && ok "$1: the instance main lists still synced" \
    || { bad "$1: instance has '$got', want '$WANT'"; why; }
  [ "$RC" -ne 0 ] && ! grep -q "propagated to fleet\|fleet updated from main\|fleet already current" <<<"$LOGS" \
    && ok "$1: the partial run is not a success" || bad "$1: the partial run reads as a success (rc $RC)"
  [ "$(notes | grep -c .)" = 1 ] && notes | grep -q "PARTIAL: .*$2.*lessons-daily.log" \
    && ok "$1: one alert, with the count and the log's path" || bad "$1: want one PARTIAL alert holding '$2', got '$(notes)'"
  grep -q "$SECRET" <<<"$LOGS" && ! notes | grep -qi "$SECRET" \
    && ok "$1: the private name is in the log and not in the alert" || bad "$1: private name in the alert or missing from the log: '$(notes)'"
  grep -q '"streak": 2' "$C/streak" \
    && ok "$1: the streak is neither reset nor bumped" || bad "$1: the streak moved: $(cat "$C/streak")"
}
run_job_with_streak() {
  echo '{"streak": 2, "previous": 1}' > "$C/streak"
  export KIPI_STREAK_FILE="$C/streak"; run_job; unset KIPI_STREAK_FILE
}
# $1: a second row for the shared checkout's registry, an edit main does not have.
add_row() {
  python3 - "$C/shared/instance-registry.json" "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["instances"].append(json.loads(sys.argv[2]))
json.dump(d, open(sys.argv[1], "w"))
PY
}

case_d() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  # A conflict marker in the file, and one instance that only this copy lists.
  printf '<<<<<<< HEAD\n{"instances": [{"name": "%s", "path": "/nowhere"}]}\n' "$SECRET" > "$C/shared/instance-registry.json"
  DISTILL_FIRST="touch '$C/distilled'"; run_job_with_streak; DISTILL_FIRST=""
  expect_partial "d unreadable shared registry" "1 machine-local instance(s) skipped"
  # The distiller's privacy check reads the names from the registry, and main's copy lacks some.
  [ ! -e "$C/distilled" ] && ok "d: no lesson is written without the full list of names" || bad "d: lessons were distilled against main's shorter list"
}
case_e() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  DISTILL_FIRST="( cd '$C/pusher' && echo '# changed mid-run' >> q-system/.q-system/scripts/lessons-daily.sh && echo 'main 2' > q-system/marker.md && git commit -qam mid && git push -q origin HEAD:main ) >/dev/null 2>&1"
  WANT="main 2"; run_job; DISTILL_FIRST=""
  expect_synced "e main moved mid-run"
}
case_f() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  printf '#!/bin/bash\necho "could not arm %s"\nexit 1\n' "$SECRET" > "$C/shared/q-system/.q-system/scripts/install-plist.sh"
  run_job
  [ "$(cat "$C/inst/q-system/marker.md" 2>/dev/null)" = "$WANT" ] && [ "$RC" -ne 0 ] && notes | grep -q "arming.*see log" \
    && ok "f jobs could not be armed: the fleet synced, the run failed and the alert says so" \
    || bad "f: arming never ran and the run ended rc $RC with alert '$(notes)'"
  grep -q "$SECRET" <<<"$LOGS" && ! notes | grep -q "$SECRET" \
    && ok "f: the arming output stays in the log" || bad "f: the arming output is in the alert, or not in the log: '$(notes)'"
}
case_g() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  add_row '{"name": "'"$SECRET"'", "path": "'"$C"'/gone", "type": "subtree", "subtree_prefix": "q-system"}'
  run_job_with_streak
  expect_partial "g a listed folder is gone" "1 of 2 instance(s)"
}
case_h() {
  new_case; move_main 1; git -C "$C/shared" pull -q
  mkdir "$C/unmanaged"
  add_row '{"name": "'"$SECRET"'", "path": "'"$C"'/unmanaged", "type": "standalone", "skeleton_managed": false}'
  run_job
  grep -q "SKIP: declared not skeleton-managed" <<<"$LOGS" || bad "h: nothing was skipped, so this control proves nothing"
  expect_synced "h only a planned skip"
  [ -z "$(notes)" ] && ok "h: and nobody is alerted" || bad "h: a planned skip raised an alert: '$(notes)'"
}

run_cases "$@"
