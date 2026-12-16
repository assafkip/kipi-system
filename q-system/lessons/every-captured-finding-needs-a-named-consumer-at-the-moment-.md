---
id: every-captured-finding-needs-a-named-consumer-at-the-moment-
kind: methodology
title: Every captured finding needs a named consumer at the moment of reuse
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a system records lessons, findings, or remedies so they can be reused later, writing them down is only half the loop. A record helps only if something puts it in front of the next actor at the moment that actor is about to repeat the mistake. A store that is written to but only read for unrelated purposes is a write-only log. It can hold the exact answer while the same failure recurs.

How to apply:

1. For every capture mechanism, name its consumer explicitly. Ask: who or what reads this record, at what trigger, and what question does it answer? If the honest answer is 'nobody, unless someone thinks to search', the capture is incomplete.

2. Check the question the existing readers actually ask. Tools that read a backlog or ledger usually ask about the item itself, such as 'is it well-formed?', 'is it ready?', or 'should it be promoted?'. They rarely ask 'is this item relevant to what someone is about to do right now?'. Relevance-at-the-point-of-action is a separate read path, and it must be built on purpose.

3. Put the lookup at the decision point. Before an actor records a conclusion that tends to recur, such as 'this is impossible', 'this capability is unavailable', or 'this is blocked', require a query against prior findings that match that conclusion. Show any match, with its remedy, before the conclusion is accepted.

4. Make 'fix direction' fields name an owner. A remedy that says what should change but not which component, routine, or role will act on it is an orphan. Reject or flag findings whose fix direction has no consumer.

5. Treat a repeat occurrence that had a remedy on file as a process defect, not an individual one. The root cause is the missing path from stored knowledge to the actor, not the actor who failed to search.

6. Close the loop with a test. When you add a finding, simulate the next occurrence and confirm the finding actually surfaces without manual searching.

Heuristic: if you cannot point to the exact trigger that will retrieve a record and the exact reader that will act on it, you have documented a lesson but not learned it.
