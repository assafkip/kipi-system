#!/usr/bin/env bash
# No state of the shared checkout stops the fleet's daily sync (ASK-7953).
#
# THE SCAR. 2026-12-23: one untracked rule file in the checkout people edit made
# kipi-update.sh print "ABORT: the skeleton's .claude/ or plugins/ is not committed", and no
# instance got a sync. The job's log holds 19 aborts of the same family: not on
# main, not AT main, not committed. Landing the one file fixes one morning. This holds the
# class: the job runs from its own checkout, pinned to origin/main.
#
# WHAT RUNS. The real chain, on a copy: the job's committed plist is rendered by the real
# install-plist.sh, and the rendered ProgramArguments are executed. That is lessons-daily.sh
# (behind kipi-job-pinned.sh when job-checkouts.json pins it) and the real kipi-update.sh,
# against one scratch instance. Everything lives in a temp dir with its own HOME, its own bare
# origin and a stubbed launchctl, distiller and notifier. No live instance is reachable: the
# scratch registry holds only the scratch instance.
#
# RED FIRST: KIPI_SYNC_TREE_UNDER_TEST=<a checkout of origin/main> runs the same cases on
# that tree's code. a, b and c fail there.
#
#   control   a clean shared checkout: syncs on BOTH versions, so a red below is the planted state
#   a         an untracked file under .claude/rules/ in the shared checkout
#   b         a modified tracked file under plugins/
#   c         3 commits behind main, held there by a local edit git will not overwrite
#             (plain "behind" was already fast-forwarded by the job; this is how the log's
#             "on main but not AT main" really happened, 2026-12-06 and 12-07)
#   d         the shared checkout's registry is not JSON: what main lists syncs, the run fails
#   e         main moves, and changes lessons-daily.sh itself, while the job is distilling
#   f         new jobs cannot be armed from the shared checkout: the fleet syncs, the run fails
#   negative  the job's OWN tree holds a tracked edit and is behind: still aborts
#   negative2 the job's OWN tree is detached at a commit main never had: still aborts
# Run some of them: test-lessons-daily-pinned-sync.sh a c
set -uo pipefail
unset KIPI_SKELETON_REMOTE KIPI_INSTANCE_REGISTRY KIPI_SKELETON KIPI_JOB_READS_PRIMARY
unset KIPI_LINEAR_API_KEY LINEAR_API_KEY KIPI_PROPAGATE_CMD KIPI_PERSIST_CMD PYTEST_CURRENT_TEST
unset KIPI_LESSONS_LOG KIPI_STREAK_FILE KIPI_ESCALATIONS_FILE KIPI_FLEET_SWEEP_HISTORY
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
SRC="${KIPI_SYNC_TREE_UNDER_TEST:-$ROOT}"
LABEL=com.kipi.lessons-daily
PLAIN=com.kipi.weekly-improve
FAILS=0
WORK="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/kipi-pinned-sync-XXXXXX")" && pwd -P)"
trap 'rm -rf "$WORK"' EXIT
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t.t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t.t
export GIT_CONFIG_GLOBAL="$WORK/gitconfig" GIT_CONFIG_NOSYSTEM=1
printf '[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n[protocol "file"]\n\tallow = always\n' > "$GIT_CONFIG_GLOBAL"

ok()  { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; FAILS=$((FAILS+1)); }

# One seed commit holds the code under test plus a small skeleton for it to ship. The job's
# scripts are the real ones; the payload is small so a case takes seconds.
build_seed() {
  local s="$WORK/seed" f
  mkdir -p "$s/q-system" "$s/plugins/demo" "$s/.claude/rules" "$s/lesson-candidates"
  ( cd "$SRC" && git ls-files -co --exclude-standard -- '*.sh' '*.py' '*.json' '*.plist' \
      | grep -E '^(kipi-[^/]*|fleet-[^/]*|validate-separation\.py|settings-template\.json|q-system/\.q-system/([^/]*\.json|scripts/[^/]*|hooks/[^/]*|state/[^/]*)|q-system/hooks/[^/]*)$' \
  ) | while IFS= read -r f; do
    [ -f "$SRC/$f" ] || continue
    mkdir -p "$s/$(dirname "$f")" && cp -p "$SRC/$f" "$s/$f"
  done
  # Two job templates stay: this job, and one that is not pinned (to prove arming a new job
  # still renders the shared checkout). All 38 would create 29 worktrees per case.
  find "$s/q-system/.q-system/scripts" -name 'com.kipi.*.plist' \
    ! -name "$LABEL.plist" ! -name "$PLAIN.plist" -exec rm -f {} +
  # Not what this test is about, and it has its own suite.
  rm -f "$s/q-system/.q-system/scripts/settings-template-sync-check.py"
  # The leak, replica and capability gates read this repo's full declared tree, which the seed
  # leaves out. Each prints its verdict.
  printf 'print("propagation leak gate: stubbed")\n' > "$s/q-system/.q-system/scripts/propagation-leak-gate.py"
  printf 'print("fleet replica divergence: stubbed")\n' > "$s/q-system/.q-system/scripts/fleet-replica-divergence.py"
  printf 'print("capability-gate: GREEN (stubbed)")\n' > "$s/q-system/.q-system/scripts/capability-gate.py"
  printf '# demo\n' > "$s/plugins/demo/README.md"
  printf '# demo rule\n' > "$s/.claude/rules/demo.md"
  printf '{}\n' > "$s/.claude/settings.json"
  printf 'one\n' > "$s/q-system/marker.md"
  cp "$SRC/.gitignore" "$s/.gitignore"
  cat > "$s/instance-registry.json" <<JSON
{"skeleton": {"path": "$WORK/case/shared"},
 "instances": [{"name": "testinst", "path": "$WORK/case/inst", "type": "subtree", "subtree_prefix": "q-system"}]}
JSON
  ( cd "$s" && git init -q && git add -A -f && git commit -qm seed )
}

