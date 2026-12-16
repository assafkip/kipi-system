---
id: keep-commit-time-checks-fast-run-long-test-suites-in-ci
kind: methodology
title: Keep commit-time checks fast; run long test suites in CI
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

Pre-commit hooks or local commit gates that run the full test suite make every commit slow, often taking many minutes. That delay discourages small, frequent commits and turns the commit step into the biggest source of slow feedback.

How to apply:
1. Measure first. Time the commit-time checks and the CI pipeline so you know where the developer waits are. Rank them by how much they slow the feedback loop.
2. Split checks by speed. Keep commit-time checks limited to things that finish almost instantly: formatting, linting, type checks on changed files, secret scanning, and very fast unit tests. Move slow suites to CI. These include full unit runs, integration, end-to-end, and long-running tests.
3. Verify CI coverage before removing anything locally. For each check you plan to drop from the commit step, confirm that CI runs the same check, on every branch or pull request, with the same configuration. Confirm it also blocks merging when it fails. Only move a check after you have confirmed CI catches the same failures just as reliably.
4. Make CI a real gate. Require the CI checks to pass before merging, so that moving tests out of the commit step does not let regressions in.
5. Keep CI itself fast. Parallelize or shard long suites, cache dependencies and build outputs, and run only the tests affected by a change where that is safe. Keep a full run on the main branch or on a schedule.
6. Re-measure after the change to confirm commits are near-instant and CI time is acceptable. Revisit whenever either one starts creeping up.

Principle: commits should be instant, and thorough verification belongs in an enforced CI gate. Never relax a local check until an equivalent CI check has been confirmed.
