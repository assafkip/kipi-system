---
id: define-the-unit-of-analysis-before-patching-a-multi-job-text
kind: methodology
title: Define the unit of analysis before patching a multi-job text matcher
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a review loop where every round fixes one edge case in a text-matching routine, and each fix exposes the next. That usually means one pattern is doing several jobs at once: locating the thing of interest, capturing its argument, and judging context such as negation or conditionals. Nobody has written down the unit it operates on. Each patch moves one implicit boundary, and the real open question ('where does one item end and the next begin?') stays unanswered.

How to apply:
1. Before patching, name the unit of analysis explicitly (clause, sentence, token span). If the current answer is 'N characters or the next terminator', that is an approximation, not a unit, and it will leak across neighboring items.
2. Split the work into stages. First segment the text into units. Then, within each unit, detect the item, extract its argument from that unit only, and evaluate context scoped to that unit. Each stage gets its own boundary rule and can be tested on its own.
3. Scope context checks to their syntactic target. For example, a modifier must govern the specific item, not just appear somewhere earlier in the text.
4. Read only the named capture you mean. Do not scan the whole match, which may include the trigger word itself.
5. When two review findings reduce to the same boundary question, stop patching symptoms and fix the segmentation.

Testing:
- Include inputs with two or more items in one unit (e.g. two clauses in one sentence), where the first item is fully formed. Otherwise window overlap and swallowing never show up.
- Make sure a regression test actually exercises the failure path. If the first item lacks the trigger, the test passes without proving anything.
- Cover: a modifier far from versus adjacent to the item, an item followed closely by another item, and an argument word that also matches the trigger vocabulary.
- For each fix, add a test that would have failed before it, and confirm that it does fail.
