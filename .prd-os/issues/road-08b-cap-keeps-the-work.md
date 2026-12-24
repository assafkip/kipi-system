---
id: road-08b-cap-keeps-the-work
title: The review cap never closes a branch that holds work, and a false finding has an exit
status: in-progress
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_split_open_prs.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cap_keeps_the_work.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_cap_states.py.json
  - q-system/.q-system/scripts/test/test_cap_ladder_reads_at_once.py
  - q-system/.q-system/scripts/test/test_cap_ladder_split_open_prs.py
  - q-system/.q-system/scripts/cap-ladder.py
  - q-system/.q-system/scripts/review-rounds.py
  - q-system/.q-system/scripts/review_dispute.py
  - q-system/.q-system/scripts/fable-escalate.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/linear-worker.sh
  - q-system/.q-system/terminal-states.json
  - kipi-dispatch.sh
  - q-system/.q-system/scripts/converge.sh
  - q-system/.q-system/scripts/review-redrive.py
  - q-system/.q-system/cap-states.json
  - q-system/.q-system/scripts/cap_states.py
  - q-system/.q-system/scripts/test/test-worker-wip-liveness.sh
  - q-system/.q-system/scripts/test/test-worker-next-actor.sh
  - q-system/.q-system/scripts/test/test-review-chain.sh
  - q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json
  - q-system/.q-system/scripts/lessons-daily.sh
  - q-system/.q-system/scripts/test/test-review-reopen-refused.sh
  - q-system/.q-system/scripts/test/test-review-redrive.sh
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/review-tier.py
  - q-system/.q-system/scripts/review-risk-lib.sh
  - q-system/.q-system/scripts/ci-redrive.py
  - q-system/.q-system/scripts/test/test_cap_ladder_closed_ticket_pr.py
  - q-system/.q-system/scripts/test/test_cap_ladder_killed_step.py
  - q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py
  - q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/tests/test_cap_states.py
  - q-system/.q-system/tests/conftest.py
  - q-system/.q-system/hold-label-consumers.json
  - q-system/output/rca/rca-ask3829-pr1508-second-2026-12-24.md
  - q-system/.q-system/scripts/test/test_cap_ladder_unread_read.py
  - q-system/.q-system/scripts/test/test-converge.sh
  - q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh
  - q-system/.q-system/scripts/test/test-review-reopen-refusal.sh
  - q-system/.q-system/ticket-producers.json
  - q-system/.q-system/scripts/test/test_cap_ladder.py
  - q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py
  - q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py
  - q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py
  - q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py
  - q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py
  - q-system/.q-system/scripts/test/test-review-round-cap.sh
  - q-system/.q-system/scripts/test/test-dor-files-line.py
  - q-system/.q-system/scripts/test/test-worker-dispute.sh
  - q-system/.q-system/tests/test_fable_escalation.py
  - q-system/.q-system/tests/test_exec_ticket_gate.py
  - q-system/.q-system/tests/test_cap_keeps_the_work.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-review-reopen-refusal.sh.json
  - .gitignore
  - q-system/.q-system/scripts/linear-alert-triage.py
  - q-system/.q-system/scripts/test/test-worker-wip-ceiling.sh
  - q-system/.q-system/scripts/test/test_cap_ladder_fleet_release.py
  - q-system/.q-system/scripts/test/test-pr-owner-contract.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_no_same_head.py.json
  - q-system/.q-system/scripts/test/test-risk-seat-session.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q -n 4 q-system/.q-system/tests/test_fable_escalation.py
  - python3 -m pytest -q -x -n 4 q-system/.q-system/tests/test_cap_states.py
  - python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py
required_reviews: []
bypass_check: "python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py"
gate_lifecycle: regression
deliverables_count: 11
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-10 at=2026-12-23T02:04:20Z -->

# The review cap never closes a branch that holds work, and a false finding has an exit

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: the 21 recorded splits replay with 0 tickets filed and 0 PRs closed at an unread head that was not spared first, and the two rung 4 commands of 2026-12-22 replay with 0 of 2 closed. Then `--refold` puts 2 of 2 split parents back on their own PRs (1482 and 1489) with 8 of 8 child tickets folded back.

