---
id: keep-completion-criteria-status-records-and-review-approvals
kind: methodology
title: Keep Completion Criteria, Status Records, and Review Approvals Consistent With the Process That Checks Them
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a piece of work gets stuck in repeated review rounds and still cannot be finished, look at three common causes. Each has its own fix.

1. Completion criteria that can only become true after completion.
If a task's checklist includes an item that can only happen after the task is closed (for example, 'archived after close'), then any automated closer that requires every item to be checked faces a contradiction. It can either mark an undone item as done or never close.
- How to fix: when writing deliverables, label each item as pre-close or post-close. Only pre-close items should gate closure. Move post-close work into a follow-up task, or into a separate phase that the tooling understands.
- How to prevent: add a lint step that flags checklist items using temporal language such as 'after close', 'once merged' or 'post-release'. Make the closer's semantics explicit in writing: 'all items must be verifiable before close'.

2. Status changed by hand with no machine record.
If someone edits a status field directly (e.g. sets it to 'closed') instead of going through the tool that closes things and writes a receipt, the system's two sources of truth diverge. Nothing notices until a later step depends on the receipt and refuses to proceed. By then the error is several changes removed from its cause.
- How to fix: add a CI check that reconciles declared status against recorded receipts and fails on any mismatch. Treat the tool-generated receipt as authoritative. Either forbid hand edits to status fields, or require a matching receipt in the same change.
- General principle: whenever state is recorded in two places, test their agreement continuously rather than at the point of use.

3. Approvals bound to an exact revision, combined with fix-by-sentence review loops.
If an approval only counts for the current revision, every small fix invalidates it. Any finalization step that must attach to an approved revision then keeps getting deferred to 'the next round'. This gets worse when each round of review raises minor findings of the same type, and each fix addresses only the literal instance cited.
- How to fix the process:
  - Batch all intended finalization steps into the revision you submit for final approval, so the approval covers them.
  - Decide up front which findings block approval and which can be handled after merge, so minor issues don't reset the approval.
  - Consider whether purely non-functional changes, such as wording, should be allowed without re-approval.
- How to fix the loop: when a finding arrives, identify the class of problem it represents. Sweep the whole change for every instance of that class before resubmitting. If the same class shows up in two consecutive rounds, stop and fix it systematically, or agree to accept it.

General takeaway: when a change cannot converge, check whether the spec, the status records and the approval rules make 'done' reachable at all. Do this before spending another round on content.
