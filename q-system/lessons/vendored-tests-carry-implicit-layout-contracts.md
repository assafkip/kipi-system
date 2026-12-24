---
id: vendored-tests-carry-implicit-layout-contracts
kind: pattern
title: Vendored tests carry implicit layout contracts
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When tests are copied (vendored) from a template or upstream repository into another project, they often silently depend on the original project's layout: they import or reference subject modules expected at specific locations (e.g., the repository root). If the receiving project includes the tests but not the code they exercise, or arranges it differently, the tests fail at collection time rather than at assertion time, which can break a broader test run in confusing ways.

This gap usually persists because CI is configured to exclude vendored tests, so nothing ever verifies the contract between the tests and the layout they assume.

How to handle it:
1. Treat vendored tests as having an implicit contract: list what modules, paths, fixtures, and config they expect to exist.
2. When vendoring, either bring the subjects along in the expected layout, adapt the tests' imports and paths to the local layout, or leave the tests out entirely. Do not ship tests whose subjects are absent.
3. If CI deliberately excludes vendored tests, add at least a cheap check that they can be collected/imported (a collect-only or dry-run pass), or document the exclusion and make sure broader local test runs use the same exclusion.
4. Make test discovery configuration explicit (include/exclude patterns), so that running the whole suite and running CI test the same set.
5. When a suite fails at collection, check first for a mismatch between assumed and actual layout before debugging the code under test.
