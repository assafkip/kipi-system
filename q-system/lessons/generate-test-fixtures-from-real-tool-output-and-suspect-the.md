---
id: generate-test-fixtures-from-real-tool-output-and-suspect-the
kind: methodology
title: Generate test fixtures from real tool output, and suspect the input after repeated identical failures
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a test exercises code that consumes a structured format (diffs, patches, serialized records, protocol messages), the fixture is part of what is being tested. A fixture hand-written from memory of the format spec can be subtly malformed, and the test will then fail for reasons that have nothing to do with the code under test.

How to avoid it:
1. Produce fixtures with the real tool that emits the format (e.g. run the actual diff/serialize command on sample inputs) instead of typing them by hand. If a hand-written fixture is unavoidable, validate it first by feeding it to a trusted reference consumer and confirming it is accepted and produces the expected result.
2. Treat fixture validity as its own check: add a small assertion or setup step that confirms the fixture is well-formed before the main test uses it.
3. Apply a stop rule while debugging: if the same failure shows up twice after changes to the code under test, stop changing that code. Examine the inputs (fixtures, test data, environment) instead. A failure that repeats unchanged after code edits usually means the defect is outside the code you are editing.
4. When investigating, compare the failing input byte for byte with real tool output. Check headers, line counts, context lines, whitespace, and trailing newlines, since these are the details memory tends to get wrong.

Why it matters: debugging the consumer when the input is broken wastes iterations and can introduce real bugs into correct code just to accommodate a bad fixture.
