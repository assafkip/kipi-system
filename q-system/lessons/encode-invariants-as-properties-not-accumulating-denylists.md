---
id: encode-invariants-as-properties-not-accumulating-denylists
kind: methodology
title: Encode invariants as properties, not accumulating denylists
date: 2026-12-16
prose_accepted: 2026-12-16 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a check needs to decide which outputs of another component are acceptable, look for the single underlying property that makes them acceptable instead of filtering specific messages or cases one at a time. A rule expressed as a growing list of string matches tends to get one patch per review round, because each round surfaces another case the list missed. If the true rule is something like 'this kind of input is taken literally, so no transformation applies to it', implement that rule directly and skip the transformation entirely, rather than suppressing its individual outputs.

When a bound or limit depends on how input is tokenized, compute it from a normalized form that does not trust the tokenizer's separators. For example, if a limit counts words and a compound token is assumed to be one word, split the token on its internal separators (hyphens, underscores, dots, and the like) before counting. Otherwise a change in separator style lets arbitrary long content pass as a single token.

When a fix removes or changes one safeguard, check whether that safeguard was also blocking other bad inputs by accident. Before resubmitting, rerun not only the tests for the targeted behavior and the directly covered code, but also the known hard adversarial cases in every variant form (different separators, casing, encodings). Keep these hard cases as a standing regression set that runs on every iteration, so a later round cannot quietly reopen a hole that an earlier side effect had been closing.
