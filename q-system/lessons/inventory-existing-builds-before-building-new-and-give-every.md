---
id: inventory-existing-builds-before-building-new-and-give-every
kind: methodology
title: Inventory existing builds before building new, and give every wait a reason and a release check
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a class of problems keeps recurring, take an inventory of what has already been built before you design a new fix. Many teams already own partial answers that were never fully switched on, were built for a neighboring problem, or were abandoned before merge.

How to run the inventory:
1. Search everything ever built against the problem class: merged and active work, merged but partly enabled work, and closed or unmerged work.
2. Sort each item into one of these buckets. Working and fully applied. Working but only partly enabled. Built for another purpose but adaptable. Discarded.
3. For each discarded item, record why it was closed. Separate deliberate rejections from items that expired through inactivity. Auto-closure from staleness is not a verdict on merit. Review those items again before you rebuild the same thing.
4. State plainly whether any existing item solves the class completely. Partial coverage is common. Do not present it as a full fix.
5. Turn on and finish the partly enabled pieces first. They usually give the cheapest gains.

Make the reuse check structural. If you have a "did we already build this?" gate, measure how many things it can actually recognize. A gate that knows only a small fixed list will miss most prior work while still looking active. Extend its catalog as part of normal delivery, so that every new capability is registered when it ships.

Apply the same audit to waits, holds, and parked items. For every kind of hold, a registry should record four things:
- the reason the wait exists
- the exact condition that releases it
- the component that evaluates that condition
- when that component runs next

Then look for these failure modes:
- **Holds with no testable release condition.** Each evaluation run clears nothing, so items sit until a generic timeout decides their fate. Every hold needs a check that can be executed. If none is possible, treat it as a backlog item with an owner, not as an automatic wait.
- **Holds released only by elapsed time.** A clock is not a reason. Write down why that duration is correct, or replace the clock with a real condition.
- **Registries that map holds to release code but omit the reason and the schedule.** Add both fields, so anyone can answer "why is this waiting, and when will it be rechecked?"

Check regularly how many held items each evaluation run actually releases. A run that consistently releases zero suggests the hold's release check is not doing anything.

If a request contains an ambiguous term, such as a word that may be a transcription error, state your interpretation explicitly before you answer.
