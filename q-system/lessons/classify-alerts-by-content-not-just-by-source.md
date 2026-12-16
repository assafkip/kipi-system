---
id: classify-alerts-by-content-not-just-by-source
kind: pattern
title: Classify alerts by content, not just by source
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When an automated filter decides which alerts become tickets, it must evaluate what the alert actually says, not only where it came from. A common failure mode is a filter that only checks whether the emitting job or script is known/registered. That check answers 'is this a legitimate source?' but not 'is this a problem?' As a result, routine success or status messages (e.g. 'all checks passed', 'run completed on schedule', or a normal informational report such as a count of items flagged for review) get treated exactly like genuine failures and generate noise tickets.

How to apply:
1. Separate the two questions explicitly: source validation (is this sender trusted/known?) and severity classification (does this message describe a failure, degradation, or required action?). Require both to pass before filing a ticket.
2. Classify on the message payload itself: prefer structured fields (status code, severity level, exit status, explicit ok/fail flag) over free text. If only text is available, match on failure indicators rather than assuming anything from a known source is bad.
3. Treat a job's normal output as non-actionable by default. Informational findings that are the job's intended product (reports, summaries, flagged-item lists) are not crashes, even if they contain words that sound alarming.
4. Encourage emitters to send a machine-readable status alongside human text so the filter doesn't have to guess.
5. Add test cases for both directions: a success/status message from a registered source must NOT create a ticket, and a real failure from that same source MUST.
6. Log or count suppressed messages so misclassification can be audited instead of silently dropped.

Applies to any alert-to-ticket, alert-to-page, or notification-routing pipeline.