The merges of 1482, 1479 and 1489 are not this issue's number. They belong to `road-01`, `road-02` and `road-07`. If they were counted here, this issue would wait for issues that wait for it.

### What happened

Rung 4 closed PR 1482 at 5:00 PM and PR 1489 at 5:13 PM Pacific on 2026-12-22. It filed 8 tickets. Neither last commit had been read. Every counted round was by a seat with no tools. The lead's brief had sent both lanes to `cap-ladder.py --apply` without reading which rung was next. The tool knew, and did not say.

### Rounds

- Every usable round counts toward the cap, whoever read it. The first version left out rounds by a seat with no tools. Since PR 1568 and PR 1622 code goes only to a reader with tools, so a round with none is a text change and must count. The old rule guessed the seat from failed-login files and dropped real Opus rounds on 24 live work keys (review of 2026-12-24, 3:49 AM Pacific). Whether a reviewer had tools is ASK-7844's `had_tools`, and the count does not ask it.
- `review-rounds.py` gets one function for what counts. The reviewer's own per-PR count (`PRIOR_ROUNDS` in `pr-review-agent.sh`) and the work-keyed count both call it. Today they are two counts and the larger wins, so fixing one fixes nothing.
- A struck finding gives its round back when nothing else in that round blocks.

### A false finding has an exit

- Start from branch `sana/ask-7814-dispute` (`dispute_why` and `dispute_flag` in `linear-worker.sh`). Do not take its three review files: this repo is public. Its missing part is the consumer, and that is `cap-ladder.py`.
- The builder writes a test that drives the finding's own input, and a break that must turn it red. A new script, `review_dispute.py`, runs both on the same head in a throwaway worktree.
- The test is green, and red with the break: the claim is false. The finding is struck and the round is given back. If nothing else blocks, the same head gets one fresh review by a tools seat, with no push.
- The test is red: the claim is true and stays.
- The test stays green with the break, or does not run: it settles nothing. Opus, with tools, judges the claim once.

### Before any rung

- A head that no reviewer with tools has read gets one review first. The rule is ASK-7786's (PR 1613, on main): up to 4 reads per branch, the 4th kept for the closing rung. Start that review with `KIPI_ROUTE_SEAT=claude` and `--full`, so it is Opus until `road-08a-tools-fork` lands.
- A closing rung at a head nobody read passes it over once per branch, then closes. The close comment says that the head was not read, gives the commit and names the branch, which keeps its commits.
- Finish is asked for 3 times on a branch. If it never ran by then, decide follows, so no state waits for ever.
- No rung while a required CI check on the head is running. The next 2-hour run asks again.
- The rung count is kept per branch and restarts when a PR for the ticket merges.

### Rung 4 is "finish on the same PR"

- SPLIT is removed: `split_dor`, `split_gate`, the SPLIT arm of `apply_decision`, the "default to SPLIT" answer and the `split-close` prompt. The ladder files no ticket.
- Rung 4 gives Opus, with tools, the same ticket, branch and PR, the real findings and the CI result. It lands the PR or cuts it to the part that is ready.
- The branch is always the PR's own `headRefName`. Today it is built from the ticket, so ASK-7911 names `sana/ask-7444`, which does not exist.
- If finish fails, the next rung is "decide": CLOSE with evidence, or BLOCKED-ON with a named owner. Two unusable answers leave the PR open and red in the report.
- The ladder's write-up runs on Opus with tools (`fable-escalate.py` passes `--tools ""` today, so it cannot see the finding or CI). The model comes from `model_route.py pick`. This replaces "use fable to do a full rca" (2026-11-06) for this job only. `road-08a-tools-fork` records it in `decisions.md`.

### No surprise close

`--apply` prints the next rung and whether it can close the PR. If it can, it stops with exit 5 unless the caller passes `--rung <name>` with that rung's name. An unread head is read first even with the name, and nothing is closed in that run. The check runs before any write. A dry run makes the same check and prints the same refusal. The scheduled job follows it too: it takes a closing rung only through the same function, after the finish rung ran on that PR.

