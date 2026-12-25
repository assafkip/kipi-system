---
id: why-a-recurring-red-build-survives-every-fix-watchers-masked
kind: methodology
title: Why a recurring red build survives every fix: watchers, masked steps, and silent monitors
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a scheduled pipeline stays red for many consecutive runs despite repeated fixes, look for three structural failures. Fixing individual failures will not clear them.

1. A ticket's 'consumer' must be someone who changes the code, not a re-checker.
- Many systems require every automated finding to name a consumer, meaning who acts on it. That requirement is easy to satisfy in form only: the monitor that filed the finding is listed as its own consumer, with the action 're-runs the check'. Re-checking is observation. It is not remediation.
- Fix: make the contract explicit. Every finding producer must declare an owner whose action changes the system: a team, a rotation, or an automated fixer that edits code or config.
- Add a validation test that rejects any producer whose declared consumer is the producer itself, or any other read-only checker.
- Treat 'who fixes this?' as a required field with a test behind it, not a convention.

2. Fail-fast step ordering hides later failures.
- Most CI runners stop a job at the first failed step. When two independent checks are both broken, the earlier one masks the later one. The masked failure can stay invisible for days, and fixing the first only reveals the second.
- Reordering steps does not help. It only moves the blind spot.
- Fix: run independent checks so that every one always executes and reports. Options:
  - parallel jobs or a matrix;
  - per-step continue-on-error with an aggregate gate at the end that fails if any step failed;
  - an 'always run' condition on later steps.
- Report the status of each check separately, so a red run lists every broken component, not just the first.

3. Monitors that count failures must fail loudly when they cannot read.
- A watcher that tallies red runs over a time window usually queries an API with a page or result limit. Once activity in the window exceeds that limit, the query fails or truncates. A watcher that then logs 'could not read, nothing judged' and writes no record turns into silence.
- Downstream metrics built on that record can read silence as 'no failures', and may auto-close the issue as resolved.
- Fix:
  - paginate, or narrow the query (shorter window, filter by branch or workflow) so volume growth cannot exceed limits;
  - treat an inability to read as its own alerting state, never as absence of data;
  - have consumers of the record check freshness (last-written timestamp) and refuse to judge, or escalate, when data is stale;
  - never let a closure rule fire on missing data.

Review checklist for any repeatedly failing scheduled job:
- Does each finding have a remediating owner, enforced by a test?
- Do all independent checks run and report even when an earlier one fails?
- Does every monitor in the loop distinguish 'zero failures' from 'could not observe', and alert on staleness?
