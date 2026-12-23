---
id: run-local-enforcement-gates-in-ci-and-make-co-writers-of-sha
kind: methodology
title: Run local enforcement gates in CI and make co-writers of shared files aware of each other
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a local enforcement tool (a hook, gate, or linter that rewrites or reverts files to a known-good form) runs only on installed machines, while CI never runs it. Changes that the tool will certainly undo pass review with green checks, and they get reverted only after merge. A second automation that watches the same working tree, such as a sync or follow job that pauses when it sees uncommitted changes, then treats the tool's rewrites as human edits. It holds, alerts, and never advances. Each tool is correct alone. Together they have no stable end state.

How to prevent it:

1. Ask the same question at merge time that you ask at runtime. If a gate judges files against a baseline on installed machines, run that exact gate source in CI against every file it governs. Do not rely on a reimplementation or a partial test. Use the copy in the repository and check that it matches what gets installed.

2. Make tests run in CI instead of skipping there. A test that skips when the installed tool is absent gives false confidence. Have CI provide the tool from source, or fail loudly when it is missing.

3. Cover every governed file, not just one. Enumerate all files and sections the gate applies to and check each of them. Measure the current failure count across the whole set so you know the real scope. Often it is a single offender, which makes a full-coverage check cheap to adopt.

4. Confirm the gate actually saw the change. If the gate logs every edit it evaluates, a missing log entry for a branch means the change bypassed it. Treat 'no record' as a signal, not as a pass.

5. Classify writers explicitly. Any automation that reacts to tree changes should distinguish at least three kinds of writer: humans, scheduled jobs, and self-healing tools that restore known content. Self-healing tools should mark their writes (a log, marker, or known-content hash) so watchers can recognize them and avoid pausing or paging.

6. Design for convergence. When two automations touch the same file, write down the contract between them and check that the combined system reaches a fixed point. A restore followed by a re-revert, repeated forever, is a livelock. Either one tool defers to the other, or the root conflict gets fixed upstream so neither needs to act.

7. Alert on staleness. A synced checkout that falls many commits behind and stays there is a symptom worth monitoring. Alert on 'behind and not moving for N cycles', not only on individual errors.
