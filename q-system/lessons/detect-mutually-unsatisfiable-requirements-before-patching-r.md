---
id: detect-mutually-unsatisfiable-requirements-before-patching-r
kind: methodology
title: Detect Mutually Unsatisfiable Requirements Before Patching Round After Round
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a change goes through several review rounds, and each round fixes the objection from the previous one but brings back a problem that an earlier round had already solved. When this happens, stop patching. Treat the oscillation as evidence that the design cannot satisfy every requirement at once.

How to diagnose:
1. Write down every requirement the reviewers have enforced across all rounds as an explicit, testable statement. Typical examples are a cost or latency bound, a fail-closed or no-leak guarantee, and resistance to denial or availability attacks by untrusted parties.
2. Trace what the current design forces. A hard cap on a shared resource forces overflow. Overflow must then be handled in one of two ways: let it through, which breaks safety, or reject or evict it, which lets an attacker exhaust the shared resource and deny service to legitimate users. If every overflow branch breaks at least one requirement, the defect is in the design structure, not in the latest patch.
3. Change the structure instead of the overflow handling. Options include partitioning the capped resource by trust domain or owner so that one party cannot exhaust another's share, making the expensive per-item cost independent of item count (for example, indexed lookup instead of a scan of each stored entry), or asking the requirement owner to explicitly drop or weaken one requirement.

How to prevent recurrence with tests:
- Unit and mutation tests that each lock in one implementation choice are not enough. Each round can pass its own tests while silently breaking a requirement from an earlier round.
- Add one conjunctive property or invariant test that asserts all the requirements together on the same scenarios: the cost stays under the bound at the maximum load, every overflow path fails closed, and an untrusted actor cannot erase or block a legitimate owner's data.
- Run this combined test on every revision. A design that cannot satisfy the requirements jointly will then fail immediately, rather than surfacing as review churn.

Rule of thumb: if two consecutive fixes trade one requirement for another, write the joint invariant first and redesign until it passes.
