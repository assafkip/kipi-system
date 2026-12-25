---
id: declare-exemption-properties-on-the-producer-s-output-not-in
kind: pattern
title: Declare exemption properties on the producer's output, not in a consumer allow-list
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: A downstream validator that blocks certain changes keeps an allow-list of exempt rule or category names. Each review round finds another legitimate case being rejected. The team adds the missing names and the next round finds more.

Why it happens:

1. Split authority creates an implicit contract. The set of possible categories is defined by several independent producers, which may live in different components or repositories. A consumer-side list is a copy of that set. Nothing keeps the copy in sync, so it drifts whenever a producer adds or renames a category. Fixing only the names a reviewer happened to mention patches a subset and leaves the rest broken.

2. Tests are built from the wrong source. Fixtures are derived from the consumer's own tables, or from hand-built stand-in objects, instead of from the producers' real output. Such a test is circular: it cannot fail on a rename or a missing category, and it can actively certify the defect.

3. The integration happens too late. The component is reviewed and merged before the wiring that produces real, production-shaped inputs is exercised. Defects only appear in the next integration step, one hop later than they should.

How to fix and prevent it:

- Put the property on the token. If a property describes a category, for example "fixes for this violation may legitimately alter X", the producer should attach it as a field on each emitted item. The consumer reads that field and keeps no list of names. New or renamed categories then work automatically, because the knowledge lives where the category is defined.

- If a central registry is unavoidable, make it the single source. Have producers register into it, and add a test that enumerates every producer's actual outputs and asserts each one is classified.

- Write contract tests against real producers. Generate fixtures by invoking each producer, or by importing its exported constants, rather than copying values into the consumer's tests. Avoid test doubles that stand in for the very object whose shape is under question.

- Before fixing a reported instance, enumerate the whole class. When a reviewer flags one missing case, ask where the authoritative set lives and fix structurally, instead of appending the one case.

- Exercise the real wiring before merging. Run at least one end-to-end path in which the component receives genuinely produced inputs from the actual integration point. If that path lives elsewhere, review and merge the two changes together, or gate the merge on that integration test.

Heuristic: if a fix consists of adding names to a list owned by someone other than the code that defines those names, expect repeated escapes. Move the property to the source.
