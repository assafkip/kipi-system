---
id: let-the-requesting-agent-execute-its-own-single-use-approved
kind: pattern
title: Let the requesting agent execute its own single-use approved destructive command
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When an automated agent must obtain a one-time approval before running a destructive operation, and that approval is bound to the exact text of the command, have the same agent execute the command immediately after the approval is granted. Do not have it hand back a code or command string for a human or another process to replay later.

Why: single-use approvals tied to exact command text are brittle. If the approved command is copied, reconstructed, reformatted, or regenerated later, even a tiny difference (argument order, quoting, whitespace, a timestamp, a changed flag) breaks the match. The approval then no longer applies, and the operation needs a fresh approval every time. Recording an approval code for later reuse defeats its purpose and creates repeated friction.

How:
1. Structure the workflow so that the requester, the approval, and the execution happen in one continuous step owned by the same agent.
2. The agent builds the final command text once, submits that exact text for approval, and on approval runs that same in-memory text unchanged.
3. Avoid any handoff between approval and execution, such as printing a code for someone to paste, storing it for a later run, or having a different component rebuild the command.
4. For a recurring destructive task, expect a new approval on each run. Do not try to cache or replay a previous one-time approval.
5. Log the approved command and its result together for auditability.

Scope: this applies only to one-time, single-use approvals bound to an exact command string. It does not apply to standing or scoped permissions that intentionally cover a class of commands across runs. If a recurring task truly needs to run without per-run approval, request an appropriate standing permission explicitly rather than reusing one-time codes.
