# RCA: PR #1040 (one derivation of a registry row's board name) hit the 3-round review cap (ASK-458)

**Date:** 2026-12-08
**Trigger:** three review rounds on one PR (fleet rule: round 3 means an RCA, then hand off; never a round 4)
**Owner:** Sana. Next actor: `cap-ladder.py` (com.kipi.cap-ladder, kicked by pr-review-agent.sh at the cap
on 2026-12-08T20:0xZ, else its 2h run). It closes #1040 (branch kept) and opens the successor PR on
`sana/ask-458-one-derivation`, which already carries the round-3 fix (824590f1).

## What happened

ASK-458 asked for one derivation of "a registry row's name on the board". Four retyped copies of
`(linear_project or name)` were on main: `alert-to-linear.py`, `cap-ladder.py` (two) and
`capability_block_expiry.py` (two). The PR routed all of them through `linear_registry.linear_project`.

## Surface symptom

| Round | Verdict | Findings that cost the round |
|---|---|---|
| 1 | REQUEST CHANGES | 2 majors: the per-call sibling load broke `test_alert_to_linear.py` (3 tests) and `test_capability_route.py`, whose fixtures copy a script alone into a temp tree; the load failure was swallowed inside an `except OSError` rung. 5 minors, one of them: the "home row resolves to empty" premise was false on main |
| 2 | APPROVE WITH NITS | the one-derivation scan read line by line, so a `.get(` wrapped across lines passed |
| 3 | APPROVE WITH NITS | the round-2 self-test checked the regex, not the scan's loop, so a return to line splitting stayed green |

Nothing shipped. Every finding was fixed on the branch.

## Surface root cause

Round 1: the new dependency was loaded lazily, inside code that already caught `OSError`. Rounds 2 and 3:
the enforcing test's self-test exercised a component (the regex), not the path the claim rests on.

## Structural root cause

type: process

(An unverified premise, plus a self-test that drove a copy of the logic.)

1. **The premise came from the wrong tree.** I read `instance-registry.json` in the shared checkout
   `~/projects/kipi-system`, which has uncommitted edits. Its skeleton row had `name` and no
   `linear_project`, so the divergence looked live. On origin/main the skeleton row carries
   `linear_project`, and all four copies agreed. The PR body and a behaviour test asserted a bug that
   main does not have, and the reviewer had to prove that.
2. **The new dependency was not traced to its importers' fixtures.** Making a script import a sibling
   changes every test that copies that script alone. I searched for tests that call the changed
   functions by name, not for tests that copy the changed files, so the two broken fixtures were missed.
3. **The negative self-test tested a copy of the logic.** Asserting `READ.search(wrapped)` proves the
   regex can match. It does not prove the scan applies the regex to whole files. A self-test has to drive
   the same function the real assertion uses.

## Contributing factors

- The lean contract (founder 2026-12-08) limits local runs to the one test plus one neighbour. That was
  right for cost, but the neighbour choice was "calls the function by name". The rule that catches
  this case is "imports or copies the changed file".
- Round 1 ran before that contract existed, so there were 3 rounds where 2 would have done.

## Fixes shipped (on the branch, riding the successor PR)

- 9a379eb7: `linear_registry` loads once, at import, by explicit path in all three scripts. A missing
  module now fails at import (mutant: collection error). Both fixtures copy `linear_registry.py`. The
  premise is corrected in the comments, test and PR body. The scan covers subscript form and `.sh`
  heredocs.
- 764a37df: the scan reads whole files.
- 824590f1: the scan is `_hits(text)`, and the self-test calls `_hits` on wrapped text (mutant: per-line
  `_hits`, red).

## Verification

- `test_linear_project_one_derivation.py`: 2 passed on 824590f1. Mutants killed:
  - each script reverted alone (round 0)
  - subscript form dropped from the regex
  - a wrapped read appended to cap-ladder.py
  - per-line `_hits`
- `test_alert_to_linear.py` + `test_capability_route.py` + the new test: 65 passed on 9a379eb7.

## Action items

- [x] Fix every finding on the branch (zero new spillover; none filed).
- [ ] Successor PR review and merge. Owner: `cap-ladder.py`, which opens it; the reviewer then runs
      under the ladder's own round count.
- [x] Lesson recorded below. It becomes a memory note for Sana.

## Lessons

- A count or a premise names its tree. Read registry facts from `git show origin/main:<file>`, never
  from the running checkout.
- When a file gains an import, search for tests that copy or import that file, not only tests that
  name the function.
- A negative self-test must drive the production function, or it is a test of a copy.
