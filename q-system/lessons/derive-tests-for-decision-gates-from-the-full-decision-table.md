---
id: derive-tests-for-decision-gates-from-the-full-decision-table
kind: methodology
title: Derive Tests for Decision Gates from the Full Decision Table, Not from Stories
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change introduces a gate (a filter, classifier, or router that accepts some inputs and routes others elsewhere), treat it as a decision table and derive tests from that table, rather than writing tests one scenario at a time.

Why scenario-only testing fails: each realistic scenario (a typical commit, a mixed input set, an error case) exercises only the arms it happens to touch. Nobody checks which arms remain unexercised, so reviewers keep finding them one at a time, and each review round surfaces a new unpinned arm.

How to do it:
1. Enumerate the table explicitly. List every accept arm as the cross product of its dimensions, for example each allowed prefix times each allowed suffix, plus the reject or default arm. Separately list every outcome branch, such as the normal result, the empty-result fallback, the error fallback, and the not-applicable path.
2. For each arm, name its near-miss neighbor: the closest input that must NOT match, such as a sibling extension that shares a prefix with an allowed one, a sibling directory, or a wildcard-widened version of a pattern. Write one positive and one near-miss negative test per arm.
3. Build a coverage matrix that maps each arm and outcome branch to the test(s) that pin it. Any empty cell is a gap to fill before review.
4. Mutate the gate itself, not just your design choices. Mutants that revert decisions you made only prove those decisions. Also generate structural mutants of the gate: delete each arm in turn, widen each arm to its near-miss or to a wildcard, and drop each outcome branch. Every surviving mutant points to an unpinned arm. Run this before the first review, since a single pass can catch findings that would otherwise appear across several rounds.
5. When a review finding has one cause, fix that cause narrowly. If the fix also adds a new mechanism alongside it, that mechanism has its own decision surface. Run steps 1-4 on it too, or leave it out of the change, because unpinned new surface tends to become the next round's finding.

Signal that you need this: review rounds keep finding a different untested case in the same gate, or your mutation list contains only reversions of your own choices.
