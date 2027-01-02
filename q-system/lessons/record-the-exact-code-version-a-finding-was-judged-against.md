---
id: record-the-exact-code-version-a-finding-was-judged-against
kind: pattern
title: Record the exact code version a finding was judged against
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When findings about code are later re-checked (e.g., 'was this issue real at the time it was reported?'), the phrase 'the code at that time' is an implicit contract that often has several different meanings depending on how the finding was produced. Examples: a finding captured live corresponds to the code at capture time; a finding from a review round corresponds to the revision under review in that specific round; a finding imported in bulk later may carry a timestamp that has nothing to do with the code that was examined. If you model only one of these meanings and patch the others as misses appear, every downstream consumer keeps reconstructing the answer differently and the bug recurs.

How to apply:
1. Enumerate every source that produces findings and write down, for each, what 'the code it refers to' actually means. Treat this as an explicit contract, not an assumption.
2. Capture the precise code identifier (commit hash, revision, snapshot ID) at the moment the finding is produced, and store it on the record itself. Do not rely on timestamps as a proxy.
3. For sources where the reviewed revision cannot be known (e.g., bulk backfills), mark the field as explicitly unknown rather than inferring it, and have consumers handle 'unknown' deliberately (skip, flag, or use a documented fallback).
4. Make all readers consume the stored identifier instead of re-deriving it; centralize any unavoidable derivation in one function with per-source tests.
5. When a verification fails repeatedly for different sources, stop patching individual cases and check whether the data model is missing a field that the producer knew and the consumer needs.
