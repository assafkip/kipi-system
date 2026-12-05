---
id: make-publish-guards-check-the-exact-payload-not-shared-ambie
kind: methodology
title: Make publish guards check the exact payload, not shared ambient state
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automated job publishes from a workspace that other people or jobs also touch (a shared checkout, a common staging directory, a shared queue), a review loop that keeps finding "one more gap" usually means the safety design is aimed at the wrong thing. Use this method to break the loop.

1. Name what the publish step actually sends. If the step publishes a mutable reference (a branch name, a 'latest' pointer, a whole directory) rather than a fixed artifact, then anything that changes that reference between your check and your publish gets sent too. A precondition check on shared state always leaves a time-of-check/time-of-use window, and the window grows with whatever runs in between (builds, test suites, network calls).

2. Stop adding filters on ambient state. If each review round adds another check ("is it clean?", "is it ahead of upstream?", "does upstream exist?"), each check is a separate reader of state that can race or fail open when its assumption is missing. Treat a second gap of this kind as a signal to redesign, not to patch again.

3. Bind the publish to an immutable payload. Build the exact thing you intend to publish (a specific commit id, a content hash, a sealed artifact). Verify that object, then publish that object by identity: push the commit id to the destination ref, upload by digest, or use compare-and-swap against the expected prior value. Concurrent changes then either do not ride along or make the publish fail loudly.

4. Scope writes to what you planned, and drop refusals that protect nothing. If the job stages and commits only an explicit list of paths, unrelated files in the workspace cannot be published. A blanket 'refuse if anything foreign is present' guard then adds no safety, and it turns any stray file into a failed run, which can trigger partial rollbacks downstream. Before keeping a defensive refusal, ask what it prevents that path-scoping does not. Also check whether an earlier design decision already ruled such policing out. Repeated 'non-blocking' review findings on the same guard are a cue to resolve it, not to carry it forward.

5. Test outcomes, not refusal messages. Tests that only assert 'exit code X and message Y' for each guard prove the guards exist, not that the wrong bytes can't ship. Add tests that:
   - inject a concurrent change after the check and before the publish, and assert it is not published;
   - remove an assumed precondition (missing upstream, missing config, empty state) and assert the job fails closed;
   - put stray files in the workspace and assert the publish still succeeds and the strays are not included.
   Assert on what reached the destination (the exact commit, files or bytes), not on log text.

Rule of thumb: if you cannot state which immutable object will be published, you cannot make the publish safe with checks. Fix the identity first, then the checks become simple or unnecessary.
