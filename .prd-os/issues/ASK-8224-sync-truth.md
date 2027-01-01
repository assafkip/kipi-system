---
id: ASK-8224-sync-truth
title: [kipi-system] Fleet learning (2026-12-28): 0 new lesson(s), propagate FAILED (streak 6, 13 escalations in 30d)...
status: in-progress
priority: p1
parent_prd: linear:ASK-8224
allowed_files:
  - kipi-update.sh
  - q-system/.q-system/scripts/lessons-daily.sh
  - q-system/.q-system/scripts/fanout_failure_reason.py
  - q-system/.q-system/scripts/capability-gate.py
  - q-system/.q-system/scripts/capability_manifest.py
  - q-system/.q-system/scripts/test_capability_gate.py
  - q-system/.q-system/scripts/test/test-lessons-daily-exit.sh
  - q-system/.q-system/scripts/test/test-kipi-update-sweep-history.sh
  - q-system/.q-system/scripts/test/test-updater-arms-new-jobs.py
  - q-system/.q-system/scripts/test/fixtures/fanout-gate-red-2026-12-31.log
  - q-system/.q-system/tests/test_every_test_is_selectable.py
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-lessons-daily-exit.sh
  - bash q-system/.q-system/scripts/test/test-kipi-update-sweep-history.sh
  - python3 q-system/.q-system/scripts/test_capability_gate.py
  - python3 -m pytest -q q-system/.q-system/tests/test_every_test_is_selectable.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/test/fixtures/fanout-gate-red-2026-12-31.log
run_step: "the merged list check, run on the real brag folder, says mode=instance and GREEN; the merged message script, fed the real log of the 2026-12-31 8 AM run, names the red check and never says failed"
serves: "The run no longer reports `propagate FAILED`, so the streak stops incrementing."
still_open: "ASK_AI_consultant's own list: 22 tests of its own are not declared there; its own pull request adds them"
---
<!-- generated-by: prd_split.py prd=linear:ASK-8224 finding=linear-dor at=2027-01-01T00:16:17Z -->

# [kipi-system] Fleet learning (2026-12-28): 0 new lesson(s), propagate FAILED (streak 6, 13 escalations in 30d)...

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-8224`

## Acceptance

A sync that updated every project is not told as failed because a project's own list check is red: it ends with its own code 4, and the daily message says propagated and names the red check with its count and first finding. A project that only holds an ignored copy of the project list is no longer taken for kipi-system, so brag's list check is green.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A sync that updated every project is not told as failed because a project's own list check is red: it ends with its own code 4, and the daily message says propagated and names the red check with its count and first finding. A project that only holds an ignored copy of the project list is no longer taken for kipi-system, so brag's list check is green.
Readers: searched GATE_FAIL, RUN_OUTCOME, outcome, gate_failed; found lessons-daily.sh (exit code) and fleet_sweep_current.py (takes only outcome 0 with gate_failed empty, so a red check is asked again the same day); missing: a code that says updated and red, searched instance-registry.json with is_file, exists, lexists; found detect_mode and undeclared_tests (repaired here) and the repaired twin in kipi-update-voiceloop-migrate.py; the others (enforced-claim-lint.py, instance-automation-guard.py, notes-publish.py, apply_claude_changes.py, prepush-capability-gate.sh) feed no result of the sync and stay
Writers: kipi-update.sh is the one writer of the sweep history row and its outcome, lessons-daily.sh sends the one daily message through slack-notify.sh, which files it for Sana
Callers: lessons-daily.sh fan_out at 8 AM PT calls kipi-update.sh, kipi-update.sh runs capability-gate.py --check-only in each project after its sync
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job; each project gets capability-gate.py with the daily sync
Deliberate break: outcome 1 for a red check turns test-kipi-update-sweep-history.sh red; the file alone as the sign of the skeleton turns test_capability_gate.py red
Live check: the merged list check, run on the real brag folder, says mode=instance and GREEN; the merged message script, fed the real log of the 2026-12-31 8 AM run, names the red check and never says failed

## Deliverables

<!-- Check each box when it ships. -->
- [ ] [kipi-system] Fleet learning (2026-12-28): 0 new lesson(s), propagate FAILED (streak 6, 13 escalations in 30d)...
