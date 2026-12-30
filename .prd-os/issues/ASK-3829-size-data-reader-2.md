---
id: ASK-3829-size-data-reader-2
title: prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
status: in-progress
priority: p1
parent_prd: linear:ASK-3829
allowed_files:
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test_change_size.py
  - q-system/.q-system/scripts/test/test-review-large-pr-local-diff.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q -p no:cacheprovider q-system/.q-system/scripts/test_change_size.py
  - bash q-system/.q-system/scripts/test/test-review-large-pr-local-diff.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "the jobs' copy of change-size.py shortens the diff of the branch coconut-labs and names its data files without their lines"
---
<!-- generated-by: prd_split.py prd=linear:ASK-3829 finding=linear-dor at=2026-12-30T09:33:18Z -->

# prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-3829`

## Acceptance

A reader gets the names and line counts of the data, texts and page look that do not count toward the PR size, not their lines, when a diff holds more than 300 such lines. Code, tests and steering files stay whole. The list comes from is_light in change-size.py. The prompt of every reader and the PR comment say that these files were not read and that the push only checked that data parses, so silence is no approval of them. A deleted page is judged by its own text, so its script stays in the diff. A later round still names the files that no round has read. A major on a line of a left-out file counts in a later round. An empty --base is recorded as unknown. This order takes the place of ASK-3829-size-data-reader (PR 1940), whose reads found these four faults.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A reader gets the names and line counts of the data, texts and page look that do not count toward the PR size, not their lines, when a diff holds more than 300 such lines. Code, tests and steering files stay whole. The list comes from is_light in change-size.py. The prompt of every reader and the PR comment say that these files were not read and that the push only checked that data parses, so silence is no approval of them. A deleted page is judged by its own text, so its script stays in the diff. A later round still names the files that no round has read. A major on a line of a left-out file counts in a later round. An empty --base is recorded as unknown. This order takes the place of ASK-3829-size-data-reader (PR 1940), whose reads found these four faults.
Readers: the Claude seat, both Codex logins and Kimi, through the one PROMPT and the one pr.diff of pr-review-agent.sh
Writers: produce_pr_diff, the one producer of pr.diff
Callers: pr-review-agent.sh on a full read and on a later round
Copies: ~/.local/state/kipi/dispatch/kipi-system, moved by its own job
Deliberate break: the limit test taken out of shorten, so nothing is left out: the case of the real import goes red.
Live check: the jobs' copy of change-size.py shortens the diff of the branch coconut-labs and names its data files without their lines

## Deliverables

<!-- Check each box when it ships. -->
- [ ] prd-os ledgers as fragments (one file per row), and the two mechanical close blockers fixed in the runner
