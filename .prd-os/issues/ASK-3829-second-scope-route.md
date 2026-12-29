---
id: ASK-3829-second-scope-route
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-worker-refusal.sh
  - q-system/.q-system/scripts/test/test-worker-env-halt-bounds.sh
  - q-system/.q-system/scripts/test/env-halt-bounds/repro-second-runner-chain.sh
  - q-system/.q-system/terminal-states.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-refusal.sh
  - bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
  - bash q-system/.q-system/scripts/test/test-terminal-states.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-worker-refusal.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T18:59:18Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A scope refusal of the second runner reaches the ticket drafter. 1. After the second runner, linear-worker.sh reads .sana-needs-scope the way it does after the first one: label needs-scope, the reason in the note, never the note that calls the spec sound. 2. A second runner that ends with an error code and that file has answered; it is not counted as down. 3. Its prompt names the file, and step 7 (a) of the build prompt names the two new cases: the step's owner is outside the ticket's Files, or a second break shows another cause. Cause behind the review minors on PR 1925 and 1926. Built-check: searched 'sana-needs-scope' and 'codex-blocked-capability' on origin/main; found the reader of the first runner's files in linear-worker.sh, and extended it; exec_ticket_gate.py orders the same file for a ticket with parts and is served by the same reader.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A scope refusal of the second runner reaches the ticket drafter. 1. After the second runner, linear-worker.sh reads .sana-needs-scope the way it does after the first one: label needs-scope, the reason in the note, never the note that calls the spec sound. 2. A second runner that ends with an error code and that file has answered; it is not counted as down. 3. Its prompt names the file, and step 7 (a) of the build prompt names the two new cases: the step's owner is outside the ticket's Files, or a second break shows another cause. Cause behind the review minors on PR 1925 and 1926. Built-check: searched 'sana-needs-scope' and 'codex-blocked-capability' on origin/main; found the reader of the first runner's files in linear-worker.sh, and extended it; exec_ticket_gate.py orders the same file for a ticket with parts and is served by the same reader.
Readers: linear-dor-drafter.py takes tickets with the label needs-scope, the second runner reads CODEX_PROMPT
Writers: linear-worker.sh sets the label and writes the note, as it does for the first runner
Callers: none new
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the worker no longer reads the file after the second runner; the refusal test has to go red.
Live check: bash q-system/.q-system/scripts/test/test-worker-refusal.sh

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-29T19:29:35Z
Reason: second reader of PR 1927: the registry of end states counts this exit, and rung 2 is held by the chain test

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test-worker-refusal.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-worker-refusal.sh', 'bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-worker-refusal.sh

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test-worker-refusal.sh', 'q-system/.q-system/scripts/test/test-worker-env-halt-bounds.sh', 'q-system/.q-system/scripts/test/env-halt-bounds/repro-second-runner-chain.sh', 'q-system/.q-system/terminal-states.json']
- required_checks: ['bash q-system/.q-system/scripts/test/test-worker-refusal.sh', 'bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh', 'bash q-system/.q-system/scripts/test/test-terminal-states.sh']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-worker-refusal.sh
