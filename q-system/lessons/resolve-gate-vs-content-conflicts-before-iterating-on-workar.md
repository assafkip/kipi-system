---
id: resolve-gate-vs-content-conflicts-before-iterating-on-workar
kind: methodology
title: Resolve Gate-vs-Content Conflicts Before Iterating on Workarounds
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Situation: a change must add content that contains a literal token that an automated gate (linter, secret scanner, forbidden-term check) is designed to reject by matching raw bytes. At the same time, a constraint says the gate's exclusion list must not be widened. These two requirements are contradictory: the content's purpose requires the real token, and the gate's purpose is to forbid it.

Failure mode: engineers try to satisfy both by disguising the token. Renaming it breaks the content's meaning. Escaping or encoding it makes the file less readable, may still be caught by smarter matching, and hides intent from reviewers. Assembling it at runtime (string concatenation, joins) defeats the gate in spirit and adds indirection. Each disguise fixes one review objection and creates another, so review rounds pile up without converging.

How to avoid it:
1. Before writing any workaround, check whether the change requires the exact bytes the gate forbids. If it does, treat the situation as a policy conflict, not a coding problem.
2. State the conflict explicitly to whoever owns the constraint. Name the gate, the token, why the content needs the literal form, and the options available.
3. Present the real choices and their costs:
   (a) Add a narrowly scoped, documented exclusion, such as a single file, a single rule, or an inline annotation with a justification.
   (b) Move the content to a location the gate is meant not to cover.
   (c) Drop or redesign the requirement so the literal token is no longer needed.
   (d) Change the gate so it can tell legitimate references apart from violations.
4. Get a decision before iterating. Do not spend review rounds testing disguises.
5. Record the decision next to the exclusion or in the gate's configuration, so future reviewers understand the exception and do not reopen the debate.

Heuristic: if each fix for a review comment produces a new, different defect of the same family, stop. There is probably an implicit contract between two constraints that cannot both hold. Surface it rather than continuing to iterate.
