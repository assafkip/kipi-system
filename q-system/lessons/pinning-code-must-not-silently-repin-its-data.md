---
id: pinning-code-must-not-silently-repin-its-data
kind: pattern
title: Pinning Code Must Not Silently Repin Its Data
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: You run a job from a pinned snapshot of the code, such as a frozen checkout, a worktree at a fixed commit, or a copied release directory, so that in-progress edits cannot change its behavior. This is a sound technique, but it hides a second question that reviewers and authors often skip.

The failure mode: The code finds its state stores relative to its own source location (for example, a path derived from the module's file path). Examples are ledgers, history files, caches and dedup records. When the code runs from the snapshot, every one of those paths now points inside the snapshot, and there it usually finds empty or stale copies. Nothing crashes. The job runs against no history, so dedup and recency checks pass trivially, and new records go into a throwaway ledger instead of the live one. Output looks plausible, so the defect can survive several review rounds.

Why it slips through:
1. Templates are copied by analogy. A ticket says "make a pinned wrapper like the existing one." The existing wrapper may have worked only because its code was stateless or took explicit data paths. The analogy carries the mechanism over but not that precondition.
2. Review fixates on one question. Early rounds check "does it run the right code?" (correct revision, links resolve, locks exist). Nobody asks "what data does it run against?" A reviewer who reads the full change later, for example after a merge moves the base and forces a whole-PR re-read, finds a defect that was present all along.

How to apply:
- Treat code identity and data identity as separate axes for any pinned or relocated execution. Write down both: which revision runs, and which stores it reads and writes.
- Before you reuse a pinning template, list every path the target code resolves on its own (source-relative paths, working-directory-relative paths, defaults). If any of those paths points at mutable state, the template does not transfer as-is.
- Prefer explicit injection. Pass store locations through arguments or environment variables that resolve to a canonical live location. Fail closed if they are unset, rather than falling back to a source-relative default.
- Add a cheap invariant check to the wrapper or to a test. Before you write, assert that the resolved stores are the live ones: expected path, non-trivial size, or a known record count. A check like "history count dropped from N to 0" is the signal to alarm on.
- In review checklists for wrappers, schedulers and pinned runners, include "what data does this run against?" next to "what code does this run?"
- When a re-review happens only because of a base update, still treat its findings as real. Then ask why earlier rounds missed them, and add the missing question to the checklist.
