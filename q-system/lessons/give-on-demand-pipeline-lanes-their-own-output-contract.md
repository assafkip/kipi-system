---
id: give-on-demand-pipeline-lanes-their-own-output-contract
kind: methodology
title: Give on-demand pipeline lanes their own output contract
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a request path is cloned from another pipeline (for example, an on-demand lane copied from a scheduled or batch lane), it inherits that lane's lookups, gates and refusal rules without inheriting a definition of what it must deliver. The result is a chain of stages that each refuse correctly while no stage owns producing the output the requester asked for. Prevent this as follows.

1. Write an explicit contract per entry path. State what a successful run must return, which inputs are required and which are optional, and which upstream prerequisites do not apply. Encode decisions made by the requester or owner (such as "this path needs no pre-approved record") in config or code that the pipeline actually reads. A decision recorded only in conversation will keep losing to the code.

2. Make failure non-terminal where the contract promises an output. Do not let a gate rejection end the run. Escalate through a fallback ladder: relax or regenerate inputs, retry with a changed input before declaring the path broken, then use a degraded but checked output. If a gate needs information only the human has, add a step that asks for that information instead of printing a refusal and filing a ticket. Track which guarantees are actually wired into each path. A rule that is enabled on one lane and silently absent on its clone is a defect.

3. Validate the shape of the output before you judge its quality. Before quality gates run, check that a generated artifact is the right kind of thing: correct format, non-empty, not tool narration or an error message. Flag identical output fingerprints from different inputs, because that indicates the generator is not seeing its input.

4. Add an end-to-end test of the real request. Run it from a clean checkout against realistic material and assert that a usable artifact comes out. Unit tests with mocked neighbours will pass while every stage boundary fails in production. Without this test, the user finds each refusal one run at a time. Also run it in environments with missing stores or state, since a recurring blind spot there means the test environment, not just the code, needs coverage.

5. Pin or verify the generator's environment. If a subprocess's behaviour depends on hooks, config or ambient state, assert that environment at startup or isolate it, so that environment drift fails loudly instead of producing plausible garbage.
