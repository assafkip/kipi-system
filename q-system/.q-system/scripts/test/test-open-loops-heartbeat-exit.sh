#!/bin/bash
# Pins the exit contract of open-loops-heartbeat.sh (ASK-184).
#
# Why this test exists: the heartbeat ended with an unconditional `exit 0`, so a
# sweep whose agent run failed still reported success to launchd. That made
# fleet-health-daily.py's `launchd-failing` detector structurally blind to this
# job -- its failures reached Slack and a freeform log, never Linear. The four
# bars for a Linear-tracked job require failures to reach Linear, so the exit
# code is the wire.
#
# Runs fully hermetically: a temp SKEL, a fake instance, a `claude` shim, and a
# stubbed slack-notify. It never touches the live fleet, the real log, or Slack.
set -uo pipefail

SCRIPTS="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SUT="${KIPI_HEARTBEAT_UNDER_TEST:-$SCRIPTS/open-loops-heartbeat.sh}"
# The heartbeat sources the worker's classifier (PR #421 round 16), so every
# fixture tree needs it beside the script. Resolved once, here: the fixture
# builders cd elsewhere, and a path relative to BASH_SOURCE breaks there.
ENV_LIB="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/env-failure-lib.sh"
AUDIT="$SCRIPTS/run-step-audit.py"
PASS=0
FAIL=0

# THE KEY DOOR'S STAND-IN (ASK-4311). The sweep now runs each agent through
# fleet-claude.sh, beside the script. The real one would ask the real Keychain
# from inside a test, so every fixture gets this instead: it records each use
# (who the run was billed as), then runs the shimmed `claude` on PATH.
door_stub() {  # door_stub <skel> <tmp>
  cat > "$1/q-system/.q-system/scripts/fleet-claude.sh" <<EOF
#!/bin/bash
echo "\${KIPI_AGENT:-unknown}" >> "$2/door-calls"
exec claude "\$@"
EOF
  chmod +x "$1/q-system/.q-system/scripts/fleet-claude.sh"
}

# build_fixture <claude-exit-code> -> echoes the temp root
build_fixture() {
  local claude_rc="$1"
  local tmp skel inst
  tmp="$(mktemp -d)"
  skel="$tmp/skel"
  inst="$tmp/inst"
  mkdir -p "$skel/q-system/output" "$skel/q-system/.q-system/scripts"
  mkdir -p "$inst/q-system/.q-system/scripts" "$tmp/bin"

  cp "$SUT" "$skel/q-system/.q-system/scripts/open-loops-heartbeat.sh"
  cp "$ENV_LIB" "$skel/q-system/.q-system/scripts/env-failure-lib.sh"
  cp "$AUDIT" "$skel/q-system/.q-system/scripts/run-step-audit.py"
  # Stub the ONE notification channel so a test can never reach the founder.
  printf '#!/bin/bash\nexit 0\n' > "$skel/q-system/.q-system/scripts/slack-notify.sh"

  # A fake instance that reports exactly one actionable loop, which is what
  # makes work_instance wake the (shimmed) agent instead of taking the cheap
  # 0-open-loops path.
  printf 'print("- [ ] fixture loop [needs you] -> do the thing")\n' \
    > "$inst/q-system/.q-system/scripts/open-loops.py"

  printf '{"instances":[{"name":"fake","path":"%s"}]}\n' "$inst" \
    > "$skel/instance-registry.json"

  printf '#!/bin/bash\necho "$*" > "%s/claude-args"\nexit %s\n' "$tmp" "$claude_rc" > "$tmp/bin/claude"
  chmod +x "$tmp/bin/claude"
  door_stub "$skel" "$tmp"

  printf '%s' "$tmp"
}

