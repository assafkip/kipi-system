---
id: separate-scope-additions-from-critical-fixes-and-specify-rul
kind: methodology
title: Separate scope additions from critical fixes, and specify rules before review
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Failure shape: an urgent fix ships in a change set alongside a secondary addition. The addition carries an implicit rule that nobody wrote down, and nobody enumerated the cases it must handle. Review then becomes the design session for that rule. Each round finds one direction in which the rule fails, the author patches that one direction, and the next round finds another. If reviews are capped, the cap is spent on the unplanned addition rather than on the fix that actually mattered. A strong signal of this shape is reviewer feedback like 'each round is patching one direction of the same rule.'

How to avoid it:
1. Keep critical fixes minimal. If you discover a related improvement while fixing something urgent, move it to its own change unless the fix cannot work without it.
2. Before implementing any logic that decides behavior across multiple situations (classification, precedence, fallback, permission, routing), write the rule as one explicit statement.
3. Build a case table for that rule. List the inputs or conditions as rows and the expected outcome for each. Cover both directions of every boundary: what must be included and what must be excluded. Include the edge and conflict cases.
4. Put the rule statement and the case table in the change description, and ideally encode them as table-driven tests. Reviewers then check the rule and its cases instead of reverse-engineering intent from code.
5. Avoid having one rule act as the single authority over several concerns with different needs. If one rule must cover cases that pull in opposite directions, split it into separate rules or explicit layers, each with its own cases.
6. During review, watch for oscillation. If a second round raises a new counterexample against the same logic, stop patching. Return to the rule statement and case table, fix the specification, and then re-implement.
7. Treat review-round limits as a budget. If the budget is being consumed by a secondary concern, split that concern out so the primary change can land.

Outcome: review rounds converge because the design is settled before review, and critical fixes are not held hostage by scope that was added along the way.
