---
id: enforce-approval-binds-to-a-commit-at-the-writers-not-after-
kind: methodology
title: Enforce "approval binds to a commit" at the writers, not after the fact
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: In code review, an approval is implicitly tied to one exact commit (the head at approval time). Any new commit pushed afterwards, even a trivial follow-up, a generated receipt or bookkeeping commit, or an automated fix, moves the head and invalidates or weakens the approval. This creates churn: re-review cycles, lost approvals and merge delays.

Anti-pattern: Repairing on the reader side. Typical attempts: carrying approvals forward to the new head, re-checking approval state at merge time, opening a replacement change at the same head, or special-casing closed or superseded changes. Each of these reacts after the head has already moved and tries to salvage approval. They add complexity and edge cases without removing the cause.

How to fix it:
1. Make the contract explicit. State in one place that an approved change's head is frozen. Every component that can write commits to a change (humans, local sessions, CI runners, bots, automated fixers, receipt or metadata generators) must know and respect this.
2. Enforce, don't advise. Written guidance such as "don't push small fixes after approval" does not work. An agent or person facing a fixable finding will fix it. Add a hard guard that refuses pushes to a change in the approved state, for example a pre-push check, a server-side rule, or a check inside the automation before it writes. Give an explicit, deliberate override path that knowingly resets approval.
3. Route post-approval findings elsewhere. Queue minor findings for a follow-up change instead of amending the approved one.
4. Keep side-effect commits off the reviewed branch. Write receipts, logs or status markers somewhere other than the reviewed head, such as commit statuses, notes, a separate branch or an external store, so recording state never changes what was approved.
5. Use a single source of truth for review state. If several scripts each derive "is this approved / what is the head" from their own mix of records, statuses and identifiers, they will disagree. The same commit can then look like a new head to one script and like no change to another. Consolidate into one shared function or service that every consumer calls. Until that exists, expect inconsistencies and treat them as a known, tracked risk.

Checklist for RCA on similar issues: (a) What implicit invariant does the failing state violate? (b) Which components can write and break it, and do they know the invariant? (c) Are earlier fixes on the writer side (prevention) or the reader side (salvage)? Prefer prevention. (d) Is the rule enforced mechanically or only documented? (e) How many independent places compute the same state?
