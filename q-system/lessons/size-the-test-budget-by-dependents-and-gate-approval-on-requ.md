---
id: size-the-test-budget-by-dependents-and-gate-approval-on-requ
kind: methodology
title: Size the test budget by dependents, and gate approval on required checks
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a change gets approved in the last allowed review round, and then a slow required check fails on that same commit. The fix now has to land after the review budget is spent. Two independent gaps combine to cause this.

Gap 1: the local test budget is sized by name, not by fan-in.
A rule like "run the tests you touched plus one neighbouring test" assumes a file has a few dependents. Some central files (shared scripts, core modules, config generators) are referenced by dozens or hundreds of tests. Some of those tests pin exact lines, output text, or structure. For such a file, one neighbour chosen by name samples almost none of the coverage. In practice the first complete run is CI, and CI runs only after the review rounds are used up.

How to apply:
1. Before editing, measure fan-in. Search every test directory for references to the file you will change, by name, by import, and by any distinctive strings or lines tests might assert on. Count the hits.
2. Set the budget from that count, not from a fixed number. Low fan-in: run touched tests plus a neighbour. High fan-in: run every referencing test locally, or a deliberately chosen subset that covers each assertion style (behavioural, snapshot or golden output, structural or line-pinning). Say which option you chose.
3. Treat tests that pin literal content as a risk on their own. Any edit to whitespace, ordering, or wording in a high-fan-in file can break them. Find those tests first.
4. Write the measured count and the command that produced it into the change description, so reviewers can see the blast radius.

Gap 2: reviewers judge a diff and never see the required checks.
Each review round looks at the code delta and reports findings about behaviour. If the required check takes longer than the gap between rounds, no reviewer ever sees it fail. Approval then lands on a commit that has not passed CI. Approval and green CI are separate signals, and having one does not imply the other.

How to apply:
1. Make the status of the required checks on the exact head commit an input to every review round. A reviewer should not approve while those checks are pending or failing. Either wait for them, or mark the approval conditional on that commit going green.
2. Pace review rounds to the slowest required check, or start the slow checks early, so their results exist before the next round begins.
3. Never count the final review round as done until the required checks on the approved commit have passed. If they fail, the fix should count as part of that round, not as a push past the cap.
4. Automate it where possible: merge rules that require the checks to pass on the approved commit, and dismiss approval when new commits arrive.

General principle: a fixed per-change budget, whether for tests run or review rounds, quietly fails on high-fan-in changes and on slow checks. Scale verification to measured dependents, and tie approval to machine verification of the same commit.
