---
id: calibrate-heuristic-checks-against-a-real-baseline-not-a-fix
kind: methodology
title: Calibrate Heuristic Checks Against a Real Baseline, Not a Fixed Threshold
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When you build an automated check that flags a stylistic or behavioral pattern, such as repetitive sentence structure, uniform lengths, or overused phrasing, don't pick an absolute limit by intuition. Derive the limit from a known-good reference corpus.

How to do it:
1. Assemble a reference set of real, trusted examples that should pass the check.
2. Run the candidate check over that set, using sliding windows of the same size the check will see in production.
3. Measure the metric in every window and record the distribution, especially the maximum or a high percentile, not only the mean.
4. Set the threshold at or just above the busiest real window. Any trusted sample that still gets flagged is a false positive, and it means the threshold or the metric needs adjusting.
5. Re-run on the reference set after each change until it produces zero or near-zero flags.

Why it matters: Fixed thresholds chosen in the abstract tend to flag legitimate output in many places, because natural work contains bursts of the pattern being policed. A check that fires on known-good input teaches people to ignore it.

Trade-off to watch: Calibrating to the busiest real window raises the ceiling. Inputs that drift moderately above the typical rate, but stay below the observed peak, will no longer be caught. Mitigations:
- Use a high percentile instead of the absolute max if the reference set has outliers.
- Pair the peak-based window check with a separate check on the overall average rate, so sustained drift still trips an alarm even when no single window does.
- Keep a small set of known-bad examples and confirm the calibrated check still catches them.
- Re-calibrate when the reference corpus changes meaningfully.
