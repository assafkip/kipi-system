---
id: read-async-worker-results-from-durable-output-don-t-rely-on-
kind: methodology
title: Read async worker results from durable output, don't rely on delivery notifications
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an orchestrator hands work to background workers (subagents, jobs, child processes), do not treat the completion notification as proof that the result reached you. Some runtimes split notification from payload delivery. The notice can fire on time while the payload sits in a queue that only drains at certain boundaries, such as the end of a turn or the next external input. The notice may still say the result was delivered.

How to apply:

1. Make the durable artifact the source of truth. If the runtime writes each worker's full output or transcript to a file or store, and the notification carries a reference to it, put a rule in the orchestrator: when a completion notice arrives, read the result from that referenced location. Do not wait for an in-band message. Write this rule down. Don't leave it implied.

2. Don't fall back to asking the worker to resend. Re-prompting or resuming a worker to repeat its report costs time and compute. It also creates a second copy of the report that can drift from the first. A missing in-band message is a read problem, not a reason to resume the worker.

3. Don't block the orchestrator inside one long unit of work while results are due. Long sleeps or polling loops inside a single turn or transaction can hold back every delivery that is gated on that boundary. Prefer one of these:
   - Short turns that end and yield.
   - Event-driven waits.
   - Polling the durable output location directly.

4. Diagnose with queue accounting, not impressions. If deliveries seem late or lost, count enqueue against dequeue/remove events for each message type in the runtime's logs.
   - An imbalance for one type points to a delivery path that drains differently.
   - Correlate the drains that did happen with boundary events, such as stops or new inputs, to confirm the gating.
   - Before blaming the runtime, rule out your own hooks or middleware by checking whether payloads were present and intact at each stage.

5. Classify each root cause by who can fix it:
   - Environmental: platform behavior you can't change. Design around it.
   - Implicit contract: a missing rule on your side. Codify it.
   - Process: how the system was operated. Change the operating habit.
   Fix the ones you own. Don't wait on the ones you don't.
