---
id: treat-a-blocked-tool-as-a-reroute-signal-not-a-stop-signal
kind: pattern
title: Treat a blocked tool as a reroute signal, not a stop signal
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When delegating work to autonomous agents, state explicitly in the instructions what a blocked, failing, or denied tool means: it is a cue to try a different route to the same goal within the same turn, not a reason to halt and report back. Without this instruction, agents tend to stop at the first refusal or error and return a partial result, which wastes a full round-trip.

How to apply:
1. In the task instructions, name the expected fallback behavior directly. For example: if one way of fetching, reading, or executing fails, try the other available methods before giving up.
2. Where you can, list the alternate routes that exist for the goal, such as a different access method, a cached or mirrored copy of the source, an alternate interface, or a different tool that yields the same information. Agents use routes they have been told about far more reliably than routes they would have to invent.
3. Require the agent to report every route it attempted and the outcome of each, whether it succeeded or not. This makes the fallback behavior auditable and shows whether a failure was real or just a first-attempt failure.
4. Keep this instruction in the shared preamble when running several agents in parallel, so every run applies the same persistence policy.

Limits:
- This only helps when genuine alternate routes exist. If no other method can actually accomplish the task, the correct outcome is an honest report that it could not be done.
- Make explicit that rerouting never permits fabricating, guessing, or simulating a result. The agent should label any output from a degraded route, such as a stale copy or a partial read, as such.
- Rerouting should not be used to get around access controls or policies that are deliberately blocking the action. It applies to incidental failures, not intentional restrictions.
