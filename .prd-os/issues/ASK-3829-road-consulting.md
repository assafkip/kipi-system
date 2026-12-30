---
id: ASK-3829-road-consulting
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/test/test-worker-road.sh
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-road.sh
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
required_reviews: []
work_order: stated
run_step: "after the merge, road_mode ASK_AI_consultant in the jobs' copy with nothing set answers on"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T20:14:19Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

Without KIPI_ROAD the worker and converge.sh treat consulting (repository ASK_AI_consultant) as on the road, like kipi-system: the order goes into the pull request and the run closes it. off, on and report still count when set by hand. Chief and every other repository stay off. Builder: Sana, by hand, one line of worker code.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Without KIPI_ROAD the worker and converge.sh treat consulting (repository ASK_AI_consultant) as on the road, like kipi-system: the order goes into the pull request and the run closes it. off, on and report still count when set by hand. Chief and every other repository stay off. Builder: Sana, by hand, one line of worker code.
Readers: searched road_mode and KIPI_ROAD, then ORDER_PROJECT and the one repository on the road; found road_mode asked at six places in linear-worker.sh and one in converge.sh, no job that sets KIPI_ROAD, and linear-dor-drafter.py, which checks drafts against the order maker for kipi-system only; missing: consulting is off, so with kipi/road required there no worker pull request brings an order
Writers: KIPI_ROAD is set by hand only
Callers: linear-worker.sh and converge.sh, started by kipi-dispatch.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: consulting is off again when nothing is set: the case that names the modes goes red
Live check: after the merge, road_mode ASK_AI_consultant in the jobs' copy with nothing set answers on

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T20:22:31Z
Reason: Round 1 of consulting PR 1239: pr-owner.py asks a silent road judge again only where a check named verify ended, and consulting's tests are named validate

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/test/test-worker-road.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-worker-road.sh']
- disallowed_files: []
- run_step: after the merge, road_mode ASK_AI_consultant in the jobs' copy with nothing set answers on

After:
- allowed_files: ['q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/test/test-worker-road.sh', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/test/test-pr-owner.py']
- required_checks: ['bash q-system/.q-system/scripts/test/test-worker-road.sh', 'python3 q-system/.q-system/scripts/test/test-pr-owner.py']
- disallowed_files: []
- run_step: after the merge, road_mode ASK_AI_consultant in the jobs' copy with nothing set answers on
