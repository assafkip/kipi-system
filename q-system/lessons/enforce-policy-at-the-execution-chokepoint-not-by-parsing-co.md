---
id: enforce-policy-at-the-execution-chokepoint-not-by-parsing-co
kind: pattern
title: Enforce policy at the execution chokepoint, not by parsing command text
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a guard must decide whether some action is about to happen (a tool contacting the network, a job touching a protected resource, a process acting on a scoped target), put the check where the action actually executes, not in a pre-execution hook that inspects the unexpanded command text.

Why text classification fails:
- The question being answered is a fact about a running process: which program runs, with which resolved arguments. A pre-execution hook only sees source text that has not been expanded yet.
- The set of texts that can cause a program to run is open-ended: variables, command substitution, subshells, wrappers that take option values, exec-style options on other utilities, input redirection, aliases, and scripts written to disk earlier and invoked indirectly.
- Any classifier over that set must choose. It can be complete, matching every mention and so wrongly blocking harmless commands that only reference the program by name (search, print, list). Or it can be precise, matching only invocations it recognizes and so missing forms it did not anticipate. It cannot be both.
- Tuning between these two poles moves the hole without closing it. Fixing a false positive by narrowing the matcher typically opens several new bypasses. Indirect invocation through a separate script file usually beats every version.

The signal that you are in this trap: each review round finds new bypasses in the text-parsing layer. Meanwhile findings in the rest of the guard (the policy logic, path handling, the hook's contract) shrink round over round. When defects converge everywhere except the parser, the parser is the wrong enforcement point, not a buggy one.

What to do instead:
1. Name the single chokepoint every path must pass through. This is usually the program's own entry point, after the shell has expanded everything and the argument parser has settled the final values, and before the first side effect such as a network call or write.
2. Put the authoritative check there. Validate the resolved arguments against policy and refuse to proceed on any violation. Because it runs on final values, it is immune to how the invocation was spelled.
3. Keep any outer hook as advisory defense in depth: early, friendly errors for common cases. Never make it the only gate, and accept that it will be incomplete.
4. If several programs need the guard, share one check function and call it at each entry point. Add a test that fails if a new program lacks the call.
5. When a design note already says the real fix belongs inside the executed component, treat that as the primary work item, not as spillover. Effort poured into the outer layer instead tends to produce repeated review rounds with no convergence.

Review heuristic: for any gate, ask "can the guarded action happen without passing through this check?" If the answer depends on how a command was written rather than on what actually ran, the gate is in the wrong place.
