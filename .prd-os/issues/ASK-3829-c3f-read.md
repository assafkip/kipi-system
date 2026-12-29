---
id: ASK-3829-c3f-read
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/tests/test_road_repairs_list.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_road_repairs_list.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner-contract.py
required_reviews: []
work_order: stated
new_files: []
run_step: "the first hourly run on the new main ends 0 and road-repairs.jsonl keeps its rows"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-29T12:11:07Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

One failed status read costs one alert only. When GitHub does not answer which check was faked, tell_fake() switches auto merge off, says so in the log and answers False. The rows of the alerts sent before it are written, the pull requests after it are held and told in the same hour, and this one is asked again in the next hour.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: One failed status read costs one alert only. When GitHub does not answer which check was faked, tell_fake() switches auto merge off, says so in the log and answers False. The rows of the alerts sent before it are written, the pull requests after it are held and told in the same hour, and this one is asked again in the next hour.
Readers: list_repairs() reads the answer of tell_fake() and writes a row only for True
Writers: pr-owner.py appends to road-repairs.jsonl
Callers: com.kipi.pr-owner.plist runs pr-owner.py --apply every hour
Copies: ~/.local/state/kipi/jobs/com.kipi.pr-owner/kipi-system, moved by kipi-job-pinned.sh
Deliberate break: the failed read is raised again; the case with three fakes has to go red.
Live check: the first hourly run on the new main ends 0 and road-repairs.jsonl keeps its rows

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
