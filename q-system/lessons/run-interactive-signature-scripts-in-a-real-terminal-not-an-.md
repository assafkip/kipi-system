---
id: run-interactive-signature-scripts-in-a-real-terminal-not-an-
kind: pattern
title: Run interactive-signature scripts in a real terminal, not an agent shell
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Some tools require a genuine interactive terminal (TTY) to complete an action such as accepting a waiver, signing an agreement, or confirming consent. When these tools are invoked through an automated agent's shell or any non-interactive wrapper, the signature step can be silently refused while the surrounding script still reports success.

How to apply:
1. Identify any step that requires interactive confirmation or a signature (prompts, acceptance dialogs, consent flows).
2. Run those steps yourself in a real terminal application with a true interactive session, not via an agent, CI runner, piped input, or wrapped shell command.
3. Do not trust the wrapper script's summary output. Verify the outcome independently: query the actual state, check the service's records, or re-run a status command that reads from the authoritative source.
4. If you write such scripts, detect non-interactive execution (for example, check whether stdin/stdout is a TTY) and fail loudly instead of continuing. Also check each step's exit status and output rather than printing a blanket success message.
5. Batch operations make this worse because one silent failure mode repeats across every item. Spot-check at least one item before assuming the whole batch succeeded.

Scope: this only matters for tools that require an interactive terminal session for signing or acceptance. Ordinary non-interactive commands can run safely through automation.
