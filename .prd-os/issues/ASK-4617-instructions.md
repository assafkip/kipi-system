---
id: ASK-4617-instructions
title: The small-change rule in the instructions of all ticket work
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - .claude/rules/small-changes.md
  - AGENTS.md
  - CLAUDE.md
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/commands/issue-start.md
  - plugins/prd-os/.claude-plugin/plugin.json
  - plugins/prd-os/commands/prd-split.md
  - plugins/prd-os/skills/prd-os/SKILL.md
  - plugins/prd-os/templates/issue.md
  - plugins/prd-os/tests/test_prd_split_from_linear.py
  - plugins/prd-os/templates/prd.md
  - plugins/prd-os/templates/review-rubric.md
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_small_change_rule.py.json
  - q-system/.q-system/capability/skeleton_only/q-system__.q-system__tests__test_small_change_rule.py.json
  - q-system/.q-system/scripts/change-size.py
  - q-system/.q-system/scripts/linear-dor-drafter.py
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/tests/test_claude_md_commands_resolve.py
  - q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py
  - q-system/.q-system/tests/test_rule_path_scope.py
  - q-system/.q-system/tests/test_small_change_rule.py
  - q-system/CLAUDE.md
  - q-system/canonical/decisions.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py q-system/.q-system/tests/test_rule_path_scope.py q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py q-system/.q-system/tests/test_claude_md_commands_resolve.py
  - python3 -m pytest -q plugins/prd-os/tests/test_ban_override_in_place.py plugins/prd-os/tests/test_commands.py plugins/prd-os/tests/test_execution_discipline_wiring.py plugins/prd-os/tests/test_prd_template_runner_contract.py plugins/prd-os/tests/test_reviewer_five_rules.py plugins/prd-os/tests/test_prd_split_from_linear.py
  - python3 q-system/.q-system/scripts/test/test-dor-files-line.py
  - bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh
required_reviews: []
work_order: stated
new_files:
  - .claude/rules/small-changes.md
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_small_change_rule.py.json
  - q-system/.q-system/capability/skeleton_only/q-system__.q-system__tests__test_small_change_rule.py.json
  - q-system/.q-system/tests/test_small_change_rule.py
run_step: "python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T09:34:34Z -->

# The small-change rule in the instructions of all ticket work

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

Every text that tells an agent how to work a ticket says the small-change rule, and one test holds them to the script's own number.
1. The fleet worker's prompts, the ticket drafter, the issue-start and PRD texts, the order and PRD templates, the review rubric and the always-loaded files say: a PR stays under the limit, a bigger ticket lands in parts, and the same fault is looked for everywhere.
2. One rule file, .claude/rules/small-changes.md, holds the whole rule and goes to every instance. It names change-size.py and the test as its enforcers.
3. decisions.md holds the founder's words.
4. The test goes red when one place loses the rule or names another number than PR_MAX_LINES.

The PR stays under 300 changed lines, tests counted. When a review names a fault, look for the same fault
everywhere and answer each place.

## Work order

Outcome: Every text that tells an agent how to work a ticket says the small-change rule, and one test holds them to the script's own number. 1. The fleet worker's prompts, the ticket drafter, the issue-start and PRD texts, the order and PRD templates, the review rubric and the always-loaded files say: a PR stays under the limit, a bigger ticket lands in parts, and the same fault is looked for everywhere. 2. One rule file, .claude/rules/small-changes.md, holds the whole rule and goes to every instance. It names change-size.py and the test as its enforcers. 3. decisions.md holds the founder's words. 4. The test goes red when one place loses the rule or names another number than PR_MAX_LINES.
Readers: every Claude session loads CLAUDE.md, q-system/CLAUDE.md and the rule file, the fleet worker's builder reads the prompt in linear-worker.sh, linear-dor-drafter.py sends SIZE_RULE to the model that writes a Definition of Ready, prd_split.py reads templates/issue.md for every new order
Writers: agent sana by pull request, the rule file through apply-claude-changes.sh
Callers: linear-worker.sh and linear-dor-drafter.py send their prompts, /issue-start, /prd-split and /prd-start show theirs
Copies: plugins/ and q-system/ in every instance, overwritten by the fleet updater
Deliberate break: The small-change sentence in the worker's prompt gets the number 400; test_small_change_rule.py has to go red.
Live check: python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py

## Deliverables

<!-- Check each box when it ships. -->
- [ ] The small-change rule in the instructions of all ticket work

## Amendments

### 2026-12-26T20:06:51Z
Reason: reopened from 5cf39c39915a: Review of PR 1762 on 559d4605f: the drafter and issue-start told an agent to name later parts where ticket_parts cannot read them. The texts now give the Part line and the test asks the real reader.

