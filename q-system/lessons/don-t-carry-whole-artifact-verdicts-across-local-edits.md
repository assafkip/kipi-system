---
id: don-t-carry-whole-artifact-verdicts-across-local-edits
kind: methodology
title: Don't Carry Whole-Artifact Verdicts Across Local Edits
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an evaluator judges a property of a whole artifact (overall tone, whether it reads as a sales pitch, whether a narrative holds together, whether a required element is present), a past verdict cannot be safely reused after an edit just because the edit was small or localized. The property depends on how all the parts read together, so changing any part, even one word, can flip the answer. Locality checks (which section changed, whether the changed region was flagged, whether a cited excerpt still matches) measure where bytes moved, not whether the whole-artifact property still holds. They are proxies, and each new guard only closes the specific gap you just found. If review keeps finding 'one more way the guard and the property come apart', stop patching: the approach is structurally unsound, and the fix is to re-evaluate the whole artifact or drop the reuse.

How to avoid this class of problem:
1. Classify each check before caching it. Local checks (spelling, a format rule on one field) can be scoped to changed regions. Global checks (coherence, intent, voice, presence of a theme) must be re-run on any change. Only reuse a verdict when you can state an invariant showing the edit cannot affect it.
2. Treat repeated review failures with a new hole each round as a design signal, not a bug list. After the second distinct gap, ask whether the guard can ever see the property it protects.
3. Separate the decision-maker's actual instruction from the implementer's additions. When recording a decision in a brief, commit message, or ticket, quote the original ruling verbatim and list any extra optimizations or scope separately and labeled as proposals. Unlabeled additions inherit the authority of the ruling and escape scrutiny.
4. Measure value before building an optimization that carries correctness risk. Profile first: what share of total time does this step take, how much would the optimization save, and on what fraction of cases does it apply? Compare against alternatives that save as much or more with no correctness risk (for example caching deterministic intermediate computations whose outputs are provably identical).
5. Prefer optimizations that are correctness-neutral by construction (caching pure functions, memoizing deterministic inputs) over ones that skip evaluation based on heuristics about what changed.
6. Make the trade explicit: a small speedup that introduces a chance of wrong verdicts on every run is usually a bad deal when the evaluator exists to guard quality.
