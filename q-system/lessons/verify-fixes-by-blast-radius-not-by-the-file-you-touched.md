---
id: verify-fixes-by-blast-radius-not-by-the-file-you-touched
kind: methodology
title: Verify Fixes by Blast Radius, Not by the File You Touched
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a pre-commit or CI gate fails repeatedly on the same change, the cause is often in how the fixes are checked, not in the fixes. Three habits break the loop.

1. Scope verification to every consumer of what you changed.
- A narrow test run only works when the change is narrow. Code edits are often local. Edits to shared config, schemas, manifests, or contracts reach every reader of that artifact.
- Before you rerun anything, list the readers. Search for the artifact's name or its keys across code and tests. Then run the tests for all of them, not just the tests for the file that failed.
- Treat every key in a shared config as part of each consumer's implicit contract. Adding, renaming, or reclassifying an entry can break a reader that never showed up in the original failure.
- Build a fast check that answers "who reads this file?". It can be a script, a dependency map, or a test tag. Without it, the slow full gate becomes the only thing that finds blast-radius breaks, and each round costs its full runtime.

2. Prefer removing the ambiguity over registering the exception.
- When a guard or census flags something, the easiest fix is usually the one its error message suggests: add an allowlist entry, a classification, or a config exemption. That widens a shared surface and creates new blast radius.
- First ask whether the flagged code really is what the guard thinks it is. Code can be benign but look suspicious, for example a read-only call written with arguments that make it resemble a write.
- If so, change the code so it plainly matches its intent. The guard stops firing, no config changes, and no other readers are affected.

3. Never conclude a verification round without its failure name.
- Tool views, log tails, and output windows often truncate. The one line that says what failed can fall outside the visible part.
- Capture the full output to a file, or filter it explicitly for failure markers such as FAILED, ERROR, or a non-zero exit summary, before deciding what to fix.
- A round that ends without a named failure gives the next round nothing to learn from. The next fix is then a guess, and the loop continues.

Quick checklist before rerunning a slow gate:
- Did I change a shared artifact? If so, have I run the tests for all of its readers?
- Could I have fixed the code instead of adding an exception to shared config?
- Do I know the exact name of the last failure, taken from the complete output?
