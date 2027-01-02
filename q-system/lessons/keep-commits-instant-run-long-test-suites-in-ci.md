---
id: keep-commits-instant-run-long-test-suites-in-ci
kind: methodology
title: Keep commits instant; run long test suites in CI
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Pre-commit checks should finish in seconds. When local commit hooks run full or long test suites, every commit stalls for minutes, developers lose flow, and they start batching changes or bypassing the hooks. Those effects cost more than the protection the hooks provide.

How to apply:
1. Measure feedback latency. Time each pre-commit or pre-push hook and each CI pipeline stage. Rank them by how long they block a developer. A periodic review of slow feedback loops will usually show which commit-time checks cost the most.
2. Split checks by speed and scope. Keep only fast, local checks in the commit path, such as formatting, linting, type checks, secret scanning, and tests scoped to the changed files. Move slow integration, end-to-end, and full-regression suites to CI, triggered on push or pull request.
3. Verify coverage parity before removing anything from the commit path. Confirm that CI runs the same tests on every relevant branch and change, with the same configuration and environment. Confirm that a failure in CI blocks merging through required status checks or branch protection, so problems are caught just as reliably as before. If CI would miss something the hook caught, fix CI first.
4. Make CI feedback fast and visible. Parallelize or shard long suites, cache dependencies, and notify the author promptly on failure. Moving tests out of the commit should not just move the wait somewhere else.
5. Keep an optional local path. Give developers a single command to run the full suite locally on demand, for example before a risky change, without making it mandatory on every commit.
6. Re-measure. After the change, confirm that commit time dropped to near-instant and that defect escape rates did not rise. Revisit periodically, because test suites tend to grow back into the commit path.

Rule of thumb: the commit gate is for cheap checks that catch common mistakes instantly. The merge gate in CI is for comprehensive checks. Never weaken total coverage. Only change where and when each check runs.
