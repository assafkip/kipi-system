---
id: tickets-must-name-the-code-and-the-check-not-just-a-plan
kind: pattern
title: Tickets must name the code and the check, not just a plan
date: 2026-12-11
held_by: q-system/.q-system/tests/test_improve_ground_gate.py
---

Before a ticket is approved for build, require it to name the code that will change and the check that will prove the change. A plan marked approved is not evidence that any code or check exists.

The naming happens where the work happens, with read access to the repository. A filer guessing from a title alone cannot reliably name the file. The worker's pre-build step reads the repo, names the target and the existing test, and stops the build when that test already holds the lesson. A ticket that reaches a builder with neither a named file nor a named check is not ready.
