---
id: don-t-gate-natural-language-intent-with-word-patterns-let-th
kind: methodology
title: Don't Gate Natural-Language Intent With Word Patterns; Let the Reader Decide
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a gate tries to decide what a user's sentence means (for example, "is this person asking for this action to be done for them, right now?") by matching patterns over the words. Every review finds one more phrasing that slips through, a fix is made for that phrasing, and the next review finds another.

Why it keeps happening: a pattern for a sentence has to leave some slots open, such as who sends it, what it is about, and how it is worded. An open slot accepts every word nobody thought of. The design choice is only which side you list:
- List the forms that mean 'no' (someone else, a question, a refusal). Any unlisted form passes as 'yes'.
- List the forms that mean 'yes' and keep open slots inside them. Any unexpected word in a slot passes as 'yes'.
In both cases the error is built into the design. Making the pattern tighter blocks real requests. Making it looser lets through more false ones. The pattern is usually wrong in both directions at the same time, and no word list fixes this.

How to diagnose before writing fix N+1:
1. Stop testing one example per review. Generate a matrix of made-up inputs. Sort them into kinds: negation or refusal, a different recipient, a question about the object, several requests in one message, a plain request, and any other kinds that matter. Combine the parts of each sentence systematically. Include every input channel, such as typed text and speech-to-text.
2. Run the matrix against every candidate version, including the ones already rejected. For each kind, record how many inputs were classified as 'yes' and what the correct answer is.
3. Read the table for two signals:
   - Whole kinds that were open from the first version. Each 'new' bug report was just one sample from a set that was always there.
   - False negatives in the plain-request kind. The gate may be silently blocking the original feature the ticket asked for.
4. If every version fails some kind no matter how it is tuned, the defect is in the architecture, not the pattern.

The fix pattern:
- Move the decision to the component that actually understands the sentence. If a model or a human already reads the message to respond to it, give the action to that reader as a capability it can call, and let it decide from meaning and context. Do not put a lexical gate in front of it that tries to guess the same thing in advance.
- Keep deterministic code for what code can check: is the caller authorized, does the target exist, is it within size and type limits, and is the action logged and reversible. Validate the action that was chosen, not the wording that led to it.
- If a pre-filter is still needed, limit it to cheap and unambiguous signals, and let the reader see and override its result.
- Keep the generated matrix as a regression suite and run it against the reader-based design. Ambiguous kinds (such as several requests in one message) get a range of acceptable outcomes rather than one exact answer.

Rule of thumb: if a question can only be answered by understanding the sentence, a regex is the wrong owner of the answer. When every review finds one more escaping phrasing, the boundary is in the wrong place.
