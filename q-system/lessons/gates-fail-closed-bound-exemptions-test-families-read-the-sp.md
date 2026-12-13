---
id: gates-fail-closed-bound-exemptions-test-families-read-the-sp
kind: methodology
title: Gates fail closed: bound exemptions, test families, read the spec
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a validation gate keeps sprouting new bypasses after each review round, the usual cause is the gate's design rather than any single patch. Four things to apply:

1. Make exemptions fail closed too. A gate that blocks by default is undermined by exemptions that fail open. An exemption fails open when one pattern match anywhere in the input switches the whole check off. Scope each exemption to the smallest unit it justifies, such as the single claim or clause, not the whole sentence or document. Never let one match exempt unrelated items nearby. Treat every widening of a token class inside an exemption (case-insensitivity, a broader name pattern, extra keywords) as a widening of the bypass surface. Before merging, measure how many inputs it newly lets through. If you cannot state a bound on what an exemption admits, it is not finished.

2. Test the family, not the reported string. Adding the exact failing input from a review as a regression test proves only that this one input is fixed. For each finding, generate the family around it:
- case and whitespace transforms
- the same claim combined with distractor clauses that trigger exemptions
- every structural variant the input format allows
Run a composition probe that counts how many family members pass. Treat a nonzero count as a defect. Also, on every round, rerun old-versus-new behaviour over a fixed corpus of real inputs. Doing it once is not enough. This catches sibling regressions before a reviewer has to.

3. Read structure from the spec; don't re-derive it. If the input format has a published grammar (markup tables, headers, quoting rules), implement or reuse a parser that follows it. Hand-made heuristics like "a line that starts with a delimiter" or "the row just above the separator" will each miss a shape the spec permits, and every review round finds one more. Write the spec's rules as test cases: optional leading and trailing delimiters, cell-count matching, and so on.

4. Check whether this is the language problem you have already seen. A gate that decides from an open, natural language will not converge through patching. Each fix moves the boundary somewhere else. Recognise this early, and spread lessons like it to every similar gate in the codebase, not only the one where they were learned. Then change the design:
- restrict input to a closed, structured form the gate can parse exactly
- require explicit markers instead of inferring intent
- or downgrade the gate to advisory

Warning sign: three or more review rounds on the same gate, each finding a new bypass. Stop patching and redesign the exemption model and the test strategy.
