#!/usr/bin/env bash
# ASK-7565: a lefthook linear-identity founder-fallback refusal is the machine's,
# not the ticket's. The positive fixture is the 2026-12-20 worker-log block.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(cd "$HERE/.." && pwd)"
FIX="$HERE/fixtures/no-pr-reason"
PASS=0; FAIL=0
ok()  { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad() { FAIL=$((FAIL+1)); printf '  FAIL %s\n     %s\n' "$1" "${2:-}"; }

# shellcheck source=../env-failure-lib.sh
. "$SCRIPTS/env-failure-lib.sh"
# shellcheck source=../no-pr-reason-lib.sh
. "$SCRIPTS/no-pr-reason-lib.sh"

REAL="$(cat "$FIX/lefthook-linear-identity-2026-12-20.out")"
if is_environmental_commit_refusal "$REAL"; then
  ok "the real 2026-12-20 linear-identity refusal is environmental"
else
  bad "the real 2026-12-20 linear-identity refusal is environmental" \
      "is_environmental_commit_refusal said no to the worker-log text"
fi
[ "$(refusing_checks "$REAL")" = "linear-identity" ] \
  && ok "the real block's refusing check is linear-identity" \
  || bad "the real block's refusing check is linear-identity" \
          "refusing_checks gave '$(refusing_checks "$REAL")'"

VERIFY_ONLY="$(sed '/linear-identity: Linear writes would be recorded as the founder/d' "$FIX/lefthook-refusal.out")"
if is_environmental_commit_refusal "$VERIFY_ONLY"; then
  bad "a verify/pytest refusal stays per-issue" \
      "a refusal with no founder-fallback line read as the machine's"
else
  ok "a verify/pytest refusal stays per-issue"
fi
[ "$(commit_refused_why "$VERIFY_ONLY")" = "commit refused by pytest" ] \
  && ok "the verify/pytest refusal still routes as a per-issue check" \
  || bad "the verify/pytest refusal still routes as a per-issue check" \
          "commit_refused_why gave '$(commit_refused_why "$VERIFY_ONLY")'"
[ -z "$(commit_refusal_env_marker "$VERIFY_ONLY")" ] \
  && ok "the verify/pytest refusal has no environmental marker" \
  || bad "the verify/pytest refusal has no environmental marker" \
          "marker='$(commit_refusal_env_marker "$VERIFY_ONLY")'"
[ -z "$(commit_refusal_env_reason "$VERIFY_ONLY")" ] \
  && ok "the verify/pytest refusal has no environmental reason" \
  || bad "the verify/pytest refusal has no environmental reason" \
          "reason='$(commit_refusal_env_reason "$VERIFY_ONLY")'"

PROSE="$(printf '%s\n' 'Fixed the Linear identity fallback in automation/check_linear_identity.py. The old output was:' \
  'Linear writes would be recorded as the founder, not Sana. Run: python3 automation/check_linear_identity.py (0.08 seconds)' \
  'Tests: 4 passed.')"
if is_runner_commit_refusal "$PROSE"; then
  bad "a runner report quoting the line stays per-issue" \
      "a quote without lefthook's structure halted the fleet"
else
  ok "a runner report quoting the line stays per-issue"
fi
if is_runner_commit_refusal "$REAL"; then
  ok "the same line inside the real lefthook output is environmental"
else
  bad "the same line inside the real lefthook output is environmental" \
      "the runner-transcript check lost the real refusal"
fi
if is_runner_commit_refusal "$(printf '%s\n' '🥊 linear-identity: Linear writes would be recorded as the founder, not Sana. Run: python3 automation/check_linear_identity.py (0.08 seconds)')"; then
  ok "a runner that printed only the refusal line is environmental"
else
  bad "a runner that printed only the refusal line is environmental" \
      "a bare lefthook summary line was not recognized"
fi

CONTINUED='🥊 linear-identity: Linear writes would be recorded as the founder, not Sana. Run: python3 automation/check_linear_identity.py (0.08 seconds) and then the agent kept talking.'
if is_environmental_commit_refusal "$CONTINUED"; then
  bad "the fallback line is whole-line anchored" \
      "a sentence continuing past the marker read as the machine's"
else
  ok "the fallback line is whole-line anchored"
fi

MARK="$(commit_refusal_env_marker "$REAL")"
[ "$MARK" = "linear-identity: Linear writes would be recorded as the founder, not Sana" ] \
  && ok "the filed marker is the closed phrase, without timing" \
  || bad "the filed marker is the closed phrase, without timing" "marker='$MARK'"

grep -q 'is_environmental_commit_refusal "\$COMMIT_REFUSED_OUT"' "$SCRIPTS/linear-worker.sh" \
  && ok "wiring: the worker classifies its own commit refusal" \
  || bad "wiring: the worker classifies its own commit refusal" \
          "linear-worker.sh never tests COMMIT_REFUSED_OUT"
grep -q 'is_runner_commit_refusal "\$AGENT_OUT"' "$SCRIPTS/linear-worker.sh" \
  && ok "wiring: the worker classifies a runner's commit refusal" \
  || bad "wiring: the worker classifies a runner's commit refusal" \
          "linear-worker.sh never tests AGENT_OUT"
grep -A6 'elif \[ -n "\$RUN_WIP" \]; then' "$SCRIPTS/linear-worker.sh" \
  | grep -q 'elif \[ -n "\$COMMIT_ENV_SRC" \]; then' \
  && ok "wiring: the no-PR charge site holds a non-empty commit-refusal source" \
  || bad "wiring: the no-PR charge site holds a non-empty commit-refusal source" \
          "the no-PR charge site no longer tests COMMIT_ENV_SRC"

echo "PASS $PASS  FAIL $FAIL"
[ "$FAIL" -eq 0 ]