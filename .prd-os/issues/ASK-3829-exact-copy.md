---
id: ASK-3829-exact-copy
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: closed
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/spec-merge-gate.py
  - q-system/.q-system/scripts/skeleton_bytes.py
  - q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py
  - q-system/.q-system/road-files.json
  - q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - q-system/.q-system/scripts/test_review_risk.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py
  - python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py
  - python3 -m pytest -q q-system/.q-system/tests/test_road_repair.py
required_reviews: []
work_order: stated
run_step: "after the merge, the judge from kipi-system's main, read only, on the open sync pull request of the consulting repository and on its last 50 merged ones; road-replay.py in kipi-system shows 0 differ"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T19:12:17Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

The judge of kipi/road lets a pull request through that only brings exact copies of kipi-system files into a project repository, with the words exact copy of kipi-system and the commit. One changed byte, an extra file, a deleted file that kipi-system still has, the updater's merge of settings.json, a commit that is not on kipi-system's main, or a question without an answer: the normal rule. In kipi-system itself nothing changes. skeleton_bytes.py also refuses, for the reviewer's lane, to drop a file that kipi-system still has. Builder: Kimi through fleet-run.sh, then Ergo.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: The judge of kipi/road lets a pull request through that only brings exact copies of kipi-system files into a project repository, with the words exact copy of kipi-system and the commit. One changed byte, an extra file, a deleted file that kipi-system still has, the updater's merge of settings.json, a commit that is not on kipi-system's main, or a question without an answer: the normal rule. In kipi-system itself nothing changes. skeleton_bytes.py also refuses, for the reviewer's lane, to drop a file that kipi-system still has. Builder: Kimi through fleet-run.sh, then Ergo.
Readers: searched skeleton_bytes, carry_lane_why, carry-ok, exact copy, then road(, judge_at_head, no order of its own; found skeleton_bytes.py as owner of the byte proof, review-risk-lib.sh carry_lane_why as its only caller for a PR, spec-merge-gate.py as owner of the merge answer, road-repair.py, road-replay.py and pr-owner.py as its callers; missing: the judge never asks for the byte proof
Writers: none new: road.yml writes kipi/road as before
Callers: GitHub Actions through road.yml and road-repair.py; pr-review-agent.sh through review-risk-lib.sh carry-ok
Copies: main of kipi-system on GitHub's runner; ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the judge takes every answer of skeleton_bytes.py as a copy: the changed byte, the extra file and the deleted file have to go red
Live check: after the merge, the judge from kipi-system's main, read only, on the open sync pull request of the consulting repository and on its last 50 merged ones; road-replay.py in kipi-system shows 0 differ

## Deliverables

<!-- Check each box when it ships. -->
- [x] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Amendments

### 2026-12-30T19:42:10Z
Reason: Round 1 of PR 1952: a lost call has to be no answer (3), so the judge's own samples need the two repository ids, and the files that now decide a green belong in road-files.json

Before:
- allowed_files: ['q-system/.q-system/scripts/spec-merge-gate.py', 'q-system/.q-system/scripts/skeleton_bytes.py', 'q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py', 'python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py']
- disallowed_files: []
- run_step: after the merge, the judge from kipi-system's main, read only, on the open sync pull request of the consulting repository and on its last 50 merged ones; road-replay.py in kipi-system shows 0 differ

After:
- allowed_files: ['q-system/.q-system/scripts/spec-merge-gate.py', 'q-system/.q-system/scripts/skeleton_bytes.py', 'q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py', 'q-system/.q-system/road-files.json', 'q-system/.q-system/scripts/test/test-spec-merge-gate.py', 'q-system/.q-system/scripts/test_review_risk.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_skeleton_bytes_ask_7575.py', 'python3 q-system/.q-system/scripts/test/test-spec-merge-gate.py', 'python3 -m pytest -q q-system/.q-system/tests/test_road_repair.py']
- disallowed_files: []
- run_step: after the merge, the judge from kipi-system's main, read only, on the open sync pull request of the consulting repository and on its last 50 merged ones; road-replay.py in kipi-system shows 0 differ
