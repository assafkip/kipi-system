---
id: enforce-how-output-was-produced-not-just-what-it-looks-like
kind: pattern
title: Enforce How Output Was Produced, Not Just What It Looks Like
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: a rule says that some category of output must go through a dedicated production pipeline, for example a style-conformance writer, a review lane, or a generator. The enforcement is a gate that scores the finished artifact and checks for a receipt that matches its current content. That gate proves the artifact passes a check. It does not prove the pipeline produced it. Hand-written or externally generated content that happens to score well satisfies the rule, so the pipeline is silently bypassed.

Three failure layers tend to stack:

1. Implicit contract: score instead of provenance.
- Rules phrased as "X goes through pipeline P" often get implemented as "X passes P's checker."
- If some exits demand a receipt that only the producing step can mint, and other exits accept a check-only receipt, the weaker exits become the bypass route.

2. Missing route: checker without a producer.
- A new output type gets added as something to judge against, such as a new rubric surface or template, with no producer that can create it.
- The intended path then does not exist for that type.
- Pointers and docs that send people to the nearest existing producer yield the wrong shape of artifact, so people write by hand and only run the checker.

3. Process-only enforcement: the requirement lives in a prompt or brief.
- "Use the pipeline for this" is written as an instruction rather than wired as routing.
- Instructions do not enforce behavior. Nothing sends the work to the producer, so it does not get there.

How to apply:

- **Distinguish two receipts.** A verification receipt says "this content passed the check." A production receipt says "this content was emitted by the producer." The production receipt is minted only inside the producer and is bound to the exact content hash plus the inputs and configuration used.
- **Make every exit demand the production receipt.** For each exit that ships a governed artifact type, require a production receipt and consume it on use. Audit every exit for consistency, since one lax door defeats the rule.
- **Pair every judged surface with a producer.** When adding a new artifact type to the checker, block the change unless a producer exists for it, or mark the type as unproducible so it cannot ship.
- **Keep a coverage table.** Maintain a machine-readable mapping of artifact type to producer to required receipt. Fail CI when a type has a checker but no producer, or an exit has no receipt requirement.
- **Route structurally.** The task router or tooling should dispatch governed artifact types to the producer automatically, instead of relying on a sentence in a brief.
- **Make sure the producer fits.** It must emit the real target shape (sections, figures, structured tags) and not a near neighbor, or people will route around it.
- **Handle edits explicitly.** Edits after production invalidate the receipt. Either re-run the producer with the edit as input, or allow a bounded, logged manual-edit path that is itself receipted and reviewable.

RCA checklist for "the rule was followed but not really":
- Does the gate check outcome or provenance?
- Do all exits enforce the same proof?
- Does a producer exist for this artifact type?
- Was the requirement encoded only as an instruction?
