---
id: state-data-egress-invariants-on-the-bytes-not-on-their-prove
kind: methodology
title: State Data-Egress Invariants on the Bytes, Not on Their Provenance
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a mechanism decides which content may leave a boundary (sync, publish, export, carry-forward of changes), define the invariant in terms of the content itself, not in terms of how that content arrived. A rule like 'carry the paths touched by commits from the trusted process' is a proxy. It breaks every time some other producer writes into the same paths or commits. A rule like 'only bytes that exactly match what the trusted source shipped may leave' is the real invariant, and it can be checked directly.

Symptom to watch for: successive review rounds each find a new leak through a different producer (a state-snapshot commit, a later unrelated commit, an uncommitted local edit swept into the mechanism's own commit). If each fix closes one producer, the check is on provenance and the invariant is stated wrong. Stop patching producers. Restate the invariant on the content and enforce it at the egress point.

How to apply:
1. Write the invariant as one sentence about content, e.g. 'nothing leaves unless its blob or hash is in the set the authoritative source shipped.'
2. Find out whether the codebase can already answer 'did the source ship this exact content?' (a shipped-content map, a hash lookup, an authored-blob predicate used elsewhere). Reuse it instead of inventing a parallel heuristic. A quick grep inside the egress function for that predicate shows whether the function actually consults it.
3. Enforce the check per file or blob at the final egress step, after all selection logic. That way any producer, including ones nobody has thought of yet, is covered.
4. Treat dirty working-tree content as one more producer. Never let the mechanism's own commit or stage step sweep in files it did not write.

Test fixtures must reproduce the real producer, not the bug description. Derive fixture paths and contents from where the actual producing code writes: read it or run it. Do not use the narrative of the bug. A fixture that places the offending file outside the mechanism's scope makes 'X stays out' assertions pass for the wrong reason. For each negative assertion, also assert the precondition: the offending content sits inside the scope the mechanism would otherwise pick up. Without that, the test proves nothing.

Shell hazard: under strict mode (`set -euo pipefail`), especially with SIGPIPE trapped or ignored, `producer | grep -q pattern` is nondeterministic. grep exits early on first match, the producer may get SIGPIPE or EPIPE and exit non-zero, and pipefail turns a match into a failure depending on timing. Safer forms:
- capture the output first, then match it: `out=$(producer); grep -q pattern <<<"$out"`
- or drop `-q` and redirect to [PATH] so grep reads all input

Add a lint or CI grep that rejects `| grep -q` in strict-mode scripts, so the idiom cannot creep back in.

Process takeaway: if a review loop keeps finding a new major issue of the same family each round, run a root-cause pass on the invariant's wording and on fixture fidelity before attempting another fix round.
