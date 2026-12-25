---
id: attribute-mutant-kills-per-check-and-make-empty-producers-di
kind: methodology
title: Attribute mutant kills per check, and make empty producers distinguishable from clean results
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Mutation testing only shows that a specific check works if you record, per mutant, which check actually failed. An aggregate verdict of "the suite went red" does not tell you that.

Problem 1: aggregate kill counting hides checks that cannot fail.
A common setup runs several required checks against each mutant (unit tests, integration tests, a proof or receipt script, a dependency-readiness check). It marks the mutant 'killed' if any one of them fails. This proves the suite catches the mutant. It proves nothing about any individual check. A check can survive every mutant while one sibling test catches them all. That check is still counted as evidence, and it gets promoted to a regression gate or cited as proof of correctness. The per-check results are often already on disk, but nothing reads them that way.

How to fix it:
1. Store mutant results as a matrix of (mutant, check) → pass/fail, and read them that way. Do not collapse the matrix to one boolean per mutant.
2. Any check you will cite as proof of a property must itself fail on at least one mutant that violates that property. If it survives every relevant mutant, it is not proof. Fix the check or stop citing it.
3. Before a check is registered as a regression or bypass gate, run it against the mutant set. A gate that has never faced a mutant has not been tested. The mutant runner should include every gate type, not just the test suites.
4. In review, flag any closure whose supporting evidence was never attacked. 'Evidence exists' is not the same as 'evidence can fail'.

Problem 2: an empty producer looks the same as 'no findings'.
Some tools import or capture findings and exit successfully even when they wrote nothing. A downstream consumer that counts rows then cannot tell 'zero rows because there were zero findings' from 'zero rows because the writer silently dropped them'.

How to fix it:
1. Producers should always emit an explicit result record, even when empty. Include input count, output count, and a status such as ok-empty, ok-nonempty, or error.
2. Exit nonzero, or write an error status, when inputs were present but nothing was written.
3. Consumers should require that record. A missing record is a failure, not an empty result.

Process lesson: when a review loop hits its round cap, check what it was actually circling on. Often the code findings were settled early and correctly marked non-blocking. The loop stalled because a non-blocking approval was converted into a closure with no follow-up queue. After that, the only thing left to review was untested evidence. Route non-blocking findings to a tracked queue rather than to closure. Then attack the closing evidence (problem 1) before the first review round, not after the last.
