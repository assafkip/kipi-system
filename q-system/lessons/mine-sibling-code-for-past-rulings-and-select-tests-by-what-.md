---
id: mine-sibling-code-for-past-rulings-and-select-tests-by-what-
kind: methodology
title: Mine sibling code for past rulings and select tests by what reads the changed files
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When adding or changing code that has a close sibling (a similar script, job, or module already solving a neighboring problem), do not read the sibling only for its shape or scope. Read it for the decisions it encodes: how it resolves dependencies or consumers (and in what order), what exit codes or success semantics it uses in edge cases, and any comments or history pointing to bugs it already fixed. Before writing the new code, list those rulings explicitly and either adopt them or record why you diverge. Reviewers will otherwise re-discover the same lessons, which costs review rounds.

When choosing which tests cover a change, do not pick them by name or by guessing which suites look related. Find every reader of the artifacts you changed or added: search the test tree (and the code tree) for references to the file names, name patterns, identifiers, or globs involved. Pay particular attention to tests that match artifacts by pattern or wildcard, because a new file can silently fall into their scope even though nothing names it directly. Run all of those tests locally before pushing. If CI parses or validates a kind of file that no local check touches, add that validation to the local pre-push run.

Treat both steps as a pre-review checklist item, not optional diligence. A practice that is written down but not applied gives no protection. If a known rule (for example, 'find covering tests by search') exists, make it a mechanical step in the workflow, such as a script or a checklist gate.
