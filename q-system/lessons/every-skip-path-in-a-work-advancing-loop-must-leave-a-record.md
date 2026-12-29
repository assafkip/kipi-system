---
id: every-skip-path-in-a-work-advancing-loop-must-leave-a-record
kind: pattern
title: Every skip path in a work-advancing loop must leave a record
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: when a loop exists to move items toward resolution (an escalation ladder, a retry queue, a review sweeper), every exit from the per-item body that does not advance the item must leave a visible trace: a log line, a report row, or a count. A silent skip is how items vanish from the one process responsible for them.

How to apply:
1. Enumerate every early exit in the loop body (continue, return, break). Check each against its siblings. If most announce themselves and add a report entry, a bare skip with neither is almost certainly a defect, not a deliberate exception.
2. For each skip, name the next actor: which process will pick this item up, and when? If the answer is 'none' or 'it is done', check that claim against the item the loop actually advances, not against a related parent record.
3. Check your unit-of-work assumption. Skips are often keyed on a parent entity's state (a closed ticket, a finished job), on the theory that a closed parent means finished children. That breaks when one parent fans out to several children: one ticket spawning changes in multiple repositories, one job producing several artifacts. The parent can close after the first child while the others stay open and blocked.
4. Cleanup logic that correctly ends parent-scoped state (pending questions, attempt counters) does not cover child-scoped state. Reason about each separately. A comment that justifies a skip in terms of one should not be taken as covering the other.
5. Treat a terminal or capped state as something a consumer must drain. If an item reaches a cap and every path out of the consumer either advances it, reassigns it to a named owner, or reports it, nothing gets orphaned. Any path that does none of these is a leak.
6. Add an invariant check that every open child item is owned by some process that reviews, fixes, merges, or closes it. Alert on any item no process claims.

Fix pattern: replace the silent skip with a skip that logs and reports, or better, change the condition to test the child item's own state, so open children of a closed parent stay in the loop.