Before:
- allowed_files: ['.claude/rules/small-changes.md', 'AGENTS.md', 'CLAUDE.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/prd-os/.claude-plugin/plugin.json', 'plugins/prd-os/commands/prd-split.md', 'plugins/prd-os/skills/prd-os/SKILL.md', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/prd-os/templates/prd.md', 'plugins/prd-os/templates/review-rubric.md', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_small_change_rule.py.json', 'q-system/.q-system/capability/skeleton_only/q-system__.q-system__tests__test_small_change_rule.py.json', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_claude_md_commands_resolve.py', 'q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py', 'q-system/.q-system/tests/test_rule_path_scope.py', 'q-system/.q-system/tests/test_small_change_rule.py', 'q-system/CLAUDE.md', 'q-system/canonical/decisions.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py q-system/.q-system/tests/test_rule_path_scope.py q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py q-system/.q-system/tests/test_claude_md_commands_resolve.py', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh']
- disallowed_files: []

After:
- allowed_files: ['.claude/rules/small-changes.md', 'AGENTS.md', 'CLAUDE.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/prd-os/.claude-plugin/plugin.json', 'plugins/prd-os/commands/prd-split.md', 'plugins/prd-os/skills/prd-os/SKILL.md', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/prd-os/templates/prd.md', 'plugins/prd-os/templates/review-rubric.md', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_small_change_rule.py.json', 'q-system/.q-system/capability/skeleton_only/q-system__.q-system__tests__test_small_change_rule.py.json', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_claude_md_commands_resolve.py', 'q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py', 'q-system/.q-system/tests/test_rule_path_scope.py', 'q-system/.q-system/tests/test_small_change_rule.py', 'q-system/CLAUDE.md', 'q-system/canonical/decisions.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py q-system/.q-system/tests/test_rule_path_scope.py q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py q-system/.q-system/tests/test_claude_md_commands_resolve.py', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh']
- disallowed_files: []

### 2026-12-26T20:25:13Z
Reason: GitHub went red on test_ban_override_in_place.py, which reads a text this order changes and was not in its checks. Added with the other plugin tests that read the changed texts.

Before:
- allowed_files: ['.claude/rules/small-changes.md', 'AGENTS.md', 'CLAUDE.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/prd-os/.claude-plugin/plugin.json', 'plugins/prd-os/commands/prd-split.md', 'plugins/prd-os/skills/prd-os/SKILL.md', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/prd-os/templates/prd.md', 'plugins/prd-os/templates/review-rubric.md', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_small_change_rule.py.json', 'q-system/.q-system/capability/skeleton_only/q-system__.q-system__tests__test_small_change_rule.py.json', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_claude_md_commands_resolve.py', 'q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py', 'q-system/.q-system/tests/test_rule_path_scope.py', 'q-system/.q-system/tests/test_small_change_rule.py', 'q-system/CLAUDE.md', 'q-system/canonical/decisions.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py q-system/.q-system/tests/test_rule_path_scope.py q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py q-system/.q-system/tests/test_claude_md_commands_resolve.py', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py

After:
- allowed_files: ['.claude/rules/small-changes.md', 'AGENTS.md', 'CLAUDE.md', 'plugins/kipi-dsse/.claude-plugin/plugin.json', 'plugins/kipi-dsse/commands/issue-start.md', 'plugins/prd-os/.claude-plugin/plugin.json', 'plugins/prd-os/commands/prd-split.md', 'plugins/prd-os/skills/prd-os/SKILL.md', 'plugins/prd-os/templates/issue.md', 'plugins/prd-os/tests/test_prd_split_from_linear.py', 'plugins/prd-os/templates/prd.md', 'plugins/prd-os/templates/review-rubric.md', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_small_change_rule.py.json', 'q-system/.q-system/capability/skeleton_only/q-system__.q-system__tests__test_small_change_rule.py.json', 'q-system/.q-system/scripts/change-size.py', 'q-system/.q-system/scripts/linear-dor-drafter.py', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/tests/test_claude_md_commands_resolve.py', 'q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py', 'q-system/.q-system/tests/test_rule_path_scope.py', 'q-system/.q-system/tests/test_small_change_rule.py', 'q-system/CLAUDE.md', 'q-system/canonical/decisions.md']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py q-system/.q-system/tests/test_rule_path_scope.py q-system/.q-system/tests/test_rule_files_pass_the_gate_ask_6093.py q-system/.q-system/tests/test_claude_md_commands_resolve.py', 'python3 -m pytest -q plugins/prd-os/tests/test_ban_override_in_place.py plugins/prd-os/tests/test_commands.py plugins/prd-os/tests/test_execution_discipline_wiring.py plugins/prd-os/tests/test_prd_template_runner_contract.py plugins/prd-os/tests/test_reviewer_five_rules.py plugins/prd-os/tests/test_prd_split_from_linear.py', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'bash q-system/.q-system/scripts/test/test-worker-rework-prompt.sh']
- disallowed_files: []
- run_step: python3 -m pytest -q q-system/.q-system/tests/test_small_change_rule.py