# run_case <name> <claude-exit-code> <expected-script-exit: zero|nonzero>
run_case() {
  local name="$1" claude_rc="$2" expect="$3"
  local tmp rc
  tmp="$(build_fixture "$claude_rc")"
  PATH="$tmp/bin:$PATH" KIPI_REPO="$tmp/skel" \
    bash "$tmp/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
  rc=$?

  local ok=0
  if [ "$expect" = "nonzero" ] && [ "$rc" -ne 0 ]; then ok=1; fi
  if [ "$expect" = "zero" ] && [ "$rc" -eq 0 ]; then ok=1; fi

  if [ "$ok" -eq 1 ]; then
    echo "PASS  $name (exit $rc, expected $expect)"
    PASS=$((PASS + 1))
  else
    echo "FAIL  $name (exit $rc, expected $expect)"
    echo "      run-log: $(cat "$tmp/skel/q-system/output/heartbeat-run-last.json" 2>/dev/null | tr -d '\n')"
    FAIL=$((FAIL + 1))
  fi
  rm -rf "$tmp"
}

echo "test-open-loops-heartbeat-exit"
# The bar-2 case: an instance whose agent run failed must NOT report success to
# launchd, or the launchd-failing detector never files the Linear issue.
run_case "failed agent run exits non-zero" 7 nonzero
# The guard against a fix that just always fails: a clean sweep stays exit 0.
run_case "clean sweep exits zero" 0 zero

# --- ASK-4311: every agent run goes through the fleet key door ---------------
TMPD="$(build_fixture 0)"
PATH="$TMPD/bin:$PATH" KIPI_REPO="$TMPD/skel" \
  bash "$TMPD/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
DOOR_CALLS="$(sort -u "$TMPD/door-calls" 2>/dev/null | tr '\n' ' ')"
if [ "$DOOR_CALLS" = "openloops-heartbeat " ]; then
  echo "PASS  the agent run goes through the fleet key door, billed as openloops-heartbeat"
  PASS=$((PASS + 1))
else
  echo "FAIL  the agent run did not go through the key door (door calls: ${DOOR_CALLS:-none})"
  FAIL=$((FAIL + 1))
fi
rm -rf "$TMPD"

# --- ASK-7964: the agent launch states its own permission mode ----------------
# The heartbeat's claude seat used to inherit permissions.defaultMode from each
# project's .claude/settings.json, so changing that file for the founder's own
# sessions also changed this unattended run. The launch itself must state the
# mode it has always had, and nothing wider.
TMPM="$(build_fixture 0)"
PATH="$TMPM/bin:$PATH" KIPI_REPO="$TMPM/skel" \
  bash "$TMPM/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
MODE_ARGS="$(cat "$TMPM/claude-args" 2>/dev/null)"
MODE_FLAGS="$(grep -o -- '--permission-mode[ =][^ ]*' <<<"$MODE_ARGS" | tr '\n' ' ')"
if [ "$MODE_FLAGS" = "--permission-mode acceptEdits " ]; then
  echo "PASS  the heartbeat launch states --permission-mode acceptEdits, and nothing wider"
  PASS=$((PASS + 1))
else
  echo "FAIL  the heartbeat launch permission mode is ${MODE_FLAGS:-unset}, want --permission-mode acceptEdits"
  FAIL=$((FAIL + 1))
fi
rm -rf "$TMPM"

# --- the job must be able to find the program it calls ------------------------
# The launchd PATH is not the shell's. A job that cannot find its program must
# report a FAILED run, never a quiet successful skip: a skip that exits 0 is
# indistinguishable from a night with no work, which is how a wrong path can
# process zero items for days.
run_without_claude() {
  local tmp rc
  tmp="$(build_fixture 0)"
  rm -f "$tmp/bin/claude"
  # The real launchd PATH from com.kipi.openloops-heartbeat.plist, minus the
  # home directory this fixture controls. No claude can be found on it.
  PATH="$tmp/bin:/usr/bin:/bin:/usr/sbin:/sbin" KIPI_REPO="$tmp/skel" \
    bash "$tmp/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
  rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "PASS  a missing claude CLI fails the sweep instead of skipping it (exit $rc)"
    PASS=$((PASS + 1))
  else
    echo "FAIL  a missing claude CLI reported a clean run with no work done"
    FAIL=$((FAIL + 1))
  fi
  rm -rf "$tmp"
}
run_without_claude

