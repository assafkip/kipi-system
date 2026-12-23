---
id: pair-selective-ci-with-a-scheduled-full-run-on-the-main-bran
kind: methodology
title: Pair selective CI with a scheduled full run on the main branch
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: When CI runs only the tests affected by a change, a test that breaks on the main branch can stay broken without anyone noticing. Nothing selects it until some later, unrelated change happens to touch code that triggers it. That change then fails, and its author and reviewers spend review rounds diagnosing and fixing a breakage they did not cause. The real cost lands far from the cause and is hard to attribute.

How to prevent it:
1. Keep selective test runs for pull requests, since they give fast feedback. Treat them as an optimization, not your source of truth.
2. Add a scheduled full test run against the main branch, for example nightly or after each merge. Make it fail loudly by sending alerts to a channel the team watches, opening a ticket, or marking the branch red. A silent dashboard is not enough.
3. Assign an owner to fix red-on-main failures within a short service-level target. Treat a failing main branch as an incident, not background noise.
4. When a selective run fails on a pull request, first check whether the same test also fails on the main branch's current head. If it does, label it as pre-existing. Route the fix to a separate change, and do not count it against the pull request's review cycle.
5. Optionally, keep a known-broken list that the full run maintains. Selective runs can then warn or skip with a clear pre-existing-failure message instead of blocking unrelated work.
6. In retrospectives, count how many review rounds or blocked merges came from inherited failures. A rising count means the full-run cadence is too slow or failures are not being fixed fast enough.

Principle: Any test-selection scheme leaves coverage gaps in time. Close them with a periodic exhaustive check that makes breakage visible the moment it reaches the main branch, so the cost falls on whoever caused it and not on whoever finds it next.
