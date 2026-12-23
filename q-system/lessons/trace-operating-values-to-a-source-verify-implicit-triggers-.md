---
id: trace-operating-values-to-a-source-verify-implicit-triggers-
kind: methodology
title: Trace operating values to a source, verify implicit triggers exist, and test monitors against independent expectations
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a scheduled or automated process silently stops doing what everyone assumes it does, the cause is often a combination of three latent defects. Each can be checked for directly.

1. Require a source for operating values, not just for rules.
Schedules, caps, intervals, timeouts and quotas in config files can constrain a system as much as any written policy. Teams usually demand justification for policy changes, but a config value often passes through review, requirements and tests unchallenged. A reviewer sees the current value and records it as a given. A spec turns it into an acceptance criterion. A test pins it. Nobody ever chose it on purpose. Prevent this:
- Whenever a requirements or review step converts an observed current state into a deliverable, ask where each value came from: a decision, a constraint, or an accident.
- Record the source next to the value, for example as a comment or a link to the decision. Treat a value with no source as a question to raise, not a fact to preserve.
- Watch for the reverse case too. A ruling like 'no limit' can harden into a literal value that later binds as if it were the requirement.

2. Verify that every trigger the docs claim actually exists in code.
Comments and config often say a job runs 'on schedule X, and also when Y triggers it'. If Y is really a human or an interactive session doing it by hand, the schedule's gaps stay hidden as long as that human is involved. When the work is automated or handed off, the gaps become outages, for example changes merged but not deployed for days.
- For each documented trigger, search the codebase for the actual invocation. If the only hits are the docstring itself or test text, the trigger is folklore.
- When you automate a workflow that a person used to drive, list the side actions that person performed implicitly, and either automate them or remove the dependency.
- Prefer event-driven links, such as a merge that triggers a deploy, over a schedule plus an assumed manual nudge.

3. Never let a monitor derive its expectation from the thing it monitors.
If a watchdog reads the job's own config to decide when the job should have fired, it inherits every mistake in that config. A wrong schedule then looks healthy by definition.
- Define the expected behavior independently, for example as a maximum allowed lag between merge and deploy, and check observed outcomes against it.
- Add a test that fails when the config and the independent expectation disagree.

Quick audit checklist: for each automated pipeline, (a) list every operating value and its recorded source; (b) list every claimed trigger and the code that fires it; (c) confirm each health check compares against an expectation that lives outside the monitored artifact.
