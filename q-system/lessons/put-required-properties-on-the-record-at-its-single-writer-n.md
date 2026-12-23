---
id: put-required-properties-on-the-record-at-its-single-writer-n
kind: methodology
title: Put Required Properties on the Record at Its Single Writer, Not in Path-Walking Readers
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a review keeps finding one more route the check does not cover. Each fix adds another walker, and the next round finds a new path. This means the check sits in the wrong place.

1. Move the property onto the token, not into the reader.
If a property must hold for every downstream use of a record (release status, sensitivity, handling, permission), do not verify it at read time by walking the provenance chain (record -> source -> derived artifact -> origin). Provenance is a graph. Every new route needs its own walker: a rendered view, a derived file, a hand-made entry. Instead:
- Find the one writer that creates the record consumers actually read.
- At write time, resolve the origin once. Copy the relevant property onto the record, or refuse or flag the write if the origin does not allow it.
- Readers then check one field on the record they already hold. No walker exists, so no route can be missed.
- If the record has more than one writer, either collapse them to one or make every writer go through the same stamping function.

2. Map writers and readers before the first push.
For any field your change depends on, list every site that writes it and every site that reads it before you submit. Writers include creation paths, in-place setters, bulk or shell ingest paths, and manual edits. Readers include automated gates and human operators. Put the rule (for example, what counts as valid permission) into a shared function. Then confirm that each writer and each reader uses it. If you patch one writer per review round, the remaining writers become the findings of the next round.

3. Read the real ordering of cooperating tools; do not assume it.
When your logic depends on a field that another tool writes, check when and under what conditions that tool writes it. A field may be written only if a later step has already run. In the normal order (for example, ingest first, then process), the field is then absent. Do not write tests by hand-building the ideal data shape. Produce the fixture by running the actual tools in their canonical order, and also in any other order users really run them.

Pre-push checklist:
- Is the invariant stored on the record by its writer, or reconstructed by readers?
- Have all writers and readers of each relied-on field been listed and checked?
- Do tests produce their fixtures through the real tool sequence?
- If a reviewer can name a new route, does the design need a new walker? If yes, the design is wrong. Fix the design instead of adding a walker.
