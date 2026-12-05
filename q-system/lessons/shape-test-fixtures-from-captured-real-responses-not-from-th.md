---
id: shape-test-fixtures-from-captured-real-responses-not-from-th
kind: methodology
title: Shape Test Fixtures From Captured Real Responses, Not From the Code's Assumptions
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an adapter for an external API keeps passing its tests but reviewers keep finding new overstatements or wrong results, suspect the fixtures before suspecting the fixes. A fixture written by hand from the same mental model that produced the code agrees with the code by construction. It cannot catch a wrong assumption about the API, because it encodes that assumption. Fixing a bug and then testing the fix against a fixture built from that same reading only certifies the misunderstanding.

How to apply:

1. Capture before you model. Before writing or extending fixtures, pull real responses from the live service for a few representative entities: a typical one, a busy or large one, and one in an edge state such as freshly created, pending, or failed. Store these captures byte-for-byte as fixtures. Hand-built builders can only be derived from captured shapes.

2. Diff your builders against reality. For every field the code reads, check with grep or a script whether the fixtures actually contain that field in the form the live API returns. Typical gaps:
   - A status that is represented by two fields (for example a coarse state plus a detailed result), where fixtures set only one of them or set the other to null.
   - Field names that differ between endpoints, such as a timestamp key that is named differently on one resource type.
   - Pagination cursors that carry non-string values like booleans.
   - Identifier fields that are sometimes present but empty strings rather than absent.

3. Enumerate value combinations, not just fields. Tally the distinct tuples of state fields you see across a real sample. Rare combinations, such as an 'error' state paired with a transient 'still processing' result, are exactly the ones that were left untested and that produce bugs. Add one fixture per observed combination.

4. Validate identity and dedup keys against real data. If you key records on a field such as a transaction or request ID, check whether that field can be empty or shared across distinct records. An empty string groups as a single value, so a key built on it silently collapses many real records into one. Prefer keys made from fields that are guaranteed unique and always populated, such as position or sequence coordinates. Keep the problematic real value, such as the empty identifier, in a regression fixture.

5. Apply the same skepticism to your own analysis tooling. Scripts you write to inspect captures can carry the same assumption as the code. A group-by on a field that is often empty will misreport the data. When a summary surprises you, or confirms you too neatly, look at the raw records.

6. Run at realistic scale. Small synthetic fixtures hide collisions, pagination edges, and rare states. Include at least one test fed by a large real capture, sized to what production will see.

Signal that this is needed: repeated review rounds each turn up a new, different discrepancy between what the code claims and what the source system actually says.
