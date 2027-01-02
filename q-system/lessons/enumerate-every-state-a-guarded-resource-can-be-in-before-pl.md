---
id: enumerate-every-state-a-guarded-resource-can-be-in-before-pl
kind: methodology
title: Enumerate every state a guarded resource can be in before placing a check that serves two roles
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When one component plays two roles against a shared resource (for example, it both reports integrity violations AND is the only legitimate writer of that resource), a single check placed in its path must be designed against the full set of states the resource can be in at the moment the check runs, not just the obvious ones.

How to apply:
1. Before writing or moving the check, write down an explicit state table for the resource at that point in execution. Typical states: (a) expected and clean, (b) tampered or externally modified, (c) intentionally mid-change by the sanctioned writer itself (partial, interrupted, or being retried). Add any others specific to your system (first run, missing, stale, concurrently written).
2. For each state, write down the required outcome of the check (pass, fail, repair, retry). A check that cannot distinguish 'modified by an attacker' from 'modified by me, unfinished' will either block legitimate recovery or excuse real tampering.
3. Separate the roles where possible. Let the writer mark its own in-progress state (a marker, a journal, or a lock with intent) so the guard role can recognize sanctioned partial states instead of inferring them.
4. Every time review feedback forces you to move or reshape the check, re-walk the full state table. Do not fix only the scenario the reviewer named. Iterative point fixes that skip this step tend to trade one broken state for another and burn review rounds.

Testing discipline for each fix round:
- Prove the new behavior. Add a test that reproduces the reported finding and passes only with the fix.
- Prove the old behavior is preserved. Run, and if missing write, tests for every previously supported path that touches the same check, especially recovery paths such as 'an interrupted operation is completed by the next run'.
- Mutation testing on new branches shows those branches can fail. It does not show the existing branches still succeed, so pair it with regression coverage of the prior states.
- Keep a test per row of the state table, so moving the check later is automatically validated against all states.

Signal to watch for: if consecutive review rounds each report a different failure around the same check, stop patching. Rebuild the state table and redesign the check against all of it.
