---
id: ASK-7973-review-wait
title: The wait for a review is measured
status: in-progress
priority: p1
parent_prd: linear:ASK-7973
allowed_files:
  - q-system/.q-system/scripts/review-wait.py
  - q-system/.q-system/tests/test_review_wait.py
  - q-system/.q-system/scripts/review-outcome-watch.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_review_wait.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/scripts/review-wait.py
  - q-system/.q-system/tests/test_review_wait.py
run_step: "tail -1 \"$HOME/.local/state/kipi/review-outcome-watch.jsonl\" | grep -E '\"review_wait\": \\{\"prs\": [0-9]+'"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7973 finding=linear-dor at=2026-12-24T20:34:50Z -->

# The wait for a review is measured

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7973`

## Acceptance

The wait for a review is a number anybody can read. review-wait.py gives, for the last 20 merged changes that a reader read, the minutes from tests green to the verdict over all commits of the change, split into minutes with no reader reading and minutes of reading, who read, and each read that ended without a verdict. A carried approval, the light lane and the reviewer floor are not a read. --open gives the same for the open changes. Without an answer from GitHub there is no number and the exit is 1. The daily job review-outcome-watch.py writes the same numbers into its row.

## Work order

Outcome: The wait for a review is a number anybody can read. review-wait.py gives, for the last 20 merged changes that a reader read, the minutes from tests green to the verdict over all commits of the change, split into minutes with no reader reading and minutes of reading, who read, and each read that ended without a verdict. A carried approval, the light lane and the reviewer floor are not a read. --open gives the same for the open changes. Without an answer from GitHub there is no number and the exit is 1. The daily job review-outcome-watch.py writes the same numbers into its row.
Readers: review-outcome-watch.py puts the numbers in its daily row and its log line, the session that works ASK-7973 reads them before and after each change to the reviewer
Writers: review-wait.py writes nothing; review-outcome-watch.py alone writes its row
Callers: com.kipi.review-outcome-watch, once a day, a person or an agent, by hand
Copies: queue-throughput-watch.py measures merges and run ends, not the wait for a verdict; nothing is copied
Deliberate break: Each of these must turn test_review_wait.py red: a floor status counts as a verdict; green is the first needed check, not the last; a green commit without a verdict is dropped; a pull request on two pages counts twice; a read without a verdict still meets the goal.
Live check: tail -1 "$HOME/.local/state/kipi/review-outcome-watch.jsonl" | grep -E '"review_wait": \{"prs": [0-9]+'

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The wait for a review is measured
