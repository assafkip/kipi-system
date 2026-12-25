---
id: provenance-gates-verify-who-wrote-it-not-just-that-it-passed
kind: methodology
title: Provenance Gates: Verify Who Wrote It, Not Just That It Passed
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a system is supposed to guarantee that outbound content was produced by a specific generation process (for example, a style-matched writer, an approved template engine, or a reviewed pipeline), audit the guarantee by asking a single question at every exit: does the gate prove the content came from that process, or only that the content passed a check?

Common ways the guarantee quietly erodes:

1. Side doors that issue full credentials for externally authored content. A minting path meant to unblock edge cases ("let a human-written draft through if it scores well") produces a receipt that is indistinguishable downstream from a real one: correct structure, content-bound, single-use. Every exit accepts it. The original requirement said content must be "checked against" the reference. It never said content must be "produced by" the process. Write requirements in terms of provenance when provenance is what you need, and make externally minted receipts carry a distinct, visible origin that each exit can choose to reject. Open policy questions about whether a bypass should exist at all need an owner and a deadline. Otherwise the bypass becomes the de facto policy.

2. Coverage gaps that force bypasses. If the sanctioned producer only supports some output types or channels, any gate on the unsupported channels cannot demand a producer receipt. Someone will build a bypass to unblock them, and that bypass then spreads to every channel. Before tightening a gate, list every output surface and confirm a sanctioned producer exists for each. Treat missing producers as defects, not as exceptions.

3. Checks that are weaker than their name. A check labeled "full" often contains:
   - Advisory findings that never block, so unapplied fixes and out-of-range metrics still pass.
   - Components marked not-applicable for certain output types, which silently drop out, sometimes leaving only a few hard rules.
   - Scorers that look at only part of the input (for example, a truncated prefix) or compare against a broad, mixed reference set instead of the relevant subset.
   For each check, document what actually blocks and what is only advisory, which components are skipped per output type, and what part of the input is examined. Rename the check or close the gaps so the label matches the behavior.

4. Parallel gates with different semantics. Some exits verify a cryptographic or bound receipt. Others in the same system may only recompute a score at send time. A score-only gate accepts any content that happens to score well, whatever its origin. Inventory all exit gates and make them share one verification primitive.

How to run this audit:
- Enumerate every path by which content leaves the system, including browser, API, document, and messaging exits.
- For each path, record what proof it requires: a provenance receipt, a quality score, or nothing.
- For each way of obtaining that proof, record who or what actually authored the content.
- Flag any path where an author outside the sanctioned process can obtain an accepted proof.
- Classify each finding as an implicit-contract gap (the requirement was ambiguous) or a code defect (the implementation diverged). Fix the contract wording as well as the code.
