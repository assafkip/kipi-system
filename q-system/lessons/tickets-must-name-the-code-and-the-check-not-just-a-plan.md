---
id: tickets-must-name-the-code-and-the-check-not-just-a-plan
kind: pattern
title: Tickets must name the code and the check, not just a plan
date: 2026-12-11
held_by: q-system/.q-system/tests/test_exec_ticket_gate.py
---

Before a ticket is approved for build, require it to name the code that will change and the check that will prove the change. A plan marked approved is not evidence that any code or check exists.

The gate refuses a ticket that names no code path or no check, at creation and in the open-board sweep. A filer guessing from a title alone cannot reliably name the file. When the code or the check cannot be named, the ticket is not ready.
