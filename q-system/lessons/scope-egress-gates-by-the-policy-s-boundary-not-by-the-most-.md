---
id: scope-egress-gates-by-the-policy-s-boundary-not-by-the-most-
kind: methodology
title: Scope Egress Gates by the Policy's Boundary, Not by the Most Familiar Artifact
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a policy says that everything produced inside a protected workspace may leave only through one sanctioned exit, the enforcement often narrows silently to the artifact type its authors had in mind. The gate then blocks that one type and lets everything else out: intermediate analyses, working notes, state files, raw evidence, and archives of the whole workspace. This lesson covers how to find and close that gap.

1. Define the protected set by origin, not by shape. Write the gate's predicate as "anything read from, derived from, or located inside the protected workspace". Do not write it as "files of kind X in folder Y". If the policy wording is broader than the code, the code is wrong. Put the policy's scope sentence next to the predicate so reviewers can compare them.

2. Enumerate egress channels as well as artifact types. Data can leave through a plain copy, a shell redirect, a pipe, a copy call from a scripting language, an editor or tool write, a sync or mirror utility, an archiver, and a rename or move. A guard that matches particular command names will miss most of these. Prefer enforcement at the destination: watch or deny writes to user-facing locations such as download, desktop, shared, or synced folders unless the sanctioned exit made the write. Alternatively, enforce at the source with read-tracking or tagging, so that any process carrying workspace content is checked wherever it writes.

3. Route natural-language requests to the sanctioned exit. When an operator or agent receives an instruction like "put this in my downloads" or "send me that file", treat it as a delivery request and hand it to the exit command. Do not treat it as permission to copy the file directly. Build this as a mapping in code or tooling, not as a habit, because the next request with the same wording will take the same path. If the exit refuses the item because it is ungated or not a deliverable type, report the refusal and the reason, and do not work around it.

4. Make the sanctioned exit the only writer. Give the exit, and nothing else, write permission to the egress destinations. Make every other path fail closed. A broad allow-list with narrow deny rules will always leak.

5. Test against the policy boundary, not the familiar case. A suite that proves refusals for the expected artifact in many spellings still says nothing about other artifacts. Build a probe matrix with every class of workspace content on one axis (final outputs, intermediates, notes or state, raw inputs, whole-workspace archives) and every egress channel on the other. The guard should refuse every cell except the sanctioned exit. Add a negative control showing that non-workspace content is not blocked.

6. Replay the matrix during incident review. After a leak, run the full matrix against the current guard and record which cells pass. The ratio of passing to refused probes shows how far the implementation has drifted from the policy. It also gives you the regression tests to add before you call the fix done.

Rule of thumb: if a policy says "everything", any test suite that only exercises "this one kind of thing" is evidence of an implicit-contract gap. It is not evidence of coverage.
