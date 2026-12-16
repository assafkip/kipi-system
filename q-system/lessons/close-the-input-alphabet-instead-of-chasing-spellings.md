---
id: close-the-input-alphabet-instead-of-chasing-spellings
kind: methodology
title: Close the Input Alphabet Instead of Chasing Spellings
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When building a content filter (for example, rejecting forbidden phrases in identifiers, slugs, or free text), avoid the trap of patching bypasses one spelling at a time.

1. Normalize, then restrict the alphabet. A deny-list of variant spellings over an open character set never closes: separators, look-alike characters, invisible characters, and layered encodings are effectively unbounded. Instead, decode the input once to a canonical form and then reject anything outside a small, closed alphabet (e.g., printable ASCII). After that, the phrase check operates on exactly what a human reader sees, and an entire class of encoding bypasses disappears with one rule. Make this the first design, not the last.

2. Check the property the reader experiences, not the unit the parser produces. A phrase split across adjacent items, fields, or path segments still reads as one sentence. Run the phrase check over a sliding window of the joined, normalized text rather than over each token or segment in isolation.

3. Re-read prior root-cause findings before each fix round. When iterating under pressure, it is easy to reintroduce a design that a previous analysis already rejected (e.g., applying a broad prose deny-list to short identifier segments, which produces many false rejections). Before each new round, reread the recorded fix direction and explicitly confirm the new change does not contradict it. Probe for false positives as well as bypasses.

4. Budget review capacity for design churn. If review cycles are capped, a design that keeps changing can outrun its reviewers, leaving later rounds unreviewed. Do not use shortcuts that carry forward an earlier approval to unreviewed code, especially when consecutive probes keep finding bypasses; that pattern signals the design itself has not settled. Pause, settle the design (step 1), and obtain a fresh review.

Heuristic: if you have patched the same filter more than once for a new spelling variant, stop and change the axis, constrain the input space rather than enumerating bad inputs.
