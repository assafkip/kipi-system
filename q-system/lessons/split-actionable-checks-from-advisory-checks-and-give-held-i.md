---
id: split-actionable-checks-from-advisory-checks-and-give-held-i
kind: pattern
title: Split actionable checks from advisory checks, and give 'held' its own verdict
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: a pipeline runs quality checks on generated output and then decides whether to release it. A blanket rule like 'checks advise but never block; revise once, then release either way' is right for some checks and quietly wrong for others.

1. Classify every check by whether its finding is locatable and verifiable.
   - Advisory findings point at no specific span. Examples: a length band, an open editorial question. No revision can be checked against them, so 'note it, revise once, release anyway' is reasonable.
   - Located findings name a specific span. A targeted fix can be re-checked, so the finding can and should gate release.
   - Encode this split explicitly in the contract and the types. Never let one policy cover both kinds. Otherwise 'a note never blocks' silently becomes 'a flagged defect always ships'.

2. Give located findings a check-and-retry loop.
   - Apply a surgical revision to the flagged span.
   - Re-run the same check on the result.
   - Retry up to a bound.
   - If the finding still stands, do not release the output.

3. Make every outcome representable.
   - If the verdict type only has 'release' and 'discard', and discarding is forbidden or loses the content, every unresolved case collapses into 'release'.
   - Add a distinct 'held' state that keeps the full text and the outstanding findings, so a human or later pass can act on it.
   - Audit any enum that drives a release decision: for each real-world outcome, ask which value represents it. A missing value means some other value is absorbing those cases.

4. Test the invariant, not the current behaviour.
   - Add a property-style test: no output with an unresolved located finding ever reaches a releasable verdict.
   - Review tests that assert the old fallback message (e.g. 'not cleared; original released'). They may be pinning the bug as the spec.
   - Scan your 'clean' fixtures with the real checks. A clean fixture that actually trips a check means the suite certifies flagged output as clean.

5. When a policy change generalises a rule, list the cases it was designed for. Then explicitly decide whether each other case should get the same rule. Implicit inheritance is where contracts break.
