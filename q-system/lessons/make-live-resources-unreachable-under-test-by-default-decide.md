---
id: make-live-resources-unreachable-under-test-by-default-decide
kind: pattern
title: Make Live Resources Unreachable Under Test by Default, Decided by One Authority
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a component reads live external state, such as a network endpoint, an OS credential store or a production cache file. Tests are meant to swap these out through seams like environment variables or injected paths. A fix that patches only the caller that just failed tends to fail again on the next suite, and several review rounds go by without convergence.

Three failure modes usually combine:

1. Duplicate answers to "am I running under a test?"
   - Each new live reader invents its own detection: an explicit flag here, a per-suite env var there, a check on the binary's location somewhere else.
   - Each guess covers the tests the author was looking at and misses others.
   - Fix: keep exactly one authority for test-mode detection (a single function combining the reliable signals: an explicit env flag, the test runner being active, a binary launched from a temp location) and make every live reader call it.
   - When a detection gap appears, fix it inside that authority, never at the caller.
   - Review heuristic: if you are writing a second patch for the same class of leak, stop. The question is being answered in too many places. Consolidate before patching again.

2. Production as the default, safety as an opt-out
   - If endpoints, credential sources and cache paths resolve to production values at import or construction time, and seams only override them when a test sets them, then every test must remember to opt in. Any test that forgets silently goes live.
   - Invert it: when the single authority says "under test", the production endpoint, the real credential store and the production cache are unreachable.
   - The only way to get a reading in test mode is an explicit seam. With no seam set, the component should return a neutral or unavailable result, or fail loudly. It should never fall through to the real resource.
   - Resolve production defaults lazily, behind the test-mode check, not at import time.

3. No test proving the live path cannot be reached
   - Positive tests that drive behaviour through seams pass, but they say nothing about leakage.
   - Add a negative test that runs the component under a representative suite environment with the live path booby-trapped:
     - remove the credential tool from PATH, or shadow it with a stub that records invocation and fails;
     - point the cache path at a sentinel location;
     - make the endpoint unroutable or a recording stub.
   - Assert none of them were touched.
   - Run this guard across each suite's typical env setup, not just one, so a new suite that forgets its seams is caught immediately.

Checklist when adding any new reader of live state:
- Call the shared test-mode authority; do not add a new detection rule.
- Gate production defaults behind it so they are unreachable under test.
- Expose explicit seams for tests that need a value.
- Add a sentinel/tripwire test that fails if the real resource is ever contacted.
- If review rounds keep finding new leaking callers, treat that as a signal to move the fix to the authority and the default, not to patch another caller.
