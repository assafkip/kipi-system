---
id: deduplicate-test-runs-across-independent-execution-entry-poi
kind: methodology
title: Deduplicate test runs across independent execution entry points
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: the same tests run repeatedly on the same code, and much of the load lands on the most constrained machine (often a developer laptop) instead of shared CI.

How to diagnose:
1. List every entry point that can trigger tests (pre-commit or commit hooks, task or ticket runners, CI on push or PR, scheduled jobs). For each one, write down how it chooses which tests to run and where they run.
2. Pick one concrete change at one exact revision. Record which tests each entry point actually ran on it, and how many times. Look for tests that ran more than once on identical code.
3. For each entry point, check whether it ever reads results produced by the others. A common finding is that an entry point already calls the CI system for other purposes (reviews, status), yet its verification step never asks whether CI already passed the same tests at the same revision.
4. Test each proposed cause against every entry point separately. One cause rarely explains all of them. Keep separate causes separate.

Root-cause categories to check:
- Implicit contract between entry points. Each one decides alone what to run, with no shared record of results keyed by revision and test. Fix: before running a test, look up a green result for the same test at the same content or commit hash, and skip it if one exists. Adding this lookup to even one entry point removes that entry point's duplication immediately.
- Opt-out selection. A change-based test selector that includes a test on every change based on a heuristic (for example, the test's code looks like it scans the whole tree) will grow with every new test. A voluntary, hand-written way to declare narrower dependencies will be adopted by only a few tests. Measure it: track the size of the always-run set over time, then run file-access traces on those tests to see how many files each one really touches. If most touch a small part of the repo, the heuristic is wrong. Fix: make inclusion opt-in, derived from declared or traced dependencies, and enforce it (for example, fail when a test has no declared dependencies) instead of relying on volunteers.
- Process. Review past fixes in a table with three columns: the fix, what it changed, and why the problem returned. If each fix changed a number (fewer tests, fewer triggers) but not who decides what runs, the waste will come back. Fix: assign one owner and one decision point for test selection and result reuse that every entry point must consult.

Verification: after the fix, repeat step 2 on a new change and confirm each test runs at most once per revision across all entry points, and that the constrained machine runs only what CI cannot.
