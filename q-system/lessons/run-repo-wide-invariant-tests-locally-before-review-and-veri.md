---
id: run-repo-wide-invariant-tests-locally-before-review-and-veri
kind: methodology
title: Run repo-wide invariant tests locally before review, and verify path-sensitive choices in the real execution context
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Two failure modes can cause a change to exhaust its review budget with a valid issue still open.

1. Test selection by file ownership misses repo-wide invariants. Pre-commit or pre-push gates often run only the tests that map to the changed files. Some tests instead enforce global rules over every artifact of a kind, such as every scheduled job definition or every registered hook. They never name the new file, so ownership-based selection skips them. They then run for the first time in CI, often after reviewers have approved, and the fix costs another review round.

How to prevent it:
- When a change adds a new instance of a registered or enumerated artifact type (job, hook, plugin, config entry, route), find the tests that iterate over all instances of that type. Run them locally before requesting review.
- Keep a short map from artifact type to the global invariant tests that cover it. Better still, make the local gate run them automatically whenever a file of that type is added.
- Treat the first CI run as confirmation, not discovery. Run the full validation suite before the first review round, not after approval.

2. Validating in a context that hides the behavior you chose. A wording cue in the requirement (for example, pinned versus live, or a frozen copy versus the working tree) can drive a design choice without anyone checking what it means at runtime. This matters most for code that locates resources relative to its own location. If your proof that everything passes runs from a different checkout, or with an environment override that redirects resource lookup, the proof says nothing about the deployed configuration.

How to prevent it:
- For any choice about which copy or version of code runs, write down how the code resolves its dependencies (self-relative path, env var, working directory) and what that resolves to under the chosen option.
- Run the verification in the same context production will use: same checkout or tree, and without convenience overrides. Or run it once with overrides and once without, and compare.
- If a reviewer can only catch an issue by reasoning about runtime location, add an explicit test or checklist item that exercises that location.

General rule: before the first review round, ask two questions. Which global checks does this new artifact fall under? Does my evidence come from the same execution context the change will actually run in?
