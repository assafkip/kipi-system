#!/bin/bash
# Pins the exit contract of lessons-daily.sh (ASK-182).
#
# Why this test exists: the script ended on an `echo`, so its exit status was
# always 0. Live evidence, the 06:00 run on 2026-07-27 -- it logged
# "propagate FAILED" and Slacked it, and `launchctl list com.kipi.lessons-daily`
# still reported LastExitStatus = 0. That makes fleet-health-daily.py's
# `launchd-failing` detector structurally blind to this job, so its failures
# lived in Slack and a 2591-line log and never reached Linear.
#
# The exit code IS the wire to Linear: non-zero here -> LastExitStatus non-zero
# -> a deduped Linear issue on the next fleet-health run. Same contract as
# test-open-loops-heartbeat-exit.sh (ASK-184).
#
# Fully hermetic: a temp SKEL git repo, stubbed distill / kipi-update / claude /
# slack-notify. It never touches the live fleet, the real log, Slack, or git.
set -uo pipefail

SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SUT="$SCRIPTS/lessons-daily.sh"
PASS=0
FAIL=0

# build_fixture <distill-rc> <distill-stdout> <update-rc> -> echoes the temp root
build_fixture() {
  local distill_rc="$1" distill_out="$2" update_rc="$3"
  local tmp skel
  tmp="$(mktemp -d)"
  skel="$tmp/skel"
  mkdir -p "$skel/q-system/.q-system/scripts" "$skel/q-system/lessons" "$tmp/bin"

  cp "$SUT" "$skel/q-system/.q-system/scripts/lessons-daily.sh"
  # Stub the ONE notification channel so a test can never reach the founder.
  printf '#!/bin/bash\nexit 0\n' > "$skel/q-system/.q-system/scripts/slack-notify.sh"

  # The distiller: exit code and stdout are the two things the job reads.
  { printf '#!/usr/bin/env python3\nimport sys\nsys.stdout.write(%s)\nsys.exit(%s)\n' \
      "$(printf '%s' "$distill_out" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')" \
      "$distill_rc"; } > "$skel/q-system/.q-system/scripts/lessons-distill.py"

  printf '#!/bin/bash\nexit %s\n' "$update_rc" > "$skel/kipi-update.sh"

  # A RECORDING install-plist stub (ASK-1130). The real one refuses outside the
  # registry skeleton, which this fixture is not, so the stub is what makes the
  # call observable instead of just refused. It records the args and nothing else.
  printf '#!/bin/bash\necho "$*" >> "%s/install-plist.calls"\nexit 0\n' "$tmp" \
    > "$skel/q-system/.q-system/scripts/install-plist.sh"
  chmod +x "$skel/q-system/.q-system/scripts/install-plist.sh"

  # A real (empty) git repo: the job commits new lessons before propagating.
  git -C "$skel" init --quiet
  git -C "$skel" config user.email "test@example.com"
  git -C "$skel" config user.name "test"

  # `claude` present on PATH is the job's own precondition check.
  printf '#!/bin/bash\nexit 0\n' > "$tmp/bin/claude"
  chmod +x "$tmp/bin/claude" "$skel/kipi-update.sh" \
    "$skel/q-system/.q-system/scripts/slack-notify.sh"

  printf '%s' "$tmp"
}

# run_case <name> <distill-rc> <distill-stdout> <update-rc> <expect: zero|nonzero>
run_case() {
  local name="$1" distill_rc="$2" distill_out="$3" update_rc="$4" expect="$5"
  local tmp rc ok=0
  tmp="$(build_fixture "$distill_rc" "$distill_out" "$update_rc")"
  PATH="$tmp/bin:$PATH" \
    bash "$tmp/skel/q-system/.q-system/scripts/lessons-daily.sh" >/dev/null 2>&1
  rc=$?

  [ "$expect" = "nonzero" ] && [ "$rc" -ne 0 ] && ok=1
  [ "$expect" = "zero" ] && [ "$rc" -eq 0 ] && ok=1

  if [ "$ok" -eq 1 ]; then
    echo "PASS  $name (exit $rc, expected $expect)"
    PASS=$((PASS + 1))
  else
    echo "FAIL  $name (exit $rc, expected $expect)"
    echo "      log: $(tail -3 "$tmp/skel/q-system/output/lessons-daily.log" 2>/dev/null | tr '\n' ' ')"
    FAIL=$((FAIL + 1))
  fi
  rm -rf "$tmp"
}

