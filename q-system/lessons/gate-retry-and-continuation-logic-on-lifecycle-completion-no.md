---
id: gate-retry-and-continuation-logic-on-lifecycle-completion-no
kind: methodology
title: Gate retry and continuation logic on lifecycle completion, not only on outcome evidence
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a system decides whether to allow another attempt (another review round, retry, iteration, or escalation), it is tempting to define the gate purely in terms of outcome evidence: 'grant another round if the last one produced findings or a change.' This silently assumes the last attempt actually finished. An attempt that crashed, timed out, or never returned produces no findings and no change, so an evidence-only gate reads it as 'nothing left to do' and refuses. If the code that judges the round's verdict shares the same premise, both checks refuse the same state and the process deadlocks or exhausts its budget with work still open.

How to avoid it:

1. Ask the lifecycle question before the evidence question. Every gate should first check 'did the previous attempt complete?' and only then 'did it produce evidence that another attempt pays off?'. An incomplete attempt needs its own explicit exit: retry the same slot, escalate, or fail loudly. It must never fall through to 'no evidence, stop'.

2. Make claim-versus-completion semantics a single, explicit contract. Decide once whether a started-but-unfinished attempt consumes budget or whether a retry reuses the open claim. Put that decision in one shared helper that every runner calls. Do not let each runner reimplement it. When parallel runners diverge (one counts at claim time, another reuses open claims), any feature layered on top will copy one behavior in its docs and the other in its code. Grep for every place that increments the counter or appends the log, and confirm they all agree.

3. Record claim and completion as separate events. That makes 'claimed, never completed' an observable state rather than an inference from missing data.

4. Test the state machine, not just the reader and the predicate. Unit tests and mutation testing on the validation logic and the gate condition will not reach states that live between events or in the environment. Add a state-machine walk: enumerate every combination of the relevant flags (for example claimed, completed, has-findings, has-delta), and for each one assert that there is a defined exit (proceed, retry, grant, or explicit failure) and that no combination is refused by every path. Also cover which specific rule refused, so a test can tell 'refused for the right reason' apart from 'refused by a different branch'. Add environment-fault cases too, such as a dependency resolver returning a path whose sibling module is missing.

5. Treat 'budget exhausted with open items' as a signal to audit the gates. When a capped loop ends with unresolved work, check first whether some intermediate state had no exit. Do not assume the work was simply hard.
