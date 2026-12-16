---
id: give-every-on-demand-entry-point-its-own-output-contract-and
kind: methodology
title: Give every on-demand entry point its own output contract and an end-to-end 'something comes out' test
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a new entry point (such as a manual, user-initiated request path) is built by copying an existing pipeline, it inherits that pipeline's gates, lookups and refusal rules without inheriting a definition of what it must actually deliver. Each stage then refuses correctly by its own logic, no stage owns producing the requested output, and the user hits one refusal per attempt.

How to prevent and fix this:

1. Write an explicit contract for each entry point. State what a valid request on this path is, what it must return, and which upstream prerequisites do NOT apply. Put owner decisions (for example, 'requests on this path do not need X') in configuration or code the pipeline actually reads. A decision recorded only in conversation or notes will be contradicted by code that enforces the old assumption.

2. Name a single owner for the deliverable. One component should be responsible for making sure an output is produced. The other stages advise or constrain it. They do not get to end the run on their own.

3. Replace terminal refusals with recovery steps. When a gate fails, follow an ordered fallback ladder: relax or regenerate the input, retry with a different strategy, and if information is genuinely missing, ask the requester a specific question. Only then fail, and say exactly what is needed. If a recovery mechanism exists for one path, check that every path that needs it is wired to it. Track 'rule defined but not implemented for this path' as visible debt.

4. Validate the shape of each stage's output before you judge its quality. Before quality gates run, confirm that a generator's output is the kind of artifact expected and not narration, an error message, or a reply to some intermediate prompt or hook. Add cheap invariants. For example, identical output hashes from different inputs should raise an alarm.

5. Add at least one end-to-end test per entry point. Run it from a clean, realistic checkout, using realistic input and real stores or close fixtures, and assert that a deliverable comes out. Unit tests with mocked neighbours cannot catch the case where every stage refuses for a locally valid reason. If several incidents trace back to the same missing test, make that test a release gate.

6. Pin the generator's environment. When a step shells out to a subprocess or external tool, declare and check the environment it depends on (config, hooks, credentials, working directory) so the step behaves the same across machines and worktrees.

Heuristic: if a user can find your pipeline's failure modes faster than your tests can, you are missing an end-to-end contract test for that path.
