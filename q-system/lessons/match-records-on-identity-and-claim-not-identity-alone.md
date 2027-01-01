---
id: match-records-on-identity-and-claim-not-identity-alone
kind: pattern
title: Match records on identity and claim, not identity alone
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a reader scans a shared record store (log, ledger, state file) for evidence that something happened, matching on an identifier alone is an implicit contract: it assumes every row carrying that identifier means the same thing. An identifier tells you which entity a row is about; it does not tell you what the row asserts about that entity. The assumption holds only until some writer starts emitting a second kind of row for the same entity, at which point the reader silently accepts unrelated rows as proof.

How to apply:
1. For every reader that treats a row as evidence, write down the exact claim it needs (e.g. 'X was completed', not 'X was mentioned').
2. Make each row self-describing: include an explicit record kind/type field alongside the identifier, and have writers always set it.
3. Make readers filter on identifier AND kind (and any other field that defines the claim). Treat rows of unknown kind as non-matching, not as matching.
4. Apply the same discipline on both sides of any comparison; if one side is loose, the pair is loose.
5. Close the gap between writer and reader tests: any test that exercises a writer of the shared store should also run the store's readers over the output, so adding a new row kind to an existing store fails a test instead of shipping.
6. When a change adds a new kind of row to an existing store, treat it as a contract change: search for all readers of that store and review their match conditions.
7. Watch for branch timing: work branched before a writer change will pass its own tests yet break on merge. Re-run reader tests against the latest writers before merging.
