---
id: resolve-entities-across-sources-via-hard-identifiers-before-
kind: methodology
title: Resolve entities across sources via hard identifiers before labeling them new
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When classifying an actor, account, or entity as 'new' versus 'continuing' or 'pivoting' (e.g., a seller, vendor, publisher, or service operator), first consolidate its activity across every source you observe it in.

How to apply:
1. Before classification, run an entity-resolution pass across all sources or channels you collect from.
2. Link records only on hard, verifiable shared identifiers: a common contact handle, automation or bot identifier, payment or wallet identifier, account ID, signing key, or an explicit cross-reference the actor published.
3. Do not link on soft signals such as similar writing style, naming patterns, formatting, or timing alone. Treat those as leads to investigate, not as merge criteria.
4. Build the actor's history from the merged record set, then classify. An entity that looks brand new, or newly active in a category, within one source may turn out to be an established actor shifting from a different line of activity once its linked presence elsewhere is included.
5. Record the evidence for each link (which identifier, where observed) so merges can be audited and reversed if an identifier turns out to be shared, reused, or spoofed.
6. If no hard link exists, classify on the single-source view and flag the result as 'unlinked', not as confirmed new.

Why: Single-source views systematically overcount novelty and misread pivots as new entrants. That distorts trend analysis and attribution. Restricting merges to hard identifiers keeps the correction from adding false links.
