---
id: detect-mutually-unsatisfiable-requirements-before-iterating-
kind: methodology
title: Detect Mutually Unsatisfiable Requirements Before Iterating on Patches
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change goes through repeated review rounds in which each fix satisfies one requirement but breaks another that an earlier round had satisfied, stop patching. Treat that pattern as a sign that the design cannot meet all the requirements at once.

How to recognize it:
1. List every requirement the reviewers have raised across all rounds. Typical ones are a performance or cost bound, a safety property such as failing closed with no data leak, and an availability property such as an outside party being unable to erase or deny legitimate data.
2. Look for a forcing mechanism in the design. A fixed-size cap per input source is a common one. A cap guarantees an overflow condition. Then ask what overflow must do. If every possible overflow behavior breaks at least one requirement, for example failing open leaks data while failing closed lets an attacker blank legitimate results, the requirements cannot all hold under this design.
3. Measure the cost driver that motivated the cap, for example how latency scales with the number of stored entries. This tells you whether the cap is truly needed or whether a different structure would remove the need for it.

What to do instead:
- Redesign so that the forcing mechanism goes away. Options include partitioning state so that an untrusted party cannot fill a trusted party's quota, keying limits by trust domain rather than by a shared source, or changing the algorithm so its cost does not grow with the stored set.
- If no design satisfies all the requirements, escalate. Make an explicit, documented decision about which requirement gives way and under what conditions, rather than letting review rounds swing between the options.

Testing practice:
- Tests that pin each individual implementation choice, including mutation-tested ones, do not stop regressions across rounds. Each new patch passes its own tests while quietly dropping a requirement that an earlier round established.
- Write one combined property or invariant test that states all the requirements together. For example: under adversarial overflow, no unauthorized data is exposed, legitimate data still survives, and cost stays within the bound. Run it against every candidate fix. If no candidate can pass it, you have proof that the design must change.
- Add each requirement to this combined test as soon as it is identified, so that later rounds cannot silently violate it.

Process rule: if the same change reaches a second round in which a fix breaks something previously fixed, write the full requirement set down as a single statement and check whether it can be satisfied at all before writing another patch.
