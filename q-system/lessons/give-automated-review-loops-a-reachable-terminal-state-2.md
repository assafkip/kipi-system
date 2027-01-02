---
id: give-automated-review-loops-a-reachable-terminal-state-2
kind: methodology
title: Give Automated Review Loops a Reachable Terminal State
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated or agent-driven code review runs as a rework loop (review, fix, re-review, up to N rounds), check that the loop has a fixed point, meaning a verdict the reviewer can realistically return on good code. Reviewers tuned for a high bar almost always find something. If the only passing verdict is 'zero findings', the loop will use every round and still fail to converge. Engineers then merge by bypassing the gate, which quietly turns the gate into theater.

How to apply:

1. Define an explicit terminal state that accepts residual low-severity findings, such as 'approve with minor notes'. Pair it with a required follow-up path: a tracked ticket, or a disposition comment on each remaining item. If policy forbids any spillover, replace the terminal state rather than just deleting it. Options include a severity threshold for passing, a final delta-only review at the round cap, or a human arbiter. Never leave the reviewer with no reachable pass state.

2. Make the reviewer's instructions and the gating policy agree. If the reviewer prompt assumes findings are always present, a gate that requires none is contradictory by construction. Audit both together whenever either one changes.

3. Measure convergence with data, not anecdotes.
   - Count reviews that returned zero findings. If that count is near zero, the pass condition is unreachable.
   - Track findings per round, split by severity. A healthy loop trends toward zero major findings. A loop with a long tail of minor findings needs a severity-based exit.

4. Be skeptical of the 'fast merges' comparison set. PRs that merged in few rounds may reflect a missing gate, such as a repo that doesn't require review status on each head commit, or a rule that wasn't followed. They don't necessarily reflect better code. Check for that before treating them as a model.

5. Classify later-round findings by origin. For each finding in round 2 or later, compare its cited line with the diff between the previously reviewed head and the current head.
   - 'Fix-introduced': the line falls inside, or within a few lines of, a hunk written by the last fix.
   - 'Missed': the line existed unchanged at the previously reviewed head.
   A high fix-introduced share means each rework round creates new, unreviewed design under pressure, so more rounds won't converge. Respond by keeping fixes minimal and scoped, reviewing fix deltas specifically, and pushing larger redesigns into separate changes. A high missed share means earlier rounds were shallow. Respond by improving first-round coverage.

6. Close the bypass holes. Require review status on the exact head commit being merged, so that unreviewed fix pushes can't land. This only works once a reachable terminal state exists. Otherwise it simply blocks every merge.
