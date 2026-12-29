---
id: enumerate-every-reader-of-a-component-s-outputs-before-speci
kind: methodology
title: Enumerate every reader of a component's outputs before specifying a change
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: A change to a component is scoped from its diff alone. The allowed files are the component, its config and its tests. Nobody first lists who consumes what it produces. Review then rejects the change several times in a row, and each round names a different downstream consumer that the change breaks. This happens because a reviewer reports the worst fault they find, not a complete inventory. Review is a poor tool for discovering a contract surface, so the misses arrive one round at a time.

Why a name search is not enough: A component usually has more outputs than its explicit interfaces. Sort them into tiers:
1. Direct outputs, such as log lines, status messages and return values. Searching for the component's name usually finds their consumers.
2. Persisted artifacts, such as state files, caches and records. Searching for their paths or keys usually finds their consumers.
3. Side-effect state: the condition the component leaves the world in. Examples are which files exist, which revision is checked out, and what a directory contains after it runs. Consumers of this tier never mention the component. They just read the resulting state. A name search misses them completely, and this tier is where the surprises come from.

Method:
1. Before writing the work order, list every output of the component across all three tiers. Ask: "After this runs, what is different, and who could observe it?"
2. For each output, find its readers, writers, callers and copies. For tier 3, search for consumers of the resulting state, such as the paths, revisions or files involved. Do not search for the component's identity.
3. Put this inventory in the specification. If it was not gathered, say so explicitly. A spec marked "built from the diff, consumers not stated" is a known risk, not a neutral default.
4. Widen the allowed change scope to include the affected consumers, or state the contract they depend on as an invariant the change must keep.
5. Give reviewers the inventory, so they check it for completeness instead of finding consumers one at a time.

Signal to watch for: Repeated review rejections that each cite a different downstream breakage mean the contract surface was never mapped. Stop iterating on the fix, do the full consumer inventory, and then re-specify the change.
