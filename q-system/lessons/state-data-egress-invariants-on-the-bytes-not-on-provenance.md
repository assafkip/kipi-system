---
id: state-data-egress-invariants-on-the-bytes-not-on-provenance
kind: methodology
title: State data-egress invariants on the bytes, not on provenance
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a mechanism decides what content is allowed to leave a boundary (sync, publish, upload, carry-forward), write its invariant in terms of the content itself, e.g. "only bytes that match a known shipped/approved artifact may leave", rather than in terms of where the content appears to come from (which commit, which path set, which tool marker). Provenance-based filters fail one producer at a time: every new way that non-approved content can land inside an approved-looking path or commit becomes a fresh bug, and review rounds turn into whack-a-mole. If each review round finds a new instance of the same leak class, stop patching producers and restate the invariant.

How to apply:
1. Write the invariant as a single sentence about the payload ("nothing but X bytes leaves"). Then enforce it at the point of egress by checking each outgoing blob against the authoritative set (hash or content map). Do not rely on upstream classification alone.
2. Look for an existing content-identity check elsewhere in the codebase (e.g., a function that already answers "is this blob one we shipped?"). Reuse it at every egress path, and add a cheap static check that each egress function calls it.
3. Treat the working tree as hostile input. Dirty or locally modified files can be swept into an otherwise clean operation, so validate the final staged content, not just the selection logic.

Test fixtures:
- Build fixtures from the real producer's behavior. Run the producer, or copy its exact output paths and formats. Do not build them from a prose description of the bug. A fixture placed somewhere outside every scope makes "X stays out" assertions pass vacuously.
- Pair every negative assertion ("X is excluded") with a positive control that proves X was actually in scope and would have been included without the fix.

Shell hygiene:
- In scripts that run with strict error flags (errexit + pipefail) and that alter SIGPIPE handling, avoid `producer | grep -q`. grep exits early, the producer can die on SIGPIPE, and pipefail turns that into a nondeterministic failure. Capture the output first and then match it, or use `grep -c`/`grep >[PATH]` on complete input.
- Add a lint rule or CI check that bans the idiom in such scripts, so the hazard cannot come back.

Process signal: a review cap reached with a new major issue in each round means the design invariant is wrong or under-specified. Run a root-cause pass on the invariant before writing another patch.
