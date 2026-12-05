---
id: preflight-multi-step-verification-runs-and-pin-down-ambiguou
kind: methodology
title: Preflight Multi-Step Verification Runs and Pin Down Ambiguous Status Flags
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a verification or acceptance run is made of many sequential items, and some steps need a scarce human (an approver, an owner, someone with physical access or special credentials), do not drive the items one at a time and discover blockers as you go. That pattern turns one long run into a chain of stalls. Each defect or human request only shows up after everything before it has finished, so total elapsed time grows with the number of blockers instead of staying close to the time for a single round.

How to apply:
1. Before executing any item, run a preflight pass that lists, for every item, its preconditions: environment state, data, credentials, services, and device state. Check each one without running the item itself.
2. In the same pass, list every step that only a specific human can perform. Combine them into one consolidated request so the person can handle them all in a single session, rather than being interrupted repeatedly.
3. Fix or escalate every precondition failure found in the preflight before starting the run. Treat a run that starts with known gaps as a planning defect.
4. Make the preflight a mandatory gate in the run procedure, not an optional checklist. Record its output so later reviews can see what was known before the run started.

A second, related trap is a status flag whose meaning differs from what its name suggests. A boolean such as 'locked', 'ready', or 'offline' often reflects one specific low-level system condition. That condition may cover harmless states, such as an idle screen shield that needs no credentials to dismiss. If an orchestrator reads the flag as 'a human must intervene', it raises false escalations and waits on people for nothing.

How to apply:
1. For every status signal that triggers a decision, document exactly what underlying condition sets it and which real-world states it covers.
2. Where one signal covers several states that need different handling, split it into distinct values (for example: idle-shield vs. credential-required), or add a cheap probe that tells them apart.
3. Before escalating to a human, try the automatic remedy for the benign case, and escalate only if it fails.
4. Write down the contract between the component that produces a signal and the one that consumes it, so the interpretation is explicit rather than inferred from the name.

Outcome: blockers surface in one batch up front, human asks happen once, and escalations reflect real need rather than misread flags.
