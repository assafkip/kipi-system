---
id: define-a-quality-gate-by-its-full-required-checklist-not-by-
kind: methodology
title: Define a quality gate by its full required checklist, not by a shared name
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a gate (a review step, a delivery check, a pre-release door) is described by a shorthand name, that name often covers two different things: a smaller tool that runs some checks, and a larger manifest of required checks that the owner actually means. A gate built to the smaller meaning will pass work that the larger meaning would have refused.

How to avoid it:

1. Resolve the name before you build. When a plan says a gate should run "the check", write down the exact list of parts it must run. Read the tool's own description of its scope. If it says it does not cover something, assume that part is still required somewhere else until the owner tells you otherwise.

2. Write the definition of done from the full required list, not from the first concrete gap. A plan that reads "the channel already exists, it only lacks reference data" makes a narrow done-condition (right input, right config, one planted-defect test) look complete. Before you accept it, check every required part against the done-condition and record which ones are missing.

3. When a boundary decision rules out reusing a component, such as not importing another module's store or runner to keep a dependency rule intact, ask what capability goes with it. If the gate now has no route to some required checks, say so in the plan and provide another route. Do not leave the gap silent.

4. Make coverage itself a tested property. A red/green test that plants one defect proves that one check works and nothing else. Add a test asserting that every required part ran (for example, ran 1 of 1). Add a negative test where a required part ran 0 times and the gate must refuse.

5. Treat "not checked" as a failure, never as a neutral state. If a gate records that a required part was skipped or not run but still lets the work through, it is reporting coverage without enforcing it. A required part that did not run should block delivery the same way a failed part does.

6. In postmortems, separate the two causes: the implicit contract (an ambiguous name produced a smaller scope) and the missing test (nothing checked full coverage). Fix both. Clarifying the scope without a coverage test lets the gap return. A coverage test without a clarified scope enforces the wrong list.
