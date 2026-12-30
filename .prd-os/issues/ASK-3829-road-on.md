---
id: ASK-3829-road-on
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/test/test-worker-road.sh
  - q-system/.q-system/scripts/test/test-worker-next-actor.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-worker-road.sh
required_reviews: []
work_order: stated
run_step: "after the merge, road_mode kipi-system in the jobs' copy with nothing set answers on"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T07:16:59Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

Without KIPI_ROAD the worker and converge.sh treat kipi-system as on the road: the order goes into the pull request and the run closes it, so the required check kipi/road can turn green. off, on and report still count when they are set by hand. Chief and every other repository stay off. Builder: Sana, by hand, one line of worker code.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Without KIPI_ROAD the worker and converge.sh treat kipi-system as on the road: the order goes into the pull request and the run closes it, so the required check kipi/road can turn green. off, on and report still count when they are set by hand. Chief and every other repository stay off. Builder: Sana, by hand, one line of worker code.
Readers: searched road_mode and KIPI_ROAD, then report mode, mode report and the job files in LaunchAgents; found road_mode asked at six places in linear-worker.sh and one in converge.sh, no job that sets KIPI_ROAD, two test runs in test-worker-road.sh that lived on the old default; missing: the default was report, so an unset worker kept its order out of the pull request
Writers: KIPI_ROAD is set by hand only; no job sets it
Callers: linear-worker.sh and converge.sh, started by kipi-dispatch.sh
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: road_mode answers report again when nothing is set: the run without a mode keeps its order out of the branch
Live check: after the merge, road_mode kipi-system in the jobs' copy with nothing set answers on

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T07:42:43Z
Reason: test-worker-next-actor.sh lifts next_actor and lived on the old default (CI red)

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/test/test-worker-road.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-worker-road.sh']
- disallowed_files: []
- run_step: after the merge, road_mode kipi-system in the jobs' copy with nothing set answers on

After:
- allowed_files: ['q-system/.q-system/scripts/pr-verdict-lib.sh', 'q-system/.q-system/scripts/test/test-worker-road.sh', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-worker-road.sh']
- disallowed_files: []
- run_step: after the merge, road_mode kipi-system in the jobs' copy with nothing set answers on