### `--refold`, used one time

`cap-ladder.py --refold ASK-7814 ASK-7444` is dry. With `--apply`, for each parent whose last decision is SPLIT and whose branch exists on origin:

- it reopens the same PR and puts the parent back to Backlog;
- it copies each child's comments to the parent first. The lead put three left-out parts of the waits change there: the three 2-hour plists on ASK-7914, linear-sync and the 20-hour memory on ASK-7912, pr-owner on ASK-7915;
- it cancels each child in Backlog that has no branch and no PR, as "folded back into" the parent. A child a builder started is left and named;
- it writes a real `Live:` line on the parent, so chief's live gate does not close it again;
- it clears the rung count for that branch.

Running it twice changes nothing the second time. A PR that will not reopen leaves its parent and children as they are, and says so.

### Reproducer, from the real records

Red on main first. Add cases to `test_cap_ladder.py`, `test_cap_ladder_review_caps.py`, `test_cap_ladder_no_same_head.py` and `test-review-round-cap.sh`. Use these fields. Never copy review text.

- ASK-7814: branch `sana/ask-7814-base-red`, PR 1482. Round heads `56c3879d5`, `9e5ff1a6e`, `90222fcc4`, `fce0a650e`, all by Kimi: 4 rounds on main, 4 after, so its unread head is read before any rung. Rung 1 was taken on PR 1447, rungs 2 and 3 on 1482. Head at the close `8ba53e5b3`, never read. Children ASK-7908, 7909, 7910.
- ASK-7444: branch `sana/ask-7444-waits`, PR 1489. Round heads `518e1e549`, `0babdd8ff`, `02adce16b`, `27b6b1535`, all by Kimi: 4 on main, 4 after. Rungs 1 and 2 were taken on PRs 1390 and 1409. Head at the close `cfa086584`, never read, with `validate` still running. Children ASK-7911 to 7915.
- ASK-7789: branch `sana/ask-7789-one-decision`, PR 1479. Six rounds by Kimi: 6 on main, 4 after the two false ones are struck. Head `caacee230`, not read. Rounds 4 and 5 were false and end as struck. Round 6 was true and stays open.
- Two more false findings must end as struck: chief PR 804 round 1, and PR 1429 round 3.
- Control: the same three histories reach the cap at 3, also with both failed-login files beside each review.

One mutant for each decision point, and each must turn a named test red: (1) a struck round still counts; (2) a round beside failed-login files does not count; (3) only one of the two counts is fixed; (4) a test that stays green with its break strikes a finding; (5) the kept-PR skip comes back; (6) a rung runs while CI is running; (7) the rung count survives a merge; (8) the branch is built from the ticket; (9) the closing rung is taken with no name; (10) an unread head is closed without its read or its one pass; (11) refold cancels a started child; (12) refold drops a child's comments.

### Added on 2026-12-23, from the second read of merged PRs

Four confirmed problems have their rows in this issue's table, so they are fixed here. The scope closes with them.

- Both sweeps run after the ladder's lock, and with `--issue` they touch only that ticket's PRs.
- Two records are two opinions only when their models differ. `review-tier.py` has the one comparison.
- A capped PR on a branch the worker does not serve stays with the ladder. Once a rung was taken at its head, the next step is finish, because `pr-owner.py` can only close it.
- The worker no longer closes a capped PR. `cap-ladder.py` is the only close door for it.

The third local review added two more rules. A reviewer refusal that names `cap-ladder.py` is the ladder's turn, not a wait. A patch in main's history is proof only while main still holds it.

The required checks name only the suites this issue owns. `test_cap_ladder.py`, `test_cap_ladder_dry_run.py`, `test-worker-next-actor.sh` and the other neighbour suites are left to the CI run.

There is no 20 hour wait. The worker writes a run record for each run on an open PR. A wait for rework ends on a new head, or on a run record at the same head.

`--refold` writes the finish row before the parent goes to Backlog, and the worker's pick asks for the finish branch first. Without that the pick answers "a first build" next to the reopened PR.

### Order

