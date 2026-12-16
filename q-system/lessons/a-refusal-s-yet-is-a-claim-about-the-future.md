---
id: a-refusal-s-yet-is-a-claim-about-the-future
kind: pattern
title: A refusal's 'yet' is a claim about the future
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Every forward-looking word in a message shown to a person ("yet", "not supported yet", "still being built", "soon") promises a future. If nothing in the system can reach that state for that input, the sentence sounds true and stays wrong, and the person keeps waiting.

How to apply:
- Grep user-facing strings for yet, not supported, still, soon, coming, for now. For each, name the input that makes it false and check whether the system can ever reach the promised state for it.
- When the answer is never, say so plainly and say what the person can do instead.
- Also say what did not happen, so nobody believes something was recorded when it was not.
- The module that owns the capability often documents its own ceiling in a comment. Grep for it before theorising.
