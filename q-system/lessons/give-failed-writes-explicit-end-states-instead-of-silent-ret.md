---
id: give-failed-writes-explicit-end-states-instead-of-silent-ret
kind: pattern
title: Give failed writes explicit end states instead of silent retry counters
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When code polls or reconciles external state, reads and writes fail differently and need different handling.

1. Treat refused reads uniformly. A failed read means 'no answer yet, ask again'. Route every read through one helper that encodes this rule, so no call site invents its own meaning for a failure.

2. Do not let writes bypass that discipline. A write (triggering a job, a rerun, a mutation) that goes through a bare call tends to grow an ad-hoc state machine at its call site. Watch for 'marked means done' or 'N tries, then done'. In both, 'done' and 'gave up' share one mark, so the failure ends silently. A retry counter only delays the silent end; it does not remove it.

3. Define the closing events for a pending record before writing the retry logic. Ask: which observed facts may end a waiting record? Valid closers are external, verifiable outcomes, such as:
- the remote system confirms the action took effect;
- the target has truly moved on, confirmed by a successful read;
- an explicit, visible give-up that is surfaced to a human or an alerting path.
A count of attempts is not a closing event. Your own local note that you sent the request is not one either.

4. Hunt for every other path into the silent end. Common ones:
- Keying records too coarsely, for example one record per entity instead of one per attempt. Later attempts then get no tracking at all.
- Treating an unanswered read (auth error, timeout) as a meaningful negative answer, such as 'the target changed', and dropping the record.
- Ending the wait on your own bookkeeping instead of observed state. An error on a request the remote actually accepted then causes a duplicate send.
Write a failing test for each path before fixing it.

5. Fix the class, not the finding. When a reviewer reports one instance ('a failed write is marked done'), do not patch only that symptom. Restate the finding as a question about the class, such as 'what may end this state?', and answer that. If several reviewers flag the same spot, even as minor, take it as a sign of a structural problem rather than a narrow nit.

6. Make tests pin the right end. A test asserting that the system goes quiet after N failed attempts locks the defect in place. Assert instead that every terminal path is either a confirmed success or a visible, reported failure, and that an unconfirmed write is never closed silently.
