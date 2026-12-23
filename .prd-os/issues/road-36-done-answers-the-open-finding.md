---
id: road-36-done-answers-the-open-finding
title: A ticket is not Done while its newest finding is open
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/linear-sync.py
  - q-system/.q-system/scripts/done_claim.py
  - q-system/.q-system/tests/test_done_claim.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_done_claim.py.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_done_claim.py
  - python3 -m pytest -q q-system/.q-system/tests/test_done_refuses_lessons.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-36-done-answers-the-open-finding.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_done_claim.py"
gate_lifecycle: regression
new_files:
  - q-system/.q-system/scripts/done_claim.py
  - q-system/.q-system/tests/test_done_claim.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_done_claim.py.json
deliverables_count: 5
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-40 at=2026-12-23T11:58:48Z -->

# A ticket is not Done while its newest finding is open

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: in a replay of the real records, 3 of 3 false closings are refused (ASK-7772, ASK-7669 and ASK-7325) and 3 of 3 true ones whose check command passes are let through.

### What happened

The worker has one exit for "nothing to change": `linear-sync.py done`. It needs a clean tree and some text from the agent. Code checks nothing else. Of 27 closings through it, 3 were false. For ASK-7772 the fix was finished and set aside after a refused commit. The next run saw a clean tree, proved the first request of the ticket again, and closed it. The finding was still open. This lands before `road-11-work-order`, `road-13-worker-joins` and `road-15-close-gate-reports`, and all three then use it.

### The check

One function in `done_claim.py`. `cmd_done` calls it before it writes. It refuses with a reason and moves nothing when any of these is true:

1. **A set-aside build is not landed.** A stash whose message is `ASK-n: pre-commit refusal` is newer than the last merged pull request that names the ticket.
2. **The newest finding is open.** A re-review major, a Live FAIL or a move back to open is newer than that merge, and code has not run that finding's own command on a clean origin/main and read the pass word. The order rule is the one in Chief's `live_close_gate.py`, `moved_back_after_merge`.
3. **Code ran nothing.** There is no finding, and code has not run the command in the ticket's own check on a clean origin/main with a pass. A ticket with a Live line needs a PASS receipt newer than the merge.
4. **The answer cannot be read.** Linear, git or the command failed.

The agent's text is still posted as a comment. It never moves the state. The command runs in a worktree of its own at origin/main, with a time limit, and the worktree is removed after.

### Who acts after a refusal

- Case 1 and 2: `linear-worker.sh`. It already reads a non-zero answer from `done` as a run with no pull request, so it needs no change here. The refusal text names the stash or the finding. `road-36b-builders-get-the-finding` puts it in the next prompt.
- Case 3 with no command: `linear-dor-drafter.py`, through the `needs-scope` label, to add one.
- Case 4: the worker, on its next pass.

### Two traps

- The re-review commands exit 0 in both states. Read `STILL_PRESENT` or `NOT_PRESENT`, and `control_ok=True` where it is printed. Never the exit code.
- Only 5 of the 27 tickets had a command that a simple pattern found on their check line. So many tickets go to the drafter first. That is the price, and the count goes in the log.

One mutant for each decision point, and each must turn a named test red: (1) a stash is ignored; (2) an older merge counts; (3) the exit code is trusted over the word; (4) a ticket with no command closes; (5) a FAIL receipt counts; (6) a failed read closes.

The first required check is a new test file. Commit it red before the code. The stash cases use a repository made in the test, never a real one.

What stays elsewhere: the return of a set-aside build is in `road-13-worker-joins`, the red main hold in `road-01-red-base`, and Chief's own closer has this rule already.

RUN step (the deployed path, output kept): from the pinned checkout, run `linear-sync.py done` on one real ticket with an open finding. Keep the refusal, and read the unchanged state back from Linear. Dry run: `done_claim.py <ticket>` by itself, which judges and writes nothing.

Linear ticket: ASK-3829. Size: small.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] `linear-sync.py done` refuses when a set-aside build is newer than the last merge
- [ ] It refuses while the newest finding on the ticket is open, and only the finding's own command on clean main can answer it
- [ ] It refuses when code ran no check, and the drafter gets the ticket
- [ ] A read that fails refuses, and nothing moves
- [ ] The refusal names the stash or the finding and the script that acts next
