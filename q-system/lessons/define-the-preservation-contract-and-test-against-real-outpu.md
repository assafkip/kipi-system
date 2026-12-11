---
id: define-the-preservation-contract-and-test-against-real-outpu
kind: methodology
title: Define the preservation contract and test against real outputs before hardening edit-safety rules
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: You are building a rule that checks automated edits to user-authored content. Typical examples are 'preserve the original', 'leave their text untouched', and 'don't restructure'. These rules tend to drag through many review rounds. Each round turns up one more edge case. Two habits prevent this.

1. Write down the contract before enforcing it.
- An informal promise like 'untouched' can mean several different things:
  - every original word is kept, in order;
  - no original sentence is reworded;
  - no new content is added around the original;
  - the layout and structure are unchanged.
- Before writing the check, state in one or two sentences exactly what is protected. Also state what is explicitly allowed.
- Go back to the original complaint. Usually it concerns the user's own words being changed or reframed. It is rarely about any added material at all.
- Check the contract against legitimate cases:
  - Can the user's instructions request additions?
  - Does the generation step allow new sections or paragraphs?
  - If yes, then 'original content kept verbatim, plus additions' is not a violation. The check must not treat it as one.
- When a reviewer flags something, first ask whether it breaks the written contract. Only then treat it as a defect. If no written contract exists yet, write it before changing code.
- Signal that you are enforcing an unstated contract: fixes keep tightening the rule, yet nobody can point to the sentence that says the behavior is wrong.

2. Build fixtures from real producer output, not hand edits.
- Test inputs made by string-replacing or hand-editing a clean sample only contain the variations you thought of.
- Real generator output brings variations you did not think of:
  - typography such as quote styles, dashes, and whitespace or line-break conventions;
  - paragraph splitting and merging;
  - spacing and list formatting.
- Before the first review round, capture at least one live output from the real producer. Use it as a fixture, and diff it against your hand-made fixtures to spot categories you missed.
- Normalize or explicitly handle each category of difference you find. Do not wait for reviewers to find them one at a time.
- Keep adding live samples to the fixture set as the producer changes.

Checklist before the first review:
- the contract is written, including both what is protected and what is allowed;
- the triggering complaint is mapped to that contract;
- at least one live output sample is in the test suite;
- the known formatting variance is enumerated and handled.
