---
id: keep-model-edited-outputs-out-of-the-human-reference-corpus
kind: methodology
title: Keep model-edited outputs out of the human reference corpus
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a generation pipeline learns from a corpus of human-written examples meant to capture a person's style. A recurring banned output pattern keeps coming back even after you suppress it. A likely cause is a feedback loop: drafts the model produced and the human then approved or lightly edited were added to the corpus labeled as human-authored. Every approval cycle moves the reference toward the model's own habits, so drift is built into the process.

How to diagnose:
1. Audit provenance for every exemplar. Check each item's own source metadata, not only its authorship label. Look for origins such as a draft queue, review file, or assistant reply, and for notes like 'revised', 'edited', or 'approved'. Headers saying 'draft, review before use' are a strong signal.
2. Split the corpus into model-derived and purely human-written items. Measure the banned patterns in each subset as rates per item. A pattern that appears in the model-derived subset but rarely or never in the human subset confirms contamination.
3. Measure exposure, not only composition. Count what share of real generation calls actually showed a model-derived exemplar in the prompt. Retrieval or ranking can make exposure much higher than the corpus share.
4. List every downstream tool that uses the same corpus as ground truth, such as style fingerprints, threshold files, and authorship or drift scorers. If they were calibrated on contaminated data, they will score drift as normal. Treat their silence as unreliable until you recalibrate them.

How to fix:
- Define eligibility narrowly: 'written by the human from scratch'. 'Corrected or approved by the human' does not qualify. Record a provenance enum with at least three values: human-original, human-edited-model-draft, and model-draft.
- Exclude or heavily down-weight model-derived items in few-shot selection, and rebuild the statistical instruments from the clean subset only.
- If edited drafts carry signal, store the human's diff separately as correction data rather than as style exemplars.
- Add a guard at ingestion time that rejects items whose source traces back to the generator, plus a recurring metric that tracks the model-derived share of both the corpus and prompt exposure.

General principle: any system that learns from human-approved outputs of itself needs provenance tracking. Without it, approval becomes self-reinforcement, and the evaluators built on the same data lose the ability to see the drift.
