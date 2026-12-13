---
id: shift-gate-checks-left-test-against-the-real-corpus-and-gate
kind: methodology
title: Shift gate checks left, test against the real corpus, and gate on check state rather than review verdicts
date: 2026-12-05
prose_accepted: 2026-12-05 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Use this pattern when a change keeps failing a required gate across several review rounds. The failures usually trace back to three gaps that compound each other.

1. Run the gate's cheap checks locally, before the push.
- If the CI gate has fast structural or policy checks, the same checks must run in a local hook.
- Verify that the hook really runs. A hook manager can install a shim that has no configured stage behind it. A hooks directory can exist without the hooks path setting pointing at it. To audit, look at the installed hook files and the active hooks path setting, not only the config file.
- The pre-commit stage should stay fast and scoped. Put the gate's structure checks in pre-push, where a slower check is acceptable.
- In CI, run cheap deterministic checks first and fail fast. Print the finding as soon as it is computed. Do not let a check that takes seconds report only after a long test suite finishes.
- If a process action from a past incident was a habit ("remember to run X") and the same class of failure came back, turn it into an enforced hook or CI ordering change. A habit with no hook will not hold.

2. Validate data-processing tools against the full real input before review.
- A fixture built from a single sample misses the shapes that occur in production. Examples include alternate content encodings, error or synthetic leading records, sections in an unexpected order, malformed records, and records missing fields that downstream code needs.
- Before asking for review, run the tool over the whole real corpus. Count and categorize every record it skips, rejects, or mis-parses, and confirm that each category is handled on purpose. Turn each discovered shape into a fixture case.
- Treat a skip counter that is not zero as a finding to explain, not as noise.
- When a fix lands, re-run the full-corpus pass. Fixes can introduce new edge-case bugs.
- In tests that maintain allow and deny lists, assert the invariants between them, such as disjointness.

3. Make automation gate on check state, not on review verdicts.
- A review verdict describes the code the reviewer read. It does not carry the pass or fail state of the required checks on the current head.
- Any loop that iterates on a change must read the required check status for the exact head commit before starting another review round or declaring success.
- Stop or redirect the loop when checks are red, instead of spending review rounds on a head that cannot merge.
- State this contract explicitly. Do not assume that one signal implies the other.

Outcome: gate failures show up in minutes on the developer's machine, edge cases show up before review instead of one per round, and review budget is not spent on heads that are already failing.
