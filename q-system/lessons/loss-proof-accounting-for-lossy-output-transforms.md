---
id: loss-proof-accounting-for-lossy-output-transforms
kind: methodology
title: Loss-Proof Accounting for Lossy Output Transforms
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a component trims, collapses, or rewrites output and reports a summary like 'N items, nothing dropped', apply these practices:

1. Derive the integrity count from the input, not the output. Any 'nothing was lost' figure must come from the raw input, counted before any lossy step, and then be compared with what was emitted. A count taken after the transform only confirms the transform agrees with itself. Add a test that asserts input record count equals emitted plus reported-dropped, for every input class.

2. Remove decisions the input cannot support, instead of tuning them. If two meanings produce identical bytes (for example, in-place progress redraws versus genuine records separated by the same control character), no heuristic can tell them apart reliably. Each patch only moves the misclassification boundary to a different input. If repeated fixes keep shifting a threshold, treat that as the signal. Choose a lossless default, such as preserving everything or escaping the ambiguous character visibly, or require an explicit signal from the caller. Do not guess.

3. Write test oracles from the invariant, not from the fix. A regression test written alongside a fix tends to encode that fix's mental model. It kills the mutant in the new branch but cannot see neighbouring inputs the fix breaks. Write the oracle as a property that holds for all inputs (for example, 'no record is silently lost'). Then run it over a deliberately mixed corpus: pure-separator input, mixed separators, separators with and without trailing newlines, empty input, and very large input. A fuzz or property-based generator helps here.

4. Verify reachability with a live probe before calling a case theoretical. If a review asks whether a hostile or unusual input can actually reach the component, run the real pipeline end to end. Log the exact bytes the component receives, and settle the question with evidence. Upstream layers often pass raw control characters through unchanged.

5. Escalate after repeated review rounds on the same defect class. Two or more rounds of 'fixed' followed by 'still losing data' mean the design is wrong, not the latest patch. Stop patching and restate the contract: what the input can express, what must be preserved, and how loss is measured.
