---
id: separate-re-attestation-of-a-moved-head-from-code-review-whe
kind: pattern
title: Separate re-attestation of a moved head from code review when review rounds are capped
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a change request is approved, then its head moves for a reason that adds no change-owned code (most commonly integrating the latest base branch to resolve a conflict). Approval is pinned to the exact head revision, so the new head needs a fresh verdict. If the only way to get a verdict is a full review, and reviews are budgeted per change request rather than per meaningful code delta, an honestly spent budget leaves an approved change permanently unmergeable.

Why it happens:
1. The approval-carry path is too narrow. A mechanism that copies an approval forward to a newer revision often classifies the delta as 'identical', 'trivial/metadata-only', or 'other', and carries only the first two. A base-branch merge lands in 'other', so it falls through to full review. This is an implicit contract: whoever wrote the carry rule assumed every non-trivial delta deserves review, without considering deltas the author did not write.
2. The budget counts reviews, not reviewed content. A cap on review runs per change request charges a round for every verdict, including verdicts on deltas with zero new author code.
3. Correct review behavior makes it worse. A good reviewer treats a range that crosses a base merge as expensive and re-reads the whole change, because a naive two-point diff would attribute base-branch code to the change. That is right for review and wrong for re-attestation.
4. Nobody misbehaved. Each round can find real issues and the cap can be reached legitimately; the failure is ordering (a forced base merge after final approval), not reviewer overrun.

How to fix:
- Add an explicit delta class for 'base integration': the new head's diff against the merge base equals the approved head's diff against its merge base, plus only conflict resolutions. Compute this by comparing the change-owned patch (e.g. range-diff or patch-id over the change's own commits) before and after, not by diffing the two heads directly.
- Carry approval automatically when the change-owned patch is identical. When conflict resolution touched change-owned lines, require a narrow re-attestation scoped to just those hunks.
- Make re-attestation a distinct, cheap operation that does not consume the review budget, or budget reviews per unique change-owned patch rather than per run.
- Keep the expensive whole-change re-read for actual review triggered by new author code; do not route mechanical re-pins through it.
- Process mitigation: integrate the base branch before requesting final review when a conflict is foreseeable (e.g. shared version or changelog lines), and avoid having changes edit high-contention single lines that base also edits.
- Detection: alert when a change request is in state 'approved at an earlier head, current head differs, budget exhausted'; that state should be unreachable after the fix.

Checklist when designing approval gates: Is approval pinned to a revision? What deltas can occur after approval that the author did not write? Does each have a carry or re-attest path that does not depend on a scarce resource? Are budgets charged for review effort or for verdict issuance?
