---
id: monitor-the-behavior-not-the-bookkeeping
kind: methodology
title: Monitor the Behavior, Not the Bookkeeping
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a user-facing service can fail silently (returns nothing useful while still running), make sure at least one automated check exercises the real behavior on a schedule. Do not rely on proxies such as job receipts, closed tickets, or process liveness.

How to apply:

1. Audit what each monitor actually measures. For every existing check, write one line: 'this fires when X.' If X is 'a job wrote an artifact,' 'a ticket closed,' or 'a process is up,' it is a bookkeeping check. Ask directly: does any check send a real request to the service and judge the answer? If none does, a user will be your detector.

2. Separate gates from probes. A gate reads evidence (for example, it reopens work that lacks a fresh pass record). A probe produces evidence (it calls the live system and records pass or fail). Gates are useless without a probe feeding them. Name each component as one or the other, and confirm something produces every record a gate consumes.

3. Scope probes to the thing that can break, not to open work items. A probe that only runs when a ticket is flagged will never notice a component that breaks with no ticket open. Run probes on a fixed schedule across the whole inventory of live components, and also on demand for specific changes.

4. Treat 'merged' and 'installed' as different states. Shipping a scheduled job's code does not register or run it. Done criteria for any monitor must include:
   - proof it is registered in the scheduler (list the scheduled jobs and see it);
   - proof it has run at least once on its own;
   - proof it produced a record.
   Do not close the work item on merge.

5. Verify by counting real outputs. After rollout, check the probe's output log. Confirm the record count grows on the expected cadence and that the earliest records come from the automation, not from manual runs. A log filled only by people running things by hand means the automation is not running.

6. Make sure alert suppression can't hide a total outage. Flood caps and dedup rules should collapse repeats into a summary such as 'N failures across M components since T.' They should never drop the signal entirely. Escalate when the failure rate is high or failures persist past a time threshold. Test the suppression path by simulating a widespread failure.

7. In post-incident analysis, ask 'why did no check catch this before a human did?' as its own root cause, separate from why the service broke. Classify each answer as a missing test, a process gap, or an implicit contract, such as one component assuming another produces its inputs.
