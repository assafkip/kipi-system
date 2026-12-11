---
id: declare-the-exits-of-any-new-intermediate-state-before-shipp
kind: methodology
title: Declare the Exits of Any New Intermediate State Before Shipping It
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change introduces a new intermediate state (for example: work that is held aside, neither committed nor discarded, neither applied nor rolled back), that state is a contract. Every code path that can reach it must eventually leave it, and if the ways out are not written down, each caller ends up inventing its own exit. Reviewers then find the missing exits one at a time, which costs extra review rounds and leaves inconsistent behavior.

How to apply:

1. Name the state precisely. Write one sentence describing what is true while something is in it, such as 'the change exists, is not persisted, and is not undone.'

2. Enumerate every exit. Most held or pending states have a small, closed set, typically: finalize it (persist or commit), undo it (revert or discard), or abandon it (leave it in place and return). For each exit, state the risk. Finalizing may reintroduce the problem the hold was meant to prevent. Undoing may destroy legitimate content. Abandoning may strand the caller or leak the state into later runs.

3. Enumerate every caller that can enter the state, and record which exit each one takes and why. If a caller has no defined exit, the design is incomplete.

4. Encode the exits in code, not only in prose or prompts. Use an explicit enum or return type for the exit outcome, a docstring on the function that creates the state listing its exits and its callers, and a test that walks every caller through the state and asserts it leaves by a declared exit. For long-running or looping processes, define the exit conditions in code before writing any instructions or prompts that drive the loop.

5. Add a gate that fails loudly when the state persists past the point where it should have been resolved. This makes a forgotten exit visible immediately instead of during review.

Review heuristic: whenever a diff adds a 'hold', 'defer', 'pending', 'quarantine', or 'skip for now' mechanism, ask: what are the exits, who are the callers, and where in the code is that mapping enforced? If the answer is 'nowhere', the contract is implicit, and some callers have probably not been considered.
