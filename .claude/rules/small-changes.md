---
description: A PR stays under the size limit and a bigger ticket lands in parts; a fault a review names is looked for everywhere.
paths:
  - "**/*.py"
  - "**/*.sh"
  - "**/*.js"
  - "**/*.ts"
  - "**/*.tsx"
  - "**/*.json"
  - "**/*.yml"
  - "plugins/**"
  - ".prd-os/**"
---

Rule-ID: RULE-2026-12-25-SCOPE-SMALL
Enforced by: q-system/.q-system/tests/test_rule_path_scope.py

# Small changes, and one fault fixed everywhere

Rule-ID: RULE-2026-12-25-SMALL
Enforced by: q-system/.q-system/scripts/change-size.py, q-system/.q-system/tests/test_small_change_rule.py

Founder, 2026-12-25: "bulid this into the instructions for all ticket work for all repos and enforce that in code". And: "shouldnt a fix be looked for everywhere so this doesnt happen?"

- Keep each PR under 300 changed lines, tests counted. The number is `PR_MAX_LINES` in the script `change-size.py`, held by the test above. Not counted: `.prd-os` records, lock, generated and vendored files, deleted or moved files.
- A bigger ticket lands in parts, one after the other. Each part has its own tests and works alone. Cut it before you build. Write them into the ticket's Definition of Ready under `**Parts:**`, never under "Not doing", one line per part in build order: `- [ ] Part 1: <outcome; its files; its check>`. The script `exec_ticket_gate.py` reads these lines, and the ticket stays open until the last one is ticked.
- When a review names a fault, look for the same fault everywhere and answer each place: fixed, or not the same and why.
- Judged per ticket: all review rounds and hours until it is live, not per PR.
- The script `pr-review-agent.sh` refuses the first review of a bigger PR and tells the agent that opened it how to cut it. A PR opened before the rule, and a later round, go on.
- A change that truly cannot be cut: one line `Size-exception: <why, 30 characters or more>` in the PR text. Every exception is counted.
