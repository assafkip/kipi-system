---
id: enumerate-the-full-blast-radius-and-verify-the-review-gate-b
kind: methodology
title: Enumerate the Full Blast Radius and Verify the Review Gate Before First Push
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change alters how a shared artifact is located or read (a config file, registry, path, or schema), the review cycle tends to be spent discovering consumers you missed, not judging the change. Three habits prevent this.

1. Enumerate consumers mechanically before the first push.
- Before editing anything, search for the artifact's literal identifier (filename, key, path fragment) across every language and file type in the repo: application code, shell scripts, tooling, tests, fixtures, and marker or sentinel files. Do not limit the search to one language or to the call sites you already know.
- Assume the reviewer will run the obvious repo-wide search. Run it yourself first and treat its output as the checklist.
- Work through the list. For every hit, either change it or write down why it is out of scope. Put that inventory in the change description so the reviewer checks your perimeter instead of building it.
- Pay particular attention to out-of-band paths that rarely run: updaters, rollback and recovery scripts, dispatchers, audit or fleet-wide jobs, and tests that build the artifact themselves. These are the paths most often missed.

2. Confirm the review process can produce a passing gate before you spend rounds.
- If a required status check depends on a review tool, confirm early that the invocation you were given actually publishes a status for the current commit. A tool that only records a verdict locally, a dry run, never turns the check green, however many approvals it gives.
- Check that your process rules can all be satisfied together. One rule may say "address every finding, including nits," which means pushing a new commit. Another may cap the number of review rounds, and the required status may be tied to each commit. These can deadlock. Either agree in advance that nit-only follow-ups reuse or carry forward the approval, or keep a round in reserve for the final head.
- When a round ends in "approved with minor comments," settle how the final commit will get its required status before you push fixes.

3. Run local verification in an environment that matches CI.
- Pre-commit hooks and local test runs can read the developer's real home directory, credentials, or live machine state. Tests that pass in CI's clean environment can then fail locally, or the reverse.
- If a test fails locally, run it on the unmodified base branch. A failure there too means the cause is the environment, not your change.
- To reach parity, point the environment at an empty, isolated location, for example an empty temporary home directory. This is not skipping the gate. Say in the change description that you did it, and file a follow-up so the tests get hermetic isolation and stop reading ambient user state.

Checklist before first push: repo-wide literal search done and inventory recorded; review command confirmed to publish the required status per commit; round budget leaves room for a nit-fix head; local hooks run hermetically or confirmed against the base branch.
