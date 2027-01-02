---
description: After two patches miss the same problem, patch 3 does not start; a root cause analysis of the class does.
paths:
  - "**/*.py"
  - "**/*.sh"
  - "**/*.json"
  - "q-system/output/rca/**"
---

Rule-ID: RULE-2026-12-23-SCOPE-PATCHES
Enforced by: q-system/.q-system/tests/test_rule_path_scope.py

# Three patches, then a root cause analysis

Rule-ID: RULE-2026-12-22-CORE
Enforced by: q-system/.q-system/tests/test_problem_classes.py, q-system/.q-system/scripts/problem_classes.py

Founder, 2026-12-22, by voice: "We also need to have a rule that if ... an issue keeps coming back and we keep doing patches, that after we do that 3 times, the work needs to stop and do a root cause analysis of what's causing these multiple patches, because we don't do patches, we fix things at the core." And: "before you do the fix, you need to make sure that we didn't actually already build this fix."

- The number is 3 (`MAX_PATCHES`): two patches missed and the problem came back, so patch 3 does not start.
- The count is per problem, in `q-system/.q-system/problem-classes.json`. A new ticket, PR or agent does not reset it.
- A fix counts only when the symptom printed again after the fix before it was deployed. Planned parts with no return between them are one patch.
- What starts instead: `python3 q-system/.q-system/scripts/problem_classes.py packet <class>`, then an RCA from it. The packet asks first whether the whole fix is already built.
- Work resumes when the RCA passes rca-lint and carries `Problem-class:` and `Whole fix:` lines.
- A class closes when its symptom stops printing for 7 days, never on a merge.
- Limit: work the matcher cannot place, and a class with no log line, are listed and not stopped.
