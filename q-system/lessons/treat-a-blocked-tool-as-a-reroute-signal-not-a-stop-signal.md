---
id: treat-a-blocked-tool-as-a-reroute-signal-not-a-stop-signal
kind: pattern
title: Treat a blocked tool as a reroute signal, not a stop signal
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When delegating work to autonomous agents, state explicitly in the instructions how to handle a tool that is blocked, denied, rate-limited, or failing. Without this guidance, agents tend to halt at the first refusal and report back, even when other viable paths exist.

How to apply:
1. In the task prompt, say upfront that a blocked or failing tool means trying an alternate route within the same turn, not ending the task.
2. Name the kinds of fallback routes that are acceptable for the task, for example a different retrieval method, a cached or mirrored copy of the source, or an equivalent tool with a different access path.
3. Require the agent to list every route it attempted, with the outcome of each, so the reviewer can see how thorough the search was and where it failed.
4. Define a clear stopping condition: once the reasonable alternatives are exhausted, the agent stops and reports honestly what could not be done.
5. When running several agents in parallel, put the same instruction in every prompt so that behavior is consistent across runs.

Why it works: agents often read a single tool failure as a hard boundary. Stating that rerouting is expected changes that default, and asking for a list of attempted routes makes the persistence visible and auditable.

Limits: this only helps when genuine alternatives exist. It does not permit fabricating, guessing, or simulating a result when no route can actually do the job. Make that explicit too, for example: 'if no route succeeds, say so; never invent the output.' Also respect intentional blocks. If a tool was denied on purpose for policy or permission reasons, the agent should not go around that restriction.
