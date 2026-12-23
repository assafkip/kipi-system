---
id: keep-model-facing-instructions-out-of-user-facing-output-and
kind: pattern
title: Keep model-facing instructions out of user-facing output, and enforce output rules on every delivery path
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two failure patterns tend to show up together when a system has an AI agent that talks to a human.

1. Model-facing text leaking to the human. Requirements sometimes get written as "build the answer from the agent's configuration so it can't drift." That turns an unstated contract into a bug. System prompts and agent instruction files are written for the model. They are not written for the person. Showing them verbatim is confusing, can leak internal details, and reads as machine output.

How to prevent it:
- When you turn a human's request into a spec, keep their words separate from your own implementation choices. Treat any phrase that names a data source as a design decision that needs review, not as a requirement.
- Write the audience contract down explicitly. Example: "Instruction or prompt files are model-facing and must never be rendered to end users." Keep it where builders and reviewers will see it.
- Acceptance criteria must test what the user actually experiences, such as "reads as written for the user" or "contains no prompt or instruction text." Tests for drift or file existence alone are not enough.
- Add an automated leak test that runs across every agent or persona. It should assert that user-facing replies never contain substantial spans of model-facing instruction text.
- Don't use a reply's content as a liveness or health check unless that content is a valid user-facing message. Liveness probes should be separate from user-visible answers.

2. A policy enforced on only one of several output paths. If a rule like "only agent-authored content may reach the user; script-generated text must not" is checked inside one sender function, every other delivery path silently bypasses it. Typical bypasses are interactive replies, fixed commands, and error messages. New features added later tend to land on the unguarded path.

How to prevent it:
- Put the policy check at the single lowest-level choke point that every outbound message passes through. Don't put it in one caller.
- If a single choke point isn't possible, list every outbound path. Add a test that fails when a new sender is added without the guard, for example by asserting that all calls to the transport go through the guard.
- Scope the guard's documentation to the rule ("everything sent to the user"), not to the first caller ("scheduled posts"). That way readers don't assume the narrower scope is intended.
- When a policy ruling is recorded, check right away that the code enforces it on all paths. Record any explicitly agreed exceptions in the same place as the rule.
- Review new features that add user-facing output against the existing output policies before merging.
