---
id: fix-a-shared-defect-at-every-generator-not-just-the-repo-whe
kind: methodology
title: Fix a shared defect at every generator, not just the repo where you found it
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you find and fix a configuration defect that can exist in more than one codebase (for example, a missing setting that leaves scheduled background jobs heavily CPU-throttled by the OS scheduler), the fix is not finished when your own repo passes.

1. Fix at the generator, not the output. Find every place that renders or emits the affected artifact (templates, install scripts, renderers, code generators) in every repo that produces that kind of artifact. A fix in one repo's templates does nothing for another repo with its own renderer.

2. Ask 'who else has this?' as a mandatory checklist step. If your commit message or notes already list which items stay unfixed, that is a signal the question was within reach. Turn it into an explicit step: enumerate all producers of the artifact across the fleet and either fix them or record why not.

3. Record the lesson where shared lesson searches actually look. Commit messages and test docstrings don't travel. Write a short learning or RCA note in the location your cross-project lesson search indexes. Include the measurement (before vs. after), the exact setting or key name, and the searchable symptom words someone would type later ('slow', 'throttled', 'cpu', the scheduler name). Then check that a search for those words finds it.

4. Don't rely on drift checks to catch absent settings. A check that compares each installed artifact with its committed template sees only differences. It cannot see a setting missing on both sides, and it skips installed items that have no template at all. Add these:
   - A positive assertion that required keys are present in every installed artifact, whatever the template says.
   - An inventory check that flags installed artifacts with no owning template or source.

5. Pin the fix with a test in every producer. Write a test that fails if the required setting is missing from any rendered artifact, and place it next to each renderer, not just the first one you fixed.

Heuristic: a defect measured as a large slowdown in one place is probably present wherever the same kind of artifact is generated. Budget the sweep as part of the fix.
