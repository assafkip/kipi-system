---
id: exercise-every-printed-remedy-and-tool-flag-before-shipping
kind: methodology
title: Exercise Every Printed Remedy and Tool Flag Before Shipping
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a check, gate, or error message tells the user how to fix or bypass a problem (e.g. "run this command to waive"), treat that remedy text as code: actually run it against the failing case and confirm the gate then passes. Remedies written from memory often reference the wrong target (wrong file, wrong key, wrong identifier) because the bypass mechanism is keyed on something more specific than you assumed.

Likewise, when a check depends on a command-line flag of an external tool (e.g. a version-control listing option), do not assume its behavior on edge cases. Construct the specific edge case your check must handle (such as files explicitly tracked inside otherwise-ignored directories) and verify the flag produces the expected output before relying on it.

Practice:
1. Before submitting a fix, identify every instruction your code prints and every tool option it relies on.
2. For each, either read the producer/consumer source that defines its semantics, or run it end-to-end on a reproduction of the case in question.
3. Add a test that executes the printed remedy and asserts the gate subsequently passes, and a test covering the tool flag's edge case.
4. Do this before requesting review, not in response to review feedback; late discoveries consume review rounds and can leave fixes pushed after final review.

Rule of thumb: if you wrote it from memory and did not execute it, it is unverified, and unverified remedies are a common cause of exhausted review cycles.
