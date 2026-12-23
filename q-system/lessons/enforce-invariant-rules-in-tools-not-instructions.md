---
id: enforce-invariant-rules-in-tools-not-instructions
kind: pattern
title: Enforce Invariant Rules in Tools, Not Instructions
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a rule must hold on every run without exception, enforce it inside the tool or interface that performs the action rather than relying on agent or operator instructions to remember it. Instructions are advisory: across many runs, agents will drift, reinterpret, or forget them, especially when the triggering condition recurs (for example, a recurring alert that nobody acts on getting re-reported again and again). Instead, put the constraint at the choke point: make the action tool itself refuse, cap, or deduplicate when the rule would be violated (e.g., a creation tool that rejects new items during a run, enforces a per-run quota, or checks for existing equivalents before creating). Return a clear message when the guard trips so the caller understands why the action was blocked. Verify by running again and confirming the unwanted action count drops to zero. Reserve this approach for invariants you need held every single time; for one-off or situational guidance, plain instructions are sufficient and cheaper than adding code-level guards.
