---
id: avoid-shared-line-version-bumps-and-census-the-data-before-c
kind: methodology
title: Avoid shared-line version bumps and census the data before changing a matching rule
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two separate failure modes can stretch a review cycle that is already capped at a fixed number of rounds.

1. Implicit merge-conflict contracts. Some conventions require every change to edit the same line, for example a version string or changelog entry bumped on each change. Under such a convention, any two open changes conflict. Whichever merges second needs a rebased or merged head. If approval is tied to a specific commit (required per head SHA), that trivial resolution throws away the approval and forces another full review. A change that used up its review budget can then be blocked by a one-line conflict it did not cause.

How to handle it:
- Look for conventions that make every change touch the same hotspot, and treat them as serialization points.
- Prefer designs that avoid shared-line edits. Options include deriving the version at release time, adding per-change fragment files that a release step collates, or having automation bump the version after merge.
- If the convention has to stay, sequence related changes on purpose. Merge the change with the most review risk first, or rebase right before final review so the approved head is the one that merges.
- Check whether your approval gate can carry approval across a conflict-only or mechanical update. That means verifying the diff outside the hotspot is unchanged, rather than requiring a full re-review.

2. Changing a matching or classification rule without measuring it against real data. When a reviewer flags a heuristic (a pattern, token match, or name-based filter), it is tempting to adjust the rule from reasoning alone. The adjusted rule can be just as wrong in a different direction. That costs another review round.

How to handle it:
- Before proposing a new rule, run a census against the actual corpus it will apply to. Count how many targets each candidate rule catches, how many it misses, and which unintended items it sweeps in.
- Show both directions explicitly. For example: 'rule A matches 3 of 22 intended lines; rule B matches 35 of 76 functions, including entry points it should not.'
- If the census shows no single rule is exact, say so in the first response. Then pick a different approach, such as an explicit allowlist, annotations at the source, or a combined rule with tests on the known cases. Do not iterate on heuristics one round at a time.
- Attach the census output to the review reply so the reviewer can check the tradeoff in the same round.

General principle: under a fixed review budget, spend effort up front on the things that cause extra rounds. Those are hidden conflict hotspots and unmeasured rule changes.
