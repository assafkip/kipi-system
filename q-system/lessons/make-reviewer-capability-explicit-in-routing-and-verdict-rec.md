---
id: make-reviewer-capability-explicit-in-routing-and-verdict-rec
kind: pattern
title: Make reviewer capability explicit in routing and verdict records
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When automated review is routed across several model 'seats' (primary, fallbacks), treat what each seat can actually do as first-class data, not an implicit assumption.

1. Declare capability per seat in the routing config. Next to each reviewer entry, record whether it has tools: can it open files, run commands, execute tests, read the full diff? Have the router read this field, so a job that needs tools is never sent to a seat that lacks them. Otherwise it should fail loudly or escalate.

2. Separate model limits from invocation limits. A model may have no tools only because of how it is called, for example a plain chat API call instead of an agent harness. Write down why each seat is invoked the way it is, and link the reason to the original error.

3. Re-test workarounds when their cause is found. If a capability was removed because of a vague error, and that error is later traced to an unrelated fix (budget limits, schema problems), check every path that took the workaround, not just the one that was fixed. Give each workaround an owner and an expiry or re-check trigger, so it does not quietly become the default when the primary seat runs out of capacity.

4. Record capability in every verdict. Each review result should carry the seat used, whether it had tools, and a 'degraded' flag based on actual capability, not on how far down the fallback list the seat is. Check the flag's direction: a fallback with full tools is not degraded, and a primary-order seat without tools is.

5. Make downstream gates read capability, not only the verdict word. Merge signals, auto-merge triggers, and convergence logic should require an approval from a capable reviewer for work that needs verification. A tool-less approval should give a weaker status, such as advisory or needs-verification, and should not arm automation.

6. Watch for the symptom. Work that is built, hits a review-iteration cap, gets closed, and is then filed again as new tickets often means reviewers cannot verify the work. Alert when closures at the cap or re-filings rise, and correlate them with which seat reviewed.

General rule: any implicit contract about what a component can do should be an explicit field. Producers should set it honestly, and consumers should check it before trusting the output.
