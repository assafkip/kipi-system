---
id: late-stage-repairs-inherit-the-whole-pipeline-s-contract-kee
kind: methodology
title: Late-stage repairs inherit the whole pipeline's contract; keep one concern per review
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you add a repair, fallback, or patch-up step partway through a processing pipeline (after an initial gate but before a final verify), that step inherits an implicit contract it did not write: every check that runs between the gate and the verify must still hold on the repaired output, and every value derived from the original content (hashes, lengths, counts, summaries, indexes, metadata) must be recomputed from the repaired content. These obligations are usually not written down anywhere, so they get missed.

Failure mode: the re-validation for the repair is written from the bug report or review comment that prompted it. It covers what the reviewer named and nothing else. Later reviews then find the invariants the pipeline enforces that the patch quietly broke.

How to avoid it:
1. Before writing a mid-pipeline repair, list every check, invariant, and derived value between the insertion point and the final verify. Read the stage's code, not the finding.
2. For each item, either re-run it on the repaired output or explicitly justify why it cannot be affected.
3. Prefer to send repaired output back through the same validation path as fresh output instead of a hand-written partial recheck.
4. Recompute derived values from the final bytes, never carry them over from the pre-repair state.
5. Add a test that feeds a repaired artifact through the full downstream check sequence.
6. Consider making the contract explicit: a single named 'post-repair validation' function or a checklist that any new repair point must call.

Process companion: keep each change request to one concern. Bundling an unrelated change, even a small guard, splits reviewer attention. The top review finding may land on the side change, the main change gets a shallower review, and the side change may be reverted or reworked anyway, wasting a round. Split unrelated fixes into separate PRs, especially when the main change is subtle.
