---
id: resolve-event-attribution-at-write-time-not-by-inference-at-
kind: pattern
title: Resolve Event Attribution at Write Time, Not by Inference at Read Time
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a metric links one kind of event to an earlier one, such as a user's response to the item it answers or an action to the exposure that prompted it. Every review round turns up a new case where the link fails. Each fix adds another join rule (by actor, by text, by key, by subject) that covers only the row shapes named in that finding. Some fixes also remove an old fallback, which breaks a case that used to work.

Root cause: the stored row does not record what it refers to. The reader rebuilds that link later from several heterogeneous row shapes, each with a different set of fields. Any shape that lacks the field the current join relies on becomes the next bug. Adding join rules only moves the gap to another shape and never closes it.

How to recognize it:
- Two or more rounds of fixes, each adding a join condition for specific record types.
- Read-side code that branches on many row shapes to work out which earlier item an event belongs to.
- Some record types lack the join field entirely, for example rows that carry only a key, or events with no payload when nothing new was shown.
- A fix for one shape quietly drops a fallback that another shape needed.

Fix that ends the class:
1. Resolve the reference once, at write time. When the response or action is stored, look up the item it refers to and store its stable identifiers on the row (item key plus the source or owner that presented it). The writer usually already has this context, for example a 'last offered item' state, so no guessing is needed.
2. Fill missing attributes on referenced rows with deterministic lookups by key, such as taking the subject from the canonical record of the same thread. Never use a fuzzy match by text or a guess by actor.
3. Decide explicitly how out-of-band items count: things the user acted on that never appeared in the 'shown' list. Usually they should count toward the source that presented them, whether the outcome was a dismissal or no answer. Write that rule down rather than letting such items fall through silently.
4. Backfill or migrate existing rows once, using the same resolver. The reader then becomes a plain join on stored identifiers.

Process lessons:
- After the second fix that adds a join rule for a newly named shape, stop patching. Ask whether the data model is missing a reference.
- When you remove a fallback, list every row shape that relied on it before merging.
- Add one test per row shape, including the ones that lack fields. Assert the attribution rather than only the presence of a match.
- If the review-round cap is reached, hand off with the structural fix written up rather than shipping another narrow patch.