# --- ASK-869: one machine-wide condition is ONE alert, not one per instance ---
# Measured 2026-08-15: the account hit its weekly limit, every `claude -p` in the
# sweep died on it, and the heartbeat filed a ticket per instance -- 10, plus a
# step-audit ticket for the 10 "failed" steps, plus the job's own exit-1 ticket.
# Twelve tickets for one fact, and the sweep kept waking agents that could not
# run after the answer was already known.
#
# The fixture uses THREE instances and a claude shim that emits the real line from
# that log. Three is the minimum that can tell "one alert" from "one per instance"
# AND show that the sweep stopped early rather than merely deduping its output.
build_env_fixture() {
  local tmp skel
  tmp="$(mktemp -d)"
  skel="$tmp/skel"
  mkdir -p "$skel/q-system/output" "$skel/q-system/.q-system/scripts" "$tmp/bin"
  cp "$SUT"   "$skel/q-system/.q-system/scripts/open-loops-heartbeat.sh"
  cp "$ENV_LIB" "$skel/q-system/.q-system/scripts/env-failure-lib.sh"
  cp "$AUDIT" "$skel/q-system/.q-system/scripts/run-step-audit.py"

  # The notify stub COUNTS instead of exiting silently: the whole assertion is
  # how many times this channel was reached, so a stub that records nothing
  # could not fail. Still never reaches the founder.
  printf '#!/bin/bash\necho "$*" >> "%s/notifies"\nexit 0\n' "$tmp" \
    > "$skel/q-system/.q-system/scripts/slack-notify.sh"

  local names=(alpha bravo charlie) inst
  local reg='{"instances":['
  for n in "${names[@]}"; do
    inst="$tmp/$n"
    mkdir -p "$inst/q-system/.q-system/scripts"
    printf 'print("- [ ] fixture loop [needs you] -> do the thing")\n' \
      > "$inst/q-system/.q-system/scripts/open-loops.py"
    reg="$reg{\"name\":\"$n\",\"path\":\"$inst\"},"
  done
  printf '%s]}\n' "${reg%,}" > "$skel/instance-registry.json"

  # The exact string the live log carried, once per failing instance. Records
  # every invocation so the test can prove the later instances were never tried.
  # A variable, not a ${:-default}: bash matches quotes inside ${...} even within
  # double quotes, so the apostrophe in "You've" there is an unterminated string.
  local limit_default="You've hit your weekly limit · resets Aug 18 at 2pm (America/Los_Angeles)"
  printf '%s\n' "${HB_LIMIT_LINE:-$limit_default}" > "$tmp/limit-line"
  printf '%s' "${HB_CLAUDE_RC:-1}" > "$tmp/rc"
  cat > "$tmp/bin/claude" <<EOF
#!/bin/bash
echo "\$PWD" >> "$tmp/claude-calls"
cat "$tmp/limit-line"
exit "\$(cat "$tmp/rc")"
EOF
  chmod +x "$tmp/bin/claude"
  door_stub "$skel" "$tmp"
  printf '%s' "$tmp"
}

TMP="$(build_env_fixture)"
PATH="$TMP/bin:$PATH" KIPI_REPO="$TMP/skel" \
  bash "$TMP/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
ENV_RC=$?
N_NOTIFY="$(wc -l < "$TMP/notifies" 2>/dev/null | tr -d ' ')"
N_CALLS="$(wc -l < "$TMP/claude-calls" 2>/dev/null | tr -d ' ')"

if [ "${N_NOTIFY:-0}" = "1" ]; then
  echo "PASS  weekly-limit files ONE alert, not one per instance (notifies=$N_NOTIFY)"
  PASS=$((PASS + 1))
