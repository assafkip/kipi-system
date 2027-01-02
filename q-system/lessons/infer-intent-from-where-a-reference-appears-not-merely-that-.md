---
id: infer-intent-from-where-a-reference-appears-not-merely-that-
kind: methodology
title: Infer intent from where a reference appears, not merely that it appears
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When building an automated rule that derives meaning from references in free-form text (e.g., deciding that a change 'resolves' an item because the item's identifier shows up in a message), first enumerate every reason a reference can appear. A single identifier is often mentioned for several distinct purposes: to declare the item being worked on, to record provenance (where a finding or note came from), and to cross-reference related work (roll-ups, 'see also', sibling links). A rule that treats any mention as the primary intent will produce false positives, and iterating on heuristics over the whole text tends to take several rounds without converging.

How to get it right the first time:
1. List the mention types. Sample real data and classify each occurrence by purpose before writing the rule.
2. Find the actual contract. Identify the one convention that reliably carries the intent you care about. Check both the written rule and the observed practice: an enforcement check may be lenient (accepting the reference anywhere) while the team consistently places it in one structured position. The convention people actually follow is the signal to key on.
3. Scope the rule to that position. Match only the field or location that carries the contract (e.g., a summary/subject line) and ignore secondary regions (bodies, footers, quoted or generated text) where incidental mentions accumulate.
4. Treat other mentions as different relationships. If provenance or cross-references are useful, model them as separate, explicitly named signals rather than folding them into the primary one.
5. Validate precision against counterexamples. Build a test set that includes each non-primary mention type and confirm none trigger the rule.
6. Write the contract down. Record the implicit convention as an explicit rule so future automation doesn't have to rediscover it.

Root-cause lesson: when a deterministic rule needs repeated precision fixes, the problem is usually an unmodelled implicit contract, not a weak pattern. Name the contract before tuning the matcher.
