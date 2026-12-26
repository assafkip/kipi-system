---
id: ASK-4617-push-door
title: The size door at every repo's push
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - kipi-update.sh
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_size_push_door.py.json
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/lessons-daily.sh
  - q-system/.q-system/scripts/size-push-door.py
  - q-system/.q-system/scripts/test/test-kipi-update-sweep-history.sh
  - q-system/.q-system/scripts/test_size_push_door.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_size_push_door.py q-system/.q-system/scripts/test_change_size.py
  - bash q-system/.q-system/scripts/test/test-kipi-update-sweep-history.sh
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_size_push_door.py.json
  - q-system/.q-system/scripts/size-push-door.py
  - q-system/.q-system/scripts/test_size_push_door.py
run_step: "python3 -m pytest -q q-system/.q-system/scripts/test_size_push_door.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T08:39:53Z -->

# The size door at every repo's push

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A branch that would open a PR over 300 changed lines is refused at the push, in every repo of the fleet.
1. The door runs as a git pre-push config hook, beside the repo's own hooks and in every linked worktree. The number and the count are change-size.py's. A stacked branch is counted from the pushed branch it stands on, an open PR from its own base.
2. The refusal says who cuts it, where the work stays and the commands to cut it. A written Size-exception line in a commit message passes and is logged.
3. A reviewed PR, a PR from before the rule, the updater's kipi-sync/ branches, the default branch, tags and deletes pass. Anything that cannot be read lets the push go on, says so and is logged.
4. kipi-update.sh sets the hook in every registry repo and every repo of this machine's list. A missing list or hook script, a repo that is gone or whose git does not run the hook is an error in the updater's summary and makes the run a 3 (not everyone), in its exit and its history row. A folder without git, a merged row, another repo under --only and a dry run are no failure. A registry outside the home folder never reads the machine's list.

## Work order

Outcome: A branch that would open a PR over 300 changed lines is refused at the push, in every repo of the fleet. 1. The door runs as a git pre-push config hook, beside the repo's own hooks and in every linked worktree. The number and the count are change-size.py's. A stacked branch is counted from the pushed branch it stands on, an open PR from its own base. 2. The refusal says who cuts it, where the work stays and the commands to cut it. A written Size-exception line in a commit message passes and is logged. 3. A reviewed PR, a PR from before the rule, the updater's kipi-sync/ branches, the default branch, tags and deletes pass. Anything that cannot be read lets the push go on, says so and is logged. 4. kipi-update.sh sets the hook in every registry repo and every repo of this machine's list. A missing list or hook script, a repo that is gone or whose git does not run the hook is an error in the updater's summary and makes the run a 3 (not everyone), in its exit and its history row. A folder without git, a merged row, another repo under --only and a dry run are no failure. A registry outside the home folder never reads the machine's list.
Readers: git runs the hook at every push; pr-review-agent.sh reads pr_door's answer for the last door, size-push-door.py install is the only reader of ~/.config/kipi/size-door-repos.txt
Writers: size-push-door.py appends to ~/.config/kipi/pr-reviews/size-door.jsonl, next to the review's door, the agent that adds a repo to this machine writes ~/.config/kipi/size-door-repos.txt
Callers: kipi-update.sh calls size-push-door.py install after the instance loop of a real run, before the outcome is decided, never in a dry run; lessons-daily.sh reads the outcome
Copies: none found
Deliberate break: The loop that clears git's own variables is taken out of the hook; the linked worktree test has to go red.
Live check: python3 -m pytest -q q-system/.q-system/scripts/test_size_push_door.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The size door at every repo's push