else
  echo "FAIL  weekly-limit filed $N_NOTIFY alert(s); one machine-wide condition is one alert"
  FAIL=$((FAIL + 1))
fi

# The sweep must STOP, not merely stay quiet. Continuing wakes agents that cannot
# run: every later instance shares the environment that just refused this one.
if [ "${N_CALLS:-0}" = "1" ]; then
  echo "PASS  sweep halts on the environmental failure (agent invoked $N_CALLS time)"
  PASS=$((PASS + 1))
else
  echo "FAIL  sweep kept waking agents after the environment refused: $N_CALLS invocation(s)"
  FAIL=$((FAIL + 1))
fi

# A REAL 529 IS AN OUTAGE HERE TOO (PR #421 round 16, minor). This file kept its
# own copy of the classifier, without the 529 marker the worker's lib learned
# from the 2026-08-18 log, so a real overload filed one ticket per instance and
# kept waking agents. The line is the captured one (limit-charges-2026-09-23.json).
R529="API Error: 529 Overloaded. This is a server-side issue, usually temporary — try again in a moment. If it persists, check https://status.claude.com."
TMP529="$(HB_LIMIT_LINE="$R529" build_env_fixture)"
PATH="$TMP529/bin:$PATH" KIPI_REPO="$TMP529/skel" \
  bash "$TMP529/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
N529_NOTIFY="$(wc -l < "$TMP529/notifies" 2>/dev/null | tr -d ' ')"
N529_CALLS="$(wc -l < "$TMP529/claude-calls" 2>/dev/null | tr -d ' ')"
if [ "${N529_NOTIFY:-0}" = "1" ] && [ "${N529_CALLS:-0}" = "1" ]; then
  echo "PASS  a real 529 halts the sweep with ONE alert (notifies=$N529_NOTIFY calls=$N529_CALLS)"
  PASS=$((PASS + 1))
else
  echo "FAIL  a real 529 did not halt as one outage: notifies=${N529_NOTIFY:-0} calls=${N529_CALLS:-0}, want 1 and 1"
  FAIL=$((FAIL + 1))
fi

# A REFUSED KEY DOOR (ASK-4311: no key, paused, credit spent) is one machine-wide
# fact: the sweep halts with ONE alert, exits 0, and never falls back to the plan.
# Without door_refused() the refusal line matches no env-lib marker, so it filed
# one failure per instance and woke every agent (calls=3).
TMPR="$(HB_CLAUDE_RC=4 HB_LIMIT_LINE="fleet_api_key: no key for slot 1; refusing to fall back to the plan login" build_env_fixture)"
PATH="$TMPR/bin:$PATH" KIPI_REPO="$TMPR/skel" \
  bash "$TMPR/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
R_RC=$?
R_NOTIFY="$(wc -l < "$TMPR/notifies" 2>/dev/null | tr -d ' ')"
R_CALLS="$(wc -l < "$TMPR/claude-calls" 2>/dev/null | tr -d ' ')"
if [ "${R_NOTIFY:-0}" = "1" ] && [ "${R_CALLS:-0}" = "1" ] && [ "$R_RC" -eq 0 ]; then
  echo "PASS  a refused key door halts the sweep with ONE alert (notifies=$R_NOTIFY calls=$R_CALLS exit=$R_RC)"
  PASS=$((PASS + 1))
else
  echo "FAIL  a refused key door was not one halt: notifies=${R_NOTIFY:-0} calls=${R_CALLS:-0} exit=$R_RC, want 1, 1, 0"
  FAIL=$((FAIL + 1))
fi
rm -rf "$TMPR"

