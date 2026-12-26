---
id: classify-ambiguous-replies-by-structured-fields-not-wording
kind: pattern
title: Classify Ambiguous Replies by Structured Fields, Not Wording
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: a system asks a user an open question, and the user's free-text reply has to be classified. For example: is this an answer to the pending question, or a request to start new work? A common failure is to decide by matching the reply's wording against keyword lists. Each time a reviewer finds a missed phrasing, it gets added to the list and to a test. Free text is open-ended, so the list always misses the next phrasing, and the defect keeps coming back.

How to do it instead:

1. Classify on the structured output, not the words. If a model or parser already returns a structured record for each reply, find the field that actually separates the cases. Make the instructions name that field explicitly, so the producer knows which field carries the decision.

2. Measure before you trust a field. Count it against real recorded outputs and live logs, not assumptions. Check which field is present in every positive case and absent in every negative case. Watch for fields that look like the obvious signal but are not reliable. For example, an explicit 'new' flag that is sometimes missing on genuine new requests. Pick the field that held in every observed case, and record the counts so the choice can be re-checked later.

3. Make the unknown case fail safe. When the input matches no known pattern, the system must not take the action that writes or creates state. Route unknowns to the non-destructive path: ask a clarifying question and persist nothing. Review every classifier branch and ask which side the default falls on. If the default creates records, sends messages, or starts work, flip it.

4. Test with inputs no list contains. Keyword-derived tests only prove the list matches itself. Add tests that use phrasings deliberately absent from any list, short or terse replies, and records with expected fields missing. Assert that unrecognized input takes the safe path. Prefer tests driven by recorded real outputs over hand-written examples copied from review comments.

Warning sign: if each review round fixes the bug by adding one more example to a list and one more matching test, you are patching symptoms. Stop, find the structural signal, and fix the default branch.
