---
id: a-single-owned-pipeline-for-every-work-item
kind: methodology
title: A single owned pipeline for every work item
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Route every unit of work, from creation to confirmed outcome, through one fixed sequence of stages, with exactly one automated owner per stage. A typical sequence: create, ready, pick, build, verify, review, merge, close, post-close follow-up. No work item skips a stage or takes a side road.

1. Label status honestly. Tag each part of the plan with one of four states: PLANNED (designed only), BUILT (merged), RUN (observed working), VERIFIED (its success metric was met). Never describe a design as done. Expect most items to start as PLANNED.

2. Put the real fix upstream, in the work order. Have the most capable planner write a complete specification before any building starts. It should include the acceptance test and every code location the change touches. Downstream checks and receipts only prove the spec was followed. They cannot make up for a vague spec.

3. Keep builders narrow. Whatever executes the work (an agent, tool or person) should only edit files. Commits, merges and state changes belong to the pipeline's own scripts, so authority over history stays in one place. Swap builders behind the same interface without changing the road.

4. Run quality checks at fixed points: before the build, after the build, and after the review. Make sure every check writes its records before any step that destroys its working context, such as deleting a temporary workspace at merge.

5. Make the merge gate depend on evidence, not on a person. One script turns the merge signal green, and only when every required receipt is present. Reviewers give their verdict but do not flip the gate themselves.

6. Make waiting explicit. An item may pause only with a stated reason, an end condition and a scheduled next check. Audit existing waits and give each one a decision: drop the reason for waiting, change how it is handled, or keep it with those three fields filled in.

7. Cap repeated patching. When the same class of problem would get a third patch, block that patch. Run a root-cause analysis first, and require its fix to add a permanent automated check that stops the class from coming back.

8. Redefine done. Work is complete only when the fix is seen working in the live environment. A merge or deploy is an intermediate stage, not the finish line.

9. Deliver the pipeline itself through the pipeline. Break it into a numbered set of changes and run them as one tracked initiative under the same stages and gates, so the process proves itself on its own rollout.

10. Open with a short summary for the busy reader: the stages, who owns them, the gate rule, the wait rule, the repeat-fix rule and the definition of done. Put the detail after it.
