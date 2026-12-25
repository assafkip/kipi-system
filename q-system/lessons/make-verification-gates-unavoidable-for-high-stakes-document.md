---
id: make-verification-gates-unavoidable-for-high-stakes-document
kind: methodology
title: Make Verification Gates Unavoidable for High-Stakes Documents
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When documents carry factual claims to an external or high-stakes audience, automated checks only protect you if the workflow cannot route around them. Apply these practices together:

1. Scope gates to the artifact, not the location. If validation hooks only fire on certain directories or paths, any deliverable written elsewhere silently skips every check. Either force deliverables into the gated location (refuse or warn on writes outside it) or attach checks to the document type or status, wherever it lives. Make 'done' contingent on an independent claim audit having passed, not on someone remembering to run it.

2. Verify meaning, not just value. A checker that confirms a cited number exists in a source of record will happily pass a number used with the wrong meaning (for example, a row count cited as a count of distinct entities). Record how each number was computed (query, unit, deduplication key) alongside the value, and validate that the declared unit matches the computation. Add tests to analysis scripts that fail when a count is computed over rows instead of the entity it claims to count.

3. Treat inherited text as unverified. When a new version of a document reuses content from a prior version, copied sentences must be re-checked against current evidence, not grandfathered in. Diff against the previous version and route every carried-over claim through the same audit as new text.

4. Evidence first, conclusions second, and enforce it. Do not write rankings or conclusions into deliverables before the checks that support them have run; a later correctness pass that reverses claims forces rushed edits across multiple documents. Gate prose claims on a stored, verified evidence record. When corrections are needed, prefer regenerating the affected section from verified evidence over many small manual patches under time pressure, and re-run the full audit after any fix, since hurried edits introduce new errors (duplicated sentences, leftover editor notes, stale figures).

5. Encode publication constraints as machine-checkable rules. Rules like 'this entity may only be named in document X' or 'this detail must not appear in external versions' should live in a structured config that a linter enforces per document, not only in prose guidance that relies on human memory.

General principle: any rule that exists only as written guidance, or any check that runs only when invoked by hand, will eventually be skipped under deadline pressure. Convert each into an enforced gate tied to the artifact's completion state.