No dependency. It can start now. It shares no file with `road-03`, `road-04`, `road-05` or `road-06`. It goes before `road-08a-tools-fork` because it stops the loss of finished work, and both edit `pr-review-agent.sh`.

It shares `cap-ladder.py`, `test_cap_ladder_hold_exits.py` and `ticket-producers.json` with open change 1479 (`road-02`). It does not wait for 1479, because 1479 is one rung from being split by the code this removes. The one that lands second takes main in. Until this is live no lane runs `cap-ladder.py --apply` on 1479, and the lead keeps its lane mark fresh.

It shares `linear-worker.sh` with open change 1432, in a different part of the file. The one that lands second takes main in.

### RUN step (the deployed path, output kept)

After the merge, and once `git -C ~/.local/state/kipi/dispatch/kipi-system log -1` shows it:

1. `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/cap-ladder.py --issue ASK-7789 --rung decide`. No `--apply`, so it writes nothing. It prints the next rung, whether it can close the PR, and, when nobody with tools has read the head, that it is read or spared first. It closes nothing.
2. `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/cap-ladder.py --refold ASK-7814 ASK-7444`, read the plan, then the same command with `--apply`.
3. `gh pr view 1482 -R assafkip/kipi-system --json state,headRefName`, and the same for 1489. Both say OPEN on their own branches.
4. `launchctl kickstart gui/501/com.kipi.cap-ladder`, then read `~/.config/kipi/cap-ladder.out`. No new line says SPLIT. A capped PR gets one review or "finish" on the same PR number.

Then the normal road takes them in this order: 1482, 1479, 1489.

Study, in the main checkout and not committed: `~/projects/kipi-system/q-system/output/rca/rca-finished-work-split-at-review-cap-2026-12-22.md`, changes 4 to 7.

Linear ticket: ASK-7844. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. BUILT is not VERIFIED.

This spec closes at BUILT, because the merge gate refuses an open spec and the RUN step needs the merge. That close says the code, its tests and the dry run are done, and nothing more. The ticket carries the rest: ASK-3829 stays open until the live refold has run and its output is on the ticket.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [x] Every usable round counts toward the cap but one whose blockers and majors are all struck, in both counts
- [x] A disputed finding is settled by a test on its own input. A false claim is struck and its round is given back
- [x] An unread head gets one review before any rung
- [x] No rung is taken while a required CI check is running
- [x] The rung count belongs to one line of work, and it restarts after a merge for the ticket
- [x] SPLIT is gone. Rung 4 finishes the same work where it is, and the ladder files no ticket
- [x] A hand run is refused a rung that can close the work unless it names it. The scheduled run takes it only after finish ran on that PR, or was asked for 3 times and never ran. An unread head is read or passed over once first, in both
- [x] The refold code, its tests, and its dry run on the real tickets ("2 parents, 8 children folded back, 0 left"). The live refold is a RUN step after the merge. BUILT is not VERIFIED: ASK-3829 stays open until it has run
- [x] Every state a capped PR can be in is a row in `cap-states.json`: the evidence, one actor, an exit, a limit. One test runs every row. A read that fails closes nothing, and a close needs the closing check, the head it was decided on, and a finish run record
- [x] The dispatcher and converge ask the ladder for the finish branch before they assume `sana/<id>`
- [x] The reviewer's reopen refusal has its own exit code and a record, accepts the ladder's unspent raise, and spends no round. converge, the worker and review-redrive read that record

## Amendments

### 2026-12-23T04:10:48Z
Reason: Removing SPLIT removes cap-ladder.py from the ticket create paths. test_exec_ticket_gate.py pins at least 8 registered create paths and 7 are left, so its floor moves from 8 to 7.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'bash q-system/.q-system/scripts/test/test-review-round-cap.sh', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'bash q-system/.q-system/scripts/test/test-review-round-cap.sh', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py']
- disallowed_files: []

### 2026-12-23T05:23:16Z
Reason: verify reads a failing test by name only from pytest or unittest, and three required checks were plain scripts, so every mutant they caught read as silent. The same three scripts now run at their tracked paths under one pytest file, plus test_cap_ladder_cap_rate.py, which holds the closing rung mutant. No check was dropped.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'bash q-system/.q-system/scripts/test/test-review-round-cap.sh', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

