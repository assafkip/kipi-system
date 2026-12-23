---
id: enumerate-the-full-change-perimeter-and-verify-gate-mechanic
kind: methodology
title: Enumerate the full change perimeter and verify gate mechanics before the first review round
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change touches a shared artifact (a config file, registry, path, or data format) that many components read, and review rounds are capped, budget the rounds for real design feedback, not for discovering scope you could have found yourself.

1. Enumerate consumers mechanically before the first push. Do not build the list from memory or from a narrow code search. Run one broad search for the artifact's literal identifier (its filename, key, or path fragment) across every language and file type in the repo: application code, shell scripts, maintenance and rollback tooling, scheduled or fleet-wide audits, tests, and marker or sentinel files. Assume the reviewer will run exactly this search. Record the result as a checklist and either update or explicitly exempt each hit. If later review rounds keep turning up 'one more reader,' treat that as a sign the first enumeration was too narrow, and redo it rather than patching hits one at a time.

2. Check that the review step actually satisfies the merge gate. Before round one, confirm that the review command publishes its result to the place the required check reads, such as a posted status or check run, rather than only writing a local record. A dry-run review can produce an approval that never turns the required check green, and that wastes the whole round budget. If the status is required per commit, every new push needs a fresh verdict on that exact commit.

3. Look for contradictory process rules up front. A rule like 'address every finding, including nits' combined with 'no review round after the cap' and 'approval is per-commit' cannot all be satisfied if the last round is an approval with nits. Settle the order of precedence before you start. Common options are to let nits after a final approval ride without a push, to treat a nit-only push as exempt from re-review, or to reserve the last round for confirmation only. Raise the conflict with whoever owns the process instead of discovering it at the cap.

4. Make local verification match CI's environment. If pre-commit or local test runs read the developer's real home directory, user config, or live service state, tests can fail (or pass) for reasons unrelated to the change. Confirm this by running the same tests on the unchanged mainline. If mainline fails the same way, the failure comes from local state. Run local gates with an isolated, empty environment (for example, a throwaway home directory) that mirrors CI. Document this as a parity measure, not a bypass, and file a ticket so the tests stop depending on ambient local state.
