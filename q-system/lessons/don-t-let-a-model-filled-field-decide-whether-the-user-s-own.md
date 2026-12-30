---
id: don-t-let-a-model-filled-field-decide-whether-the-user-s-own
kind: pattern
title: Don't let a model-filled field decide whether the user's own words count
date: 2026-12-29
prose_accepted: 2026-12-29 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Pattern: when an LLM returns a structured field that your code uses to decide whether to accept the user's input (for example, a field indicating 'this message answers the question, here is the answer'), the code often enumerates which shapes of that field are 'good' (a quoted substring, a boolean, absent, etc.). Because the field is free text from a model, its space of forms is open-ended. Every fix that adds or removes an accepted form just moves the bug: one change lets a boolean pass everything through (accepting wrong values), the next rejects the boolean (dropping correct values). Meanwhile the user's actual message is always present and is the ground truth for what they said.

How to apply:
1. Treat the user's raw message as the primary source of truth. Let model output annotate or refine it, never gate it. If the model's field is missing, malformed, or in an unexpected form, fall back to evaluating the user's message directly rather than discarding it.
2. Validate model-provided extractions against the source (e.g., the extracted value must appear in, or be derivable from, the user's text) and against the expected type (a date is not a city). Failing validation should trigger re-extraction or fallback, not silent loss of input.
3. Avoid control logic that branches on enumerated output shapes of a free-text field. If you need a decision, ask for a constrained enum or schema and handle 'unknown' explicitly with a safe default that preserves user data.
4. Write a table of every recent fix and what it made the deciding factor. If each fix changes who decides, the contract itself is wrong; redesign it instead of patching another case.

Related environmental trap: instructions and parsing code that change together can be out of sync in long-lived or resumed model sessions. If a conversation session is resumed and its system instructions are captured only once (at session start), a deploy that updates both the prompt and the parser will have the new parser reading outputs produced under the old prompt until the session rolls over.
- Know where your system prompt is recorded in persisted sessions and whether resumption re-sends the current version or replays the original.
- On deploy, either force new sessions, inject the updated instructions into resumed sessions, or keep the parser backward compatible with the previous prompt's output format for at least one session lifetime.
- When debugging, inspect the actual requests sent to the model (the system text it really received), not the instruction file currently in the repository.
- Do not dismiss the mismatch as transient just because it self-heals; fix it, but also fix the underlying contract, which does not self-heal.
