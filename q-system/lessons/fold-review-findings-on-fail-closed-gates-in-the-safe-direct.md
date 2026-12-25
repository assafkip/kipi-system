---
id: fold-review-findings-on-fail-closed-gates-in-the-safe-direct
kind: methodology
title: Fold review findings on fail-closed gates in the safe direction only
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: a fail-closed gate (a check that refuses unless input clearly qualifies) is going through iterative review. Late-round findings tend to cluster on the code written to address earlier findings, especially fixes that made the gate more permissive.

1. Classify each finding by direction before acting.
- False-refusal: the gate blocks something legitimate.
- False-pass: the gate lets through something it should block.
On a fail-closed gate a false refusal has a small, bounded cost: the user rewords or adjusts the input and retries. A false pass silently defeats the gate.

2. Prefer a decision over a code change for false-refusal findings.
The cheapest correct answer is often: accepted as a known limitation, and the refusal message says exactly how to rephrase. Only change code if the refusal is frequent or the workaround is unreasonable.

3. If you do loosen the gate, scope the change to the measured case.
- Require at least one real, observed instance. If a scan of historical inputs shows the case never happens, do not fold it.
- Widen only to the exact shape observed. Do not generalise one example into a family of synonyms, wrappers, list forms, or alternate syntaxes.
- Never give up an existing refusal form to fix a hypothetical case.

4. Never reuse a matcher across opposite directions.
A pattern written deliberately wide for the refusing path is safe there, because extra matches cause extra refusals. Reused inside an exception or allow path, the same width causes extra passes.
- Give each direction its own pattern, built for that direction: wide where a match refuses, narrow where a match permits.
- Comment each pattern with the direction it assumes, and treat that comment as a contract that reviewers check at every use site.

5. Diff each fold against its parent at the finest granularity, against ground truth.
- Run both the old and the new version over a matrix of input shapes and over the real historical corpus.
- Compare intermediate outputs (for example, the extracted items), not just final verdicts. Verdict-level sweeps hide changes that cancel out or are masked by other rules.
- Check the results against the authoritative system's actual behaviour, not against your own expectations.
- List every input the new version passes that the old version refused. Each one needs explicit justification or the fold is rejected.

6. Track direction across review rounds.
Tally which fixes moved toward refusal or stayed neutral and which moved toward pass, and count the next round's findings against each group. If the new findings concentrate on pass-ward folds, stop widening and revert to decisions plus better refusal messages.
