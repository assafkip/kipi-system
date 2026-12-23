---
id: replace-unexplained-time-based-waits-with-explicit-clearing-
kind: methodology
title: Replace Unexplained Time-Based Waits with Explicit Clearing Conditions
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Automation that holds work items (tickets, pull requests, jobs) often uses a fixed time delay as a stand-in for a question the system could not answer when the delay was written, such as 'is someone already working on this?' These delays outlive their purpose and hide real problems.

Why fixed waits go bad:
1. They are guesses that become permanent. A delay added because no ownership or activity signal existed tends to stay after direct signals (claims, assignment markers, activity logs) arrive. The guess and the real answer then sit side by side, and the guess keeps winning.
2. They are too cheap to add. A one-line constant needs no justification and looks prudent in review. Other holding mechanisms, such as labels or states, may already require a named consumer, while the time constant escapes that rule.
3. They hide missing actors. 'Waits N hours' reads like a plan even when nothing will happen during those hours. Often the item is really waiting on an event (a new commit, a reply), and each automated component assumes another one will act. Remove the timer and the circular handoff, where A defers to B and B defers to A, becomes visible.
4. They drift from their context. When a job's schedule or limits change (for example, from daily to every few hours), embedded time windows sized for the old cadence silently become wrong. Fixes applied to one location leave copies elsewhere untouched.

How to apply:
- Treat every hold as a contract. Any wait must state (a) the question it stands in for, (b) the event that clears it, and (c) who or what produces that event. If no actor produces the clearing event, the item is stuck, not waiting.
- Prefer direct signals over elapsed time. When an ownership, claim, or activity record exists, query it and delete the time-based proxy.
- Apply the same rule to time constants as to other holding mechanisms. Enforce it with a check or test: a wait with no documented reason and clearing event fails review or CI.
- Make waits observable. Record how often each hold fires and what ended it. A hold that always expires without its clearing event having happened is a sign that nobody is coming.
- Audit for circular deferral. For each item type, trace who acts next. Every path must end at a concrete actor or event, not at another component's wait.
- When a cadence or limit changes, search the whole codebase for derived time windows and fix them all together, not only the instance that was reported.
- When removing a class of waits, remove every copy. Grep for the pattern rather than relying on the files someone happened to look at.
