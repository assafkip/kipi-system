---
id: make-intent-explicit-instead-of-re-inferring-it-and-evaluate
kind: methodology
title: Make intent explicit instead of re-inferring it, and evaluate fixes against a labelled set
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a validation check keeps failing review, and each round adds another keyword rule or threshold tweak, yet new cases still slip through.

Root cause 1 is an implicit contract. A downstream check tries to work out the intent behind an upstream step, such as which parts of a document were meant to change. It does this by parsing free-text notes with heuristics like regexes or keyword lists. Only the upstream producer actually understands its own note. The checker is guessing at the same intent a second time with a weaker method, so the two can disagree on any phrasing nobody anticipated. If a check needs N successive patches at the same inference step, that usually means an authoritative signal is missing.

How to fix it:
1. Make the producer emit its intent as structured data alongside its output, for example an explicit list of the sections or IDs it intended to modify, with a reason for each.
2. Have the checker compare actual changes against that declared list. It should not re-derive intent from prose.
3. Treat any change outside the declared list as a violation. Treat a declared change that never happened as a separate violation. Both become exact comparisons instead of guesses.
4. If free text must stay the source, put interpretation in one place, run it once, and have every consumer read its structured result.

Root cause 2 is a process failure: each fix was evaluated only against the previous round's repro. With one or two examples, a round cannot tell whether a heuristic improved overall or just overfit the latest failure. Thresholds set from n=1 or n=2 are not evidence.

How to fix it:
1. Before tuning any heuristic, build a labelled set of real inputs with expected outcomes. Collect dozens of real cases and include the past failures.
2. Score every candidate change against the whole set and report precision and recall, or pass/fail counts. Do not report only whether the newest repro passes.
3. Add each new reviewer repro to the set as a regression case. Do not let it become the sole acceptance test.
4. If you cannot assemble a labelled set, take that as a sign the heuristic approach is unsound. Prefer the explicit-contract fix above.

Rule of thumb: when a second component re-infers what a first component already knows, give it the answer directly. When you must keep a heuristic, judge it on a labelled set and never on the last bug alone.
