---
id: generate-test-fixtures-from-the-real-tool-and-suspect-the-in
kind: methodology
title: Generate test fixtures from the real tool, and suspect the input when a fix repeats
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a test exercises code that consumes a structured format (diffs, patches, serialized payloads, protocol messages), the fixture is part of the test, and it can be wrong too. A fixture written by hand from memory of the format often has small errors: wrong header lines, off-by-one hunk counts, missing context lines, or bad whitespace and newline handling. The code under test may then fail for reasons that have nothing to do with its own logic.

How to apply:
1. Produce fixtures with the real tool that generates the format in production (for example, run the actual diff or serializer over real inputs). Do not type them by hand. If a hand-written fixture is unavoidable, first check it against the real tool: feed it to a reference consumer or compare it to tool output before trusting it.
2. Keep the command or script that made the fixture next to the fixture, so the fixture can be rebuilt and audited.
3. Add a sanity check for the fixture itself: confirm that a known-good reference implementation accepts it. This keeps 'the input is broken' apart from 'the code is broken'.
4. Use a stop rule while debugging. If the same failure appears twice after you changed the code under test, stop editing that code. Check the inputs, fixtures, and test harness instead. Repeated failures from changes to the system under test suggest the defect is somewhere else.
5. When you find the cause, record that the fixture was at fault, and add the fixture validation step so the same class of bug cannot come back silently.
