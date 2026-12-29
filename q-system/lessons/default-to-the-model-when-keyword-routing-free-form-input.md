---
id: default-to-the-model-when-keyword-routing-free-form-input
kind: pattern
title: Default to the model when keyword-routing free-form input
date: 2026-12-29
prose_accepted: 2026-12-29 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: code intercepts free-form natural-language input and decides from keyword lists whether to answer it deterministically or pass it to a model. It may also post-process the model's output using the same lists. Every review finds another phrasing that slips through, and each fix adds another word.

Why it keeps happening:
1. Open-ended input has no closed vocabulary. If the code claims every input unless an exception list releases it, that exception list can never be complete. Treating it as complete is a design defect, not a gap to keep patching.
2. The two kinds of error cost different amounts. A wrong 'handle it in code' loses the answer entirely, because no model runs. A wrong 'pass it through' usually costs nothing, provided the model gets the same facts the code would have used. Pick the default for the cheap error.
3. Classification often hides two separate decisions: 'is this my kind of question' and 'which source answers it'. When these come from separate lists and several call sites combine them, each call site must handle the case where one decision matches and the other is empty. Usually only some of them do.
4. If the same classifier also edits model output, for example stripping sentences that contain numbers, every misclassification damages good answers too. That damage spreads to every surface where output is shown or handed off.
5. Tests built from the examples reviewers named only prove those examples. They never show how narrow or broad the real need is.

How to do it instead:
- Invert the default. Pass input to the model unless a narrow, explicit positive match proves a deterministic answer is both possible and complete. Keep the allow-list small, and accept that it will miss some cases.
- Give the model the same deterministic data, such as counts or records, as context, so pass-through loses no accuracy.
- Merge the two decisions into one function that returns a single result, either a complete route or none. Have every call site use that function, so the empty case is handled once.
- Do not let a fuzzy input classifier rewrite model output. If output needs constraints, enforce them with structure, such as a schema, typed fields or tool results, not with word matching.
- Before designing the router, replay a real sample of user messages through it. Measure how many genuinely need the deterministic path, and size the mechanism to that number.
- Add regression tests from the real replayed corpus, not only from review anecdotes. Check both directions: wrongly intercepted input and wrongly passed input.
- Warning sign: if each review cycle adds words to a list, stop patching and re-examine the default and the cost of each error.