### 2026-12-23T07:14:33Z
Reason: Acceptance line on the closing rung said it always needs a name. The spec body lets the scheduled run take it after finish ran on that PR. The line now says both halves; behaviour unchanged.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

### 2026-12-23T08:29:48Z
Reason: verify counts tests only from pytest or unittest output, so it refused three plain scripts. The same three scripts now run under test_cap_keeps_the_work.py. No check was dropped.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 q-system/.q-system/scripts/test/test_cap_ladder.py', 'python3 q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'python3 q-system/.q-system/scripts/test/test-dor-files-line.py', 'python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

### 2026-12-23T09:38:18Z
Reason: The refold deliverable needed the merge, and the merge gate needs this spec closed. The deliverable is now the refold code, its tests and the dry run on the real tickets. The live refold is a RUN step after the merge; ASK-3829 stays open until it has run. BUILT is not VERIFIED.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

### 2026-12-23T10:40:48Z
Reason: Both issue reviews refused. Scope: the dispatcher, converge and review-redrive join (the fleet could not start a finish on a suffix branch), plus a state table with one test that runs every row, and the four reopen parts, which are rows of that table. Ruled by the coordinating session 2026-12-23.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'kipi-dispatch.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/cap-states.json', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/tests/test_cap_states.py', 'q-system/.q-system/scripts/test/test-converge.sh', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

### 2026-12-23T12:28:57Z
Reason: Second read of merged PRs confirmed four problems whose rows this table owns: writes before the lock, one model counted twice, a capped PR with no mover, a worker close outside the ladder. The clock rows are replaced by a run record. Files those fixes touch join the scope.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'kipi-dispatch.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/cap-states.json', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/tests/test_cap_states.py', 'q-system/.q-system/scripts/test/test-converge.sh', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'kipi-dispatch.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/cap-states.json', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/review-tier.py', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/ci-redrive.py', 'q-system/.q-system/scripts/test/test_cap_ladder_closed_ticket_pr.py', 'q-system/.q-system/scripts/test/test_cap_ladder_killed_step.py', 'q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py', 'q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/tests/test_cap_states.py', 'q-system/.q-system/scripts/test/test-converge.sh', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

### 2026-12-23T19:26:02Z
Reason: Second part after two local reviews: the state table, the close conditions, refusal records, the finish branch lookup in the dispatcher, converge and the worker pick, four confirmed re-review problems, and the state table test as a required check. Scope ruled by the coordinator on 2026-12-23.

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'kipi-dispatch.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/cap-states.json', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/review-tier.py', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/ci-redrive.py', 'q-system/.q-system/scripts/test/test_cap_ladder_closed_ticket_pr.py', 'q-system/.q-system/scripts/test/test_cap_ladder_killed_step.py', 'q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py', 'q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/tests/test_cap_states.py', 'q-system/.q-system/scripts/test/test-converge.sh', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'kipi-dispatch.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/cap-states.json', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh', 'q-system/.q-system/scripts/test/test-review-chain.sh', 'q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json', 'q-system/.q-system/scripts/lessons-daily.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refused.sh', 'q-system/.q-system/scripts/test/test-review-redrive.sh', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/review-tier.py', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/ci-redrive.py', 'q-system/.q-system/scripts/test/test_cap_ladder_closed_ticket_pr.py', 'q-system/.q-system/scripts/test/test_cap_ladder_killed_step.py', 'q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py', 'q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/tests/test_cap_states.py', 'q-system/.q-system/scripts/test/test-converge.sh', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q -x -n 4 q-system/.q-system/tests/test_cap_states.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

### 2026-12-23T19:45:52Z
Reason: Third local review: a refusal naming the ladder is its turn, a suffix PR goes to finish, a reverted patch is not on main; required checks name only the suites this issue owns

