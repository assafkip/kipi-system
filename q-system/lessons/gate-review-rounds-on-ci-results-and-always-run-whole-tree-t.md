---
id: gate-review-rounds-on-ci-results-and-always-run-whole-tree-t
kind: methodology
title: Gate review rounds on CI results and always run whole-tree tests locally
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two process gaps let a change use up its whole review budget while CI was still red, and let tests reach live external systems.

1. Review rounds must wait for CI before they count.
- If a review round takes less time than one CI run, later rounds will review commits whose CI result is not known yet. The budget can be gone before CI gives its first verdict on the first fix.
- A failure that shows up after the last allowed round then needs a round the cap will not allow. It also means any follow-up push, even a one-line fix, will reset the reviewer approval status that merge requires.
- Rule: do not start review round N+1 until the required CI checks have reported on the commit from round N.
- A round should only count against the cap once CI is known for the commit it reviewed.
- Compare how long CI takes with how often rounds run. If CI is slower, add an explicit wait-for-CI step to the loop.
- Check exactly which status checks merge requires. Know which ones a new push will invalidate, so you can plan the last round with that in mind.

2. Local test selection needs an always-run floor that matches CI.
- Some tests scan the whole repository, such as tests that check something across every tracked file. Any change anywhere can break them, so CI usually runs them on every change.
- A local selector that matches tests to changed files by name or by grep will pick these tests inconsistently. A file name that happens to appear in a comment can pull one in. A missing match leaves it out. Either way the selection is luck, not a rule.
- Rule: the local selector must include every test that CI runs on every change, in addition to whatever the name-based match picks. Build that list from the same metadata CI uses, for example tests that declare no coverage scope.
- Log the exact selection command and its output. That makes a skipped test something you can audit afterward.

3. Tests must not write to real external services.
- Mock or sandbox outbound calls to issue trackers and other live systems by default.
- Make tests fail closed when real credentials are present without an explicit opt-in.
