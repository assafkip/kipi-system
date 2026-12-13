---
id: preserve-the-failure-reason-when-wrapping-external-tools
kind: pattern
title: Preserve the Failure Reason When Wrapping External Tools
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a script drives an external tool such as a headless browser, downloader, or proxy client, do not discard its diagnostic output (for example, redirecting stderr to a null device). That output is often the only signal that separates distinct failure classes. An environmental failure means the target was unreachable, gone, or the network path failed. A tool failure means the operation was blocked or broken by your own code or configuration. If both collapse into one generic status like 'incomplete' or 'failed', nobody can tell from the results whether to retry later, ignore the target, or fix the tool.

How to apply:
1. Capture stderr (and exit codes) from every external process to a per-run log or variable instead of silencing it.
2. Parse the known error signatures (network error codes, DNS or proxy connection failures, timeouts, permission or blocking errors) into an explicit failure-reason field.
3. Record the outcome as a status plus a reason, such as INCOMPLETE with reason=host_unreachable versus reason=render_blocked. Keep the raw error text alongside the reason so new error types are not lost.
4. Classify each reason as environmental (external, usually not actionable in code) or internal (a bug to fix). Report them separately in summaries so a batch of failures is triaged correctly.
5. Add a test that forces each failure class, such as an unreachable host or a deliberately blocked operation. Assert that the recorded result includes the correct, distinct reason. A failed run must never produce a reason-less result.
6. Treat a generic or unknown failure reason as a signal to extend the classifier, not as an acceptable final state.

General principle: any capture or automation step that can fail for more than one reason is under-instrumented if its output cannot tell those reasons apart. Design the result schema so 'why it failed' is a required field, and pin that requirement with tests.
