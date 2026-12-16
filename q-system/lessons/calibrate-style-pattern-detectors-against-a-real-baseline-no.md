---
id: calibrate-style-pattern-detectors-against-a-real-baseline-no
kind: methodology
title: Calibrate style-pattern detectors against a real baseline, not a fixed threshold
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When building an automated check that flags undesirable writing patterns (for example, repetitive sentence structure or other signs of formulaic or machine-generated text), do not hard-code an absolute limit chosen by intuition. Instead, derive the threshold from a corpus of known-good writing that represents the style you want to accept.

How to do it:
1. Collect a representative sample of trusted, human-authored text in the target style.
2. Run the detector's raw metric over that sample using the same windowing it will use in production (e.g., a sliding window of N consecutive items).
3. Find the worst-case (busiest) window in the trusted sample, not just the average. Set the threshold at or slightly above that peak so the trusted corpus produces zero flags.
4. Re-run the check against the trusted corpus as a regression test; any flags there indicate the threshold is miscalibrated, not that the writing is bad.
5. Record the resulting tolerance relative to the baseline average so reviewers understand how much drift above normal is permitted before a flag fires.

Why: a fixed limit that seems reasonable in the abstract often flags genuine writing repeatedly, eroding trust in the tool and causing people to ignore it. Anchoring to the peak of real accepted output keeps false positives near zero.

Trade-off to be aware of: calibrating to the peak raises the ceiling, so content that drifts moderately above the typical rate will also pass. If catching modest drift matters, consider a second, softer signal (e.g., a warning based on the average rather than the peak) instead of tightening the hard limit back into false-positive territory.
