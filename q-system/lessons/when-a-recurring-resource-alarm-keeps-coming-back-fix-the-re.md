---
id: when-a-recurring-resource-alarm-keeps-coming-back-fix-the-re
kind: methodology
title: When a Recurring Resource Alarm Keeps Coming Back, Fix the Real Consumer, Not the Symptom Label
date: 2026-12-31
prose_accepted: 2026-12-31 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: an alarm keeps firing after many clean-up fixes. Each fix works on its own terms, and the alarm still returns. This usually means the team is repairing the resource the alarm is named after. The real driver is a different resource that shows up through it.

How to diagnose:
1. Break the alarmed metric into its components before acting. A storage-full alert, for example, can be driven by persistent files or by memory spilling into swap. Measure each component's share of the minute-to-minute swing, not just its total size. The volatile component is usually the one causing repeat incidents.
2. Count your past fixes and sort them by which component they touch. If dozens of changes all target one component and the alarm still recurs, that component is already stable. Stop investing there.
3. Treat cleanup tools' self-reported savings with suspicion. Tools often overcount, for example by counting shared or deduplicated data once per copy. Verify with the system's own free-space or pressure metric before and after.

How to keep a known cause from getting lost:
4. Search prior incident notes, reviews and tickets for the same diagnosis. If it appears several times with no owner, the gap is ownership, not knowledge.
5. Turn the diagnosis into one owned work item. Its done-condition must be a measurable reduction, such as lower peak memory or fewer concurrent heavy processes. Do not accept 'added a log line' or 'added a check note' as an outcome.
6. When reviewing a capacity plan, flag any resource dimension it does not address. Block approval until that dimension has a plan or an explicit, accepted risk.

How to make an admission control actually hold:
7. List every path that can start resource-heavy work: automated schedulers, interactive sessions, sessions spawned by other sessions, and ad-hoc scripts. A capacity gate on only one path is an implicit contract that the other paths will be well behaved. They won't be.
8. Move the gate to a shared chokepoint every launcher must pass through, or apply it to each path. Re-check the gate whenever a new launcher is added.
9. Make the lean configuration the default for every launcher. If one launcher was fixed to skip heavy helper processes, apply the same default to all the others. One unfixed path can multiply the load, for example when each session brings its own set of helpers.
10. Afterwards, confirm the volatile component's peak has dropped under real concurrent use, not only in isolated tests.

Rule of thumb: if the same alarm survives several fixes aimed at the resource it is named for, assume the cause sits in another resource. It is likely entering through a path your controls don't cover.