# ONLY THE MARKER LEAVES THE MAC (ASK-3981, guarded by ASK-3989). A run killed at
# its timeout exits non-zero with whatever the agent printed, so the tail of a
# limit-shaped line is not proof of the CLI. The page carries the marker; the
# sweep's own log keeps the whole line.
TMPX="$(HB_LIMIT_LINE="You have hit your weekly limit - resets 6am. TOKEN=XYZ123 copied out of the issue body" build_env_fixture)"
PATH="$TMPX/bin:$PATH" KIPI_REPO="$TMPX/skel" \
  bash "$TMPX/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
NOTX="$(cat "$TMPX/notifies" 2>/dev/null)"
if grep -qi 'weekly limit' <<<"$NOTX" && ! grep -q 'XYZ123' <<<"$NOTX"; then
  echo "PASS  a failed exit pages the marker only, never the line's tail"
  PASS=$((PASS + 1))
else
  echo "FAIL  the page carried the line's tail or no marker: ${NOTX:-<empty>}"
  FAIL=$((FAIL + 1))
fi
# The sweep's OWN halt line, not the agent output it tees into the same log: the
# tee alone would pass this with that line deleted (PR #646 round 1).
if grep -q 'environmental failure (.*XYZ123.*) -- halting the sweep' "$TMPX/skel/q-system/output/open-loops-heartbeat.log" 2>/dev/null; then
  echo "PASS  ...and the sweep's own log keeps the whole line"
  PASS=$((PASS + 1))
else
  echo "FAIL  the sweep's own log lost the whole line"
  FAIL=$((FAIL + 1))
fi

# THIS ASSERTION WAS INVERTED ON PURPOSE (PR #198 review, major). It previously
# demanded a non-zero exit here, on the reading that ASK-184 requires any failed
# sweep to reach launchd. Measured consequence: the non-zero exit trips the
# launchd-failing detector under a DIFFERENT dedupe key, so the halt filed its
# own informative alert AND a generic "job failing" one -- two permanent tickets
# for the condition this whole change exists to reduce to one. Yesterday's pile
# carried exactly that pair.
#
# ASK-184 guards against a SILENT failure: a dead agent run reaches nobody unless
# the exit code carries it. An environmental halt is not silent; it files a named
# alert. The contract keeps its purpose, and the per-instance failure case it was
# written about still exits non-zero -- pinned by the first two cases above, which
# is what stops this inversion from quietly disarming the whole contract.
if [ "$ENV_RC" -eq 0 ]; then
  echo "PASS  environmental halt does not also trip launchd-failing (exit $ENV_RC, one ticket not two)"
  PASS=$((PASS + 1))
else
  echo "FAIL  environmental halt exited $ENV_RC, which files a second generic ticket beside its own alert"
  FAIL=$((FAIL + 1))
fi

# The unreached instances must not be recorded as `failed`: nobody attempted them.
# Logging them as failures is what produced the step-audit ticket on top of the ten.
#
# NAMED instances, not a bare grep for the word "skipped". The first cut of this
# assertion searched the whole run-log for that substring and PASSED against the
# unfixed script, because instances legitimately skip for other reasons. An
# assertion that cannot fail is not an assertion -- the exact trap this suite is
# meant to catch. bravo and charlie are the two the halt must leave untried, and
# their status is read from their own rows.
UNREACHED_OK=1
for n in bravo charlie; do
  st="$(python3 - "$TMP/skel/q-system/output/heartbeat-run-last.json" "$n" <<'PY' 2>/dev/null || echo missing
import json, sys
try:
    d = json.load(open(sys.argv[1]))
except Exception:
    print("missing"); raise SystemExit(0)
steps = d.get("steps", d) if isinstance(d, dict) else d
row = next((s for s in steps if isinstance(s, dict) and s.get("id") == sys.argv[2]), None)
print(row.get("status") if row else "missing")
PY
)"
  [ "$st" = "skipped" ] || { UNREACHED_OK=0; echo "      $n status=$st (want skipped)"; }
done
if [ "$UNREACHED_OK" = "1" ]; then
  echo "PASS  unreached instances are recorded as skipped, not failed"
  PASS=$((PASS + 1))
