---
id: tests-that-pass-alone-but-fail-in-the-full-suite
kind: methodology
title: Tests that pass alone but fail in the full suite
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a test passes in isolation but fails in a combined run (CI, the full directory, one shared process), check these three failure modes before blaming the platform.

1. Hand-maintained isolation lists drift. If fixtures reset module-level caches or globals from an explicitly enumerated list, any newly added cache that is not on the list leaks state between tests. Individual tests that patch the new cache locally hide the gap, because they pass on their own. Fix: derive the reset set from the module itself (for example, by naming convention or by a registry that every cache must register with). Alternatively, add a guard test that enumerates the module's caches and fails if any is missing from the fixture's reset list. Remove per-test ad-hoc patches once the fixture covers the cache, so the shared contract is the only mechanism.

2. Consumers must not rely on properties the producer does not own or document. If a reader assumes something about its input, such as a file's modification time reflecting when it was staged, that assumption must be a written contract at the writer. Otherwise the writer may legitimately violate it; a copy that preserves metadata, for instance, keeps the source's timestamp. Fix: either have the writer explicitly establish the property, or have the reader use a signal the writer controls, such as a marker, manifest, or explicit timestamp. Also, test fixtures must construct inputs the same way the real producer does. A fixture that builds its input by a different route tests the assumption, not the code.

3. Reproduce with the same instrument that failed. "It passes locally" only counts if it was measured the same way the failing check runs: same scope of tests, same single process, same ordering. Before attributing a failure to the most visible difference (OS, runner, environment), rerun locally at the identical scope. Order-dependent and shared-state bugs usually reproduce immediately once the scope matches. As a habit, run the full suite in one process, and optionally in randomized order, before declaring a fix.
