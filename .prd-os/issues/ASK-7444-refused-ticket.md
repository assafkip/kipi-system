---
id: ASK-7444-refused-ticket
title: One ticket that does not start leaves its repo in the tick
status: in-progress
priority: p1
parent_prd: linear:ASK-7444
allowed_files:
  - kipi-dispatch.sh
  - kipi-dispatch-pinned.sh
  - q-system/.q-system/scripts/test/test-dispatch-pinned.sh
  - q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh
disallowed_files: []
required_checks:
  - bash q-system/.q-system/scripts/test/test-dispatch-pinned.sh
  - bash q-system/.q-system/scripts/test/test-dispatch-capacity-lanes.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "bash q-system/.q-system/scripts/test/test-dispatch-pinned.sh"
---
<!-- generated-by: prd_split.py prd=linear:ASK-7444 finding=linear-dor at=2026-12-24T15:55:00Z -->

# One ticket that does not start leaves its repo in the tick

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-7444`

## Acceptance

A refusal of one ticket leaves that ticket out for the tick and the repo is asked again for another one. Only a repo with nothing ready is left out.

1. The four exits that concern one ticket say so: a branch refusal, a run already live, a red-CI attempt already claimed, a reviewer attempt already claimed.
2. The rotation and the capacity passes both read it.
3. A repo whose tickets are all refused ends after FILL_MAX refusals, and the other repos get their turns.

## Work order

Outcome: A refusal of one ticket leaves that ticket out for the tick and the repo is asked again for another one. Only a repo with nothing ready is left out. 1. The four exits that concern one ticket say so: a branch refusal, a run already live, a red-CI attempt already claimed, a reviewer attempt already claimed. 2. The rotation and the capacity passes both read it. 3. A repo whose tickets are all refused ends after FILL_MAX refusals, and the other repos get their turns.
Readers: the rotation loop and capacity_fill in kipi-dispatch-pinned.sh read refused= and ask_on= from the pass verdict
Writers: pass_verdict_write in kipi-dispatch.sh stays the one writer of the verdict
Callers: com.kipi.dispatch runs kipi-dispatch-pinned.sh every tick, which runs kipi-dispatch.sh once per pass
Copies: the pinned dispatch checkout carries both files at one commit
Deliberate break: Each of these must turn test-dispatch-pinned.sh red: one of the four exits says nothing; the rotation does not read the word.
Live check: after the merge, a tick in dispatch.log in which kipi-system starts a run after a refusal of another ticket there

## Deliverables

<!-- Check each box when it ships. -->
- [ ] One ticket that does not start leaves its repo in the tick
