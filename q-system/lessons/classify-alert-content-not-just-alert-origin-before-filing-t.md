---
id: classify-alert-content-not-just-alert-origin-before-filing-t
kind: pattern
title: Classify Alert Content, Not Just Alert Origin, Before Filing Tickets
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When building a filter that decides which alerts become tickets, do not treat 'this came from a known, registered source' as proof that something went wrong. Source checks only answer 'is this sender allowed to talk to us?' They do not answer 'is this message reporting a failure?' If the filter stops at the source check, routine status output (heartbeats, 'all checks passed', summaries of normal findings) gets filed as an incident just like a real crash.

How to apply:
1. Split the filter into two independent gates: (a) provenance: is the source recognized and trusted; (b) severity: does the payload itself indicate a failure. Require both before creating a ticket.
2. Make the severity decision from structured fields where possible: an explicit status/level field, a non-zero exit code, or a failure flag. Have emitters set these deliberately rather than relying on free text.
3. When only free text is available, classify it explicitly: match known success/informational phrasings as non-failures, match known error signatures as failures, and route anything ambiguous to a low-priority review queue instead of auto-ticketing.
4. Separate 'the job reported a finding' from 'the job failed.' A job that runs correctly and reports something noteworthy (e.g., it detected duplicates or flagged items for review) is a successful run with output, not a crash. Give findings their own channel or label if they need attention.
5. Add test cases for the filter that include a clean success message, a normal findings report, and a genuine failure from the same registered source, and assert that only the failure produces a ticket.
6. Periodically review auto-filed tickets for ones closed as 'not a problem'; each is a signal the severity gate is missing a pattern.

Rule of thumb: a trusted sender tells you whose message it is, not what the message means. Judge the content.
