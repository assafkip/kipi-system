---
id: ASK-3829-other-unblock
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - kipi-update-voiceloop-migrate.py
  - q-system/.q-system/scripts/test_voiceloop_migrate.py
  - plugins/kipi-core/voiceloop/prompt_render.py
  - plugins/kipi-core/voiceloop/tests/test_opencode_failure.py
  - plugins/kipi-core/.claude-plugin/plugin.json
  - q-system/.q-system/capability/expected_tests/plugins__kipi-core__voiceloop__tests__test_opencode_failure.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_voiceloop_migrate.py
  - python3 -m pytest -q plugins/kipi-core/voiceloop/tests/test_opencode_failure.py
required_reviews: []
work_order: stated
new_files:
  - plugins/kipi-core/voiceloop/tests/test_opencode_failure.py
  - q-system/.q-system/capability/expected_tests/plugins__kipi-core__voiceloop__tests__test_opencode_failure.py.json
run_step: "after the merge, a dry run of kipi-update.sh for the two projects gets past the refusal"
serves: "the fix merges and a PASS receipt for each line above lands after that merge (build/checks/LIVE.py); com.chief.livegate then closes this ticket."
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-31T00:45:20Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The fleet sync reaches the two projects it refuses: a failed OpenCode run is one refused, metered call and never a second Claude call (the fix one project already merged, so its engine is level with kipi-system again), and only a registry that git tracks makes a repository the skeleton.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The fleet sync reaches the two projects it refuses: a failed OpenCode run is one refused, metered call and never a second Claude call (the fix one project already merged, so its engine is level with kipi-system again), and only a registry that git tracks makes a repository the skeleton.
Readers: searched instance ahead, voiceloop, that is the skeleton, then opencode, returncode, refused; found the refusal in kipi-update.sh (instance_ahead_preflight), its text in kipi-update-voiceloop-migrate.py, and the merged fix in one project; missing: that fix in kipi-system, and a check that the registry belongs to the repository
Writers: none new
Callers: kipi-update.sh for each project, daily through lessons-daily.sh; every caller of voiceloop prompt_render
Copies: ~/.local/state/kipi/jobs/com.kipi.lessons-daily/kipi-system, moved by its own job
Deliberate break: the tracked question answers yes for a file git does not track: the new test has to go red; and prompt_render.py as on main: test_opencode_failure.py has to go red
Live check: after the merge, a dry run of kipi-update.sh for the two projects gets past the refusal

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