else
  echo "FAIL  an instance the halt never attempted is not recorded as skipped"
  FAIL=$((FAIL + 1))
fi
rm -rf "$TMP"

# THE GUARD ON THE GUARD. An ordinary per-instance failure must STILL alert per
# instance and must NOT halt the sweep. Without this case, a classifier that
# matched too broadly would turn every routine failure into a fleet-wide halt and
# a single vague ticket -- strictly worse than the noise being removed, and
# invisible to every assertion above, all of which only exercise the limit path.
TMP2="$(build_env_fixture)"
# Same fixture, ordinary failure: no limit line, just a non-zero exit.
printf '#!/bin/bash\necho "$PWD" >> "%s/claude-calls"\necho "TypeError: something broke"\nexit 7\n' \
  "$TMP2" > "$TMP2/bin/claude"
chmod +x "$TMP2/bin/claude"
PATH="$TMP2/bin:$PATH" KIPI_REPO="$TMP2/skel" \
  bash "$TMP2/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
ORD_NOTIFY="$(wc -l < "$TMP2/notifies" 2>/dev/null | tr -d ' ')"
ORD_CALLS="$(wc -l < "$TMP2/claude-calls" 2>/dev/null | tr -d ' ')"
# 3 instances tried, 3 per-instance alerts (+1 step-audit alert for the 3 failed
# steps, which is the pre-existing behaviour this change does not touch).
if [ "${ORD_CALLS:-0}" = "3" ] && [ "${ORD_NOTIFY:-0}" -ge 3 ]; then
  echo "PASS  an ordinary failure still alerts per instance and does not halt (calls=$ORD_CALLS notifies=$ORD_NOTIFY)"
  PASS=$((PASS + 1))
else
  echo "FAIL  ordinary failure path changed: calls=$ORD_CALLS (want 3), notifies=$ORD_NOTIFY (want >=3)"
  FAIL=$((FAIL + 1))
fi
rm -rf "$TMP2"

# AGENT PROSE IS NOT THE RUNNER SPEAKING (PR #198 review, minor).
# An agent working on THIS issue writes the marker into its own transcript. If the
# classifier matches anywhere in the output, that agent plus a non-zero exit halts
# the whole fleet and blames a dead runner. A false halt is worse than the noise
# being removed: it stops work that could have run, and it lies about why.
# Same shape as ASK-747 -- mentioning a marker is not raising it.
TMP3="$(build_env_fixture)"
cat > "$TMP3/bin/claude" <<EOF
#!/bin/bash
echo "\$PWD" >> "$TMP3/claude-calls"
echo "I reviewed ASK-869. The log line was: You've hit your weekly limit - resets Aug 18."
echo "  quoted indented: You've hit your weekly limit"
echo "And here it is in a fenced block, at column 0 where the anchor alone matched:"
# Backticks ESCAPED: this heredoc is unquoted (it interpolates \$TMP3), so a bare
# backtick opens a command substitution and the fenced lines never reach the
# fixture -- which made this very case pass vacuously on the first run.
echo "\`\`\`"
echo "You've hit your weekly limit - resets Aug 18 at 2pm"
echo "\`\`\`"
echo "TypeError: unrelated crash"
exit 7
EOF
chmod +x "$TMP3/bin/claude"
PATH="$TMP3/bin:$PATH" KIPI_REPO="$TMP3/skel" \
  bash "$TMP3/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
PROSE_CALLS="$(wc -l < "$TMP3/claude-calls" 2>/dev/null | tr -d ' ')"
if [ "${PROSE_CALLS:-0}" = "3" ]; then
  echo "PASS  agent prose quoting the marker does not halt the fleet (calls=$PROSE_CALLS)"
  PASS=$((PASS + 1))
else
  echo "FAIL  agent prose halted the sweep: only $PROSE_CALLS instance(s) attempted, want 3"
  FAIL=$((FAIL + 1))
