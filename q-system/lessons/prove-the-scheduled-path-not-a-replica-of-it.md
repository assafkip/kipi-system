---
id: prove-the-scheduled-path-not-a-replica-of-it
kind: methodology
title: Prove the scheduled path, not a replica of it
date: 2026-12-24
prose_accepted: 2026-12-24 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When verifying that an automated job will behave correctly in production (a go-live check, a dry run, a smoke test before enabling a schedule), the proof is only valid if it executes the same entry point, with the same arguments, that the scheduler will invoke. A hand-written script that reassembles the steps tests a different program, and it can pass while the real path fails.

How to do it:
1. Build one reusable dry-run harness that calls the production entry point exactly as the scheduler does, including any 'live' mode flags.
2. Run it in an isolated, disposable copy of the working tree so it cannot mutate real state.
3. Replace only the irreversible side effect (sending, publishing, charging, writing to external systems) with a stub that records intent but cannot deliver. Leave everything else real.
4. Pin time-dependent inputs (clocks, slot calculators, 'today') to the target run's values so scheduling logic is exercised deterministically.
5. Make the harness discoverable: reference it from runbooks, checklists, and onboarding notes so future verifications use it instead of improvising a fresh script. An unreferenced harness gets rebuilt ad hoc and the original lesson is lost.

Keep the stubs honest:
- Any function you substitute must match the real signature, including optional and keyword parameters. A stub that accepts fewer parameters than the production code passes will raise on exactly the branches that use them, and those branches are often the less common ones that most need coverage.
- Prefer stubbing via wrappers that forward arbitrary arguments, or derive stubs from the real function's signature, so they do not drift when the production signature changes.
- Add a test that runs the harness end to end across every channel or branch the scheduler can take, so signature mismatches show up as a failing check rather than at go-live.

Root-cause signal: if a verification 'passed' but production failed on a path the verification never executed, ask whether the proof ran the real entry point and whether every substitution matched the real interface.
