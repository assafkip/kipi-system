---
id: classify-the-failure-before-choosing-its-retry-policy
kind: methodology
title: Classify the failure before choosing its retry policy
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated agent's own action fails (an API call, a push, a branch update), don't route that failure into the decision table that judges the *work item's content* (failing checks, merge conflicts, rejected reviews). Content verdicts often end in destructive steps like closing, abandoning, or escalating. A failed call tells you nothing about the content, so sending it through that table produces wrong outcomes. No retry tweak inside the wrong table fixes this. Each tweak only moves the failure to a different wrong outcome. Common versions:
- Count before acting: transient blips get the item closed.
- Never count: the item retries forever.
- Cap at N: a long outage closes the item anyway.

How to apply:
1. **Classify first.** Before picking any retry policy, ask whose fault the failure is. Separate at least these classes:
   - Content failures: the work itself is bad.
   - Environmental failures: auth errors, server errors, outages, rate limits.
   - Own-logic failures: bugs in the agent.
   Each class gets its own handling path and its own set of allowed outcomes.
2. **Give environmental failures a non-destructive path.** Stop or back off. Surface the failure to a human or a status channel. Never let it reach terminal actions such as closing, deleting, or escalating as if the content were bad. Write this down as an explicit rule.
3. **Check existing rules before inventing a new policy.** If your system already has a failure-classification or retry rule, apply it. A review fix that invents a fresh policy is a sign the failure was routed to the wrong class.
4. **Test the input class, not the last bug report.** When a review finds a bad input, list the whole class it belongs to and cover the boundaries:
   - a single transient failure
   - a persistent failure
   - a failure that lasts longer than any cap or threshold
   - recovery after the cap is reached
   - recovery before the cap is reached
   - different error kinds (5xx vs 4xx vs auth)
   Reproducing only the reported case lets the next reviewer find the neighbor case.
5. **Test behavioral promises, not their anchors.** If the docs or contract tests promise something like 'retried once per revision, never closed for this', test that promise directly. Drive the scenario and assert the outcome. A test that only checks that the referenced functions or keywords exist will keep passing after the promise has become false.
6. **Escalate repeated review churn into a root-cause analysis.** If successive fixes keep moving the same failure to a different wrong outcome, stop patching. Re-examine the classification.