Before:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'kipi-dispatch.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/cap-states.json', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh', 'q-system/.q-system/scripts/test/test-review-chain.sh', 'q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json', 'q-system/.q-system/scripts/lessons-daily.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refused.sh', 'q-system/.q-system/scripts/test/test-review-redrive.sh', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/review-tier.py', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/ci-redrive.py', 'q-system/.q-system/scripts/test/test_cap_ladder_closed_ticket_pr.py', 'q-system/.q-system/scripts/test/test_cap_ladder_killed_step.py', 'q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py', 'q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/tests/test_cap_states.py', 'q-system/.q-system/scripts/test/test-converge.sh', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q -x -n 4 q-system/.q-system/tests/test_cap_states.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []

After:
- allowed_files: ['q-system/.q-system/scripts/cap-ladder.py', 'q-system/.q-system/scripts/review-rounds.py', 'q-system/.q-system/scripts/review_dispute.py', 'q-system/.q-system/scripts/fable-escalate.py', 'q-system/.q-system/scripts/pr-review-agent.sh', 'q-system/.q-system/scripts/linear-worker.sh', 'q-system/.q-system/terminal-states.json', 'kipi-dispatch.sh', 'q-system/.q-system/scripts/converge.sh', 'q-system/.q-system/scripts/review-redrive.py', 'q-system/.q-system/cap-states.json', 'q-system/.q-system/scripts/cap_states.py', 'q-system/.q-system/scripts/test/test-worker-wip-liveness.sh', 'q-system/.q-system/scripts/test/test-worker-next-actor.sh', 'q-system/.q-system/scripts/test/test-review-chain.sh', 'q-system/.q-system/scripts/test/fixtures/worker-next-actor/cases.json', 'q-system/.q-system/scripts/lessons-daily.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refused.sh', 'q-system/.q-system/scripts/test/test-review-redrive.sh', 'q-system/.q-system/scripts/pr-owner.py', 'q-system/.q-system/scripts/review-tier.py', 'q-system/.q-system/scripts/review-risk-lib.sh', 'q-system/.q-system/scripts/ci-redrive.py', 'q-system/.q-system/scripts/test/test_cap_ladder_closed_ticket_pr.py', 'q-system/.q-system/scripts/test/test_cap_ladder_killed_step.py', 'q-system/.q-system/scripts/test/test_cap_ladder_retry_stamp.py', 'q-system/.q-system/scripts/test/test_cap_ladder_same_head_carry.py', 'q-system/.q-system/scripts/test/test-pr-owner.py', 'q-system/.q-system/tests/test_cap_states.py', 'q-system/.q-system/scripts/test/test-converge.sh', 'q-system/.q-system/scripts/test/test-dispatch-branch-refusal-exit.sh', 'q-system/.q-system/scripts/test/test-review-reopen-refusal.sh', 'q-system/.q-system/ticket-producers.json', 'q-system/.q-system/scripts/test/test_cap_ladder.py', 'q-system/.q-system/scripts/test/test_cap_ladder_review_caps.py', 'q-system/.q-system/scripts/test/test_cap_ladder_no_same_head.py', 'q-system/.q-system/scripts/test/test_cap_ladder_cap_rate.py', 'q-system/.q-system/scripts/test/test_cap_ladder_dry_run.py', 'q-system/.q-system/scripts/test/test_cap_ladder_hold_exits.py', 'q-system/.q-system/scripts/test/test-review-round-cap.sh', 'q-system/.q-system/scripts/test/test-dor-files-line.py', 'q-system/.q-system/scripts/test/test-worker-dispute.sh', 'q-system/.q-system/tests/test_fable_escalation.py', 'q-system/.q-system/tests/test_exec_ticket_gate.py', 'q-system/.q-system/tests/test_cap_keeps_the_work.py', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_cap_rate.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_cap_ladder_review_caps.py.json', 'q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test-worker-dispute.sh.json']
- required_checks: ['python3 -m pytest -q q-system/.q-system/tests/test_fable_escalation.py', 'python3 -m pytest -q -x -n 4 q-system/.q-system/tests/test_cap_states.py', 'python3 -m pytest -q q-system/.q-system/tests/test_cap_keeps_the_work.py']
- disallowed_files: []
