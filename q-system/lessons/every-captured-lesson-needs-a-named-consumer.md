---
id: every-captured-lesson-needs-a-named-consumer
kind: pattern
title: Every Captured Lesson Needs a Named Consumer
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Writing a finding down doesn't make it reusable. The finding also needs a path that puts it in front of whoever hits the same situation next. If nothing reads it at the moment of need, the remedy can sit in a log while the same failure gets recorded again, maybe more than once.

Why it happens: records like issue logs, retrospective ledgers, and spillover queues are usually read by tooling that asks administrative questions, such as "Is this item ready?" or "Should this be promoted?" Nothing asks the question that matters: "Is this record relevant to what I'm about to do or conclude right now?" So the organization holds the answer, but the person or agent making the decision never sees it.

How to apply:
1. When you write any finding, name its consumer: the specific process, check, or role that will read it, and the trigger that makes them read it. "Someone should fix this" names no one, so treat it as no consumer.
2. Prefer pull at the decision point over push to a store. Before recording a conclusion like "can't be done", "blocked", or "unsupported", search existing findings for the same capability or symptom and show any matches before the conclusion is accepted.
3. Make the remedy retrievable by the situation, not just by the item's status. Index or tag findings by the symptom or decision they apply to, so a lookup at decision time can find them.
4. Add a field such as "Consumer / trigger" to the finding format, and treat a finding without one as incomplete.
5. When a failure recurs, first check whether its fix was already recorded. If it was, the root cause is the missing path to the decision-maker, not the original problem. Fix that path.
6. Audit your knowledge stores now and then. For each kind of record, ask who reads it and when. A store with writers but no relevant readers is write-only memory.
