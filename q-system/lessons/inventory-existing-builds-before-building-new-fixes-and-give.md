---
id: inventory-existing-builds-before-building-new-fixes-and-give
kind: methodology
title: Inventory existing builds before building new fixes, and give every wait a reason and a working exit
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Recurring problems are often already partly solved by work that exists but was never fully switched on, was built for a neighboring problem, or was abandoned before it merged. Run a periodic inventory to find that work before you build anything new.

How to run the inventory:
1. Frame it as an inventory, not a root cause analysis. Its job is to list what exists and how it relates to each problem class. Skip RCA format checks for it on purpose, and say so at the top.
2. Lead with short, direct answers to the questions being asked. Did we build something we are not using? Did we build a complete fix? What is the most common kind of reusable asset? What was thrown away? Why does this keep happening? Put the evidence after.
3. Sort every find into buckets:
   - Working but only partly enabled. These are the cheapest wins: turn them on fully.
   - Built for a different purpose but adaptable. These are usually the largest group and need adaptation work.
   - Abandoned: closed or never merged. Record why. Closures caused only by inactivity timers are not rejections. Reconsider them first.
   - Complete fixes. Say explicitly when none exist, so nobody assumes coverage.
4. Check the tool that is supposed to prevent duplicate work. A "has this already been built?" check is only as good as its catalog. If it can only recognize a handful of items, it will miss most prior work. Grow its catalog from the inventory results.
5. When a request contains an ambiguous word, such as a likely transcription error, state how you read it and why, then proceed.

How to audit waits and holds:
1. List every hold or wait state in the system.
2. For each one, record four things:
   - Why the wait exists.
   - What condition releases it.
   - Which code releases it.
   - When that code next runs.
   A list of release handlers that leaves out the reason and the schedule is incomplete.
3. Look for waits whose release check cannot actually test anything. For example, items parked on a missing prerequisite with no way to detect that the prerequisite arrived. Measure them: how many are parked, how many the last run released, and how many have no testable condition.
4. Flag every wait whose only real exit is a timeout or expiry clock. A clock that silently decides the outcome is a hidden policy. Either give the wait a testable release condition or make the timeout an explicit, documented decision.
5. Keep the reason-and-exit list in one place and treat a missing entry as a defect.

The principle: before adding new machinery, prove that the existing machinery is fully on, reusable, or deliberately retired. Every wait should be able to answer why it is waiting and what will end it.
