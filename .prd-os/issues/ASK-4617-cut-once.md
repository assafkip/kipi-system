---
id: ASK-4617-cut-once
title: A failed cut closes and opens the PR one time
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
  - q-system/.q-system/scripts/no-pr-reason-lib.sh
  - q-system/.q-system/scripts/test/test-no-pr-reason.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-27T02:48:19Z -->

# A failed cut closes and opens the PR one time

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A change that is too big for one PR is cut at most once in a worker run. 1. cut_refused_pr in linear-worker.sh answers 1 only when the PR was not refused as too big. 2. When the push of the cut fails, the PR is closed and opened again one time in that run, and no review is started. 3. The next run tries the cut again. Item 9 of the follow-up order of 2026-12-26. Measured with the real worker in a scratch repo: main closes and reopens twice and starts a review.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A change that is too big for one PR is cut at most once in a worker run. 1. cut_refused_pr in linear-worker.sh answers 1 only when the PR was not refused as too big. 2. When the push of the cut fails, the PR is closed and opened again one time in that run, and no review is started. 3. The next run tries the cut again. Item 9 of the follow-up order of 2026-12-26. Measured with the real worker in a scratch repo: main closes and reopens twice and starts a review.
Readers: the three calls of cut_refused_pr in linear-worker.sh; only the first reads the answer
Writers: cut_too_big in linear-worker.sh closes, pushes and opens again
Callers: the skip of an existing PR in linear-worker.sh, the step after review_unreviewed_pr, and the refusal branch after a build
Copies: none found
Deliberate break: cut_refused_pr hands on the answer of a failed cut again; the case of the refused push has to go red with two closes.
Live check: bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A failed cut closes and opens the PR one time

## Amendments

### 2026-12-27T03:33:53Z
Reason: The second seat's finding: the new reason of a failed cut needs its route in no-pr-reason-lib.sh

Before:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test-linear-worker-refusal.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh

After:
- allowed_files: ['q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/scripts/test/test-linear-worker-refusal.sh', 'q-system/.q-system/scripts/no-pr-reason-lib.sh', 'q-system/.q-system/scripts/test/test-no-pr-reason.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-linear-worker-refusal.sh
