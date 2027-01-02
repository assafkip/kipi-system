---
id: stop-repeat-review-rejections-by-fixing-the-contract-not-the
kind: methodology
title: Stop repeat review rejections by fixing the contract, not the symptom
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change keeps getting rejected after each fix, the individual faults are usually symptoms of a few structural causes. Look for these four.

1. Make implicit contracts explicit.
If several components each infer the same fact on their own (for example, what capabilities an actor has), they will eventually disagree. Each infers it from whatever clues are nearby: a name, a directory, a leftover artifact. Patching one inferring component only moves the disagreement to the next one.
- Define the fact once, as an explicit, authoritative value.
- Have every consumer read that value instead of guessing.
- During analysis, group faults by the question they answer. If many faults are different answers to one question, the fix is a single source of truth, not more patches.

2. Check whether a rule still has a subject.
When a related change elsewhere removes the state a rule was written for, that rule can only be dead or wrong.
- After upstream changes land, ask: can the condition this rule handles still occur?
- If it can't, delete the rule or rewrite it for the state that now actually happens. Don't keep tuning it.

3. Treat merging the mainline as a semantic event, not just a mechanical one.
Passing conflict checks and tests does not mean the assumptions in your change still hold.
- After each merge, list the facts and invariants your change depends on.
- Check whether the incoming work changed any of them.
- Add this as an explicit step in your merge or review checklist. Late-stage regressions often come in exactly this way.

4. Make sure tests run in the environment they claim to test.
Tests that launch a subprocess or agent may inherit environment variables from the developer's or reviewer's shell. CI never sets those variables, so the test passes in one place and fails in another. Sometimes only one kind of runner can see the failure.
- Start child processes with an explicit, minimal environment.
- Assert on the variables the code depends on.
- Run the test at least once with a scrubbed environment to confirm it does not depend on ambient state.

General heuristic: if each round of fixes brings a new rejection, stop fixing faults one at a time. Classify them by root cause (implicit contract, obsolete rule, unexamined merge, environment leakage) and fix the cause.