PUBLISHED='{"scanned": 1, "published": ["a lesson"], "held": []}'
EMPTY='{"scanned": 0, "published": [], "held": []}'

echo "test-lessons-daily-exit"
# The bar-2 case, observed live on 2026-07-27: lessons published, fleet
# propagation failed, and launchd recorded a clean run.
run_case "propagate failure exits non-zero"   0 "$PUBLISHED" 1 nonzero
# A distiller that dies emits no JSON, so every count parses as 0 and the run
# reads as a quiet night. A zero result must prove it is empty, not broken.
run_case "distill crash exits non-zero"       1 ""           0 nonzero
run_case "distill non-JSON exits non-zero"    0 "Traceback"  0 nonzero
# Guards against a fix that just always fails.
run_case "clean publish+propagate exits zero" 0 "$PUBLISHED" 0 zero
# ASK-8224: every project updated and one project's own list check red is no failed propagation.
run_case "updated with a red list check exits zero" 0 "$PUBLISHED" 4 zero
run_case "updated, but not everyone, exits non-zero" 0 "$PUBLISHED" 3 nonzero
run_case "nothing new exits zero"             0 "$EMPTY"     0 zero

# ASK-1130: a merged launchd plist must get armed on a QUIET day too. Before this,
# arming lived only inside kipi-update.sh and that call sits behind `PUB > 0`, so a
# nothing-new run (which exits at the "nothing new" line, above the propagation
# block entirely) armed nothing. Codex minor, PR #363 round 1.
arm_case() {
  local name="$1" distill_out="$2" tmp calls
  tmp="$(build_fixture 0 "$distill_out" 0)"
  PATH="$tmp/bin:$PATH" \
    bash "$tmp/skel/q-system/.q-system/scripts/lessons-daily.sh" >/dev/null 2>&1
  calls="$(cat "$tmp/install-plist.calls" 2>/dev/null)"
  if [ "$calls" = "--missing" ]; then
    echo "PASS  $name (install-plist called: '$calls')"
    PASS=$((PASS + 1))
  else
    echo "FAIL  $name (install-plist calls: '$calls', expected '--missing')"
    FAIL=$((FAIL + 1))
  fi
  rm -rf "$tmp"
}
arm_case "nothing-new run still arms new jobs" "$EMPTY"
arm_case "publish run arms new jobs"           "$PUBLISHED"

