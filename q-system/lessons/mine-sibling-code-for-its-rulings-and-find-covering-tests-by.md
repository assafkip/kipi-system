---
id: mine-sibling-code-for-its-rulings-and-find-covering-tests-by
kind: methodology
title: Mine sibling code for its rulings and find covering tests by what reads the changed artifact
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When adding a new component that sits beside existing code doing a similar job, two habits prevent avoidable review churn and late CI failures.

1. Read sibling implementations for their decisions, not just their shape. Before writing, open the closest existing analogue and list the non-obvious rulings it encodes: how it resolves dependencies or consumers (and in what order), what exit codes it returns in edge modes (e.g. dry-run vs apply, partial vs full handoff), and what it deliberately tolerates. Comments, headers, and the commit or PR history behind those lines are where hard-won fixes live. Treat each ruling as an implicit contract your new code should either adopt or explicitly reject with a reason. Skimming only for structure (inputs, outputs, scope) means reviewers will re-discover the same lessons for you.

2. Select covering tests by searching for readers of the changed artifact, not by test names. When you add or modify a config file, manifest, label, or naming pattern, grep the whole test suite (and tooling) for anything that reads, globs, or parses that artifact type or naming prefix. Wildcard and glob matches are the usual trap: a test with an unrelated name may enumerate every file matching a pattern and will pick up your new one. Run every test the search returns locally before pushing, and add any that seem irrelevant to your list rather than dismissing them by name.

Checklist before opening the change:
- Identified the nearest sibling and written down its edge-case rulings (ordering, exit codes, fallbacks).
- Confirmed the new code matches or consciously diverges from each.
- Grepped for all readers of every new or changed file pattern, including glob-based ones.
- Ran that full reader set locally, not just the name-matched tests.

If a team note already prescribes one of these steps, make it a checklist item; knowing a rule doesn't help if nothing prompts you to apply it.