fi
rm -rf "$TMP3"

# THE HALT'S EXIT 0 IS EARNED, NOT ASSUMED (PR #198 review round 3, major).
# The halt exits 0 on the grounds that it is not silent -- it files a named alert
# instead. If that filing FAILS and the failure is swallowed, the run is silent
# AND reports success: no Linear ticket and no launchd signal, which is strictly
# worse than the two-ticket problem exit-0 was introduced to fix. So a notify that
# cannot file must push the run back to a non-zero exit.
TMP4="$(build_env_fixture)"
printf '#!/bin/bash\nexit 1\n' > "$TMP4/skel/q-system/.q-system/scripts/slack-notify.sh"
PATH="$TMP4/bin:$PATH" KIPI_REPO="$TMP4/skel" \
  bash "$TMP4/skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
FAILED_ALERT_RC=$?
if [ "$FAILED_ALERT_RC" -ne 0 ]; then
  echo "PASS  a halt whose alert could not file exits non-zero, so it is never silent (exit $FAILED_ALERT_RC)"
  PASS=$((PASS + 1))
else
  echo "FAIL  the alert failed to file AND the run reported success: no ticket, no launchd signal, nobody told"
  FAIL=$((FAIL + 1))
fi
rm -rf "$TMP4"

# THE PRIVATE COPY OF AN AGENT RUN DOES NOT OUTLIVE THE RUN (PR #198 review
# round 4, minor). work_instance captures each agent's output to a temp file so
# the environmental classifier reads THIS run rather than a shared log. The
# cleanup lived inside the FAILURE branch only, so every SUCCESSFUL agent run
# left that file behind -- one per agent-waking instance, twice a day. The file
# is the agent's verbatim output, so this is disclosure, not untidiness.
#
# THE ASSERTION IS ABOUT CONTENT, NOT ABOUT A COUNT. Counting files in the system
# temp dir is a shared-resource race with every other process on the machine.
# Instead the shimmed agent emits a marker unique to this run, and the check is:
# does any file created during the sweep still carry it. That is the disclosure
# claim itself, and only the file actually being gone satisfies it.
#
# Note for anyone porting this: bare `mktemp` IGNORES $TMPDIR on macOS (measured
# -- it uses the per-user /var/folders dir), so a fixture that sets TMPDIR and
# counts files there reports a clean run against a leaking script. That was the
# first cut of this case and it passed against the unfixed code.
leak_case() {  # leak_case <script-path> <case-name> <expect: clean|leaks>
  local sut="$1" case_name="$2" expect="$3"
  local tmp skel inst marker systmp found
  tmp="$(mktemp -d)"
  skel="$tmp/skel"; inst="$tmp/inst"
  mkdir -p "$skel/q-system/output" "$skel/q-system/.q-system/scripts" \
           "$inst/q-system/.q-system/scripts" "$tmp/bin"
  cp "$sut"   "$skel/q-system/.q-system/scripts/open-loops-heartbeat.sh"
  cp "$ENV_LIB" "$skel/q-system/.q-system/scripts/env-failure-lib.sh"
  cp "$AUDIT" "$skel/q-system/.q-system/scripts/run-step-audit.py"
  printf '#!/bin/bash\nexit 0\n' > "$skel/q-system/.q-system/scripts/slack-notify.sh"
  printf 'print("- [ ] fixture loop [needs you] -> do the thing")\n' \
    > "$inst/q-system/.q-system/scripts/open-loops.py"
  printf '{"instances":[{"name":"fake","path":"%s"}]}\n' "$inst" \
    > "$skel/instance-registry.json"

  # Unique per invocation so two cases in one run cannot read each other's file.
  marker="HEARTBEAT-PRIVATE-AGENT-OUTPUT-$$-${case_name}-$(date +%s%N 2>/dev/null || date +%s)"
  # SUCCEEDS (exit 0). The leak was on the success path; a failing agent shim
  # would take the branch that always cleaned up and this case would pass
  # against the unfixed script.
  printf '#!/bin/bash\necho "%s"\nexit 0\n' "$marker" > "$tmp/bin/claude"
  chmod +x "$tmp/bin/claude"
  door_stub "$skel" "$tmp"

  systmp="$(dirname "$(mktemp -u)")"
  ls -A "$systmp" 2>/dev/null | sort > "$tmp/before.txt"
  PATH="$tmp/bin:$PATH" KIPI_REPO="$skel" \
    bash "$skel/q-system/.q-system/scripts/open-loops-heartbeat.sh" >/dev/null 2>&1
  ls -A "$systmp" 2>/dev/null | sort > "$tmp/after.txt"

  found=""
  while IFS= read -r n; do
    [ -f "$systmp/$n" ] || continue
    if grep -q "$marker" "$systmp/$n" 2>/dev/null; then
      found="$systmp/$n"
      rm -f "$systmp/$n" 2>/dev/null || true   # the test does not leak either
    fi
  done < <(comm -13 "$tmp/before.txt" "$tmp/after.txt")

  if [ "$expect" = "clean" ] && [ -z "$found" ]; then
    echo "PASS  $case_name"; PASS=$((PASS + 1))
  elif [ "$expect" = "leaks" ] && [ -n "$found" ]; then
    echo "PASS  $case_name (detector fired on $found)"; PASS=$((PASS + 1))
  elif [ "$expect" = "clean" ]; then
    echo "FAIL  $case_name: a successful sweep left the agent's output at $found"
    FAIL=$((FAIL + 1))
  else
    echo "FAIL  $case_name: the leak detector found nothing against a script with"
    echo "      the cleanup deleted, so it cannot fail and proves nothing"
    FAIL=$((FAIL + 1))
  fi
  rm -rf "$tmp"
}

