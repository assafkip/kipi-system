---
id: pin-implicit-join-keys-between-one-writer-and-many-readers-w
kind: pattern
title: Pin implicit join keys between one writer and many readers with a shared parser and agreement tests
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a string identifier (a branch name, artifact key, queue topic, file-naming scheme) is produced by one component and interpreted by several others, it is a contract even if nobody wrote it down. These contracts fail silently: each reader is individually reasonable, yet they disagree with the writer or with each other, and work produced under an unanticipated naming variant becomes invisible to the consumers that must find it.

How to apply:

1. Inventory writers and readers. For any identifier that crosses component boundaries, list every place that generates it (including recovery, retry, and re-do procedures, which often append suffixes or counters) and every place that parses, matches, or resolves it.

2. Centralize the grammar. Define the identifier format once, as a single module exposing both a constructor and a parser. Writers must build names through the constructor; readers must resolve through the parser. Ban ad-hoc regexes, prefix matches, and string splitting at call sites.

3. Treat procedures as writers. Runbooks, checklists, and recovery steps that tell an agent or human to create a variant name are producers too. Route them through the same constructor, or explicitly enumerate the variants they may emit in the shared grammar.

4. Write an agreement test. Generate every form any writer can produce (normal path, retries, re-cuts, numbered revisions, edge characters) and assert that every reader resolves each one to the same logical entity. The test should fail when a new variant is introduced without reader support, or when a new reader is added without being included in the test.

5. Test reader-to-reader consistency, not just writer-to-reader. Feed the same corpus to all resolvers and assert identical outputs; divergent semantics among readers is a defect even when each matches some writer.

6. Add a stranding check in production. Periodically detect produced artifacts that no consumer has picked up (e.g., reviewed work not merged, outputs never consumed) and alert, since this is the observable symptom of a broken implicit contract.

7. When changing the format, change the grammar module first, extend the agreement corpus, and only then allow writers to emit the new form.

Rule of thumb: one input, many readers, zero agreement tests means the contract will drift. Make the key's grammar a shared, tested artifact rather than a convention.
