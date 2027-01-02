---
id: isolate-test-run-quotas-from-production-quotas
kind: pattern
title: Isolate test-run quotas from production quotas
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a system draws on a hard, shared usage limit such as a daily API call cap, rate limit, or metered credit pool, give rehearsal, dry-run, and validation jobs their own separate allocation instead of letting them consume the production budget.

Why: test runs are often heavier than expected (retries, broad sweeps, repeated iterations) and can quietly use up most of a shared cap. Production then fails or gets refused. The refusal looks like a production bug, which hides the real cause and wastes debugging time.

How to apply:
1. Identify every hard quota your production path depends on.
2. Give non-production runs a distinct credential, key, project, or sub-quota so their usage is counted separately. If the provider can't split quotas, enforce a client-side cap for test runs that is well below the shared limit.
3. Tag every call with its run mode (live vs. dry run) so usage can be attributed.
4. Before a test run, estimate its call volume. Abort or throttle it automatically if it approaches its allocation.
5. When production hits a quota refusal, first check how much of the quota non-production runs consumed before assuming a logic error.
6. Alert on quota consumption by mode, not just on the total.

Scope: this matters only where a hard, shared quota exists. If resources are effectively unlimited or each environment already has independent limits, the separation adds little value.
