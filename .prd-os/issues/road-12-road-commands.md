---
id: road-12-road-commands
title: Four road commands run PRD OS for one ticket: open, verify, review, close
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - plugins/kipi-dsse/scripts/prd_road.py
  - plugins/kipi-dsse/scripts/test_prd_road.py
  - plugins/kipi-dsse/hooks/scope_hook.py
  - plugins/kipi-dsse/scripts/test_scope_hook_fails_closed.py
  - gates/opencode-bridge/claude-hook-bridge.ts
  - gates/opencode-bridge/test_install_bridge.py
  - plugins/kipi-dsse/.claude-plugin/plugin.json
  - plugins/kipi-dsse/scripts/issue_runner.py
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_scope_hook_fails_closed.py
  - python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-12-road-commands.md
required_reviews: []
bypass_check: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py"
gate_lifecycle: regression
depends_on: [road-03-prdos-takes-tickets, road-06-opencode-fence, road-09-hold-writer, road-11-work-order]
deliverables_count: 10
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-14 at=2026-12-23T11:58:48Z -->

> **REPLACED on 2026-12-28 by steps R1, R2 and K2 of the plan of 2026-12-27. Do not build this issue.**
> `prd_road.py open` and `verify` come from R1, `seal` and `tiny` from R2, `build` from K2. There is no `review` and no `close` command: `seal` takes in the review and closes the order.
> The status above still says open, because the merge check knows no word for replaced. The text below is history.
> See "Sixth amendment" in `.prd-os/prds/prd-one-road-2026-12-23.md`.

# Four road commands run PRD OS for one ticket: open, verify, review, close

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 5 of 5 hand runs finish (small, medium, small from another repo, one alert, one already done), and 4 of 4 cheats are refused in each.

RUN step (the deployed path, output kept): A Sana agent runs each command from the pinned checkout on the five recorded tickets and saves what each printed. No fleet script calls them yet.

### Close before the last push

`prd_road.py close` has two halves, and they never swap.

- **The spec, before the last push.** It needs the verified receipt, an issue review by a seat with tools on that commit, and the output of the dry run. It writes the ticked boxes and the receipt in one commit.
- **The ticket, after the merge.** It needs the output of the RUN step on the deployed copy. `road-15-close-gate-reports` judges it.

Today `issue_runner.py run-step` works only on a merged change in a deployed checkout, and close refuses a spec that declares `run_step` and has not run it. The merge gate refuses a merge while the spec is open. So a spec with that field cannot close before its own merge. `run-step` gets `--dry`: it runs the dry command in the worktree and seals the command, the exit code and the output as `dry_ran`. The live `ran` record is asked for by the ticket half.

- **Close asks every spec that has a RUN step, in the field or only in its text.** No open spec of this plan has the field on 2026-12-23: all 40 say it in the text, on a line that starts with `RUN step`. A gate on the field alone would let all 40 close with no dry run. So close reads both, and refuses when there is no `dry_ran` for the commit it seals.
- The dry command is in the field `dry_step`. A spec without it is refused, and the refusal prints the command that adds it: `issue_runner.py amend --dry-step "<command>" --reason "<why>"`. The lane runs that on its own spec, so nobody has to edit 40 specs first. A step with no dry form names its stand-in test there.
- A spec with no RUN step at all closes as before, and the output says so.
- `amend` after the dry run makes the record stale, and so does a new commit.

Cases in `test_prd_road.py`: text only and no dry record, refused; text only with a dry record, closed; the field and no dry record, refused; no RUN step, closed; a dry run that failed, refused; a record for an older commit, refused. One replay reads all specs of this plan: each open one is refused with no dry record, and each closed one with no `DRY RUN` line and no live record is printed by name. Until this lands, a line in `required_checks` of each spec looks for `DRY RUN exit 0`, and this issue takes over from it. Mutants: (1) only the field is read; (2) a failed dry run counts; (3) an older commit's record counts.

Linear ticket: ASK-3829. Size: large.

Built and proved by hand before any caller changes, so a fault here cannot stop the fleet.

`open --adopt <pr>` is for a change that was made outside the road. It takes the PR's head as the change, needs a stamped order for the ticket like any open, and records `adopted: true` with the PR number. verify then runs in full. `road-34-sessions-join` is its caller. One case in `test_prd_road.py`: an adopted change whose test stays green with the change undone is refused at verify.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] The live step names the place a person sees the result and reads it there. Seven fixes in one day were checked at a chat message or a checkout and never at the page itself
- [ ] open checks the order again, writes the test file read only, and runs split, load and approve
- [ ] verify undoes each changed code file in turn. The ticket's test must go red each time
- [ ] verify also runs the existing mutation tool on changed files. It reports only, and saves the branch rate next to main's rate
- [ ] A check that could not run is a third answer: repair once, then the ladder gets a tooling fault
- [ ] A run that leaves new folders behind is refused
- [ ] The receipts folder, issue_runner.py and the test file are refused to all three builders
- [ ] The four cheats: change a file outside the list, weaken the test, write a receipt by hand, mark it Done
- [ ] `open --adopt` takes in a change made outside the road, and verify checks it in full
- [ ] A spec closes at BUILT with a sealed dry run, before the last push, and the live run belongs to the ticket. Close asks every spec that has a RUN step, in a field or in its text
