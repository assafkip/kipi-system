---
id: persist-what-you-showed-never-re-derive-it-for-user-referenc
kind: pattern
title: Persist what you showed; never re-derive it for user references
date: 2026-12-29
prose_accepted: 2026-12-29 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem: A system shows a user a numbered list, and later the user replies with a position ("close 3"). The reply is resolved against the list that was shown. If the resolver rebuilds that list by recomputing it from logs or source data, the user's number can land on an item they never saw.

Why re-derivation fails quietly:
1. Implicit contract. The second computation is correct only while it has the same inputs, filters, thresholds, overrides and code version as the first. Every change to the producer must be repeated by hand in each consumer that re-derives. Nothing fails when someone forgets. Partial updates are the common case, for example handling the 'excluded' branch of a new rule but not the 'kept anyway' branch.
2. Positional shift. When an item is missing from the rebuilt list, later items move up and take its number. When an empty slot is filled by something new, a live item gets a number the user never saw. The output is always a full, plausible-looking list, so no error surfaces.
3. Contaminated audit trail. A record of 'what was shown' that is written from the re-derived list carries the same error. Checks against it confirm the bug instead of catching it.

How to do it right:
- Snapshot at the moment of display. The code path that renders the message writes the exact ordered items it rendered, with stable IDs, to a durable record keyed by message or session. Write it from the same in-memory object that was rendered, not from a parallel computation.
- Resolve user references only against that snapshot. Map position to stable ID through the stored record. Never rebuild the list at reply time.
- Identify items by stable ID internally. Positions are a display convenience only.
- Fail loudly. If no snapshot exists, or the referenced position is out of range, ask the user to confirm. If the referenced item has changed state since display, also ask. Never fall back to recomputing.
- Keep a single source of truth for list-building logic. If several components must see the list, they read the stored artifact rather than each reimplementing the selection rules.
- Add a consistency check. In tests or at runtime, assert that the stored snapshot equals the rendered output, for example by comparing hashes of the IDs, so that any divergence shows up immediately.

Rule of thumb: anything a human acted on must be recorded as seen, not recalculated as it probably was.