leak_case "$SUT" "a successful agent run leaves no copy of its output behind" clean

# THE CONTROL, BUILT FROM THE REAL SCRIPT. A leak check that has never seen a
# leak is decoration. This mutates the shipped file -- deleting the one cleanup
# call and its EXIT-trap backstop -- and requires the detector to FIRE. If a
# future refactor renames those lines, the substitutions match nothing, and the
# guard below fails the suite rather than letting the control pass vacuously
# against an unmutated copy.
MUT="$(mktemp -d)/open-loops-heartbeat-nocleanup.sh"
sed -e 's/^  _drop_agent_tmp$/  : # cleanup deleted by the leak-detector control/' \
    -e 's/^trap _drop_agent_tmp EXIT$/: # trap deleted by the leak-detector control/' \
    "$SUT" > "$MUT"
if [ "$(grep -c 'deleted by the leak-detector control' "$MUT")" = "2" ]; then
  leak_case "$MUT" "the leak detector goes red when the cleanup is removed" leaks
else
  echo "FAIL  the leak-detector control did not apply: expected 2 substitutions,"
  echo "      got $(grep -c 'deleted by the leak-detector control' "$MUT"). The"
  echo "      cleanup lines were renamed, so the control tested unmutated code."
  FAIL=$((FAIL + 1))
fi
rm -rf "$(dirname "$MUT")"

LESSON="$SCRIPTS/../../lessons/a-scheduled-job-must-find-the-program-it-calls.md"
if [ -f "$LESSON" ] && grep -q "^held_by: q-system/.q-system/scripts/test/test-open-loops-heartbeat-exit.sh$" "$LESSON"; then
  echo "PASS  the lesson names this test as its holder"
  PASS=$((PASS + 1))
else
  echo "FAIL  the lesson does not name this test as its holder"
  FAIL=$((FAIL + 1))
fi

echo "---"
echo "passed=$PASS failed=$FAIL"
[ "$FAIL" -eq 0 ] || exit 1
exit 0
