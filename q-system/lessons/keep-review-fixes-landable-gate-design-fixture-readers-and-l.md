---
id: keep-review-fixes-landable-gate-design-fixture-readers-and-l
kind: methodology
title: Keep review fixes landable: gate design, fixture readers, and late rulings
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change hits a fixed review-round cap with a fix written but not committed, three failure modes are usually involved. Each has its own prevention.

1. Keep load-sensitive timing checks out of commit gates.
A hard wall-clock assertion, such as "this must finish in N seconds", can describe a real runtime limit correctly and still be wrong as a pre-commit gate. On shared or oversubscribed machines, it fails because of load, not because of the change. It then blocks commits that never touch the timed code path.
- Run timing assertions in a dedicated, controlled CI stage, or only when the timed path changes.
- If one must stay local, give it headroom well above the real limit, or retry it, and report it as a warning rather than a hard block.
- Keep the strict check on the real timeout in the component itself. Do not duplicate it as a brittle gate.

2. Before regenerating or re-syncing an artifact, list its readers and the content only it holds.
A ticket scoped as "re-sync the fixture" or "regenerate the snapshot" looks mechanical. A derived artifact can still be the only home of a decision someone reviewed, such as a warning header, a usage restriction, or a hand-added annotation that never went back to the generator or source.
- During triage, list every consumer of the artifact: tests, probes, and install or setup scripts.
- Diff the artifact against what the source would produce. Treat any hand-only content as a decision that must move into the source before regenerating.
- Rule: a regenerated artifact must never be the only copy of a reviewed decision. If it is, fix the source first.

3. Settle merge-blocking policy early, not in the last round.
If a policy ruling, such as "zero spillover allowed", arrives in the final allowed review round, it can turn a non-blocking finding that was already deferred into a blocker. No round is then left to review the fix.
- State the blocking criteria at triage or in round 1, and reclassify findings against them immediately.
- If a ruling is unavoidable late, either carve out one extra verification round for the fix it requires or confirm the deferral explicitly. Do not leave a built fix uncommitted.
- Track deferred findings in a ledger with their severity, so any later reclassification is visible and deliberate.

General takeaway: commit gates must be deterministic and relevant to the change. Triage must list an artifact's readers before changing it. Policy that decides what blocks a merge must arrive before the review budget runs out.
