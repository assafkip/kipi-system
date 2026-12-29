---
id: ASK-3829-second-scope
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T18:47:42Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The text both prompts of the fleet worker share orders no refusal, because the second runner has a file for a missing capability only. 1. The shared text says name the owner and report the shared cause. 2. Step 7 (a) of the build prompt, which has the file for a wrong spec, takes both cases: the step's owner is outside the ticket's Files, or a second break shows another cause. Follow-up of the review minor on PR 1925. Built-check: searched 'sana-needs-scope' and 'codex-blocked-capability' on origin/main; found linear-worker.sh, where only the first runner's files carry a scope refusal; nothing new is built, two lines are worded again.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The text both prompts of the fleet worker share orders no refusal, because the second runner has a file for a missing capability only. 1. The shared text says name the owner and report the shared cause. 2. Step 7 (a) of the build prompt, which has the file for a wrong spec, takes both cases: the step's owner is outside the ticket's Files, or a second break shows another cause. Follow-up of the review minor on PR 1925. Built-check: searched 'sana-needs-scope' and 'codex-blocked-capability' on origin/main; found linear-worker.sh, where only the first runner's files carry a scope refusal; nothing new is built, two lines are worded again.
Readers: Kimi, Ergo, Codex and the Claude seat read the prompt linear-worker.sh hands them
Writers: linear-worker.sh builds both prompts, once per dispatch
Callers: none new
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the shared text says refuse again; the prompt test has to go red.
Live check: bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
