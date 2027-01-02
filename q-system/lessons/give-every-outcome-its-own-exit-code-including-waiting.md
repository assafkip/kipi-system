---
id: give-every-outcome-its-own-exit-code-including-waiting
kind: pattern
title: Give every outcome its own exit code, including "waiting"
date: 2026-12-29
prose_accepted: 2026-12-29 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a scheduled or batch job reports through exit codes, list every distinct outcome before you choose codes. Do not force a third state into a two-code contract.

The failure mode: a job has only "success" and "temporary failure, retry". A run that waits on an external rate limit or quota fits neither. If it reports failure, monitoring raises a false alarm every cycle. If it reports success, a run that processed nothing looks healthy. Reviewers will correctly object to whichever side you pick, and each fix just moves the problem to the other side. Recognize this oscillation as a sign that the contract is missing a state, not as a sign that the code is buggy.

How to apply:
1. Enumerate outcomes explicitly. Typical ones are: did full work; did partial work; did nothing because an external limit is in effect (expected, will clear on its own); did nothing because of a hard error (bad credentials, missing permission, misconfiguration); crashed.
2. Give each outcome its own exit code. Document the codes in one shared place that every command, wrapper and alerting rule imports. Alert on hard errors. Track waits as a metric. Alert on waits only if they persist past a threshold.
3. Remove side channels. Find every command that invented its own exit codes, such as a special code for "nothing fetched". Find every wrapper that only knows the old codes. Route them all through the shared mapping. An exception that nobody catches will exit with a generic error code and silently bypass your contract. Catch limit errors at every call site, including listing and pagination calls, not only per-item calls.
4. Classify errors precisely. Do not treat a whole family of status codes as "rate limited". A permission-denied response and a quota response can share a status code. If you misclassify a permanent error as a temporary limit, the job will wait forever. Inspect the error reason or body, and default unknowns to hard error rather than wait.
5. Build the test table from the outcome list, not from the code paths you happen to have. For each command, include a row for each of these: limit on a single item, limit on all items, limit on the listing or enumeration step, budget or quota exhausted, authentication refused, permission missing, and an upstream dependency limit (for example a downstream API or model). Assert the exact exit code and whether an alert would fire. Missing rows are where regressions hide; new findings usually turn out to be rows that were never written.
