---
id: deterministic-pre-pass-before-agent-triage-on-large-classifi
kind: methodology
title: Deterministic pre-pass before agent triage on large classification backlogs
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When facing a large backlog of items to classify or triage, do not start by sending every item to an agent or a human. Run a deterministic pass first, and hand off only what it cannot resolve.

How:
1. Inventory the cheap signals already present in the items: explicit tags or fields, recognizable keywords or regex patterns, structural markers, and existing links or references to known categories or records.
2. Write a script that applies these as ordered, explicit rules. Each rule either assigns a classification with confidence or abstains. Prefer abstaining to guessing.
3. Record which rule resolved each item so results can be audited and wrong rules can be fixed in one place.
4. Spot-check a sample of the script's output before trusting it in bulk. Tighten or drop any rule that produces errors.
5. Collect the unresolved remainder and hand only that set to an agent or a human reviewer, with any partial hints the script found.
6. After each round, look for repeated patterns among the items the agent or human classified. Turn the recurring ones into new rules and rerun, so the residual set keeps shrinking.

Why it works: most backlog items are routine and can be decided mechanically. Resolving them deterministically is fast, cheap, repeatable, and consistent, and it saves expensive judgment for the items that need it. In practice a rule pass often clears the majority of a large backlog before any agent is involved.

Limits: this gives little benefit when nearly every item needs case-by-case judgment, such as nuanced intent, context-dependent priority, or ambiguous ownership. In that situation the script will mostly abstain, and the work stays with an agent or a decision-maker. Use the pre-pass to separate the easy items from the hard ones. Do not force rules onto decisions that need judgment.
