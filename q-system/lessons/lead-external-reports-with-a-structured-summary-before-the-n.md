---
id: lead-external-reports-with-a-structured-summary-before-the-n
kind: pattern
title: Lead external reports with a structured summary before the narrative
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When writing a report meant for an external or public audience (for example a threat, risk or findings report), open with a compact summary block before any narrative, technical walkthrough or chronology. The block should cover, in order: a one or two sentence bottom line; what the subject is; who or what it affects or targets; what it takes to exploit, reproduce or act on it (prerequisites, effort, required access); and its current status (active, mitigated, fixed, under investigation). Only after this block should the detailed story, analysis or build steps follow.

Why: readers of external reports usually need to decide quickly whether the subject is relevant to them and how urgent it is. A draft that opens with technical detail or a chronological account reads like a work log, buries the conclusions, and tends to be rejected or sent back by reviewers. Moving the decision-relevant facts to the top makes the report scannable, easier to approve and more useful to readers who stop after the first paragraph.

How to apply:
1. Draft the full content as usual, then pull out the bottom line, scope/subject, affected audience, effort or prerequisites, and status into a short labeled section at the top.
2. Keep each item to a line or two, with no jargon that the narrative has not yet explained.
3. Check that a reader who reads only the summary block comes away with an accurate picture and a clear sense of urgency.
4. Keep the narrative and technical sections below as supporting evidence, not as the entry point.

Scope: use this structure for externally published or audience-facing reports. Internal working notes, investigation logs and scratch documents may stay chronological or detail-first, because their readers are the people doing the work.
