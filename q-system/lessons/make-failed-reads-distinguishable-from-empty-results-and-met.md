---
id: make-failed-reads-distinguishable-from-empty-results-and-met
kind: methodology
title: Make failed reads distinguishable from empty results, and meter quota use
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When automation reads from a rate-limited external API through a CLI or a thin wrapper, a common failure looks like this: the read fails (rate limited, auth error, network), the error text is discarded, and the wrapper returns an empty string or empty list. Callers then read that as a real answer such as "there are none" or "nothing is ready" and act on it. Because quotas refill on a timer, the symptom goes away by itself. Each patch makes one caller guess better, and no one questions the root cause.

How to prevent it:

1. Give failure its own value. Every wrapper around an external read must return one of three outcomes: success with data, success with an empty result, or failure. A failure must never be turned into an empty result. Use a non-zero exit, an exception, a result type, or a sentinel that cannot also be a valid answer. Keep stderr. Do not redirect it to null. Log it or pass it up so the cause (for example, a rate limit) can be seen.

2. Define what callers do on failure. A caller that gets a failed read must not take a negative action, such as closing, skipping, recreating, or reporting "none". It should retry with backoff, defer, or escalate. Write this rule down as an explicit contract, not as a habit of each caller.

3. Use one shared client. When many scripts call the same API, send them all through one shared wrapper instead of many private copies. That way the failure contract, retries, and logging are fixed once. Audit for direct calls that bypass the shared client.

4. Meter consumption. Count the calls and cost units each job uses, and record remaining quota per job or run. Watch for loops whose call count grows with the input, such as one extra call per item. Treat a call count that grows linearly with the work as a capacity risk to budget for, not something you find out about when the limit is hit.

5. Know which quota you are actually spending. A provider may keep several independent limits for the same identity, such as different API styles, endpoint classes, or secondary limits. A cheap status endpoint may show only one of them. Check which limits your calls draw from, and monitor every one, preferably from the rate-limit headers on real responses.

6. Make fixes reach every running copy. If workers, lanes, or sandboxes run their own copy of a tool, deploying a fix centrally does not change jobs started from a stale copy. Give each tool a version, have jobs log the version they ran, refresh or pin copies when you deploy, and check after deploy that new runs use the fixed version. A one-off run started by hand counts too.

7. Be suspicious of problems that heal themselves. If a problem clears on a fixed schedule, look for a periodic reset such as quota refill, token expiry, or cache TTL. Write the RCA around that mechanism, not around the caller where the problem was last seen.
