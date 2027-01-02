---
id: select-tests-by-dependency-not-by-name-and-protect-capped-re
kind: methodology
title: Select tests by dependency, not by name, and protect capped review rounds
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change adds or alters a contract between two components, the set of tests that can break is every test that loads, stubs, copies or fakes the changed component, not the tests whose names look related. Before pushing, search the test tree for every place that references or replaces the changed module, and run all of those. Picking one 'obvious' neighbour by subject name misses suites that depend on the contract indirectly, such as tests that ship their own stub of the module. A stub that does not define the new names will fail once the caller depends on them. If CI runs a much larger selection than you ran locally, assume it will find what your local sample could not, and widen your local run to match the dependency set first.

If your process caps the number of review rounds, treat each round as scarce and spend it only on the current head:
- Never wrap a review step in an outer timeout shorter than the step's own internal bound. An aborted review usually still counts against the cap.
- Do not start or let a review run against a commit you have already replaced. Finish and push the fix set first, then request review on that head.
- Batch fixes so one round covers the whole change instead of chasing individual findings.

Watch for an implicit contract between approval and caps. Approval is often bound to a specific commit, and the cap is bound to a count. Together they mean any change after the final round produces an unapprovable, unmergeable head, even a trivial fix that CI forces, such as a small guard or a timeout declaration. Mitigations:
- Run the full CI-equivalent test selection before you use the last review round.
- Keep a reserve round for CI-driven fixes.
- Propose an explicit, narrowly scoped exception path for mechanical CI-only fixes after the cap, for example a lightweight re-approval limited to small diffs, so the gap is a documented policy rather than a surprise.