# THE FAILURE ALERT NAMES THE INSTANCE AND ITS ERROR (ASK-7491). The stub prints
# the real 2026-12-21 updater lines for the instance that failed, copied from
# lessons-daily.log (fixtures/fanout-failure-2026-12-21.log), then exits 1.
# Named only because main's committed registry lists it (ASK-7953): $4 replaces that name, $5 is
# text the alert must not hold.
msg_case() {
  local name="$1" stub_out="$2" want="$3" listed="${4:-ASK_AI_consultant}" never="${5:-}" tmp line
  tmp="$(build_fixture 0 "$PUBLISHED" 1)"
  cp "$SCRIPTS/fanout_failure_reason.py" "$tmp/skel/q-system/.q-system/scripts/"
  printf '{"instances": [{"name": "%s", "path": "/nowhere/%s"}]}\n' "$listed" "$listed" > "$tmp/skel/instance-registry.json"
  git -C "$tmp/skel" add instance-registry.json
  git -C "$tmp/skel" -c commit.gpgsign=false commit -qm registry
  # The working copy also lists a private row, as the machine's own registry does.
  printf '{"instances": [{"name": "%s", "path": "/nowhere/%s"}, {"name": "Quartz_Heron", "path": "/nowhere/slate-kite"}]}\n' "$listed" "$listed" > "$tmp/skel/instance-registry.json"
  if [ -n "$stub_out" ]; then
    printf '#!/bin/bash\ncat "%s"\nexit %s\n' "$stub_out" "${UPDATE_RC:-1}" > "$tmp/skel/kipi-update.sh"
  fi
  PATH="$tmp/bin:$PATH" \
    bash "$tmp/skel/q-system/.q-system/scripts/lessons-daily.sh" >/dev/null 2>&1
  line="$(grep ' slacked: ' "$tmp/skel/q-system/output/lessons-daily.log" | tail -1)"
  if [ -n "$never" ] && { grep -qiF -- "$never" <<<"$line" || ! grep -qF -- "$never" "$tmp/skel/q-system/output/lessons-daily.log"; }; then
    echo "FAIL  $name ('$never' is in the alert, or not in the log: $line)"
    FAIL=$((FAIL + 1))
  elif grep -qF -- "$want" <<<"$line"; then
    echo "PASS  $name"
    PASS=$((PASS + 1))
  else
    echo "FAIL  $name (want '$want' in: $line)"
    FAIL=$((FAIL + 1))
  fi
  rm -rf "$tmp"
}
REAL_FAIL="$SCRIPTS/test/fixtures/fanout-failure-2026-12-21.log"
msg_case "failure alert names the instance" "$REAL_FAIL" "ASK_AI_consultant not updated"
msg_case "failure alert carries the commit error" "$REAL_FAIL" "ERROR: could not commit q-system sync"
msg_case "failure alert carries a failing test id" "$REAL_FAIL" "FAILED pipeline/tests/test_whatsapp_alert.py::test_delivered_is_ok_and_the_argv_is_chiefs_enqueue"
msg_case "failure alert carries the verify line" "$REAL_FAIL" "verify.sh FAILED (1/5): pytest:q-consult (3 selected)"
msg_case "a failure with no reason in the log keeps see log" "" "propagation FAILED, see log"
# Same real output, and now main does not list the instance that failed: neither its name nor
# its error lines may leave the machine.
msg_case "a failing private instance is counted" "$REAL_FAIL" "1 instance(s) not updated that main's list does not name" someone_else "ASK_AI_consultant"
# ASK-8224: the real end of the 2026-12-31 run. 13 of 13 updated, the list check red in two.
GATE_RED="$SCRIPTS/test/fixtures/fanout-gate-red-2026-12-31.log"
UPDATE_RC=4
msg_case "every project updated is said as that" "$GATE_RED" "1 new lesson(s), propagated to fleet"
msg_case "the alert names the project, the count and a finding" "$GATE_RED" \
  "ASK_AI_consultant (22): present-but-undeclared: q-system/.q-system/scripts/test/test_stacked_branch_guard.py"
msg_case "a red private project is counted, not named" "$GATE_RED" \
  "list check RED in 1 project(s) that main's list does not name" ASK_AI_consultant "brag"
UPDATE_RC=1
# The other lines that must stay in the log, asked of the script itself (a job run costs 3 s).
reason_case() {  # $1 name, $2 the instance main lists, $3 sed edit of the real output, $4 want, $5 never
  local out dir; dir="$(mktemp -d)"
  printf '{"instances": [{"name": "%s"}]}' "$2" > "$dir/public.json"
  printf '{"instances": [{"name": "%s"}, {"name": "Quartz_Heron", "path": "/nowhere/slate-kite"}]}' "$2" > "$dir/fleet.json"
  sed "$3" "$REAL_FAIL" > "$dir/log"
  out="$(python3 "$SCRIPTS/fanout_failure_reason.py" --public "$dir/public.json" --fleet "$dir/fleet.json" < "$dir/log")"
  if grep -qF -- "$5" "$dir/log" && ! grep -qF -- "$5" <<<"$out" && grep -qF -- "$4" <<<"$out"; then
    echo "PASS  $1"; PASS=$((PASS + 1))
  else
    echo "FAIL  $1 (want '$4' and never '$5' in: $out)"; FAIL=$((FAIL + 1))
  fi
  rm -f "$dir/public.json" "$dir/fleet.json" "$dir/log"; rmdir "$dir"
}
reason_case "a private instance's error lines stay in the log" someone_else "" "1 instance(s) not updated" "test_whatsapp_alert"
reason_case "a listed instance's line that holds a private folder stays in the log" ASK_AI_consultant \
  's|could not commit q-system sync|could not commit projects/slate-kite|' "ASK_AI_consultant not updated" "slate-kite"
# A run that died before its summary names nobody, so its instance lines cannot be judged.
reason_case "a run with no summary gives no instance's error line" someone_else '/=== Summary ===/,$d' "" "could not commit"

echo "---"
echo "passed=$PASS failed=$FAIL"
[ "$FAIL" -eq 0 ] || exit 1
exit 0
