---
id: trace-every-new-outcome-to-all-of-its-downstream-readers
kind: methodology
title: Trace every new outcome to all of its downstream readers
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you add a new outcome, status or reason code to a component, the review risk is usually not the component itself. It is everything that later reads what the component wrote. Repeated rejections that each find a different downstream problem are a sign that the outcome's readers were never listed.

How to apply:

1. Treat outcome values as a closed contract, enforced where they are written. If a field is meant to hold a fixed vocabulary, check it at the point of writing, with an assertion, an enum or a validation function. Don't leave the rule as a comment next to one of the readers. A rule that only lives near the reader lets a new writer with free text pass every existing test.

2. Before adding an outcome, write down who reads it. List every consumer of that value: labels, notifications, comments, alerts or pages, retry logic, dashboards, and downstream processes that pick up the record later. Walk each one and decide what it should do with the new value. Make this list part of the change description, so reviewers check the list instead of finding readers one round at a time.

3. Extend scenario tests past the process boundary. A test harness that only counts effects inside the component that produced the outcome can be right about that component and still miss the bug. Make end-to-end scenarios run at least one hop downstream, through whatever consumes the output, such as a converger, scheduler or notifier. Assert on the user-visible side effects, like alerts sent or items parked, at the end of that chain.

4. Find invocations by behavior, not by name. Guard or census tests that locate risky call sites by matching a known list of variable or function names break silently when someone routes a call through a new indirection, such as a generic command variable or a wrapper. Prefer one of these:
   - Route all such calls through a single wrapper that applies the guards, and test the wrapper.
   - Detect call sites structurally, or instrument at runtime and record the actual invocations.

5. Make staleness checks fail loudly. If a test asserts an expected count, for example 'there are N launches', a mismatch must fail the build. It must not warn or quietly pass. When the count drifts, update the census and the guard coverage in the same change.

Checklist for any change that introduces a new result value:
- Is the vocabulary validated at the writer?
- Is every reader listed and handled?
- Does a scenario test cover the full downstream chain?
- Does the guard or census still see every invocation path, including new indirections?