# A fresh shared checkout, origin, instance, HOME and installed job for each case.
new_case() {
  C="$WORK/case"; rm -rf "$C"; mkdir -p "$C/home/.config/kipi" "$C/bin" "$C/inst"
  git clone -q --bare "$WORK/seed" "$C/kipi-system.git"
  git clone -q "$C/kipi-system.git" "$C/shared"
  git clone -q "$C/kipi-system.git" "$C/pusher"
  ( cd "$C/inst" && git init -q && mkdir -p q-system .claude/rules plugins \
      && echo old > q-system/marker.md && echo i > README.md && git add -A && git commit -qm inst )
  local t
  for t in launchctl gh claude; do  # portability-lint-skip: names of stub files, not calls
    printf '#!/bin/sh\nexit 0\n' > "$C/bin/$t"; chmod +x "$C/bin/$t"
  done
  job_env bash "$C/shared/q-system/.q-system/scripts/install-plist.sh" "$LABEL" > "$C/install.out" 2>&1 \
    || { cat "$C/install.out"; bad "$1: could not install the job"; return 1; }
  PLIST="$C/home/Library/LaunchAgents/$LABEL.plist"
  JOBTREE="$C/home/.local/state/kipi/jobs/$LABEL/kipi-system"
}

job_env() {
  env HOME="$C/home" PATH="$C/bin:$PATH" KIPI_LAUNCHCTL="$C/bin/launchctl" \
    KIPI_NOTIFY="$C/none" KIPI_NOTIFY_CMD='printf "%s\n" "$1" >> "$HOME/notes"' \
    KIPI_NOTION_SYNC_CMD=true KIPI_FLEET_API_KEYS=0 \
    KIPI_DISTILL_CMD="${DISTILL_FIRST:-:}"'; echo "{\"scanned\":0,\"published\":[],\"held\":[]}"' "$@"
}

# Main moves $1 commits. The last one is what the instance must receive.
move_main() {
  local i
  for i in $(seq 1 "$1"); do
    ( cd "$C/pusher" && echo "main $i" > q-system/marker.md && echo "main $i" > q-system/held.md \
        && git add -A && git commit -qm "main $i" && git push -q origin HEAD:main )
  done
  WANT="main $1"
}

# Execute what launchd would: the plist's own argv and environment.
run_job() {
  python3 - "$PLIST" > "$C/argv" <<'PY'
import plistlib, re, sys
d = plistlib.loads(re.sub(r"<!--.*?-->", "", open(sys.argv[1]).read(), flags=re.S).encode())
for k, v in (d.get("EnvironmentVariables") or {}).items():
    if k.startswith("KIPI_"):
        print(f"{k}={v}")
for a in d["ProgramArguments"]:
    print(a)
PY
  local argv=() line
  while IFS= read -r line; do argv+=("$line"); done < "$C/argv"
  job_env env "${argv[@]}" > "$C/run.out" 2>&1; RC=$?
  LOGS="$(cat "$C/home/.config/kipi/logs/lessons-daily.log" "$C/shared/q-system/output/lessons-daily.log" 2>/dev/null)"
}

why() { printf '%s\n' "$LOGS" | grep -E '^ABORT|ERROR|FAILED|refused' | head -5 | sed 's/^/      /'; }

