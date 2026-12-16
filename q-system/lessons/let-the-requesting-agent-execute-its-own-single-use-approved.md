---
id: let-the-requesting-agent-execute-its-own-single-use-approved
kind: pattern
title: Let the requesting agent execute its own single-use approved command
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When an automated agent needs human approval for a destructive action, and the approval mechanism issues a one-time token bound to the exact command text, have the same agent execute the command immediately after approval is granted. Do not have it hand back a token or command for someone else to run later.

Why: single-use approval tokens are tied to a precise command string. If the approval is recorded and replayed in a later run, the command almost never comes out byte-for-byte identical. Arguments get reordered, paths or timestamps change, quoting differs, or the agent rephrases the invocation. The token then fails validation and a fresh approval is needed anyway. Detaching approval from execution adds friction and gives no reuse benefit.

How to apply:
1. The agent composes the exact destructive command and requests approval for that literal text.
2. Once approval is granted, the same agent runs that exact command in the same session, without regenerating or reformatting it.
3. Don't persist one-time tokens for future runs, and don't build workflows that depend on replaying them.
4. For recurring operations (such as periodic syncs), expect a new approval each run. If that is too costly, move the operation to a standing, scoped permission instead of trying to reuse one-time tokens.

Scope: this applies only to single-use approvals bound to exact command text. It does not apply to standing or policy-based permissions, which are meant to be reused across runs.
