---
id: measure-the-property-you-want-not-a-proxy-diff-find-the-sing
kind: methodology
title: Measure the property you want, not a proxy diff: find the single authority instead of patching writers
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a check keeps failing review in new ways, and each fix covers one more case. You are probably measuring a proxy for the property you care about. A common example is checking "what changed since a snapshot" when the real question is "what did this unit of work author."

Why it breaks: the proxy diff is moved by every writer that touches the compared state, not only by the work under evaluation. Examples include merges from the mainline, automated hooks such as version bumps or generated files, and reloads or rebases. Each of these is a separate writer that changes the diff without being part of the authored change.

Anti-pattern: patching writers one at a time, with an exclusion for merges, another for the hook, another for reloads. If you have written N special-case patches for the same check, there is a missing single authority. Reviewers will keep finding writer N+1.

Method:
1. State the property you actually want in one sentence, such as "authored by this change." State the quantity the check actually measures, such as "differs from snapshot X." Write down the gap between the two explicitly. This gap is an implicit contract.
2. List every writer that can move the measured quantity. Any writer other than the unit under evaluation is a source of false positives or false negatives.
3. Do not filter those writers individually. Redefine the baseline so that they cancel out. Compute the authoritative upstream side of the comparison, for example the merge-base or the upstream state the work started from. Compute it once, in one place, and use the same computation for every branch shape: linear, merged, rebased, reloaded.
4. Make every consumer of the check use that single baseline function. Do not let individual call sites derive their own baseline.
5. Test with a matrix of history shapes: clean linear, mainline merged in, hook-modified, rebased or reloaded. Do not test only the cases reviewers have reported so far.

Heuristic: when a review loop keeps surfacing new edge cases of the same kind, stop patching. Ask what single definition would make all of those cases disappear by construction.
