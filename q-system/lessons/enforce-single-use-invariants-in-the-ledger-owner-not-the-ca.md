---
id: enforce-single-use-invariants-in-the-ledger-owner-not-the-ca
kind: pattern
title: Enforce single-use invariants in the ledger owner, not the caller
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a resource may be consumed only once per authorization (a one-time approval, token, voucher, or exception), the rule must be enforced by the component that owns the record of consumption. Do not enforce it in the entry points that happen to call that component.

Failure pattern: the guard is written as argument checks, help text, or command construction in a front-end layer. Any other caller, or a direct call into the core function, skips it. Review fixes that move the guard to another spot in the same front-end layer only shift the gap. The next probe goes around it again. If a review round relocates a guard instead of moving it to the owner, treat that as a sign the guard is in the wrong layer.

How to apply:

1. Locate the owner. Find the single module that reads and writes the consumption record. Put the check-and-mark step there, as one atomic operation: verify the authorization is unspent, perform or record the consumption, mark it spent. Every path that consumes must go through this function. Keep caller-side checks only as friendly early errors, never as the enforcement.

2. Let the owner mint identity. Never accept a caller-supplied uniqueness key (attempt ID, nonce, delivery ID) as proof that an operation is new. The party you are constraining can choose to reuse or vary that key. Only the owner sees every earlier consumption, so only the owner can issue or validate the identifier. Callers may supply an idempotency key for their own retries, but the owner decides what it maps to.

3. Make lookups state-aware. A function that finds "the authorization for X" must filter by state, for example returning the first unspent match rather than the first match. Otherwise a spent record hides a valid newer one. Recovery advice such as "grant another approval" then silently cannot work. Check that every remediation message your system prints is actually achievable.

4. Test the multiplicities your fixtures avoid. Add cases with zero, one, and several authorization records for the same subject, in mixed states (spent then unspent, unspent then spent). Add an adversarial test that calls the core function directly and tries to consume twice with the same and with different caller-supplied keys. The core function, not the CLI, must refuse.

5. Make static policy checks follow data flow. If a lint or gate detects "this code performs a consuming call" by matching tokens that appear together in one literal, it will miss the common conditional form where a flag is appended separately. Analyze how the argument list is built across statements, or better, have the owner expose an explicit API that the gate can detect.

6. Test against the real artifact. Do not assert against a hand-written guess of code that lives elsewhere. Pin a real sample, or run the check against the actual consumer.

Rule of thumb: an invariant lives where the state lives. If bypassing a guard only requires calling one layer deeper, it is documentation, not enforcement.
