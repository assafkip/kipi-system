---
id: diagnosing-fallback-paths-that-misreport-failures-as-outages
kind: methodology
title: Diagnosing fallback paths that misreport failures as outages
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When work gets stuck behind a fallback or hold mechanism, look past the visible symptom. The usual cause is several small defects that add up. Check each of the following.

1. Rules that were never enforced. A written policy (for example, 'never hold work because a dependency is down') only takes effect when code reads it. Confirm three things: every behavior the rule targets has a real enforcement point, any 'not yet wired' note points to a live tracking item, and expiry dates on exceptions are checked by automation. Canceled tickets and lapsed expiries that nothing reads mean the rule exists only on paper. Also check timing. A behavior added before the rule existed will not have been changed to follow it.

2. Collapsing distinct outcomes into one reason code. When a fallback worker declines a task, keep its stated reason. Do not overwrite it with a generic 'dependency unavailable' code. Use separate outcomes: completed, declined with a reason, and could not run. Then measure the mix over a real window. If 'dependency down' never matches an actual case where every option failed, the label is wrong. The declined-with-reason cases often reveal fixable setup problems, such as the wrong environment or missing inputs.

3. Call sites that know only one credential. When one entry point accepts several credentials or accounts and a sibling entry point uses only the default, a single exhausted or broken account looks like a full outage. Check every call site for the same failover options. Then probe each credential directly with a trivial request, so you can tell 'the service is down' apart from 'this account cannot reach it'.

4. Fallbacks that point back to the original. Make sure the backup is actually different from the primary that just failed. If routing changes send the fallback to the same model, host, or seat that refused the task, the retry is meaningless. Keep logs and status notes in sync with the real routing, or they will mislead the next investigator.

5. Inventory every call site of a shared dependency. Make sure each one has the same fallback and error-classification behavior, so no path quietly lacks protection.

Method: rebuild the timeline from version history (when each behavior was added, when each rule was written), measure outcomes from logs rather than trusting labels, and reproduce dependency 'outages' with minimal live probes per credential. Fix the classification first, because accurate reason codes make the remaining defects visible.
