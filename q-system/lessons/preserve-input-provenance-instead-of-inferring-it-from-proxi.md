---
id: preserve-input-provenance-instead-of-inferring-it-from-proxi
kind: pattern
title: Preserve input provenance instead of inferring it from proxies, and test the variations the rule depends on
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem pattern: an early stage of a pipeline knows a fact about its input (where each piece came from: user-typed instruction, forwarded content, extracted from an image, fetched from a link). It then flattens everything into a single value and passes it on. A later stage needs that fact to make a decision, can no longer see it, and reconstructs it from a proxy such as length, format, or keyword presence. The proxy is wrong in both directions: a long instruction is not the source content, and a short caption is not 'nothing'. The failure looks like success because the downstream step still produces plausible output, just from the wrong material. Because the flattened value is often reused later (e.g., for a follow-up edit or retry), the wrong inference silently repeats.

How to avoid it:
1. Identify the decision-relevant facts at the point where they are known (origin, trust level, completeness, whether the real content was actually retrieved). Carry them forward as explicit, typed fields alongside the data rather than concatenating everything into one string.
2. Treat any downstream heuristic that infers a lost fact (length thresholds, 'looks like X') as a smell. Ask: which upstream stage actually knows this? Move the decision there or pass the fact down.
3. Store the structured form, not the flattened form, for anything that later steps will reuse, so follow-up operations make the same correct decision.
4. When a required resource could not be read (blocked page, failed fetch, empty extraction), make that an explicit state that stops or redirects the flow, independent of whatever other text happens to be present.

How to test it:
- Enumerate the dimensions the rule depends on and vary each one: empty vs. short vs. long accompanying text; text that is instruction vs. text that is actual content; each input origin; resource readable vs. unreadable. A single test with the remainder empty proves the rule only for that case, whatever the test name claims.
- Name tests after what they actually prove, and check that the name's claim holds across the variations, not just the fixture used.
- Watch for docstrings or comments that encode the loophole as intended behavior ('...and nothing else is present'). Code matching its docstring is not evidence of correctness; check the docstring against the real requirement.

How to review it:
- Reviewers should not just rerun the author's test plus the obvious minimal input. For each claimed guarantee, ask what neighboring inputs could break it and try at least one.
- Follow-up review rounds tend to focus only on prior fixes; explicitly re-question guarantees previously marked 'sound' if they were never exercised with varied inputs.
- When tracing a regression, check the history to see whether the flaw was present from the start rather than assuming the latest merge introduced it; this tells you whether the gap is in design and testing rather than in integration.
