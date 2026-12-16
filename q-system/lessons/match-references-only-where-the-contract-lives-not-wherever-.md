---
id: match-references-only-where-the-contract-lives-not-wherever-
kind: pattern
title: Match references only where the contract lives, not wherever an identifier appears
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When building an automated rule that infers meaning from an identifier appearing in free text (e.g., deciding a commit resolves a ticket because the ticket id is mentioned), first enumerate every reason that identifier can legitimately appear. A single id in a commit message may mean: (1) this change works on / resolves the item; (2) this change captured or records a finding about the item (often pasted into the body); (3) this change merely references related work (roll-ups of merged changes, 'see also', 'sibling', 'follow-up to'). A rule that models only the first reason will over-match on the others and produce false positives.

How to get precision on the first attempt:
1. Inventory mention reasons. Sample real messages and classify every occurrence of an id by why it is there. Do not assume one meaning.
2. Find the actual contract. Identify the one convention the team really enforces or consistently follows (e.g., 'the subject line names the item the change works on'). Distinguish what a validator technically accepts (an id anywhere) from what people actually write (an id in a specific position). The behavioral convention, not the permissive validator, is the contract to key on.
3. Scope the match to the contract's location. If the contract lives in a specific field or position (subject line, a structured trailer, a dedicated header), match only there. Treat ids in bodies, quoted text, and roll-up lists as non-signals by default.
4. Add explicit negative cases to tests: messages where the id appears only in the body, in merge/roll-up summaries, in 'related'/'see also' lines, and in captured notes. Assert none of them trigger the rule.
5. Prefer explicit markers when ambiguity remains: if the location alone is not decisive, require a keyword or structured trailer (e.g., 'Fixes:') rather than broadening the search area.

Warning sign: if successive revisions keep adjusting which parts of the text are scanned, stop iterating on heuristics and re-derive the rule from the documented or de facto contract.
