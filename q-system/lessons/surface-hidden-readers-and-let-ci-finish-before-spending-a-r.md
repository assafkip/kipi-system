---
id: surface-hidden-readers-and-let-ci-finish-before-spending-a-r
kind: methodology
title: Surface hidden readers and let CI finish before spending a review round
date: 2027-01-01
prose_accepted: 2027-01-01 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change introduces a file, config key, or name that previously did not exist, check who depends on its absence, not just who will write it. Code often encodes an unwritten assumption like 'this file is never present' or 'this name is unused', and adding it silently breaks those readers.

How to apply:
1. Before building, search the whole codebase, including scripts, tooling, and tests, for every literal reference to the new name. Treat each hit as a potential reader whose behavior may change. Record both writers and readers in the change plan, not only writers.
2. Turn any implicit 'X does not exist' assumption you find into an explicit, documented contract or a guarded check, so the next change cannot break it silently.
3. Add an automated test that runs shared or reusable test suites inside a fixture shaped like a real consumer after any sync, copy, or generation step. If a reviewer has to hand-build such an environment to find a bug, that setup belongs in the test suite.
4. Sequence reviews after automated checks: do not start reading a review round until CI has finished. A failure that CI reports for free should never consume a human review round. Make 'all checks green or explained' an entry condition for each round, especially the last one, where a wasted round is most costly.
5. In retrospectives, classify each cause (implicit contract, missing test, process ordering) and add one preventive step per class to your standard checklist.
