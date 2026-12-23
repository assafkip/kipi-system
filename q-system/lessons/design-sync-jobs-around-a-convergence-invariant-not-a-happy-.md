---
id: design-sync-jobs-around-a-convergence-invariant-not-a-happy-
kind: methodology
title: Design sync jobs around a convergence invariant, not a happy path
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When building an automated job that pushes, mirrors, or syncs state to a remote target, treat it as a convergent sync with an explicitly stated invariant rather than as a one-shot push script.

1. State the invariant before writing code. Example form: 'After any ordinary local operation (create, amend, rewrite history, delete), the next run exits successfully and the target reflects the current source state.' Write it down in the design notes or the script header.

2. Run a short premortem before the first review. Spend a few minutes listing every routine operation a user or tool can perform on the source that could make the next run fail or do something destructive (history rewrites, deletions, renames, force updates, empty state). Decide the intended behavior for each. This turns review rounds spent debating design into a checklist resolved up front.

3. Test the invariant, not just the happy path. Beyond 'new item gets synced once', write tests that apply each operation from the premortem and then assert the job converges: success exit code and target matches source tip. Include rewinds and deletions explicitly; a suite that never generates them cannot catch the dangerous cases.

4. Never consume subprocess output without checking success. Wrap external command calls in a helper that raises on non-zero exit and rejects empty or malformed output where a value is required. Empty strings are valid-looking values: interpolated into a command they can silently change its meaning, for example turning a write into a delete. New call sites added under time pressure should use the checked helper, never the raw call.

5. Know your coupled contracts and run their checks locally. Some artifacts carry obligations recorded in a different file and verified by a different test (for example, registering a new scheduled job in a manifest). Before pushing:
   - Run the new component's own tests for fast iteration.
   - Then run the tests guarding any registry, manifest, or cross-file contract the change touches, or the full suite if the mapping is unclear.
   - Check whether your local pre-push gate only validates structure without running tests. If it does, don't treat a passing gate as proof that CI will pass. Consider extending the gate to run contract tests for the file types that trigger them.

6. Weigh feedback latency. When CI takes many minutes, each missed check costs a full cycle. A short local run of the coupled tests is cheaper than another round trip.
