---
id: audit-a-reused-pipeline-stage-by-stage-against-the-new-targe
kind: methodology
title: Audit a reused pipeline stage by stage against the new target before adapting it
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When you reuse a pipeline built for one kind of output to produce a different kind, plan to make it fail more than once. Each run hits a different hidden assumption, and each fix answers only the last failure. This is a guess dressed as a fix. The cure is to measure the whole pipeline against the new target up front, not against the most recent rejection.

How to do it:

1. Write the target as a short list of concrete, checkable properties. Examples: number of units, size limits, provenance rules, required metadata or audit trail. Pin each one to a concrete example input, such as one short, sourced, single-line item.

2. List every stage the output passes through. Include the generator and its instructions, selection and retrieval steps, any validators or judges, quality gates, length or size floors and ceilings, style or format switches, and revision or repair loops.

3. For each stage, ask one question: what does this stage do to my concrete example? For each target property, note whether the stage preserves it, ignores it, or works against it. Fill this in as a stage x property grid before you change anything.

4. Look for implicit contracts. Stages built for the original output often assume its shape without saying so. Common examples:
   - instructions that name the old output type;
   - size parameters that influence only part of the behavior, like example selection, and not the actual limit;
   - critics or rubrics that score qualities the new output should not have;
   - validators that see less context than the generator. They then flag claims the generator grounded legitimately.
   - hard minimums or maximums sized for the old format;
   - repair or revision steps that never receive the new format's constraints.

5. Make each contract explicit. Either pass the output form as a parameter that every stage reads, or branch the stage for the new form. Give validators the same source material the generator saw.

6. Add a test per stage that asserts its behavior on the new form, so the contract is written down and cannot silently regress.

7. Only then run end to end. If it still fails, add the failure to the grid as a missed cell, rather than patching it in isolation.

Signal that you need this: the second or third fix in a row on a reused lane, where each failure comes from a different stage.
