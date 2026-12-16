---
id: a-guard-that-enumerates-by-hand-only-sees-what-was-remembered
kind: pattern
title: A guard that enumerates by hand can only see what was remembered
date: 2026-08-19
---

A check that scans a hand-written list of things is not a check on the system; it is a check on the author's memory at the moment they wrote the list. It passes cleanly on everything nobody thought of, and the passing is what makes it dangerous: the question is now retired, with a green test cited as the reason.

Observed 2026-08-19 while serialising every writer of a client registry behind one lock. The migration covered five call sites and shipped with an AST test that walked those five files, resolved the module alias from each file's imports rather than grepping, and asserted no unserialised write remained. The alias resolution was careful. The AST walk was correct. The file list was a five-name tuple typed by hand, and the package held eight writers. Two independent reviewers found the same three missed modules, and one of them held the widest read-to-write window in the repo, inside the very module whose lost-update scar had motivated the whole change. The test also carried `assert scanned == len(PROD_MODULES)`, which reads like a completeness check and proves only that the five files someone remembered still exist.

The same shape had already been filed twice that week from unrelated code: four scheduled jobs that declared a brake key but were absent from the hand-maintained tuple the staleness watcher iterates, so the watchdog never watched them; and a set of denylist variants enumerated by hand rather than derived from a normalised base. In each case the derived version was a few lines longer than the hardcoded one.

The tell is structural and easy to look for: the guard takes a literal collection as input. A tuple of filenames, a list of job names, a set of module paths, a dict of known offenders. Whenever that collection describes a population that can grow, the guard's coverage is frozen at the moment of writing while the population is not.

How to apply:

1. Derive the population, do not type it. Walk the directory, query the registry, read the manifest. If the guard's input is a literal, that literal is the defect.
2. When an exemption is genuinely needed, make it an explicit entry with a written reason, in a set the guard consults after finding the item. An argued exemption is visible and reviewable; an omission is neither.
3. Assert that the sweep actually swept. A lower bound on how many items were scanned, or the presence of two or three known members, turns a vacuous pass into a red one. `assert scanned == len(HARDCODED)` is a tautology and does the opposite.
4. Ask what a NEW member of the population does to the guard. If adding a file, job, or rule leaves the guard green by default, the guard is opt-in, and opt-in guards protect only the compliant.
5. Watch for the resolution logic being careful while the input is careless. Sophistication in the matching step reads as rigour and disguises a hardcoded scope.
