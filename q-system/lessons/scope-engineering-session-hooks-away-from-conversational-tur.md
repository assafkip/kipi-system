---
id: scope-engineering-session-hooks-away-from-conversational-tur
kind: pattern
title: Scope engineering session hooks away from conversational turns
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a conversational or end-user-facing turn is executed by reusing an engineering agent session (same settings, same working directory, same tools), it silently inherits every lifecycle hook and stop-gate built for engineering work. Those gates assume the operator is a developer: they scan the working tree for policy debt, block completion until issues are filed, or instruct the model to act on anything it would hand back. Applied to a chat answer, they push the model into side-work and leak internal artifacts (ticket IDs, rule violations, 'filed as X' lines) into a reply meant for a non-technical audience.

How to prevent it:

1. Make the execution context explicit. When handing a turn to an agent runtime, pass a marker (env var, flag, or distinct settings profile) that declares the turn type: engineering vs conversational. Do not let the turn type be inferred from the working directory or reused config.

2. Give conversational turns their own hook profile. Either run them under a minimal settings file with no engineering stop-gates, or have each gate check the turn-type marker and exit early. Audit the global hook config with a grep for every stop/post-turn hook and confirm each one either is appropriate for chat or has a carve-out.

3. Run conversational turns from a neutral working directory. Gates that scan the cwd for repo-wide debt will fire on every turn if the chat runtime sits inside a repository with outstanding violations. Pre-existing debt then becomes a constant environmental trigger unrelated to the user's question.

4. Write the implicit contract down where it is enforced. 'A chat turn answers only the question asked' should exist as a test or gate, not as an assumption. Settings that scope one concern (e.g., memory isolation) do not imply isolation of hooks, tools, or side-effects; check each dimension separately.

5. Add an audience filter on outbound conversational replies. If a filter already exists for one outbound channel (e.g., proactive notifications rejecting ticket IDs, file paths, stack traces, internal jargon), apply the same filter to direct replies. Treat a match as a block-and-regenerate or strip, and log it as a signal that engineering context leaked.

6. Regression-test it: run a representative non-technical question through the full turn path inside a deliberately 'dirty' environment (outstanding policy debt present) and assert the reply contains no engineering identifiers and that no engineering side-effects (issue filing, file edits) occurred.

Diagnostic heuristic: when an assistant's answer ends with an unexpected engineering aside, look first at which hooks ran at turn end and what cwd/config the turn inherited, before blaming the prompt or model.
