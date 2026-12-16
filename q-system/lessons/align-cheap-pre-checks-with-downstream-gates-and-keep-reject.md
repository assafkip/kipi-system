---
id: align-cheap-pre-checks-with-downstream-gates-and-keep-reject
kind: methodology
title: Align cheap pre-checks with downstream gates and keep rejected outputs
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a multi-stage generation pipeline keeps rejecting output and retries don't help, look for three linked failure modes.

1. Implicit input contracts. An input format can contain fields that neither the parser nor the generation instructions define. Such a field may sit where a meaningful field usually goes, so free text in it can be read as structured markup. Test fixtures often cover only the happy shape (short values, every optional marker present), which hides the problem. Fixes: write down every field in the input format, saying what it means and whether code reads it. Either parse or strip undocumented fields before they reach the generator. Add fixtures for the shapes you have not covered, such as missing optional markers and long free-text values.

2. Divergent validation rules. A cheap early check and a strict later gate can disagree about what is legal. The early check might validate some constructs and ignore others that the later gate rejects. Output then passes the cheap stage and fails only after the expensive step has run. Fixes: put validation rules in one shared definition that both stages use. Alternatively, add a test proving that anything the cheap check accepts, the strict gate also accepts. Run the strict gate's rules before any costly call whenever possible.

3. Discarded failure evidence. If a stage stores only a hash or summary of a rejected output, nobody can inspect what failed. Retries then turn into guesses: someone tweaks input wording or loosens constraints without data, and may make quality worse. Fixes: keep rejected outputs, or at least the offending fragments plus the rejection reason, somewhere reachable from the run record. Make the retry procedure start with reading the actual failing output and pinpointing the violated rule before anything is changed.

General rule: when a stage rejects output repeatedly, stop retrying. Capture the rejected artifact, compare the early and late validators, and check for input fields with no defined meaning.
