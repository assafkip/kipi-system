---
id: cleanup-jobs-that-never-delete-allowlists-ownerless-locks-an
kind: pattern
title: Cleanup jobs that never delete: allowlists, ownerless locks, and silent alarms
date: 2026-12-29
prose_accepted: 2026-12-29 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a periodic cleanup job (for temporary workspaces, branches, caches, containers, and similar resources) keeps resources it should remove, look for these failure patterns and fixes.

1. Do not let an allowlist of known contents decide whether something may be deleted. A safety check such as 'only delete if every file inside is one we recognize' is an implicit contract. Any tool, hook, or log writer that adds a new file breaks it silently, and the resource becomes permanent. An allowlist built from a one-time snapshot of current contents is especially fragile. Instead, base deletion on positive evidence that the resource is finished or abandoned, for example a completion marker, merged or closed state, or no owning process. Treat unknown contents as something to report, not as an automatic veto. If you must keep a safety check, test it against artifacts your own tooling writes, and add a test that fails when a new kind of file appears.

2. Every lock needs an owner and an expiry. A lock that is taken and never released, and that the cleaner trusts for a long fixed window, will pin resources long after their user is gone. Store the owner identity and a heartbeat or lease end with the lock. Have the cleaner check the owner's live status record, not just whether the lock exists. Release locks on normal completion, such as after merge or close. Watch for the recursive trap: a fix for stale locks can itself be stranded inside a locked, uncommitted workspace. Land such fixes promptly.

3. An alarm nobody acts on is not an alarm. If the job's 'cannot clean' or alert output goes only to a local log file, nothing will change. When a decision removes one escalation path, such as 'do not auto-open tickets for this', replace it with another actor: an automated remediation, a notification to a channel someone owns, or a periodic digest with a named owner. For every alert, write down who or what is expected to act on it.

4. Check that the cleanup is aimed at the real resource drain before investing in it. Measure what is actually consuming the resource. For disk, compare the total size of the cleanable items with growth in swap, system daemon databases, indexers, or file-watch services. A cleaner cannot reclaim space lost to memory pressure or runaway system services. Use the job's own periodic logs as a time series. They often show the true growth rate and source, which can differ greatly from initial assumptions.

RCA practice: classify each root cause by type (implicit contract, configuration, process, capacity). Expect several independent causes behind one visible symptom, and give each its own action item.
