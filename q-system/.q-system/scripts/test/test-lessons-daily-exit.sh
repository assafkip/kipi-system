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
  # It records each message, so a case can see what reached the channel.
  printf '#!/bin/bash\nprintf "%%s\\n" "$1" >> "%s/notify.txt"\nexit 0\n' "$tmp" \
    > "$skel/q-system/.q-system/scripts/slack-notify.sh"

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
msg_case() {
  local name="$1" stub_out="$2" want="$3" tmp line
  tmp="$(build_fixture 0 "$PUBLISHED" 1)"
  cp "$SCRIPTS/fanout_failure_reason.py" "$tmp/skel/q-system/.q-system/scripts/"
  if [ -n "$stub_out" ]; then
    printf '#!/bin/bash\ncat "%s"\nexit 1\n' "$stub_out" > "$tmp/skel/kipi-update.sh"
  fi
  PATH="$tmp/bin:$PATH" \
    bash "$tmp/skel/q-system/.q-system/scripts/lessons-daily.sh" >/dev/null 2>&1
  line="$(cat "$tmp/notify.txt" 2>/dev/null)"
  if printf '%s\n' "$line" | grep -qF -- "$want"; then
    echo "PASS  $name"
    PASS=$((PASS + 1))
  else
    echo "FAIL  $name (want '$want' in: $line)"
    FAIL=$((FAIL + 1))
  fi
  rm -rf "$tmp"
}
REAL_FAIL="$SCRIPTS/test/fixtures/fanout-failure-2026-12-21.log"
msg_case "failure alert names the instance" "$REAL_FAIL" "did not update instance ASK_AI_consultant: "
msg_case "failure alert carries the commit error" "$REAL_FAIL" "ERROR: could not commit q-system sync"
msg_case "failure alert carries a failing test id" "$REAL_FAIL" "failing tests: pipeline/tests/test_whatsapp_alert.py::test_delivered_is_ok_and_the_argv_is_chiefs_enqueue"
msg_case "failure alert carries the verify line" "$REAL_FAIL" "verify.sh FAILED (1/5): pytest:q-consult (3 selected)"
msg_case "a failure with no reason in the log keeps see log" "" "propagation FAILED, see log"
# ONE ALERT PER INSTANCE, ITS OWN LINE (ASK-7491): the instance's alert is sent on
# its own with the fixed head, so its key in alert-to-linear.py is the same every
# day. The summary goes out only with news of its own (publish test case 17).
msg_case "the instance alert is its own line, head first" "$REAL_FAIL" \
  "lessons-daily fan-out: kipi-update.sh did not update instance ASK_AI_consultant: ERROR: could not commit q-system sync; "
summary_case() {
  local name="$1" stub_out="$2" want_summary="$3" branch="${4:-main}" tmp log
  tmp="$(build_fixture 0 "$PUBLISHED" 1)"
  # On main, as the job checkout is: a skeleton off main is its own line in the summary.
  git -C "$tmp/skel" symbolic-ref HEAD "refs/heads/$branch"
  cp "$SCRIPTS/fanout_failure_reason.py" "$tmp/skel/q-system/.q-system/scripts/"
  if [ -n "$stub_out" ]; then
    printf '#!/bin/bash\ncat "%s"\nexit 1\n' "$stub_out" > "$tmp/skel/kipi-update.sh"
  fi
  PATH="$tmp/bin:$PATH" \
    bash "$tmp/skel/q-system/.q-system/scripts/lessons-daily.sh" >/dev/null 2>&1
  log="$tmp/skel/q-system/output/lessons-daily.log"
  if [ "$want_summary" = sent ] && grep -q '^Fleet learning' "$tmp/notify.txt" 2>/dev/null; then
    echo "PASS  $name"; PASS=$((PASS + 1))
  elif [ "$want_summary" = both ] && grep -q '^Fleet learning.*, fleet fan-out failed for 1 instance(s), each sent on its own line' "$tmp/notify.txt" 2>/dev/null \
       && ! grep '^Fleet learning' "$tmp/notify.txt" | grep -q 'streak\|propagate FAILED' \
       && grep -q '^lessons-daily fan-out: ' "$tmp/notify.txt" 2>/dev/null; then
    echo "PASS  $name"; PASS=$((PASS + 1))
  else
    echo "FAIL  $name (want summary $want_summary; slacked lines: $(grep -c ' slacked: ' "$log"))"
    FAIL=$((FAIL + 1))
  fi
  rm -rf "$tmp"
}
# With lessons published the summary has news of its own, so both go out; its
# failure words carry no streak, which would make a second shape (PR 1429 review).
summary_case "a summary with news goes out beside the instance alert, without the streak" "$REAL_FAIL" both
summary_case "with no instance alert the summary is still sent" "" sent

echo "---"
echo "passed=$PASS failed=$FAIL"
[ "$FAIL" -eq 0 ] || exit 1
exit 0
