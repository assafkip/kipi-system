---
id: ASK-4617-reviewer-places
title: The reviewer names every place of a fault and reads the list of the author
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/author-places.py
  - q-system/.q-system/scripts/test_author_places.py
  - q-system/.q-system/scripts/test/test-review-delta-round.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_author_places.py.json
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-review-delta-round.sh
  - python3 -m pytest -q q-system/.q-system/scripts/test_author_places.py
required_reviews: []
work_order: stated
run_step: "bash q-system/.q-system/scripts/test/test-review-delta-round.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T07:11:57Z -->

# The reviewer names every place of a fault and reads the list of the author

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

The reviewer names every place of one fault, and a later round reads the author's own list.
1. The review prompt asks for a search of the fault's shape before a finding is written. One fault is one finding; its claim ends with the other places, or with the search that found only one.
2. From round 2 the reviewer gets the author's list (search, places, answers) from the findings ledger of this ticket, in the reviewed tree and in every worktree at the reviewed commit. Rows without places and rows of another ticket are left out. It is marked as claims to check.
3. The FINDINGS block keeps its shape, so its readers give the same answer.
4. A ledger that is missing or cannot be read never stops the review.

## Work order

Outcome: The reviewer names every place of one fault, and a later round reads the author's own list. 1. The review prompt asks for a search of the fault's shape before a finding is written. One fault is one finding; its claim ends with the other places, or with the search that found only one. 2. From round 2 the reviewer gets the author's list (search, places, answers) from the findings ledger of this ticket, in the reviewed tree and in every worktree at the reviewed commit. Rows without places and rows of another ticket are left out. It is marked as claims to check. 3. The FINDINGS block keeps its shape, so its readers give the same answer. 4. A ledger that is missing or cannot be read never stops the review.
Readers: the review model reads comments.txt from round 2, pr-verdict-lib.sh, review-rounds.py and issue_runner.py read the FINDINGS block, whose shape stays
Writers: issue_findings.py stays the one writer of the findings ledger; this part only reads it
Callers: every review goes through pr-review-agent.sh
Copies: none found
Deliberate break: The line that prints the author's list is taken out of pr-review-agent.sh; the delta-round suite has to go red.
Live check: bash q-system/.q-system/scripts/test/test-review-delta-round.sh

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The reviewer names every place of a fault and reads the list of the author

## Amendments

### 2026-12-26T08:20:27Z
Reason: review finding: the list is read through the writer's own folder rule, in its own script with its own test

Before:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/test/test-review-delta-round.sh']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-delta-round.sh']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-review-delta-round.sh

After:
- allowed_files: ['q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/author-places.py', 'q-system/.q-system/scripts/test_author_places.py', 'q-system/.q-system/scripts/test/test-review-delta-round.sh', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_author_places.py.json']
- required_checks: ['bash q-system/.q-system/scripts/test/test-review-delta-round.sh', 'python3 -m pytest -q q-system/.q-system/scripts/test_author_places.py']
- disallowed_files: []
- run_step: bash q-system/.q-system/scripts/test/test-review-delta-round.sh
