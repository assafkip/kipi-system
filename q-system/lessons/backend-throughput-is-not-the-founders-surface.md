---
id: backend-throughput-is-not-the-founders-surface
kind: pattern
title: The founder's attention is the scarce resource, not the agent's backend throughput
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Batching, energy tags and time estimates exist to protect the founder's last-mile surface: his calendar, his drafts, what he does by hand. They do not cap the agent's own work. An agent that writes "run a first batch, see what we get", "park this until we have 3 more" or "capped at 5 for now" on enrichment, drafting or sync work is spending the founder's vocabulary on a resource that is measured in seconds.

Rule: when the founder says do X end to end, do X fully. Do not split it into a first phase, a "see what works" pass or a parked remainder unless a real backend constraint binds: an API cost ceiling, a rate limit, a credit budget or the context window. Generate more than the founder will ship; the surplus is inventory, not waste.

How to apply: before any scope cut, name which constraint binds: (a) a real backend cost or limit, (b) the founder's own cognitive load on his surface, or (c) the agent's conservatism dressed as either. If (c), do the work. A schedule, timeline or cadence request separates what the agent produces (now) from when the founder publishes or acts (the only thing that gets calendar time).
