---
id: verify-red-runs-per-parametrized-case-not-per-test
kind: methodology
title: Verify red runs per parametrized case, not per test
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you add a regression test for a fix, run it against the code without the fix and confirm it fails. With a parametrized test, a 'red' result for the test as a whole is not enough. Each parameter set is its own check. A case that passes on the unfixed code cannot catch the regression, no matter how many sibling cases fail.

How to apply:
1. Revert or disable the fix, then run the new test. Record the outcome of every case, not just the aggregate count (e.g. 'N failed').
2. For each case that passes on unfixed code, find out why. A common trap is the input tripping an earlier, unrelated guard, such as a missing required argument or a validation error. The case then exits before it reaches the code under test.
3. Fix the case so that the guard you are testing is the only thing that can reject it. Supply every other required input so execution gets to the code path you mean to test. Where you can, assert on the specific error or message, not just 'it failed', so the test cannot pass because of some other failure.
4. Re-run red and green. Every case must fail without the fix and pass with it.
5. Treat your own explanations for an anomaly as a warning sign. If you wrote 'this case already errors for another reason', you have found a check that cannot fail. Fix it and do not move on.

Why it matters: hollow test cases look like coverage, pass review at a glance, and get caught later, costing an extra review round. Checking each case before you ask for review closes that gap cheaply.
