---
id: ask-the-owner-don-t-sample-the-state
kind: pattern
title: Ask the owner, don't sample the state
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a supervising process needs to know who holds a shared resource (a lock, a lease, a slot), do not rebuild that answer by watching what was started and polling at intervals. A sampled view can always miss a short-lived holder, such as one that starts and loses its parent between two polls. Shortening the interval narrows that window but never closes it. If a fix leaves a second process trying to keep its copy of the state in line with the real state, expect the same bug to come back.

How to apply:
1. Ask the authority directly. Query the resource for its current holder (lock metadata, owner PID or token, lease record) at the moment you need to decide. Do not infer the holder from a history of observations.
2. Make ownership self-describing and self-expiring. Holders record an identity and a liveness proof (heartbeat, lease expiry, PID plus start time). Any waiter can then check whether the holder is still alive and reclaim the resource if not. This keeps the 'hung leftover holds the lock forever' case from depending on a watcher having seen it.
3. Keep a bounded-wait safety net on waiters. If you remove a waiter's own timeout or limit because a watcher now 'covers' it, every gap in the watcher becomes a permanent hang. Remove safeguards only after the replacement has no known gaps.
4. Treat documented limitations as test cases. If a comment says 'X between two polls is not seen', write a test that produces exactly that race: a holder that starts and becomes orphaned inside one interval. Tests whose sleeps are longer than the polling interval only exercise the easy path and hide the race.
5. Review a change for interactions. When one change both adds a known limitation and removes another safeguard, check whether together they turn a benign gap into a fatal one.

Process corollary, to save review rounds: if several parallel changes all edit one shared tracking file, merges will conflict there. Resolving the conflict changes each PR's diff, which can reset approvals and force a full re-review. Give each change its own file, or keep shared tracking documents out of code PRs, so that review effort goes to real changes and not to merge churn.
