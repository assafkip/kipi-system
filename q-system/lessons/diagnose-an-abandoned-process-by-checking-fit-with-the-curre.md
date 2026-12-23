---
id: diagnose-an-abandoned-process-by-checking-fit-with-the-curre
kind: methodology
title: Diagnose an abandoned process by checking fit with the current workflow, not just breakages
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a quality or closeout process stops being used, do not assume a single recent break. Check whether the process was built around one style of work and silently never adapted when the bulk of work moved to a different path.

1. Measure usage over time against total throughput. Count completed runs of the process per period and compare with the volume of work actually shipped in the same periods. A sharp drop while throughput stays high means the work moved elsewhere. It does not mean one component failed.

2. Trace the new path end to end. For each step the process needs (inputs named up front, receipts or records written, approvals collected), check whether the new workflow produces it. Look for instructions that tell the new path to skip the process. Look for integration code that writes only one of several required records, so the join can never complete.

3. Inventory the real shapes of inputs before trusting a parser. Sample a recent window of actual artifacts, such as the last few dozen approvals or test files. Classify every variant you find and count each one. Then compare that list with what the consumer accepts. Strict parsers often accept the single canonical form and reject legitimate variants like risk-based sign-offs, lightweight-lane approvals or approvals carried forward from an earlier revision.

4. Do not assume one toolchain. Evidence rules that rely on one test runner's output, such as a printed pass count, will reject self-running test scripts, shell tests and files with no discoverable test functions. Count how many of each exist so you can size the gap. Decide whether to accept alternative evidence, such as exit codes, or to normalize the formats.

5. Check budget-scaled behavior. Logic like 'repeat as many times as the budget allows, up to a max' quietly grows to the max whenever runs are fast. That inflates cost and latency beyond what is needed. Cap repeats at the count that gives sufficient confidence, and keep that separate from the time budget.

6. Label each root cause by type. An implicit-contract mismatch is an assumption that was never written down or adapted. A code defect is plain wrong logic. The two need different fixes: implicit contracts need explicit interface definitions and adoption in every workflow, while code defects need targeted patches.

Outcome: the fix restores fit between the process and how work is actually done today, rather than patching only the most visible failure.
