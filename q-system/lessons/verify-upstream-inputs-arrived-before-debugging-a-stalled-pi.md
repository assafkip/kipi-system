---
id: verify-upstream-inputs-arrived-before-debugging-a-stalled-pi
kind: methodology
title: Verify upstream inputs arrived before debugging a stalled pipeline
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a scheduled job, report, or sync appears stuck or produces no output, check its inputs before you investigate the job's own logic.

Steps:
1. List the upstream inputs the run depends on for the period in question. Examples include an incoming file, message, export, feed, or another job's output.
2. For each input, confirm it actually arrived for that specific run window. Check that it exists, has the expected timestamp or date, is non-empty, and is in the expected location or state.
3. If an input is missing or late, treat that as the likely cause. Follow up with the producer of that input or wait for it to arrive, rather than changing the automation.
4. Only if every input is present and valid, move on to debugging the automation itself: logs, triggers, credentials, transformation logic.

Why it works: many apparent workflow failures are really missing-input situations. A check that takes a few seconds can rule out the most common cause before an expensive investigation begins.

Make it cheaper next time:
- Have the job log or alert explicitly when an expected input is absent, so this failure is distinguishable from a logic error.

Limits:
- This only helps when the upstream sources are known and can be checked.
- It will not reveal genuine logic, configuration, or environment bugs in the automation.
- Once inputs are confirmed present, normal debugging is still required.
