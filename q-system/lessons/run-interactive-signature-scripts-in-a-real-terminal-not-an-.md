---
id: run-interactive-signature-scripts-in-a-real-terminal-not-an-
kind: pattern
title: Run interactive-signature scripts in a real terminal, not an agent shell
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Some scripts perform actions that require a genuine interactive terminal (TTY), such as accepting agreements, signing documents, or confirming consent prompts. When these run through an automated agent's non-interactive shell, the underlying tool may silently refuse or skip the action, while the wrapping script still reports success because it does not check the real outcome.

How to apply:
1. Identify scripts that depend on interactive input or a TTY (signature prompts, acceptance dialogs, password or confirmation entry).
2. Run those scripts yourself in a standalone terminal application, not through an agent or automation harness.
3. Do not trust the script's own summary messages. Verify each action independently, for example by checking the resulting status, the generated artifacts, or the remote system's record.
4. Where possible, harden the script. Detect a missing TTY at startup and fail loudly. Check the exit code or result of each step. Report per-item success or failure based on verified results rather than a fixed message.
5. Let the agent prepare inputs and verify results afterward, but keep the interactive step itself in a human-operated terminal.

Scope: this only matters for tools that require an interactive terminal session. Ordinary non-interactive commands can run through the agent normally.
