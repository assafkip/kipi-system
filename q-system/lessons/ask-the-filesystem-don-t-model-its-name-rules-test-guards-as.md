---
id: ask-the-filesystem-don-t-model-its-name-rules-test-guards-as
kind: methodology
title: Ask the filesystem, don't model its name rules; test guards as a safety×liveness matrix
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a guard must decide whether writing a path would clobber something already there, the write itself will resolve the name through the filesystem's own lookup, and that lookup may treat many spellings as the same entry. Examples include case-insensitivity, Unicode normalization forms, and equivalence in any directory component, not just the last one. The only faithful answer to 'does this name reach an existing entry?' is the filesystem's own lookup, such as an lstat or lexists call on the path. Any reimplementation of the equivalence rules in your code, like a byte-equal or lowercase compare of the final component, will be narrower than the real rules. Every gap becomes either a silent overwrite or a false stop.

Split the question into two parts:
1. Reachability. Does this name reach something? Always delegate this to the filesystem.
2. Identity. Is the entry it reaches one we own and may replace, for example a clean tracked file that is merely being renamed to a different case? Answer this by comparing stable identity, such as device and inode numbers, against the entries you know you manage. Do not compare names.

If a correct guard stops too often, fix the identity check. Do not weaken the lookup.

A guard like this has two properties:
- Safety: foreign or dirty data is never overwritten.
- Liveness: legitimate operations proceed.

Enumerate the axes that matter. These are the name equivalences the filesystem applies (identical, case-only, normalization-only, differing directory component) plus ownership state (foreign file, clean owned twin, dirty owned twin). Write a small, fast probe that checks both properties in every cell.

A fix validated only against the single cell named in the bug report can turn that cell green while regressing others. Each review round then finds new defects in the previous round's fix. Run the full matrix on every revision before you fold a fix in. Treat any fix that changes the comparison semantics, rather than adding information, as a likely regression source.
