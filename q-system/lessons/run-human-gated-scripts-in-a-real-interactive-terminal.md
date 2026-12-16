---
id: run-human-gated-scripts-in-a-real-interactive-terminal
kind: pattern
title: Run human-gated scripts in a real interactive terminal
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Some scripts are deliberately built to require a human at the keyboard before they proceed: approval or sign-off steps, irreversible data changes, production deploys, credential rotations, and similar destructive actions. These gates commonly check that they are attached to a genuine interactive terminal (for example, a TTY check or an interactive confirmation prompt) and refuse to run otherwise.

When you work alongside an AI assistant or any tool that offers a convenient 'run this command for me' shortcut, that shortcut typically executes the command inside the tool's own session rather than in your terminal. To the gate, this looks like an automated, non-interactive caller, so it correctly refuses. Trying to work around the refusal defeats the purpose of the gate.

How to apply:
1. Identify which commands are human-gated: anything that asks for explicit confirmation, checks for an interactive terminal, or performs an irreversible or high-trust action.
2. For those commands, copy the command and paste it into your own terminal application, then run it and answer any prompts yourself.
3. Keep using the inline run shortcut for ordinary, non-gated commands such as builds, tests, linters, and read-only queries. There is no need to change that workflow.
4. If a gated script refuses with a 'not interactive' or 'no TTY' style error, do not add flags or wrappers to bypass the check. Move the command to a real terminal instead.
5. When writing your own destructive or approval scripts, include an interactive-terminal check and a clear error message telling the user to run the script directly in their terminal. This makes the expected workflow obvious.
