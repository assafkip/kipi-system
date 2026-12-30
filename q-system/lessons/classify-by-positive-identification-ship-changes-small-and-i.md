---
id: classify-by-positive-identification-ship-changes-small-and-i
kind: methodology
title: Classify by positive identification, ship changes small and independent
date: 2026-12-29
prose_accepted: 2026-12-29 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a system must split input into categories (e.g., whose statement is whose, which records belong to which party), avoid a default rule of 'anything not recognized as X is Y'. Unrecognized forms silently land in the wrong bucket, and each review round only patches the specific variants someone happened to notice. The space of unknown forms is unbounded, so the parser keeps growing and the bug keeps returning. Instead: (1) require positive identification for every category; (2) route anything unrecognized to an explicit 'unknown' bucket that is excluded from downstream outputs or flagged for review; (3) add a test asserting that novel or malformed labels never end up in a substantive category. Fix the contract, not the instance.

Keep changes small and separable. Do not bundle unrelated concerns (parsing, pattern matching, selection rules, text cleanup) into one change. A defect or debate in one part blocks all the others, including the piece users need most. Ship the highest-value, lowest-risk fix first as its own change, then layer the rest in follow-ups that can each be reviewed, reverted and merged on their own.

Avoid stacking a change on another unmerged branch. If the base branch is squash-merged or rebased, the dependent change gets a new base, its diff shifts, and prior approvals no longer apply to what will actually merge. Prefer branching from the mainline. If stacking is unavoidable, merge bottom-up, rebase immediately after each merge, and re-request review on the final diff.

Check during review: Does any classification rely on 'not A therefore B'? Can this change be split so the most urgent fix lands alone? Is the base branch the mainline, and does the approval match the diff that will merge?
