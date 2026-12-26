---
id: ASK-4617-door-all
title: No PR over 300 lines is read, at any age or round
status: in-progress
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test_change_size.py
  - q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py -k "pr_size or pr_door or pr_rule"
  - bash q-system/.q-system/scripts/test/test-pr-review-light-lane.sh
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py -k \"pr_size or pr_door\""
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T20:33:49Z -->

# No PR over 300 lines is read, at any age or round

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

No PR over 300 changed lines is read by a model, however old it is and whatever round it is in. Founder 2026-12-26: The new smaller review has to be in place for all work, not only new after the fix. We cannot have giant reviews anymore, anywhere. 1. size_door in pr-review-agent.sh measures on every call: the skip for PRIOR_ROUNDS and the skip for an old review file go. 2. pr_door in change-size.py answers only fits, too-big or unknown: old, worker and exception go. 3. A base branch GitHub does not name is asked for three times. A count that still fails warns and goes on; the next part stops it. 4. Only a sync PR whose bytes are proven (_light_why says LIGHT:sync carry) passes at any size, because no model reads it. 5. The refusal record names agent sana as next actor. A replay still passes.

## Work order

Outcome: No PR over 300 changed lines is read by a model, however old it is and whatever round it is in. Founder 2026-12-26: The new smaller review has to be in place for all work, not only new after the fix. We cannot have giant reviews anymore, anywhere. 1. size_door in pr-review-agent.sh measures on every call: the skip for PRIOR_ROUNDS and the skip for an old review file go. 2. pr_door in change-size.py answers only fits, too-big or unknown: old, worker and exception go. 3. A base branch GitHub does not name is asked for three times. A count that still fails warns and goes on; the next part stops it. 4. Only a sync PR whose bytes are proven (_light_why says LIGHT:sync carry) passes at any size, because no model reads it. 5. The refusal record names agent sana as next actor. A replay still passes.
Readers: size_door reads the line change-size.py --pr-door prints, linear-worker.sh, pr-owner.py, review-redrive.py, cap-ladder.py and lessons-daily.sh read exit 14 with the refusal record, and exit 9 as the machine
Writers: change-size.py --pr-door writes size-door.jsonl, review-rounds.py refuse writes the refusal record
Callers: linear-worker.sh, review-redrive.py through kipi-dispatch.sh, cap-ladder.py, risk_kick_second_seat, pr-owner.py, lessons-daily.sh, hosted-review-gate.sh and kipi review all run pr-review-agent.sh
Copies: none found
Deliberate break: The skip for a PR with an earlier round is put back into size_door; test-pr-review-light-lane.sh has to go red.
Live check: python3 -m pytest -q q-system/.q-system/scripts/test_change_size.py -k "pr_size or pr_door"

## Deliverables

<!-- Check each box when it ships. -->
- [ ] No PR over 300 lines is read, at any age or round
