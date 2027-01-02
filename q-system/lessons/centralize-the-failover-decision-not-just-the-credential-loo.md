---
id: centralize-the-failover-decision-not-just-the-credential-loo
kind: pattern
title: Centralize the failover decision, not just the credential lookup
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a system runs work under one of several credentials or accounts and must fall back to another when one is exhausted, locked, or signed out, there are two separate decisions: (1) which credential/environment a given identity gets, and (2) after a failure, whether to switch and to which credential. Teams often build a proper chokepoint for the first decision and leave the second scattered across callers. Each new code path that launches work (interactive runs, background spawns, health probes, retries, resume or fork flows) then gets its own copy of the fallback logic, usually added only after that path fails in production. The copies drift: they classify failures differently (one switches on rate limits but not on auth refusals), compare identities differently (by config location instead of actual account, so a 'switch' can land on the same account), and some paths have no fallback at all. Outages keep recurring one path at a time.

How to detect it:
- Search version history for the fallback constant or helper name and list the commits that introduced it. Several commits that each add the same switch to one more caller, each prompted by an incident, is the signature.
- Build an inventory table of every site that selects a credential: first choice, fallback target, which failure classes trigger a switch, which do not, and how 'same account' is decided. Gaps and inconsistencies across rows are the defects.
- Flag any path that is written twice (e.g., the same resume logic duplicated in two modules).

How to fix it:
- Create one owner for the whole lifecycle: select credential, run, classify the failure, decide whether to move, pick the target, and record the outcome. Callers pass intent (identity, whether fallback is allowed, whether output was already produced) and get a result; they never implement switching.
- Define a single failure taxonomy (quota exhausted, signed out, account-switch refused, transient) and a single policy table mapping class to action.
- Compare credentials by real account identity, not by storage location.
- Make 'no fallback' an explicit, documented policy for identities that must stay pinned (e.g., because their data lives in that account), rather than an accidental omission.
- Guard against double execution: do not retry on another credential if the work already produced side effects or a response.
- Add a test or lint that fails if any code outside the owner references the fallback target or the switching helper, so new launch paths cannot reintroduce a private copy.
- Add a test per launch path that simulates each failure class and asserts the shared policy is applied.
