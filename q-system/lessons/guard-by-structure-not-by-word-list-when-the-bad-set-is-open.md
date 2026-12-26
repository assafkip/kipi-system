---
id: guard-by-structure-not-by-word-list-when-the-bad-set-is-open
kind: methodology
title: Guard by structure, not by word list, when the bad set is open
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: a guard must stop generated text from making a false claim (for example, saying an action happened when it did not). The first instinct is to scan the output for phrases that express the claim and block or correct on a match. This fails in repeated review rounds. Each round a reviewer finds a new phrasing that slips through, a few words are added to the list, and the tests are written using exactly the words that were just added. The tests can never find the next hole, so every new list has the same flaw.

Root cause to recognize: the question being asked is whether the text contains a word that can express the claim. The set of such words is open-ended in natural language. Any guard that enumerates members of an open set is incomplete by construction. If a fix adds entries to a list, assume another round will follow.

How to fix it:
1. Move the decision to ground truth wherever you can. If the system already knows the action did not happen, emit the correct statement unconditionally (for example, always append a plain line saying nothing was done). Do not inspect the generated text at all on this path. Deterministic code that states the truth beats a classifier that tries to detect a lie.
2. Where you must inspect text, for example because an unconditional line would be noise in some contexts, key on grammatical shape instead of vocabulary. Useful shapes include first-person statements of action (I, I've, I'll, we) and completed-action or passive constructions (an auxiliary such as is, are, has been, or have been followed by a past participle, or a sentence that opens with a past participle). Use cheap morphological cues such as common participle endings rather than a verb list. Exclude quoted code and literal spans from the scan.
3. Keep any existing filter that only removes bad content, but do not treat it as proof of correctness. Removal does not establish the truth.
4. Write tests that cannot be fitted to the implementation. Build the adversarial inputs from a large set (dozens) of words or phrasings that appear nowhere in the guard's source. Make that a checked property, for example by having the test assert that none of its probe words occur in the guard code. A guard that passes only on vocabulary it already knows has not been tested.
5. Prefer biasing toward over-correction. A redundant truthful disclaimer costs little, while a missed false claim costs user trust.

Rule of thumb: when reviewers keep beating a guard with synonyms, stop patching the list. Ask what structural property or system-state fact separates the bad case from the good one, and guard on that.
