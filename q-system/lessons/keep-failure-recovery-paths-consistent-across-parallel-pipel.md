---
id: keep-failure-recovery-paths-consistent-across-parallel-pipel
kind: pattern
title: Keep Failure-Recovery Paths Consistent Across Parallel Pipelines
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a system has several parallel pipelines that produce the same kind of output, check that each one handles a quality-check failure the same way. Otherwise one path recovers gracefully and its sibling just stops.

Pattern observed: a primary generation path handled a failed quality check in two steps. First it ran one automatic revision. If the check still failed, it returned the draft together with one targeted clarifying question for the user, chosen from a configured map of failed-check to question. A sibling path, added later for a different output channel, caught the same failure type and simply returned a refusal. It had no revision step and no question. The question map already covered every check that failed, so the safety net existed but was never wired into the newer path.

How to prevent and detect this:
1. Put the failure-handling policy in one shared function. Do not copy it into each pipeline. Every path that can raise the quality failure calls the same handler, which does the revision, then the question, then returns the draft.
2. Add a contract test that runs every pipeline variant against a fixture that fails a quality check. Assert that each variant ends in the same terminal state, for example draft plus one question, and never in a bare refusal.
3. Record which stages ran on each attempt. When debugging, compare the recorded stage sequence of the failing path with the healthy path. A missing stage, such as no revision step, points straight at the defect.
4. When you add a new pipeline variant, list the shared policies it must honor (revision, user questions, ordering of questions) as a checklist in review.

Related input-hygiene issue: the input mixed instructions for the writer (how to write) with facts about the content (what is in or out of scope), with nothing marking which was which. The generator cannot tell a style constraint from a content fact, and either one can end up as the output's opening line. Give inputs explicit separate fields or delimiters for method, constraints, and source material, and put the source material first.

Process rule: if the same failure happens twice on the same class of input, stop retrying and diagnose. A third run with equivalent input costs time and tells you nothing new. Before rerunning, compare the stage sequences, read the failure-handling code for that path, and check whether recovery mechanisms that already exist are actually reachable.
