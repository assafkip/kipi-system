---
id: guarding-a-statistical-threshold-measure-the-target-check-sa
kind: methodology
title: Guarding a Statistical Threshold: Measure the Target, Check Satisfiability, and Prove Tests Can Fail
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change adds or tunes a guard that enforces a numeric bar (an error rate, a false-positive rate, a coverage fraction) across several segments, partitions, or datasets, three failure modes tend to compound and stretch review into many rounds. Address all three up front.

1. Scope verification by what the change touches, not by what the last reviewer mentioned.
- Before verifying, list every segment the change can affect. Re-run the single instrument that defines the target metric (for example, a held-out or leave-one-out rate) on all of them, every round. Do not limit it to the one segment a reviewer named.
- Do not substitute proxy assertions for outcome measurement. Asserting that an internal parameter now has a new value (a threshold, a range endpoint, a band width) checks the mechanism, not the outcome the bar protects. Keep such assertions only as a supplement.
- Use the same instrument with the same settings each round, so results stay comparable and progress is real rather than shifted onto a different proxy.

2. Check that the bar is achievable on every segment before you enforce it.
- A threshold set from measurements on one segment carries a hidden contract: that it can be met elsewhere. Make that contract explicit.
- Work out the structural limit of the method. If every band, interval, or model the code can produce is bounded by some best case, compute that best case per segment. For example, if every candidate range is a subset of the observed min..max, then the widest possible range gives the lowest possible miss rate.
- Compute this floor (or ceiling) in code, and report or assert it next to the bar. If the floor already violates the bar for a segment, no tuning of the method can fix it. The decision is then about the bar, the segment's eligibility, or more data, not more iterations on the method.
- Small segments deserve extra attention. Discrete counts make the achievable rates coarse (k/n), and a bar can fall between two attainable values.

3. Do not trust a guard test until you have seen it fail.
- For each new test that claims to protect behavior, introduce a deliberate mutation into the guarded code (flip a comparison, widen or narrow a bound, return a constant, skip the guard). Confirm that the test goes red. Use a mutation tool if one is available, or do it by hand otherwise.
- A test that passes under any change to the code it guards is decoration. These usually come from asserting on values the test itself constructs, on tautologies, or on paths the code under test never reaches.
- Do the mutation check before requesting review. Otherwise reviewers find vacuous tests one at a time, and each discovery costs a full round.

Pre-review checklist for threshold-guard changes:
- Enumerate the affected segments, then run the defining metric on each.
- Compute the best-achievable value of the metric per segment, then compare it to the bar.
- Mutate the guarded logic, then confirm each new test fails.
- Record the instrument, its settings, and the results, so the next round reruns exactly the same measurement.
