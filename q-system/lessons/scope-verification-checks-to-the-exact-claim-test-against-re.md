---
id: scope-verification-checks-to-the-exact-claim-test-against-re
kind: methodology
title: Scope verification checks to the exact claim, test against real writer output, and keep check logic as testable code
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a verification check keeps getting rejected in review even though the code it verifies is sound, the check itself is usually the defect. Three patterns help prevent this.

1. Scope the check to the claim, not to a broad window.
A check should assert exactly what is being claimed, for exactly the items the claim covers. Do not assert over everything in a time range or a whole table. A broad selector pulls in unrelated, unusual records. Each one then needs its own special-case exception, and every review round finds another edge case. If you are adding a third exception, stop. Narrow the selector so it picks out only the specific entities the claim is about, such as by identifier, correlation key, or the specific request/response pair. Then assert on those.

2. Build test fixtures from the real producers, not from hand-written records.
If tests construct input records by hand, they encode the author's assumptions about the record shape, such as which flag gets set for a partial or interrupted operation. The real writing code may produce a different shape, so the check passes in tests and fails in production. Instead:
- Generate fixtures by calling the actual code paths that write the records.
- Or capture real records and replay them.
- Add at least one test per edge state (partial, retried, aborted, duplicated) produced by the real writer.
- Where possible, add a contract test that fails if the writer's output shape changes.

3. Treat verification steps as code, not as configuration strings.
A long inline command or query embedded in a config field, header, or job definition is still code. It has no separable parts to unit-test, it is hard to diff, and reviewers can't reason about it. Rule of thumb: if a step goes past a few lines or includes logic, move it out of the string.
- Put it in a named script or function with small, composable steps (select, filter, assert).
- Unit-test each step on its own.
- Have the config reference it by name, with a short description of what it proves.

Review heuristic: when a check is refused more than once, ask three questions before patching it again. Is it asserting more than the claim? Were its tests built from real data shapes? Can each part be tested and read on its own? Fix the structure rather than adding another exception.
