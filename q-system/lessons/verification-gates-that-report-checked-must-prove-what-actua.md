---
id: verification-gates-that-report-checked-must-prove-what-actua
kind: methodology
title: Verification gates that report 'checked' must prove what actually ran
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a quality gate reports content as verified when only part of the check executed, or only part of the content was examined. Three independent failure modes usually combine to cause this.

1. One name covering two different checks. When a single informal term ("the review", "the lint pass") refers both to a lightweight built-in check and to a fuller, configured set of required checks, each consumer defines "done" from whichever version its own spec mentioned. Specs get copied, so the smaller definition spreads. Repository or module boundaries can make it worse by leaving some consumers no way to reach the full set, so the partial check becomes the only one they can run.
How to fix:
- Give each check a distinct name.
- Make every exit point declare, in code, which named check set it requires.
- Load the required parts from one canonical manifest rather than restating them in tickets.
- Where a boundary blocks access to the manifest, expose the manifest through an explicit interface. Do not let each side reimplement a subset.
- Add a test asserting that every exit point resolves to the full manifest unless it is explicitly and visibly marked as partial.

2. A required part that did not run is treated as a note instead of a failure. Gates often separate blocking findings from advisory ones (for example, subjective style judgments that should never block). Outages, skipped steps, and steps that measured nothing then get filed with the advisory items, so the gate prints "not checked" or "unavailable" and still passes. If this lives in a shared engine, every consumer inherits the fail-open.
How to fix:
- Model three outcomes per required part: passed, failed, and did-not-run.
- Treat did-not-run as a refusal by default.
- Keep advisory severity only for findings that were actually measured.
- Fix the behavior in the shared engine, not per consumer.
- Test that it fails closed by injecting an outage into each required part and asserting the gate refuses.

3. Exemptions decided by labels. If a gate checks only content it believes is in scope and exempts the rest by some label, every wrong label becomes a hole. Labels include inclusion lists, per-item flags, inline markers, provenance attributes, dates, file age, or naming conventions. The symptom is iterative: each review round finds one more mislabeled item, and the labeling scheme keeps getting replaced.
How to fix:
- Invert the default so everything is checked unless it is positively proven exempt.
- Base the proof on an authoritative, verifiable record, not on heuristics such as names or timestamps.
- Report exempted items explicitly, with the evidence for each exemption, so they can be audited.
- Periodically sample exempted items and run the full check on them to measure how often labels are wrong.

General rule: a "verified" result must state which check set ran, confirm that every required part executed, and confirm that every in-scope item was covered. Anything less should be reported as unverified, not as passed with notes.