expect_synced() {
  local got; got="$(cat "$C/inst/q-system/marker.md" 2>/dev/null)"
  if [ "$got" = "$WANT" ] && grep -q "propagated to fleet\|fleet updated from main" <<<"$LOGS" && [ "$RC" -eq 0 ]; then
    ok "$1: the instance holds main's newest commit"
  else
    bad "$1: instance has '$got', want '$WANT' (rc $RC)"; why
    [ -n "${KIPI_TEST_VERBOSE:-}" ] && { cat "$C/run.out"; printf '%s\n' "$LOGS" | tail -60; }
  fi
}
expect_kept() { [ "$(cat "$2" 2>/dev/null)" = "$3" ] && ok "$1: the person's file is untouched" || bad "$1: $2 was changed"; }

expect_aborted() {  # $1 name, $2 text the abort must carry
  local got; got="$(cat "$C/inst/q-system/marker.md" 2>/dev/null)"
  if [ "$got" = old ] && [ "$RC" -ne 0 ] && grep -q "^ABORT" <<<"$LOGS" && grep -q -- "$2" <<<"$LOGS"; then
    ok "$1: aborted, instance untouched"
  else
    bad "$1: instance has '$got', rc $RC, wanted an ABORT naming '$2'"; why
  fi
}

case_control() {
  new_case control || return; move_main 1; git -C "$C/shared" pull -q
  run_job; expect_synced "control clean shared checkout"
}
case_a() {
  new_case a || return; move_main 1; git -C "$C/shared" pull -q
  echo mine > "$C/shared/.claude/rules/new-rule.md"
  run_job; expect_synced "a untracked rule file"
  expect_kept a "$C/shared/.claude/rules/new-rule.md" mine
}
case_b() {
  new_case b || return; move_main 1; git -C "$C/shared" pull -q
  echo mine > "$C/shared/plugins/demo/README.md"
  run_job; expect_synced "b modified plugin file"
  expect_kept b "$C/shared/plugins/demo/README.md" mine
  [ "$(git -C "$C/inst" show HEAD:plugins/demo/README.md 2>/dev/null)" = mine ] \
    && bad "b: the unreviewed edit reached the instance" || ok "b: the unreviewed edit did not reach the instance"
  # The pinned run still arms a newly committed job, and points it at the shared checkout.
  grep -q "$C/shared/q-system" "$C/home/Library/LaunchAgents/$PLAIN.plist" 2>/dev/null \
    && ok "b: a new job was armed from the shared checkout" || bad "b: the new job was not armed from the shared checkout"
}
case_c() {
  new_case c || return; move_main 3
  echo mine > "$C/shared/q-system/held.md"
  run_job; expect_synced "c 3 commits behind"
  expect_kept c "$C/shared/q-system/held.md" mine
}
case_d() {
  new_case d || return; move_main 1; git -C "$C/shared" pull -q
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
case_f() {
  new_case f || return; move_main 1; git -C "$C/shared" pull -q
  rm "$C/shared/q-system/.q-system/scripts/install-plist.sh"
  run_job
  [ "$(cat "$C/inst/q-system/marker.md" 2>/dev/null)" = "$WANT" ] && [ "$RC" -ne 0 ] && grep -q "arming" "$C/home/notes" 2>/dev/null \
    && ok "f jobs could not be armed: the fleet synced, the run failed and the alert says so" \
    || bad "f: arming never ran and the run ended rc $RC with alert '$(cat "$C/home/notes" 2>/dev/null)'"
}
case_e() {
  new_case e || return; move_main 1; git -C "$C/shared" pull -q
  DISTILL_FIRST="( cd '$C/pusher' && echo '# changed mid-run' >> q-system/.q-system/scripts/lessons-daily.sh && echo 'main 2' > q-system/marker.md && git commit -qam mid && git push -q origin HEAD:main ) >/dev/null 2>&1"
  WANT="main 2"; run_job; DISTILL_FIRST=""
  expect_synced "e main moved mid-run"
}
case_negative() {
  new_case negative || return
  [ -d "$JOBTREE" ] || { bad "negative: this code does not pin the job, so there is no pinned tree"; return; }
  move_main 2; echo dirt > "$JOBTREE/q-system/marker.md"
  run_job; expect_aborted "negative: pinned tree behind with a tracked edit" "not AT main"
}
case_negative2() {
  new_case negative2 || return
  [ -d "$JOBTREE" ] || { bad "negative2: this code does not pin the job, so there is no pinned tree"; return; }
  # The advance is what would repair this tree, so origin is made unreachable for it and
  # the updater is asked directly: a detached tree is trusted for its commit, not its shape.
  ( cd "$JOBTREE" && echo rogue > q-system/marker.md && git commit -qam rogue )
  LOGS="$(job_env bash "$JOBTREE/kipi-update.sh" 2>&1)"; RC=$?
  expect_aborted "negative2: detached at a commit main never had" "HEAD is detached"
}

build_seed
[ $# -gt 0 ] || set -- control a b c d e f negative negative2
for c in "$@"; do "case_$c"; done
echo "== $FAILS failed (code under test: $SRC)"
[ "$FAILS" -eq 0 ]
