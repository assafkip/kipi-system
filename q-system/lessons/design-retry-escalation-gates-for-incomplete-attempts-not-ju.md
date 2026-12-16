---
id: design-retry-escalation-gates-for-incomplete-attempts-not-ju
kind: methodology
title: Design retry/escalation gates for incomplete attempts, not just successful ones
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a gate decides whether another attempt (another review round, retry, or iteration) is allowed, it is easy to define its evidence only from attempts that completed: 'grant another round if the last one produced findings or a change.' An attempt that never finished (crashed, timed out, was abandoned) produces neither, so the gate reads it as 'nothing left to do' and refuses. If the downstream verdict logic shares the same premise, both refuse the same state and the process deadlocks at its cap with work still open.

How to avoid it:

1. Ask the completion question first. Before 'is there evidence another attempt pays off?', check 'did the previous attempt finish?' An unfinished attempt should be a separate state with an explicit exit: resume it, re-run it, or escalate. It should never be read as 'no findings'.

2. Decide when an attempt is counted, and do it the same way everywhere. Some components count the attempt when they claim the slot, before the work runs, so an interrupted attempt still uses up budget. Others reuse an open, uncompleted claim of the same kind, so a retry re-enters the same attempt. Pick one rule. Write it down once. Make every runner follow it. Check that the design docs and the code describe the same rule. Divergence here silently burns budget on failures.

3. Model the lifecycle as a state machine and test it exhaustively. Enumerate every combination of the lifecycle flags, for example (claimed, completed, has findings, has delta). For each one, assert the expected decision and that a path forward exists. No reachable state should be refused by every rule. Tests that only cover the gate's main predicate and its input validation will miss states that sit between two lifecycle events.

4. Make refusals diagnosable. When several rules can refuse, report which rule fired and why, and test each branch's message and path. Otherwise an operator cannot tell 'no evidence' apart from 'incomplete attempt'.

5. Include environment states in the walk. For example, a dependency resolver that returns a location whose sibling modules are missing. Partial environments produce states the main logic never anticipated.

6. Point mutation testing at the lifecycle. Mutants that only flip predicate conditions will not reveal a missing state. Also mutate the transitions: drop the completion event, or count at claim versus at completion. Then confirm the state-walk tests fail.

Rule of thumb: any gate that consumes evidence from a previous step must define its behavior when that step produced no evidence because it never ended.
