---
id: close-the-input-alphabet-instead-of-deny-listing-spellings
kind: methodology
title: Close the input alphabet instead of deny-listing spellings
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a content filter keeps being bypassed by new spellings of the same forbidden identifier or phrase, stop patching variants one at a time. Separators, look-alike characters, invisible characters, and encodings form an unbounded space, so a deny-list of spellings never closes.

How to apply:

1. Normalize first, then restrict the alphabet. Decode the input once (exactly once, so double-encoding is not silently accepted). Then reject anything outside a small, closed character set, such as printable ASCII, for the field in question. After that, the word check sees exactly what a human reader sees, and the whole class of encoding and look-alike bypasses is gone in one rule. Make this the first-round design, not the third.

2. Check the property the reader experiences, not individual items. If a forbidden phrase can be split across two list items, two path segments, or two tokens, a reader still sees one sentence. Run the match over a sliding window of the joined, normalized text, not per token or per field.

3. Before each fix round, reread earlier root-cause analyses and their stated fix direction. Under pressure to stop a specific bypass, it is easy to reintroduce a design that was already rejected. For example, applying a broad prose deny-list to structured identifiers causes many false refusals. Then probe the candidate fix for both false negatives (bypasses) and false positives (legitimate inputs refused) before shipping.

4. Budget review capacity for design churn. If the review cap or delta-review allowance is spent on round one, later rounds go unreviewed. When repeated probes keep finding bypasses, the design has not settled. Do not use any path that carries a prior approval forward onto a new revision without a fresh review. Escalate for review capacity or pause instead.

5. Signal to change axis: if two consecutive rounds each patch a new variant of the same class, stop enumerating. Look for a rule that removes the whole class, such as a closed alphabet, canonicalization, or an allow-list.
