---
id: avoid-burning-the-review-budget-on-trailing-nits
kind: methodology
title: Avoid burning the review budget on trailing nits
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change is gated by a capped number of review rounds and approval is tied to the exact commit reviewed, any push after the final round (even a comment-only edit) invalidates the approval and leaves the change blocked.

How to prevent it:
1. Treat the review cap as a budget. Before each round, estimate whether the remaining rounds can absorb fallout from the fixes you are about to push. On the second-to-last round, push only fixes you are confident are complete.
2. Expect each round to review the code the previous round added. Every fix is new surface area. Keep fixes minimal and self-checked before requesting review, so a fix does not create the next round's finding.
3. Do not write claims you have not verified. Comments that state guarantees (timeouts, bounds, ordering, what a mechanism covers) must be checked empirically, for example by confirming whether a timeout covers child and grandchild processes. Unmeasured claims in comments generate review findings just like code bugs.
4. When a reviewer finds a sibling instance of the same defect, decide explicitly whether to widen scope. Widening is often right, but it adds surface and rounds. Budget for that, or split the sibling fix into its own change.
5. On the final allowed round, classify any remaining nit. If it is cosmetic, either accept it as-is and merge on the approved commit, or record it as a follow-up item. Do not push it onto the approved head.
6. If you have already pushed past the cap, use a successor change that carries the final commit and gets a fresh review budget. State in its description that only the small delta needs review, so the new round stays narrow.
7. Reconcile tracked follow-up items as you go. Close any that the change itself already fixed so they do not resurface later.
