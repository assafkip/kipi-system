---
id: preventing-review-round-churn-enumerate-readers-design-consu
kind: methodology
title: Preventing Review-Round Churn: Enumerate Readers, Design Consumers Up Front, Derive Test Coverage from the Diff
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change keeps drawing new review findings round after round, and each finding lands on new or just-modified lines, the cause is usually how the change was built, not any one defect. Fixing each finding as it comes does not stop the churn. Three practices address the usual causes.

1. Implicit hand-offs need an explicit reader list.
Ambient channels are easy to set and easy to over-read. Examples are process environment variables, globals, thread-locals, and shared context objects. A value set for one intended consumer is often read by every code path that consults the channel, including paths that run later in the same process for unrelated work, such as queue drains, retries, and background flushes. Before you introduce or reuse such a channel, enumerate every reader and every call site that can run while the value is live, not just the one you are targeting. Prefer a scoped hand-off: consume the value exactly once, clear it on read, and bind it to the specific unit of work it was meant for. If you cannot list the readers, you do not yet know the blast radius of the change.

2. When requirements change mid-review, stop and redesign before pushing.
A new requirement can arrive after review has started, such as a ruling, a new consumer, or a changed contract. The temptation is to bolt the new piece on in a single pass so the review can continue. Code built that way gets reviewed in fragments. Each round exposes one more unconsidered decision, and each fix creates fresh lines that the next round critiques. Instead, treat the new requirement as a fresh design step. List its decision points up front: classification choices, user-facing wording and the claims it makes, limits, and filters. Settle them, then push the whole component at once so a single round can review it as a unit. Re-check any wording or claims after every fix, because a fix can make previously accurate text overstate what the code now does.

3. Derive test and mutation coverage from the diff, not from memory.
A claim like "every decision point is covered" is only credible if the list of decision points was produced mechanically. Walk the diff and extract every comparison operator, boundary value, constant, limit, filter predicate, and branch or classification choice. Map each one to a test or mutant that would fail if it changed, for example by flipping `>` to `>=`, changing a cap, removing a filter, or swapping a branch outcome. Coverage built from the branches you remember writing will miss the ones you wrote without thinking, and reviewers will find them one per round. Do not restate a coverage claim after new code is added until the derivation has been rerun.

General signal: if review findings keep appearing on newly changed lines rather than on old ones, pause the fix-and-push loop. Audit the process instead. Check for an unenumerated set of readers, a component designed under review pressure, or a coverage claim that was counted rather than derived.
