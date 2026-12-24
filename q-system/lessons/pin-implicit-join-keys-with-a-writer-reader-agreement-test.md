---
id: pin-implicit-join-keys-with-a-writer-reader-agreement-test
kind: pattern
title: Pin implicit join keys with a writer-reader agreement test
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When one component produces an identifier (a branch name, file name, tag, queue key, or ID format) and several other components independently parse or match it, that identifier is an implicit contract. Without a shared parser and a test spanning both ends, each reader drifts into its own interpretation. Every reader can look correct in isolation while the system as a whole silently loses items whose identifiers fall outside one reader's assumptions.

How to recognize it:
- One writer, multiple readers, each with its own matching or parsing logic (prefix checks, regexes, exact-match lookups).
- Procedures such as recovery, retry, re-cut, or rename steps generate variant forms of the identifier (added suffixes, counters, revision markers) that the original readers were never told about.
- Failures show up as missing work rather than errors: items are produced but never picked up, merged, or reported.

How to fix it:
1. Make the format explicit. Define the identifier grammar in one place, as a single module that both formats and parses. Writers call the formatter and readers call the parser. Do not reimplement matching ad hoc.
2. Enumerate every producer path. List every procedure that can emit the identifier, including recovery and exception paths documented in runbooks or checklists, not just the happy path.
3. Add an agreement test. For each form any producer can generate, assert that every consumer resolves it to the same logical entity. Run all readers against the same fixture set so they are tested against each other, not just individually.
4. Use property-style coverage where possible. Generate identifiers through the real formatter, including suffix and variant combinations, and assert that round-trip parse equals the original components.
5. Gate procedure changes. When a process document introduces a new identifier variant, require a corresponding update to the shared grammar and fixtures. Treat the process change as an interface change.
6. Fail loudly. Readers that encounter an identifier they cannot classify should raise or alert, not silently skip it.

Review heuristic: whenever a string is used as a join key across components, ask "who else parses this, and what test proves we all agree?" If there is no answer, the contract is implicit and will break on the first variant.
