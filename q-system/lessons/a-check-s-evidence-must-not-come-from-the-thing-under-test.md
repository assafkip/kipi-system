---
id: a-check-s-evidence-must-not-come-from-the-thing-under-test
kind: pattern
title: A check's evidence must not come from the thing under test
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

When a check needs a source of truth, ask whether that source can be influenced by the thing being checked. Two false greens of one shape:

1. A lenient derivation rule manufactured support. A rule that admitted every whole-numerator fraction of a percentage let one figure vouch for about thirty small integers, so a fabricated number passed. Count what a derivation admits, not only what it accepts: print the set and assert it exactly.
2. A fixture drawn from the repo's own moving HEAD contained the fabrication, because the commit that added the gate quoted the fabricated text to explain itself. Never draw a fixture for a content test from live history (HEAD, today's log, the current config). Build the artifact in a temp repo with one known commit.

How to apply: a green test on adversarial input is the moment to ask why it is green. Mutation-test every leniency rule separately from the gate.
