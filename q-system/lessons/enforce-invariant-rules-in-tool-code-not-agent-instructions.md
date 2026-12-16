---
id: enforce-invariant-rules-in-tool-code-not-agent-instructions
kind: pattern
title: Enforce invariant rules in tool code, not agent instructions
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a rule must hold on every run without exception, encode it as a hard constraint inside the tool or interface the agent uses, rather than relying on written instructions or prompts asking the agent to comply. Instructions are advisory: agents may forget them, misinterpret them, or override them when local context seems to justify an exception. A constraint enforced in code cannot be skipped.

How to apply:
1. Identify rules that are true invariants, meaning they must hold every single time (for example, a limit on how many records an automated run may create, or a ban on certain actions during a run).
2. Find the narrowest choke point where the action actually happens, such as the function or tool that performs the write, creates the item, or calls the external system.
3. Add the guard there: a cap, a deduplication check, a mode flag that rejects the action, or a counter that refuses calls past a threshold. Return a clear, explicit refusal so the agent can continue gracefully instead of retrying.
4. Keep the instruction as documentation if helpful, but treat the code-level guard as the source of truth.
5. Verify by running the workflow again and confirming the unwanted action count is zero, not merely reduced.

Typical symptom this fixes: automated agents repeatedly re-raising the same low-value item (such as a recurring alert nobody will act on) despite being told not to. Once the creating tool itself enforces the limit, the repetition stops entirely.

When not to use: for one-off or situational guidance that only needs to be followed once, or where judgment and flexibility are desirable, plain instructions are sufficient and hard-coding adds unnecessary rigidity.
