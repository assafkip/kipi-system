---
id: census-every-touch-point-and-every-reader-before-re-enabling
kind: methodology
title: Census Every Touch Point and Every Reader Before Re-Enabling a Job
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When re-enabling or changing a scheduled or background job, a fix that addresses only one place where the job is defined tends to fail review repeatedly on the same kind of defect. Three habits prevent this.

1. Take a touch-point census before the first fix. A job is rarely defined in one place. List every artifact that makes it exist or run: the script that does the work, any prompt or runbook step that invokes it, the runner and its scheduler config, any control or registry entry that records its owner and deadline, and every downstream consumer of its output. Watch for consumers that read different stores. They can disagree even when each one looks correct. Write the census down and check every proposed change against it. If a reviewer finds a touch point the census missed, treat that as a gap in the census, not a one-off fix, and re-survey before the next round.

2. Trace implicit contracts to their readers during recon. A request like "turn it back on, read-only" carries an unstated assumption: something is allowed to consume the output. Before writing code, list every reader of the job's output and check each one against current rulings, policies, and scope limits. If no allowed reader remains, the request is incoherent as written. Raise it right away, and propose either an approved consumer or a decision to leave the job off. Do not find this out mid-review.

3. Make wiring tests prove real wiring. A test meant to show that every job with a deadline has a caller must accept only evidence that the job actually runs: an active schedule entry, or an invocation from code that itself runs. A text match in a document or prompt does not count. Neither does a runner that exists but is not scheduled. Weak evidence keeps CI green while the defect survives. For each wiring test, ask what the cheapest fake that passes it would look like, and tighten the test until that fake fails. Then add a negative case: an unwired job must make the test fail.

Checklist before opening the change: the census is written and every item is addressed; every output reader is named and confirmed as allowed; and the wiring test fails on a deliberately unwired fixture.
