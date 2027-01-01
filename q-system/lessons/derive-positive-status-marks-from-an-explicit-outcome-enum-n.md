---
id: derive-positive-status-marks-from-an-explicit-outcome-enum-n
kind: pattern
title: Derive positive status marks from an explicit outcome enum, not from absence
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: when a system records a positive claim such as 'reviewed, no changes needed', never compute it as 'none of the other known outcomes happened'. If the possible endings of a process are spread across several flags or variables, every ending nobody listed silently turns into the positive claim. Each missed case then costs another full review or debug cycle.

How to apply:
1. Model how a unit of work ended as one explicit value, such as an enum or tagged union, set at each exit point. Do not reconstruct it afterward from a combination of booleans, counters, or nullable fields.
2. Set the positive outcome only on the code path that actually establishes it. Treat any other or unset value as unknown or failed, never as success.
3. Make the mapping from outcome to displayed status exhaustive, with compiler or linter exhaustiveness checks where available. Adding a new ending should force a decision rather than falling through to the default.
4. Test against the full list of endings, not just the one a reviewer reported. When a bug names one missing case, first list every way the process can terminate. Examples include crash, timeout, refusal or rejection, partial completion, cancellation, empty input, and no-op. Then add a test asserting the recorded outcome for each.
5. When answering review feedback, verify claims by running or tracing the code, not by reading identifier names. A variable named after a condition does not prove the condition is handled.
6. Recognize what process gates actually prove. A gate that checks that every review comment has a reply proves completeness of replies, not their correctness. Pair it with evidence in each reply, such as a test name or a trace, for claims of the form 'case X cannot happen'.

Smell to watch for: a success or clean status computed as NOT (A or B or C ...). Replace it with an outcome that is set explicitly and matched exhaustively.
