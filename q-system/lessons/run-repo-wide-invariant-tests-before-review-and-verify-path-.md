---
id: run-repo-wide-invariant-tests-before-review-and-verify-path-
kind: methodology
title: Run repo-wide invariant tests before review, and verify path-dependent behavior from the real execution context
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two failure modes can push a change past its review budget even when the core logic is sound.

1. Change-scoped test selection misses global invariants. Pre-commit or pre-push gates often select tests by ownership: they run only the tests that reference or own the files you touched. Some tests are different. They enumerate every artifact of a given kind, such as every scheduled job definition, every registered hook, or every config entry, and assert a property across all of them. These tests never name your new file, so ownership-based selection skips them. They run for the first time in full CI, often after a reviewer has already approved. The fix then costs an extra review round.

How to avoid it:
- When you ADD a new instance of a registered or enumerated artifact type (a new job, hook, plugin, manifest, or route), treat it as touching every test that scans that type, not only the tests that mention the file.
- Keep a mapping from artifact type to repo-wide invariant tests, or find them by searching tests for the directory, glob, or registry they iterate over. Run them locally before requesting review.
- Better still, make the local gate add these collection-level tests automatically whenever a file of that type is created or wired in.
- As a fallback, run the full CI validation job before the first review request, not after approval.

2. Choosing a mode from a requirement's wording without checking how the code resolves its own location. A requirement may say to use a "pinned", "frozen", or "vendored" copy of something. If the code finds its resources relative to its own file path, running it from the pinned copy changes what it finds. It may resolve to an older or partial tree, or behave differently than it does from the main working copy.

Why self-verification misses it: if you prove correctness from the shared or main checkout, with an environment variable that overrides location discovery, the test bypasses the exact code path the pinned mode depends on. Everything passes, and only a reviewer reasoning about the real deployment catches the problem.

How to avoid it:
- Before adopting a mode named in a requirement, write down what that mode means concretely for path resolution: which tree the code runs from, and what it will discover relative to itself.
- Verify from the same location and with the same environment the production invocation will use. Unset convenience overrides (location env vars, local config) so self-discovery logic actually runs.
- If your check needs an override to pass, treat that as a signal that the unoverridden path is untested.

General principle: a green local run proves only what it actually exercised. Before review, ask two questions. Which global checks did my selection skip? Which environment differences between my test run and the real execution did I paper over?
