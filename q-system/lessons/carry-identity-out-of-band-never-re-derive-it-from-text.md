---
id: carry-identity-out-of-band-never-re-derive-it-from-text
kind: pattern
title: Carry identity out of band; never re-derive it from text
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: a system knows exactly which entity an output refers to at the moment it produces that output, then discards that knowledge. Later steps try to recover it by matching names or phrases in the text. That breaks for three reasons. Rewording (by a model, a template change, or a human edit) changes the words. One name can contain another, so substring or fuzzy matching picks the wrong entity. Two distinct records can share the same display name. Improving the matcher only moves the failure to a different edge case. It does not remove it.

How to fix:
1. Find the moment of creation. For every emitted artifact (sent message, rendered line, list item, notification), identify where the code first knows which entity or rule it is about. That is usually one call before the emit.
2. Pass the identifier forward explicitly. Thread the stable ID (primary key, rule ID, item index plus version) through to the emit call. Do not rely on downstream code reconstructing it.
3. Persist it next to the artifact. Look for an existing write path that records one row or event per delivered output and accepts extra fields, then attach the ID there. Usually nothing new needs to be built. The gap is just that the ID was never handed to it.
4. Read identity back from the stored field, never from the text. Any later step (reply handling, edits, feedback, audits) looks up the ID that was stored with the artifact. Text is for humans only.
5. If an artifact is a composite, such as a post listing several items, store a structured mapping from each segment or position to its ID, not just a single ID.

How to test it:
- Feed the reader realistic transformed output, not the code's own canonical sentence. If a model or other rewriter sits in the path, do not stub it with an identity function. Use fixtures that paraphrase, reorder, truncate, or translate.
- Build entity tables that include the hard cases: names that are substrings of other names, exact duplicate names on different records, and near-duplicates. Equal and unrelated names alone will not expose inference bugs.
- Assert that resolution still succeeds when the text contains no recognizable name at all. That proves identity comes from the side channel.

Process guard: when a review flags an identity mismatch, first check whether the team already has a written lesson on this failure mode, and apply it before iterating on a better matcher. Repeated review rounds that each tweak the matching logic are the signal that identity is being inferred instead of carried.
