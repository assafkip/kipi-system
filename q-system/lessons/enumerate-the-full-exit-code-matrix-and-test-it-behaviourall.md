---
id: enumerate-the-full-exit-code-matrix-and-test-it-behaviourall
kind: methodology
title: Enumerate the full exit-code matrix and test it behaviourally
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a script branches on two or more exit codes together (for example, a shell `case` keyed on the combined status of two sequential steps), the branching is really a multi-dimensional decision table. Treat it as one, explicitly.

1. Write the table down before writing or fixing the code. List every outcome of each step as an axis. Include 'success', each distinct meaningful failure code, a catch-all 'other', and 'step not run' for any step that is conditional. The cross product is the set of cells. For each cell, state the intended behaviour: the final exit status, whether an alert or notification fires, and whether later steps run. Put this table in the code comment or the PR description so reviewers check against it rather than against the diff.

2. Make sure every cell maps to exactly one arm. Add an explicit default arm for unexpected combinations, and have it fail loudly rather than fall through to a success path. Fixing a single reported cell without consulting the table invites a fix-one-cell-per-review-round loop.

3. Test behaviour, not text. Tests that grep the source for expected strings (a status assignment, an alert call, a pattern list) only confirm that the text a previous fix wrote is still there. They cannot detect a combination that nobody wrote an arm for. Instead, build a small behavioural harness. Put stub executables earlier on PATH that exit with a chosen code. Replace the alerting or notification command with a stub that records its invocations to a temp file. Run the real script once per table cell, then assert on its exit status and on the recorded alerts.

4. Drive the harness from the table itself, as a parameterised list of (step A code, step B code or not-run, expected exit, expected alert). Adding a new outcome then forces a new row, and any unhandled pair shows up as a failing test instead of a review comment.

5. When a defect of this class is found in one script, audit sibling scripts that use the same multi-status branching pattern. The same gap is likely repeated there, and the same harness approach can be reused.

Signals that you need this: repeated review rounds that each find one more mishandled exit combination; tests that only pattern-match source text; alerting paths that have never actually executed under test.
