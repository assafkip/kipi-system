---
description: A Linear ticket is created only when it names its consumer (a fleet agent or a script) and the concrete action that consumer takes; otherwise it is logged, never filed.
paths:
  - "**/scripts/**"
  - "**/hooks/**"
  - "**/ticket-producers.json"
  - "**/*.py"
  - "**/*.sh"
---

### A ticket needs a consumer and an action (ENFORCED)

Rule-ID: RULE-2026-12-13-CONSUMER
Enforced by: ~/projects/kipi-system/q-system/.q-system/scripts/exec_ticket_gate.py, ~/projects/kipi-system/q-system/.q-system/tests/test_ticket_consumer_gate.py

Founder, 2026-12-13: "if you can provide a reason to why a ticket should be created and then if that reason shows that there isn't an agent that will work on it or there isn't anything that they would actually do ... the ticket should not have been created at all."

- A Linear ticket is created only when it names (a) its consumer, a fleet agent or a script, and (b) the concrete action that consumer takes. Nobody, the founder, or a label such as `owner:sana` is not a consumer. "Triage", "investigate" or "look into" is not an action.
- One check, `consumer_problems()` in `exec_ticket_gate.py`, judges both doors: `ensure()`, which every script create path calls, and the PreToolUse hook on every Linear connector tool that makes, changes or reopens a ticket (names in `q-system/.q-system/scripts/linear_connector.py`).
- A script's consumer and action live in its row of `q-system/.q-system/ticket-producers.json`. A `routes` entry with `consumer: null` and a `why` names a shape nobody works; it is never filed.
- Filing by hand: put two lines in the description, `Consumer: <agent or script>` and `Action: <what it changes or runs>`.
- Refused alerts are not dropped: alert-to-linear.py writes them to `~/.cache/kipi/alert-to-linear/noise.log` with `[no-consumer]`.
- Disk-low alerts and run-time spillover splits have no consumer (ASK-7043, ASK-7045, ASK-7055). They are logged, never filed.
- Not covered: chief's own filers in the chief repo (chief/linear.py), which do not load this check.

<!-- enforcement -->
```json
[
  {
    "clause": "A ticket needs a consumer and an action",
    "status": "ENFORCED",
    "exec": "q-system/.q-system/scripts/exec_ticket_gate.py",
    "config": ".claude/settings.json",
    "test": "q-system/.q-system/tests/test_ticket_consumer_gate.py",
    "note": "ENFORCED at create for every script path that calls exec_ticket_gate.ensure() and for the Linear connector's ticket tools (linear_connector.py) through the PreToolUse hook. chief/linear.py in the chief repo does not load the check.",
    "directives": 3
  }
]
```
