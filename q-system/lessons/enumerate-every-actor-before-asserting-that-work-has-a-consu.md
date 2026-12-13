---
id: enumerate-every-actor-before-asserting-that-work-has-a-consu
kind: methodology
title: Enumerate every actor before asserting that work has a consumer
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you build a guard that refuses to let work sit waiting unless something will act on it, the guard is only as good as its list of possible actors and its definition of 'will act'. Reviews tend to fail here in a predictable way. Each reviewer reads the diff, the diff contains only the actors its author thought of, and so each round finds one more missing actor. You can hit a review-round cap and still be finding new major issues in code everyone has already read.

How to avoid it:

1. Build the consumer list from the whole system, not from the one actor you had in mind. Before writing the check, list every scheduled job, worker, triage process, owner-bot, and periodic script that can pick up, modify, or close the kind of item in question. Get the list from the scheduler configuration and the job definitions, not from memory. Put the list in the change description and in a test fixture, so reviewers check the list instead of rediscovering it.

2. Test the refusal text against each actor. For every actor you listed, ask whether the guard's 'no consumer' verdict is actually true for that actor. If any actor would act, either the guard must recognize it or the message is wrong.

3. Bound 'has a consumer' in time and capacity. A job that processes a few items per run out of a backlog of thousands only consumes those few. Define the predicate as 'will act within a stated window, given its per-run cap and schedule'. Read the cap and schedule from the job's real configuration rather than hard-coding them. Without this bound, adding a capped job to the consumer list quietly brings back the starvation problem the guard was meant to prevent.

4. Ship the guard together with its caller. A gate with no invocation site is the same defect it was written to remove, just one layer up. Wire it into the actual entry points, using whatever language or runtime the waiting processes use. Do not defer 'who calls this' as a later integration task. If every review round raises the same issue as non-blocking, promote it to blocking.

5. Treat a repeated or round-over-round reviewer finding as a signal about the method, not just the code. When each round finds a new instance of the same class of gap, stop patching instances. Go back and do the enumeration step systematically, then re-review against the complete list.
