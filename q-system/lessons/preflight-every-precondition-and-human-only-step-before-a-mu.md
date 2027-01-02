---
id: preflight-every-precondition-and-human-only-step-before-a-mu
kind: methodology
title: Preflight every precondition and human-only step before a multi-step live run
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a live end-to-end run drives a sequence of steps, scenarios, or checklist rows, don't discover problems one at a time as each row executes. Before driving the first row, run a preflight pass. (1) List every row and, for each, its preconditions: environment state, credentials, data fixtures, device or display state, permissions, and dependencies on earlier rows. (2) Check each precondition you can check automatically, and collect all the failures into one report. Don't stop at the first one. (3) Find every step that needs a specific human, such as an approval, a physical action, a secret only they hold, or a manual login. Send those requests as a single batch up front, with the expected timing, so the person isn't interrupted repeatedly. (4) Start the run only when the preflight is green, or when every remaining gap is explicitly accepted. Without this, defects and human asks come in series, and each one adds a full round-trip of latency. A run that should take hours can stretch to a day or more.

A related failure is implicit contracts on status signals. A helper that reports a boolean such as 'locked', 'offline', or 'unavailable' often gets that value from a lower-level API whose meaning is broader than the name suggests. For example, a 'session locked' flag may also read true when the screen is only asleep. If an orchestrator treats that flag as 'requires human intervention', it will escalate things it could have fixed itself. To prevent this: document exactly what each status flag is derived from and which states produce it. Split ambiguous states into distinct values, such as asleep, locked, or logged out. Have the orchestrator first try an automatic remediation, such as waking the display, then re-check before escalating to a person. Add a test that covers each underlying state so the mapping can't drift.
