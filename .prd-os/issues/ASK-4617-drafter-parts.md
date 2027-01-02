---
id: ASK-4617-drafter-parts
title: A redraft keeps landed parts, and both PRD templates say the small-change rule
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/scripts/exec_ticket_gate.py
  - q-system/.q-system/scripts/linear-dor-drafter.py
  - q-system/.q-system/scripts/linear-not-done-reopen.py
  - q-system/.q-system/tests/test_ticket_parts.py
  - q-system/marketing/templates/prd.md
  - q-system/.q-system/tests/test_small_change_rule.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_linear_not_done_reopen.py q-system/.q-system/tests/test_small_change_rule.py
  - python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py
required_reviews: []
work_order: stated
new_files: []
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_small_change_rule.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T21:21:51Z -->

# A redraft keeps landed parts, and both PRD templates say the small-change rule

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A ticket that is drafted again keeps the parts that have landed, a merge without code ticks no part, and both PRD templates say the small-change rule. 1. linear-dor-drafter.py keeps a landed part line word for word on a redraft (exec_ticket_gate.carry_parts). 2. It refuses a Parts bullet that has no line ticket_parts can read. 3. A ticket that cannot be cut stops after the drafter's 3 tries with the cause and the next actor, agent sana, on the ticket. 4. linear-not-done-reopen.py: a merged worker PR that holds only plan or research files brings the ticket back and ticks nothing, also at the last part; when its files cannot be read, nothing happens in that run and the next run asks again. 5. q-system/marketing/templates/prd.md, the sibling of plugins/prd-os/templates/prd.md, says the two sentences of the small-change rule, and PLACES in test_small_change_rule.py names it, so the pair cannot drift again. This settles the minor of the read of PR 1762 on a8e814a1. 6. The missing check on the answer (major of the second read of PR 1762 on a8e814a1): a draft for a big ticket that comes back with no Parts bullet at all is refused and asked again, never written; the build names how it knows that a ticket is big (a landed or open part line in the old text, or an answer of the drafter that says one PR or parts), and a small ticket without Parts still passes. The prompt that asks for the draft states the same rule, from the same function (parts_route), and the end note says when the drafter refused the drafts itself. 7. The part note that the second runner gets does not point to a step 7 that its prompt does not have. No PARTS_RULE text: SIZE_RULE already says it.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: A ticket that is drafted again keeps the parts that have landed, a merge without code ticks no part, and both PRD templates say the small-change rule. 1. linear-dor-drafter.py keeps a landed part line word for word on a redraft (exec_ticket_gate.carry_parts). 2. It refuses a Parts bullet that has no line ticket_parts can read. 3. A ticket that cannot be cut stops after the drafter's 3 tries with the cause and the next actor, agent sana, on the ticket. 4. linear-not-done-reopen.py: a merged worker PR that holds only plan or research files brings the ticket back and ticks nothing, also at the last part; when its files cannot be read, nothing happens in that run and the next run asks again. 5. q-system/marketing/templates/prd.md, the sibling of plugins/prd-os/templates/prd.md, says the two sentences of the small-change rule, and PLACES in test_small_change_rule.py names it, so the pair cannot drift again. This settles the minor of the read of PR 1762 on a8e814a1. 6. The missing check on the answer (major of the second read of PR 1762 on a8e814a1): a draft for a big ticket that comes back with no Parts bullet at all is refused and asked again, never written; the build names how it knows that a ticket is big (a landed or open part line in the old text, or an answer of the drafter that says one PR or parts), and a small ticket without Parts still passes. The prompt that asks for the draft states the same rule, from the same function (parts_route), and the end note says when the drafter refused the drafts itself. 7. The part note that the second runner gets does not point to a step 7 that its prompt does not have. No PARTS_RULE text: SIZE_RULE already says it.
Readers: linear-worker.sh reads the parts through exec_ticket_gate.part_note, linear-not-done-reopen.py and linear-sync.py done through land_part, every session that writes a PRD for a product or system change reads q-system/marketing/templates/prd.md
Writers: linear-dor-drafter.py writes the part lines, linear-not-done-reopen.py and linear-sync.py done tick them
Callers: com.kipi.linear-dor runs the drafter, com.kipi.linear-not-done-reopen runs the reopen every hour
Copies: plugins/prd-os/templates/prd.md, the same sentences
Deliberate break: The redraft no longer calls carry_parts; test_ticket_parts.py has to go red. And: the check on a missing Parts bullet is taken out; the same test has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_small_change_rule.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] A redraft keeps landed parts, and both PRD templates say the small-change rule

## Amendments

### 2026-12-27T03:50:32Z
Reason: Ruling of the lead after the second seat on 4f218df3: unreadable PR files stay unknown (no action), and prompt and guard hold one parts rule.

Before:
- allowed_files: ['q-system/.q-system/scripts/exec_ticket_gate.py', 'q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/scripts/linear-not-done-reopen.py', 'q-system/.q-system/tests/test_ticket_parts.py', 'q-system/marketing/templates/prd.md', 'q-system/.q-system/tests/test_small_change_rule.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_linear_not_done_reopen.py q-system/.q-system/tests/test_small_change_rule.py', 'python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_small_change_rule.py

After:
- allowed_files: ['q-system/.q-system/scripts/exec_ticket_gate.py', 'q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/scripts/linear-not-done-reopen.py', 'q-system/.q-system/tests/test_ticket_parts.py', 'q-system/marketing/templates/prd.md', 'q-system/.q-system/tests/test_small_change_rule.py']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_linear_not_done_reopen.py q-system/.q-system/tests/test_small_change_rule.py', 'python3 q-system/.q-system/scripts/test/test-linear-dor-failure-reporting.py']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_ticket_parts.py q-system/.q-system/tests/test_small_change_rule.py
