---
id: treat-human-edited-inputs-as-live-state-not-one-time-events
kind: pattern
title: Treat Human-Edited Inputs as Live State, Not One-Time Events
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When an automation reads from a source that people edit by hand, such as a spreadsheet cell, a form field, or a shared document, do not treat the first value you see as final. Polling and change triggers can fire while someone is still typing, or right after an autosave. Your first read may be a partial value, and the person may fix it later.

The failure pattern: idempotency guards built to prevent duplicate processing end up locking in a wrong first read. Common examples:
- insert-if-absent ("on conflict do nothing") for mappings;
- updates that only fill rows still empty;
- items marked done and never revisited;
- dedup by message or event ID.

Each guard is reasonable on its own. Together they make the earliest observation permanent. Later corrections are silently ignored, and every downstream record inherits the bad value.

How to design instead:
1. Model the source as state to reconcile, not as an event stream. On each run, compare the current source value with what you derived from it. Update the derived data when they differ.
2. Make writes upserts keyed on the source identity, such as a row or cell ID, not on the observed value. Then a corrected value replaces the old one instead of creating a new entry or being skipped.
3. Store the source value and its version or timestamp next to each derived record. This lets you find and recompute everything that depended on a changed input.
4. Avoid "only fill if empty" for anything derived from editable input. If you need to protect manual overrides, mark them explicitly rather than inferring protection from non-emptiness.
5. Treat "closed" or "processed" as provisional for editable sources. Reopen an item if its source changes after closure.
6. Add a settle window. Debounce triggers or wait until the row looks complete (required fields present, no edits for N seconds) before acting. Still keep reconciliation as the real safety net.
7. Validate plausibility before committing. Check, for example, that a name matches a known entity, or that a value is not a prefix of an existing one. Route doubtful matches to review instead of auto-creating them.
8. Write a test that simulates a partial value followed by a corrected value. Assert that the final derived state reflects the correction. This catches the hidden assumption that input is written once.

Review heuristic: for every dedup or idempotency guard, ask "what happens if the first value was wrong?" If the answer is "it can never be corrected automatically," the guard needs a reconciliation path. When the same shape has shown up before, look for other pipelines with the same read-once assumption.
