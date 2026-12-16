---
id: keep-model-assisted-output-out-of-the-human-ground-truth-cor
kind: methodology
title: Keep model-assisted output out of the human ground-truth corpus
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: a system that learns a person's voice or style from a reference corpus can drift toward its own habits if drafts the model produced, and the person then approved or lightly edited, get stored as human-authored examples. Each round of approved drafts pulls the reference closer to the model. Unwanted phrasing patterns the model favors then keep returning even after you ban them, because the corpus keeps re-teaching them.

Why it hides: the same corpus usually also calibrates the drift detectors (style fingerprints, thresholds, authorship scorers). When the reference absorbs model output, those instruments are tuned to treat model-like text as normal, so they stop flagging the drift.

How to diagnose:
1. Audit provenance per exemplar. For each item, check its source or origin metadata, not just the authorship label it was stored with. Look for items that started as generated drafts, even if they were later 'approved', 'revised', or 'corrected'.
2. Split the corpus into model-derived and purely human-written items.
3. Measure the rate of each recurring unwanted pattern in each group. A clearly higher rate in the model-derived group confirms the feedback loop.
4. Measure exposure. Find out how often model-derived exemplars actually show up in prompts or retrieval at generation time. Check both a historical window and the current rendering.

How to fix and prevent:
- Use a provenance model with more than two states. Keep 'written from scratch by the human' separate from 'human edited a model draft' and from 'human approved a model draft unchanged'. Never collapse 'wrote or corrected' into one human-authored label.
- Make eligibility for the style reference require original human authorship. Edited drafts may go into a separate, lower-weight pool, or be excluded entirely.
- Never calibrate drift detectors on the generation reference set unless it is provably free of model output. Keep a frozen, human-only holdout for calibration.
- Add a standing metric: the share of exemplars, and of exemplar exposures at generation time, that are model-derived. Alert when it rises.
- After cleaning the corpus, recompute fingerprints and thresholds, then re-check the banned-pattern rates on new output.

General principle: human approval of generated output does not make it human ground truth. Any loop that feeds accepted outputs back in as references needs explicit provenance tracking. Without it, the system converges on its own style while its own metrics report no change.
