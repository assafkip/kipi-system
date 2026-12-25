---
id: keep-decisions-derived-values-and-pinned-tests-from-silently
kind: methodology
title: Keep Decisions, Derived Values, and Pinned Tests From Silently Overriding Each Other
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a system's runtime behavior drifts far from a decided policy, look for three common failure modes and close each one.

1. Out-of-scope entries that hand ownership to a document are silent drops.
Teams often keep a census or checklist of decisions and mark each one as enforced in code or out of scope. If an entry is marked out of scope because a plan, doc, or meeting owns it, the checklist passes while nothing executable reads the decision. Treat 'owned by a document' as unenforced, not as handled. For every decision that sets a number the system acts on (rates, limits, volumes, thresholds), require one of two things: a code path that reads it, or an automated check that compares the running config against it. A document can be the source of truth, but something executable has to consume it. Audit existing checklists for entries whose owner is not code, and either wire each one up or flag it as an open gap.

2. Derived values need explicit, visible contracts.
When one setting is computed from another (for example, 'channel B produces one item per channel A slot'), the dependency is an implicit contract. Changing either side silently changes the other, often in a context the original value was never meant for. Make the derivation explicit: give each consumer its own named setting, or encode the relationship in one place with a comment and a test stating that B's quantity depends on A's. When you change a derived quantity, re-check that the source value is still valid for the new consumer. Tests for mirrored or paired outputs should assert both what is produced and how much, including the absolute volume, not only that the two sides match each other.

3. Tests that pin a superseded value protect the bug.
A test asserting a specific range or constant ('the engine asks for the ceiling', 'cadence == (2, 6)') makes that value hard to change. If the governing decision later changes, the test keeps the old behavior in place, and changing the value looks like breaking a test. Mitigations:
- Have tests that pin policy values read the expected value from the same decision record the policy lives in, or reference that record by ID, so a changed decision makes a stale test visible.
- Add a consistency check that fails when a pinned value contradicts a recorded decision.
- When recording a new or reversed decision, search the test suite for assertions on the affected values and update or delete them in the same change.
- Name such tests for the rule they enforce, not for the current number, so readers know what to verify against.

General checklist for any policy-governed quantity:
- Is there exactly one authoritative source for the value?
- Does running code actually read that source, or is the code merely consistent with it today?
- Is every derived consumer of the value listed and intentionally bound to it?
- Do tests assert the value against the source rather than a hardcoded copy?
- Does changing the decision cause a failing check somewhere?
If any answer is no, behavior can drift from policy with no signal at all.
