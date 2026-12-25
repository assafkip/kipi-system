---
id: a-turn-ends-only-on-a-pending-trigger
kind: pattern
title: An autonomous turn ends only when a real trigger will wake it
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_rulings_held_f2.py
---

During an autonomous run a turn may end only when a background agent, a background shell job or a monitor is pending and will re-invoke the session, or when the founder asked a question that needs his answer. Text that says "continuing" or "next I'll" with no tool call in the same turn is the failure: it reads as work in flight while nothing runs.

How to apply: start the async thing first, then write the status. When nothing is gated, chain into the next unit with no status paragraph between.
