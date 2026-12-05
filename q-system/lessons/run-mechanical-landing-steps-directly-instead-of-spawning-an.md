---
id: run-mechanical-landing-steps-directly-instead-of-spawning-an
kind: methodology
title: Run Mechanical Landing Steps Directly Instead of Spawning an Agent
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a change is already built and reviewed and only needs to be landed (merged, released, or deployed), run those steps yourself instead of starting a new autonomous agent session for them.

Why: Starting an agent session has a large fixed cost. The agent has to load context, read the repository, and reorient itself before it does anything useful. For landing work, that warm-up cost can be much larger than the work itself. Running the steps directly avoids the cost every time, and it adds up quickly when there are many routine landings.

How to apply:
1. Classify the remaining work before you delegate. Ask whether it needs judgment (writing code, debugging, reviewing, resolving non-trivial conflicts) or only execution (merge an approved change, trigger a deploy, tag a release).
2. If it is execution only, run the known commands or pipeline actions directly. Then confirm the outcome: the merge succeeded, CI is green, and the deploy is healthy.
3. If anything unexpected comes up, escalate to a full agent run or a manual investigation. Examples include merge conflicts, failing checks, or a deploy that needs code changes.
4. Keep full agent runs for real building and reviewing. Do not let this shortcut replace review of changes that have not been reviewed yet.

Rule of thumb: match the tool's startup cost to the size of the task. Do not pay for a reasoning engine to do a scripted, deterministic step.
