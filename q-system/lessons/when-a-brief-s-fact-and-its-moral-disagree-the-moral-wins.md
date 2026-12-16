---
id: when-a-brief-s-fact-and-its-moral-disagree-the-moral-wins
kind: pattern
title: When a Brief's Fact and Its Moral Disagree, the Moral Wins
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: when you hand a generator (a human writer, an LLM, or any downstream step that produces prose or decisions) a brief containing both a precise fact and a punchy takeaway, and the takeaway implies something stronger or different than the fact, the output will follow the takeaway. Adding an explicit negation of the wrong reading next to the takeaway is usually not enough to stop it.

Why it happens:
1. Narrative pull. A writer reaching for the most compelling version of a story turns a nuanced distinction ("looks partially X") into its dramatic extreme ("looks entirely X"), because the moral rewards the extreme.
2. Hidden classification rules. If the correct reading depends on a domain rule that lives only in a separate methods document, an outsider will apply common-sense meaning to the raw facts. If a category you treat as 'not X' looks to a layperson like part of X, the writer will copy the raw fact and reach the opposite conclusion from it.
3. Contradictory signals in one brief. A fact plus a moral that contradicts it reads as ambiguous, and generators resolve ambiguity toward the more memorable, more quotable line.

How to prevent it:
- Audit every brief for fact/moral alignment. Read the takeaway line alone and ask what a reader would infer. If that inference contradicts the precise fact, rewrite the moral so it states the actual nuance (e.g. 'one view hides where something started', not 'one view makes it look brand new').
- Inline the rules that change interpretation. Any domain rule that determines how raw facts should be classified belongs in the brief itself, especially where it runs against everyday intuition. Do not rely on the generator having read the methods section.
- Prefer positive, specific statements over 'it is not X' disclaimers. Say what the thing is and why, with the deciding rule, instead of only negating the tempting misreading.
- Check reference examples too. Exemplars and sample outputs carry the same pull. If a reference uses the exaggerated moral, the generator will imitate it.
- When repeated runs fail the same way, diff the inputs, not just the outputs. Pull the exact brief each run received and look for a sentence that pulls against the intended conclusion. Treat it as an implicit-contract bug between the brief author and the generator.
- Add a verification gate. After generation, check the output's key claim against the source fact and the classification rule. Reject drafts that state a stronger or different class than the evidence supports.

Rule of thumb: a generator writes the moral, not the footnote. Make the moral exactly as true as the fact.
