---
id: record-the-exact-code-snapshot-a-finding-was-judged-against-
kind: pattern
title: Record the exact code snapshot a finding was judged against, at capture time
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When findings, verdicts, or review comments are later re-evaluated against "the code as it was when the finding was made," that phrase is an implicit contract, and it often has several different meanings depending on where the finding came from. Some examples: a finding captured live corresponds to the code at the moment of capture. A finding from a code review corresponds to the head of the change under review at that particular review round, not the merged result and not the latest revision. A finding imported in bulk from a historical source may have a timestamp that has nothing to do with the code anyone actually looked at.

Failure mode: you model one definition (usually "the timestamp on the record"), it works for the first source, and then each new source produces a miss that you fix with a special case. Every consumer of the records has to rebuild the same provenance logic, and each one can get it wrong in its own way.

How to avoid it:
1. Before writing any logic that reads code "as of" a finding, list every origin of findings and write down, for each one, what "the code at filing time" means. If any two origins differ, you have more than one definition and must handle each explicitly.
2. Store the answer on the record itself. When the finding is created, persist an immutable reference to the exact snapshot that was evaluated (a commit identifier or content hash), along with the origin type. Do not rely on readers deriving it from timestamps.
3. For origins where the snapshot cannot be known, such as bulk backfills, mark it as unknown. Never let it fall back silently to a timestamp-derived guess. Consumers should then exclude these records or handle them separately.
4. Make one shared accessor the only path to resolve the snapshot for a record, so a provenance rule is never duplicated across readers.
5. Add a test fixture for each origin type that checks the resolved snapshot matches what the evaluator actually saw.

Warning sign: if you have patched snapshot resolution more than once for a new kind of record, stop patching. The data model is missing a field. Add it at the producer side and backfill it where it can be determined.
