---
id: scope-holds-narrowly-give-them-an-exit-and-make-detectors-se
kind: methodology
title: Scope Holds Narrowly, Give Them an Exit, and Make Detectors See Persistent States
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated job keeps a shared workspace in sync and repeated fixes fail to move it, look for these recurring failure shapes.

1. One item's answer should not decide for every item. A chain of sequential gates that returns at the first unresolved item turns a local problem into a global block. Underlying tools often add to this: an operation may refuse on any pending or staged change, even one it would not touch. Check each item on its own. Act on the ones that are clear, hold only the ones that are not, and report the two sets apart. Before you rely on a tool's refusal behavior, check exactly what makes it refuse, so you know whether your hold is narrow or as wide as the whole workspace.

2. Every hold needs an end. If a blocked state only repeats the same message each cycle, and the only way out is a manual action that policy forbids, it will last forever. Track how old each hold is. Define escalation steps by age, such as notifying an owner, opening a ticket, or taking a safe automatic action like setting work aside or moving it to a side branch. Make sure at least one exit path is permitted under your own rules.

3. Precondition checks in scheduled jobs should not let one stray file abort the whole run. A sync that aborts when any single file is uncommitted turns one forgotten edit into a skipped run for every consumer. Run downstream units whose inputs are clean, quarantine or skip only the affected parts, and alert loudly with the exact offending item. Also watch for staleness downstream, such as consumers still on an old revision. That is how silent skips show up.

4. A detector must observe the state, not one past phrasing of it. A problem-class monitor that matches one log message can report zero occurrences while the problem is ongoing. This happens when the message was printed once, or when the job logs only on transitions (start or change) and not on every cycle. An auto-close rule like 'no occurrences in N days' will then close a live problem. Feed detectors a per-cycle status signal, such as a summary line that lists currently held targets. Keep the class open while any target is still in the bad state. Before trusting a zero, compare the detector's count with the raw records of the condition.

5. Validate the new detector against real data before you ship it. A broadened matcher can overshoot, for example by matching every summary line instead of only those that report a held target. Count its matches over history and compare them with a known-good tally, checking both false negatives and false positives.

Meta-lesson: when several merged fixes do not change the outcome, stop patching and do a root-cause pass. Look for the shared shape, such as 'one item blocks all', 'a state with no exit', or 'a monitor blind to a persistent state', across the job, its preconditions, and its monitoring.
