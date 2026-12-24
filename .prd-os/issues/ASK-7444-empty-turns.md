---
id: ASK-7444-empty-turns
title: An empty repo is asked after the repos that have work
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - kipi-dispatch.sh
  - kipi-dispatch-pinned.sh
  - q-system/.q-system/hold-label-consumers.json
  - q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh
  - bash q-system/.q-system/scripts/test/test-dispatch-pinned.sh
  - python3 -m pytest -q q-system/.q-system/tests/test_hold_label_consumers.py
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T18:36:00Z -->

# An empty repo is asked after the repos that have work

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

Measured in dispatch.log on 2026-12-24, 4:04 to 10:12 AM PT: 44 turns in six repos with 0 ready tickets (36 minutes) and 16 turns in one repo whose only ready ticket was held (15 minutes). Together 51 minutes.

## Acceptance

1. A repo that answered 0 ready is left out for an hour, as today. After the hour it is asked only when no other repo has something left to start in this tick.
2. Once its answer is 4 hours old it has its old place in the rotation again.
3. A repo with ready tickets of which none can start is left out for 15 minutes.
4. A repo that has a ticket to start is forgotten at once.

## Work order

Outcome: A repo that answered 0 ready is asked, after its hour, only when no other repo has something left to start, and has its old place again at 4 hours. A repo whose tickets are all held is left out for 15 minutes.
Readers: pick_list in kipi-dispatch.sh is the one reader of dispatch-empty-repos.tsv
Writers: empty_repo_note in kipi-dispatch.sh is the one writer; it now keeps the count beside the time
Callers: com.kipi.dispatch runs kipi-dispatch-pinned.sh every tick, which runs kipi-dispatch.sh once per pass and names the repos that had a turn
Copies: the pinned dispatch checkout carries both files at one commit
Deliberate break: Each of these must turn test-dispatch-capacity-lanes.sh red: an empty repo asked first after its hour, or never again; a held repo not remembered, or remembered like an empty one; a repo that had its turn counted as done.
Live check: after the merge, the turns and minutes of repos that started nothing, over the same 7.1 hours of dispatch.log, against 60 turns and 51 minutes

## Deliverables

<!-- Check each box when it ships. -->
- [ ] An empty repo is asked after the repos that have work
