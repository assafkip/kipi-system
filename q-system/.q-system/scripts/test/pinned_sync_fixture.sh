#!/usr/bin/env bash
# Shared by the test-lessons-daily-pinned-*.sh files: no state of the shared checkout stops
# the fleet's daily sync (ASK-7953).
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
# that tree's code. The cases marked RED fail there.
#
# WHY SEVERAL FILES. The capability gate gives a test 60 s. All nine cases in one file took
# 329 s on a loaded machine and were killed after two (PR #1554, second review). A file runs
# every case it defines, so no list can leave one out. Name some to run only those:
#   test-lessons-daily-pinned-sync.sh a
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
printf '[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n[protocol "file"]\n\tallow = always\n[core]\n\tfsync = none\n[gc]\n\tauto = 0\n[maintenance]\n\tauto = false\n' > "$GIT_CONFIG_GLOBAL"

ok()  { echo "PASS: $1"; }
bad() { echo "FAIL: $1"; FAILS=$((FAILS+1)); }

# One seed commit holds the code under test plus a small skeleton for it to ship. The job's
# scripts are the real ones. WHICH scripts is read from the code: every one the chain's four
# files name, and what those import. The whole folder is 523 files, and the updater's time
# follows the count: a case took 54 s with it (PR #1554, 2026-12-23), and the updater ran the
# same steps. Two job templates go in, this job and one that is not pinned (to prove arming a
# new job still renders the shared checkout); all 38 would create 29 worktrees.
# KIPI_SYNC_FULL_SEED=1 ships the whole folder, to compare the two logs.
build_seed() {
  local s="$WORK/seed"
  mkdir -p "$s/q-system" "$s/plugins/demo" "$s/.claude/rules" "$s/lesson-candidates"
  python3 - "$SRC" "$s" "$LABEL" "$PLAIN" <<'PY'
import os, re, shutil, subprocess, sys
src, dst, *jobs = sys.argv[1:]
listed = subprocess.run(["git", "-C", src, "ls-files", "-co", "--exclude-standard"],
                        capture_output=True, text=True, check=True).stdout.splitlines()
scope = re.compile(r"(kipi-[^/]*|fleet-[^/]*|validate-separation\.py|settings-template\.json|"
                   r"q-system/\.q-system/([^/]*\.json|(scripts|hooks|state)/[^/]*)|q-system/hooks/[^/]*)")
files = {f for f in listed if scope.fullmatch(f) and f.endswith((".sh", ".py", ".json", ".plist"))
         and os.path.isfile(os.path.join(src, f))}
by_name = {}
for f in files:
    by_name.setdefault(os.path.basename(f), set()).add(f)
S = "q-system/.q-system/scripts/"
chain = {"kipi-update.sh", S + "lessons-daily.sh", S + "install-plist.sh", S + "kipi-job-pinned.sh"}

def found(path, pattern, suffix=""):
    with open(os.path.join(src, path), encoding="utf-8") as fh:
        return {f for n in re.findall(pattern, fh.read(), re.M) for f in by_name.get(n + suffix, ())}

keep = set(files)
if not os.environ.get("KIPI_SYNC_FULL_SEED"):
    keep = chain.union(*(found(f, r"[\w.-]+\.(?:py|sh|json)\b") for f in chain if f in files))
    new = keep
    while new:
        new = set().union(*(found(f, r"^\s*(?:from|import)\s+(\w+)", ".py") for f in new if f.endswith(".py"))) - keep
        keep |= new
keep = {f for f in keep & files if not f.endswith(".plist")} | {S + j + ".plist" for j in jobs}
for f in keep:
    os.makedirs(os.path.dirname(os.path.join(dst, f)) or dst, exist_ok=True)
    shutil.copy2(os.path.join(src, f), os.path.join(dst, f))
PY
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

# A shared checkout, origin, instance, HOME and installed job: built once, copied for each
# case. The copy is put back at the path it was built at, because git's worktree links and the
# installed plist hold absolute paths.
build_case() {
  C="$WORK/case"; mkdir -p "$C/home/.config/kipi" "$C/bin" "$C/inst"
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
    || { cat "$C/install.out"; bad "could not install the job"; exit 1; }
  PLIST="$C/home/Library/LaunchAgents/$LABEL.plist"
  JOBTREE="$C/home/.local/state/kipi/jobs/$LABEL/kipi-system"
  mv "$C" "$WORK/built"
}
new_case() { rm -rf "$C"; cp -Rp "$WORK/built" "$C"; }

# Notes every Python process that opens an instance-registry.json: "<script> <file>".
SPY="$WORK/spy"; mkdir -p "$SPY"
cat > "$SPY/usercustomize.py" <<'PY'
import os, sys
def _note(event, args):
    if event == "open" and str(args[0]).endswith("instance-registry.json"):
        line = f"{os.path.basename((getattr(sys, 'argv', None) or ['?'])[0])} {os.path.realpath(args[0])}\n"
        fd = os.open(os.environ["KIPI_TEST_REGISTRY_READS"], os.O_WRONLY | os.O_APPEND | os.O_CREAT)
        os.write(fd, line.encode()); os.close(fd)
if os.environ.get("KIPI_TEST_REGISTRY_READS"):
    sys.addaudithook(_note)
PY

job_env() {
  env KIPI_TEST_REGISTRY_READS="$C/registry-reads" PYTHONPATH="$SPY${PYTHONPATH:+:$PYTHONPATH}" HOME="$C/home" PATH="$C/bin:$PATH" KIPI_LAUNCHCTL="$C/bin/launchctl" \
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

SECRET=Quartz_Heron   # invented; stands for a row only this machine's registry has
notes() { cat "$C/home/notes" 2>/dev/null; }
# $1: a second row for the shared checkout's registry, an edit main does not have.
add_row() {
  python3 - "$C/shared/instance-registry.json" "$1" <<'PY'
import json, sys
d = json.load(open(sys.argv[1])); d["instances"].append(json.loads(sys.argv[2]))
json.dump(d, open(sys.argv[1], "w"))
PY
}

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

# With no name given, every case runs at once, each in its own process and scratch fleet. One
# after the other they took 91 s of mostly waiting, and five repeats no longer fitted the 20
# minutes issue_runner.py verify has for them.
run_cases() {
  local c pids=()
  if [ $# -gt 0 ]; then
    build_seed; build_case
    for c in "$@"; do
      declare -F "case_$c" >/dev/null || { bad "there is no case '$c' in this file"; continue; }
      "case_$c"
    done
  else
    set -- $(declare -F | sed -n 's/^declare -f case_//p')
    [ $# -gt 0 ] || { bad "this file defines no case"; return 1; }
    for c in "$@"; do bash "$0" "$c" > "$WORK/out.$c" 2>&1 & pids+=("$!"); done
    for c in "$@"; do
      # Its exit status, not its text: a case that dies prints no FAIL line.
      wait "${pids[0]}" || FAILS=$((FAILS+1)); pids=("${pids[@]:1}")
      grep -v '^== ' "$WORK/out.$c"
    done
  fi
  echo "== $# case(s), $FAILS failed (code under test: $SRC)"
  [ "$FAILS" -eq 0 ]
}
