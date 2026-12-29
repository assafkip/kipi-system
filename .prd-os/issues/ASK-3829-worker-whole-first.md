---
id: ASK-3829-worker-whole-first
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
  - q-system/.q-system/tests/test_small_change_rule.py
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_small_change_rule.py
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T18:20:56Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

Every runner of the fleet worker gets the lessons of RULE-2026-12-29-WHOLE-FIRST in its build prompt. 1. linear-worker.sh holds them once, fitted to one ticket: who owns the step already, two searches on main, extend the owner, name what is replaced, the hardest real case first, the second break of one kind means report the cause, and where the builder writes what it searched. 2. The build prompt and the second runner's prompt both take that one text; the two copies of the same-fault line are gone. 3. Lines that said the same twice are dropped, so the prompt stays small. Built-check: searched 'engineering lessons', 'look for the same fault everywhere', 'whole_first' and 'already built' on origin/main; found linear-worker.sh (two prompts, no search for existing code), sana-startup.json (the long text for a sana subagent, not read by the worker) and ticket_step0.py (its answer goes to the log and the ticket, never into the prompt); missing: the lessons in the worker's prompts.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Every runner of the fleet worker gets the lessons of RULE-2026-12-29-WHOLE-FIRST in its build prompt. 1. linear-worker.sh holds them once, fitted to one ticket: who owns the step already, two searches on main, extend the owner, name what is replaced, the hardest real case first, the second break of one kind means report the cause, and where the builder writes what it searched. 2. The build prompt and the second runner's prompt both take that one text; the two copies of the same-fault line are gone. 3. Lines that said the same twice are dropped, so the prompt stays small. Built-check: searched 'engineering lessons', 'look for the same fault everywhere', 'whole_first' and 'already built' on origin/main; found linear-worker.sh (two prompts, no search for existing code), sana-startup.json (the long text for a sana subagent, not read by the worker) and ticket_step0.py (its answer goes to the log and the ticket, never into the prompt); missing: the lessons in the worker's prompts.
Readers: Kimi, Ergo, Codex and the Claude seat read the prompt linear-worker.sh hands them, test_small_change_rule.py and test-worker-rework-prompt.sh read the prompt text out of linear-worker.sh
Writers: linear-worker.sh builds both prompts, once per dispatch
Callers: none new: the scheduled dispatch runs linear-worker.sh as before
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the second runner's prompt no longer takes the shared text; both tests have to go red.
Live check: bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
