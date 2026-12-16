---
id: put-invariant-properties-on-the-token-at-its-single-writer-n
kind: methodology
title: Put Invariant Properties on the Token at Its Single Writer, Not in Path-Walking Readers
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a review loop where every round finds one more route that a validation check fails to follow. Each fix adds another walker, and the next reviewer finds the next uncovered route. This usually means the check sits in the wrong place, not that it needs one more branch.

1. Move the property onto the token instead of walking the provenance graph.
- If a property must hold for every downstream use (release status, sensitivity, permission, origin), do not check it by having a reader traverse references from the consumer back to the source.
- Provenance is a graph. New routes keep appearing: derived files, rendered views, manually created records. Each one needs a new traversal, and a missed traversal is a silent hole.
- Instead, find the record every consumer already reads and find the single function that creates it.
- At creation, copy the relevant property from the resolved source onto the record. Refuse or flag the write if the source is in a disallowed state.
- Readers then check one field on a record they already load. No walker is needed, and new routes are covered automatically because they all pass through the one writer.
- If no single writer exists, create one before adding more checks.

2. Enumerate writers and readers before the first push.
- Before changing rules about a field, list every site that writes it (creation-time ingest, in-place setters, manual edits, scripts) and every site that reads or enforces it (automated gates, human operators).
- Apply the rule at every writer, or centralize the writers into one, and confirm each reader sees the result.
- Patching only the writer you happened to be looking at leaves the others as the next round's findings.
- Do this inventory during recon, not after review feedback.

3. Read the real order of operations; do not assume it.
- When logic depends on a field written by another tool, read that tool to learn when and under what conditions it writes the field.
- Fields are often written only if some prerequisite step has already run. The normal workflow may run the steps in the opposite order from the one you assumed.
- Test fixtures written by hand tend to encode your assumption, so the test passes while the real sequence fails.
- Build at least one test by running the actual tools in their canonical order rather than hand-constructing the intermediate state.

4. Treat a review cap or repeated new-path findings as a design signal.
- When two consecutive review rounds each find a distinct uncovered path, stop patching.
- Ask whether the check belongs at the writer instead of the readers, and redo the writer/reader inventory before submitting again.
