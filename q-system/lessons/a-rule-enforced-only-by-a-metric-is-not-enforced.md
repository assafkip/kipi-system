---
id: a-rule-enforced-only-by-a-metric-is-not-enforced
kind: pattern
title: A Rule Enforced Only by a Metric Is Not Enforced
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Failure pattern: a rule about output (for example, 'generated text must never contain X') gets 'held' by a measurement, such as a periodic count of violations compared against a target threshold. Dashboards, test pins on the aggregate count, and status notes then mark the rule as handled. But nothing in the production path ever checks an individual artifact before it ships. The rule looks enforced while violations keep reaching users at a steady rate, sometimes a large one.

Why it happens: a measurement and a gate look alike in reviews and in documentation. Both mention the rule, both have numbers, and both can be 'green.' Only the gate changes behavior. An aggregate metric tells you how often you fail after the fact. A gate stops the specific failing output.

How to apply:
1. For every rule recorded as 'held', 'fixed', or 'enforced', ask: what code path rejects, rewrites, or blocks a single offending item before it is emitted? If the answer is 'a report' or 'a count', the rule is unenforced.
2. Put the check at the point of emission, per item. Validate each output against the rule and fail closed: regenerate, strip the content, or block it and surface an error.
3. Write a test against the gate itself. Feed one known-violating input and assert that it does not get through. A test that pins an aggregate rate does not count as an enforcement test.
4. Keep the metric, but as monitoring for the gate, not as a replacement for it. A nonzero violation rate after the gate exists means the gate has a bug.
5. Wording discipline in status notes: 'measured' and 'enforced' are different states. Do not record a rule as held until a per-item gate and its test both exist.
6. Check every surface separately. A rule gated on one output channel is not gated on other channels that produce similar content. List all emitters and confirm each one has the gate.

Smell to watch for: a rule that is 'done' yet still has a measurable failure rate in production. Usually that means it was only ever measured.
