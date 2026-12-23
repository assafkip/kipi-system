---
id: run-human-gated-scripts-in-a-real-interactive-terminal
kind: pattern
title: Run human-gated scripts in a real interactive terminal
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Some scripts are deliberately built to require a human at the keyboard: approval/sign-off steps, destructive operations, credential prompts, irreversible deploys. They typically enforce this with an interactivity gate (for example, checking that stdin/stdout is attached to a real TTY, requiring a typed confirmation, or detecting non-interactive or automated invocation) and refuse to proceed otherwise.

How to apply:
1. Identify gated scripts up front. If a script is meant to prove a human approved an action, treat it as human-only, and label it that way in its usage text or docs.
2. Execute it by pasting or typing it directly into your own terminal application. Do not route it through an assistant's or tool's inline 'run this' shortcut, an embedded runner, a CI job, or any wrapper that executes on your behalf. Those paths run the command inside the automation session, which is non-interactive, so the gate correctly rejects it.
3. When a gated script refuses to run, do not weaken or bypass the check (forcing a pseudo-TTY, piping in 'yes', setting skip flags). The refusal is the safeguard doing its job. Re-run it from a real terminal instead.
4. Keep the boundary narrow. Ordinary, non-gated commands can still run through inline or automated shortcuts as usual. Only scripts designed to require direct human input need the manual path.
5. When writing such scripts, make the failure message explicit, e.g. 'This step must be run by a human in an interactive terminal'. Operators then know to switch execution context rather than debug the script.
