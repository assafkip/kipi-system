---
id: check-blocking-preconditions-before-spending-a-run-and-give-
kind: methodology
title: Check blocking preconditions before spending a run, and give capability blocks an exit
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated agent or job runs against a gated resource (a quota, a usage limit, a permission hook, an external capability), where the gate is checked matters as much as the gate itself. Some lessons:

1. Check readable preconditions at the start, not at the final step. If a gate is enforced only at the last action (for example, a hook on the publish/push step), each run spends its full budget (reading context, making changes, running tests) before it finds a condition that was already true and readable when it began. Repeated runs then pay the full cost again just to learn the same fact. Add a cheap pre-flight read of every gate that can refuse the final action. If it would refuse, abort or park immediately. Keep the late enforcement as a backstop, not as the main way of finding out.

2. Use timestamps to decide whether a failure was knowable up front. If the refusal's evidence predates the start of the run, the failure was preventable at minute zero. Classify it as a process/ordering defect, not as bad luck from the environment. In a postmortem, separate the trigger (the environmental condition) from what multiplied its cost (the process ordering).

3. Every block needs an exit path. Ask how it clears. Automatic unblocking usually depends on a probe: a re-testable check that confirms the capability now exists. Some capabilities can't be expressed by your probe vocabulary, especially conditions inside the execution harness itself, such as a runtime hook policy that only exists inside the agent environment. For these, don't write an approximate probe that passes outside the real environment. It will falsely unblock the work, which then fails again. Record 'no probe' honestly. But recognise what follows: with no probe, the block can only clear on a timer or by hand. Such blocks may sit for a long time after the condition is fixed, or expire while it still holds. Name this as a class-wide property affecting every item gated this way. Then either extend the probe vocabulary to cover the harness, or require an explicit human or system signal to clear these blocks.

4. Scheduling must respect parked state. A work picker should not re-offer an item parked on a capability block unless the blocking condition has changed. Re-offering it with the condition unchanged guarantees another wasted run. Key re-offer eligibility on evidence of change (probe pass, explicit clear signal, changed gate reading), not on elapsed time or queue position alone.

5. In multi-cause postmortems, tag each cause by class: environmental trigger, process/ordering, or implicit contract (an unstated assumption between components). This makes clear which fixes stop recurrence and which only treat the symptom.
