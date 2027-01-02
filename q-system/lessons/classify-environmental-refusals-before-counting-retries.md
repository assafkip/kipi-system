---
id: classify-environmental-refusals-before-counting-retries
kind: pattern
title: Classify Environmental Refusals Before Counting Retries
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated worker runs a task and the run ends without producing its expected artifact, do not record a generic 'no output' failure. Record the specific reason. Pass that reason up to every layer that decides on retries and escalation.

How to apply:

1. Make refusals structured, not just logged. When a precondition check, guard, or hook blocks the work, it should return a distinct exit status or write a machine-readable reason, such as the check's name and its category. A warning in a log, followed by a fall-through to a generic 'succeeded but produced nothing' path, loses the information.

2. Keep separate outcomes for 'environmental refusal' and 'empty run'. An environmental failure means a missing credential, a missing environment variable, a wrong runtime context, or a blocked guard. Retrying cannot fix it, so stop at the first attempt and raise it to a human or to an environment fix. Retry only failures that are plausibly transient or code-level.

3. Store the exact reason in the attempts ledger. Retry counters, stuck detectors, and escalation ladders should all read the same specific reason. If they see only 'no output', they will treat the task as new work: they reset attempt counts, assign fresh runners, or split it into follow-up tasks. Those follow-up tasks then hit the same blocker, which multiplies one missing variable into a system-wide stall.

4. Guard against escalation loops. Before an escalation step resets attempts or spawns derived tasks, check whether the previous failure was environmental. If it was, do not reset or split. Pause dispatch for anything that depends on the same environment until the environment is fixed.

5. Treat execution-context changes as contract changes. If a routing or tooling change moves a side-effecting step into a different process, keep in mind that the new process may run under a different supervisor, a different shell initialization, or a different user environment. Committing, pushing, and calling APIs are examples of side-effecting steps. Write down which environment variables and credentials the step needs. Add a test that runs the step in the real production context, not in an interactive shell that loads profile files the production context never loads.

6. Check existing guards against new contexts. When the execution context changes, list the checks that can now block the moved step. Confirm that each one is satisfied in the new context.

Outcome: one missing environment variable is caught on the first attempt, with a clear reason, and does not consume every retry and spread through the escalation machinery.
