---
id: when-patches-chase-an-unbounded-tail-change-the-precision-ta
kind: methodology
title: When patches chase an unbounded tail, change the precision target
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a review or fix loop where each round corrects the specific case the last round flagged, and the next round finds a new case in the same category. If you can name the category but not list its members, more patches will not converge.

Root cause pattern: the design requires exact knowledge that can only come from fully reimplementing a complex system. Examples include predicting what a shell command will resolve to, what a parser will accept, or what a runtime will load. Any partial reimplementation has an open-ended set of constructs it gets wrong. Fixing one construct only exposes the next.

How to recognize it early:
1. After two rounds, write down what each fix addressed. If they are different instances of one class (quoting, expansion, indirection, aliasing, encoding, and so on), you are walking the tail.
2. Ask whether the full set of cases is finite and knowable. If answering it means re-deriving another tool's semantics, it isn't.
3. Treat a third patch in that class as a guess, not a fix.

How to fix it: change the requirement, not the patch.
- Fail closed on uncertainty. Handle a small, explicitly recognized safe subset precisely. For everything else, block, warn, or ask, instead of trying to interpret it.
- Move the check to where the information is concrete. Inspect the actual artifact, output, or resolved value after the system has evaluated it, not a prediction made beforehand.
- Use the authoritative evaluator. Delegate to the real system, for example by running it in a dry-run or sandboxed mode, rather than imitating it.
- Widen the net deliberately. Accept a coarser, conservative rule, such as scanning every candidate input or rejecting dynamic constructs outright, and document the false positives as a known tradeoff.

Process guardrails:
- Set a cap on review rounds. When a change hits the cap, require a short root-cause note before any further patches.
- In design review, flag any requirement phrased as "know exactly what X will do." Ask what the cheapest conservative approximation would be, and whether it is good enough.
- Record which constructs are explicitly unsupported, so reviewers can check behavior against a stated boundary instead of an implied one.
