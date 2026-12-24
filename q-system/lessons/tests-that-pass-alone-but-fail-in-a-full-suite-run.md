---
id: tests-that-pass-alone-but-fail-in-a-full-suite-run
kind: methodology
title: Tests that pass alone but fail in a full suite run
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a test passes in isolation but fails when the whole suite runs in one process (for example on CI), look for these three causes before blaming the platform.

1. Shared state is reset from a hand-maintained list.
- If fixtures reset module-level caches or globals by listing them explicitly, any new cache added later is silently left out.
- Individual tests then patch the new cache themselves. That keeps them green when run alone and hides the gap.
- Fix: derive the reset set from the module itself. For example, enumerate attributes that follow a cache naming convention, or register every cache in one registry the fixture iterates.
- Add a guard test that fails when the module holds a cache the fixture does not reset.
- Treat a test that patches shared state by hand as a sign that the central isolation contract is incomplete.

2. The consumer relies on behavior the producer never promised.
- If downstream logic depends on a property of an artifact (timestamps, ordering, permissions, encoding), that property is the producer's choice, not a guarantee.
- Example: a copy step that preserves source metadata will break a consumer that assumes the file's modification time is when the copy happened.
- Fix: write the assumption down at the producer as an explicit contract, or have the consumer use a signal it controls, such as a marker or manifest written at staging time.
- Test fixtures must build inputs the same way the real producer does, through the same code path or a shared helper. A fixture that builds the input differently tests your assumption, not the code.

3. The passing check and the failing check were not the same measurement.
- "It passes locally" often means a narrower run (one file, one test) than the one that failed (the full directory in a single process).
- Before suspecting OS, runtime, or environment differences, reproduce with the same scope as the failing check: same test selection, same process model, same ordering.
- Only once a same-scope local run passes is a platform difference a credible explanation.
- Make it routine to run the full suite in one process, and optionally in randomized order, before calling a test fix done.
