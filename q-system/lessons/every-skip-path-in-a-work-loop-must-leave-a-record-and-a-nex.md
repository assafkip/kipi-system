---
id: every-skip-path-in-a-work-loop-must-leave-a-record-and-a-nex
kind: pattern
title: Every skip path in a work loop must leave a record and a next owner
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: In any loop that drives items toward completion (a retry ladder, escalation queue, reconciliation sweep), audit every early exit. A bare `continue` or `return` with no log line and no report entry silently removes the item from view. If sibling skips announce themselves and record why the item is waiting, the silent one is almost certainly a defect.

Why it happens: The skip condition is usually justified by an assumption about what the unit of work is, e.g. 'the parent ticket is closed, so the work is done.' That assumption may hold for some artifacts hanging off the ticket (bookkeeping, requests, attempt counters) and fail for others. Common failure: one tracking item fans out into several deliverables (one per repository, service, or environment). The tracker closes when the first deliverable lands while another is still open and stuck. The loop then skips the still-open deliverable, which is the very thing the loop exists to move.

How to apply:
1. List every exit from the loop body. For each one, require (a) a human-readable log line and (b) a structured report row naming the item, the reason, and who or what acts next.
2. Decide skip conditions on the state of the artifact the loop is responsible for (the open change, the pending job), not on the state of a parent or tracking record. Parent state can be an input, but it must not short-circuit the check of the child.
3. Treat any capped, blocked, or parked state as a terminal state that needs a named consumer. Any path out of that consumer must hand the item to another named actor (a person, a queue, a cleanup job) or record it in a visible count. Silently dropping it is not allowed.
4. When a comment justifies a skip, check that it reasons about every artifact the item carries, not just one of them.
5. Add an invariant check or periodic sweep: every open artifact of the managed kind must be owned by some process that will review, fix, merge, or close it. Report any unowned ones as defects.
6. Test with the fan-out case: one parent, several children, parent closed while one child is still open and blocked. Assert that the child stays visible and has an owner.
