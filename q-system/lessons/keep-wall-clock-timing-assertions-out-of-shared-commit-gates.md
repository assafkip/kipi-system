---
id: keep-wall-clock-timing-assertions-out-of-shared-commit-gates
kind: pattern
title: Keep wall-clock timing assertions out of shared commit gates
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: A pre-commit or merge gate that runs unit tests containing wall-clock timing assertions will fail intermittently for reasons unrelated to the change being committed. Three factors compound:

1. Timing assertions measure the host, not the code. When a production deadline (e.g., minutes) is scaled down to sub-second values for fast tests, the remaining margins are often tens to hundreds of milliseconds. A loaded machine (high load average, many parallel suites) routinely exceeds those margins. The test is logically correct about the code but encodes an assumption about machine capacity.

2. Gates that select tests by dependency or ownership amplify the problem. If test selection maps a changed module to every test that reads its output (even incidentally, such as asserting on a status string), one load-sensitive test in that set blocks every commit touching the module, regardless of whether the change affects timing at all.

3. Shared hosts make load uncontrollable. When multiple agents, workers, or developers run suites concurrently on one machine, no single committer controls the load, so a load-sensitive gate fails at random for everyone.

How to fix:
- Remove real time from unit tests: inject a clock or scheduler and advance it deterministically, so deadline logic is tested by asserting order and outcome rather than elapsed milliseconds.
- If real-time behavior must be tested, move it to a separate tier (integration/soak) that runs on a dedicated or quiet host, and exclude it from the commit gate.
- Where a real-time assertion is unavoidable, express margins relative to measured baseline or allow generous multiples, and record the host load on failure so flakes can be diagnosed rather than retried.
- Audit gate test selection: tests coupled to a module only through incidental output (strings, receipts, logs) should assert on stable structured fields, or be decoupled so the module's commits don't route to unrelated slow or timing tests.
- Cap or serialize concurrent suite runs on shared machines, or give each runner isolated CPU, so one runner's load cannot fail another's gate.
- Treat repeated gate refusals on files a change does not touch as a gate defect: log it, quarantine the offending test, and fix it, rather than retrying until it passes.

Detection signal: the same commit is rejected multiple times by tests in files it did not modify, and failures correlate with machine load rather than with code content.
