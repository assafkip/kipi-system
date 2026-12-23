---
id: keep-one-behavior-in-one-pr-and-test-failure-paths-at-the-jo
kind: methodology
title: Keep one behavior in one PR, and test failure paths at the job level
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a change uses every allowed review round, and each round turns up a new major finding. Two root causes are common, and both can be prevented before review.

1. Don't split a single behavior across separately reviewed changes.
If a rule and its exception (for example, a limit and the exemption from that limit) land in different PRs, the reviewer sees one PR at a time. They will flag the missing half as a defect, and you spend a round explaining or re-deriving a fix that already exists elsewhere.
- When planning work slices, group by behavior, not by layer or component. Everything needed to make one behavior correct and complete should ship together.
- If a split can't be avoided, merge the dependency first. Or state it explicitly in the PR description ("exemption for X arrives in the follow-up; until then this path is unreachable or feature-flagged"), and make the interim state safe on its own.
- Before requesting review, ask: "Judged in isolation, is this PR correct?" If not, restructure it.

2. Test failure paths at the level of the whole job, not only per function.
Unit tests that drive each step individually against healthy dependencies do not prove the orchestration survives a partial failure. Reviewers tend to find exactly that gap.
- For each scheduled job or multi-step workflow, list its steps and its external dependencies.
- For each step, write a test that makes that step (or its dependency) raise or time out. Then assert the job-level guarantees still hold: the remaining independent steps still run, the required output is still produced, and the alert or alarm still fires.
- Assert on observable outcomes (what was produced, what was signaled), not on internal calls.
- Treat "one step fails, the job still delivers its critical side effects" as a required test category in your definition of done.

Pre-review checklist:
- Does this PR contain the full behavior, including its exceptions?
- For every step in each job, is there a test where that step fails and the job-level guarantees are still checked?
- Have I reviewed my own PR as a stranger with no context from other branches?
