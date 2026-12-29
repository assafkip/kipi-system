---
id: road-34-sessions-join
title: A change made in a session gets the same receipts as one made by the fleet
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/session_road_gate.py
  - q-system/.q-system/scripts/test/test_session_road_gate.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_session_road_gate.py.json
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - .claude/settings.json
  - settings-template.json
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_session_road_gate.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-34-sessions-join.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test/test_session_road_gate.py"
gate_lifecycle: regression
depends_on: [road-13-worker-joins, road-27-session-lanes, road-29-ask-ledger, road-33-deletes-read-first]
deliverables_count: 4
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-30 at=2026-12-23T11:58:48Z -->

> **REPLACED on 2026-12-28 by steps C1, C3 and C4 of the plan of 2026-12-27. Do not build this issue.**
> The check on GitHub holds a session's PR with no closed order. C3 takes in a PR that came another way. The local hook `session_road_gate.py` is not built.
> The status above still says open, because the merge check knows no word for replaced. The text below is history.
> See "Sixth amendment" in `.prd-os/prds/prd-one-road-2026-12-23.md`.

# A change made in a session gets the same receipts as one made by the fleet

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 10 session changes in a row have an opened, a verified and a reviewed receipt, and 0 open session changes are older than 2 hours without a next actor.

### What was missing

The road was built for the fleet worker. `road-13-worker-joins` makes the worker call open and verify. `road-27-session-lanes` only decides whether a session may start a lane. Nothing makes a session's change call the road. After `road-14-one-light` the light needs three receipts, so every change made in a session would wait for ever. Most changes of 2026-12-22 were made in sessions.

### What changes

- `session_road_gate.py` is new, a hook before a Bash call. It acts on `gh pr create` and `gh pr ready` in a registered repository, and passes everything else at once. It takes the ticket from the branch name, then from the title. It asks `prd_road.py` for the opened and verified receipts of that ticket at the current head.
- With both, it passes. With one missing it refuses and prints the exact command to run: `prd_road.py open <ticket>` or `prd_road.py verify <ticket>`. With no ticket it refuses and says to put the id in the title. A draft passes, because a draft cannot merge.
- A change with only text files needs no verify receipt. It asks the fork of `road-08a-tools-fork`.
- `fleet-run.sh` and the worker set `KIPI_FLEET_RUN=1`. The hook passes for them, because they call the commands themselves.
- The hook cannot see a PR opened in the browser, from another tool or before this landed. So `pr-owner.py`, which already looks at every open PR each hour, takes those in. For a PR with no receipts it runs `prd_road.py open --adopt <pr>` in a worktree of its own, then verify, then the reviewer. When open refuses, because the ticket has no order, the writer of `road-11-work-order` is started and the PR gets one comment that names it. That is the repair, and it needs nobody.
- `open --adopt` is an argument of the road command. `road-12-road-commands` builds it: it takes the change as it is, records that it was adopted, and skips nothing that verify checks.
- If `prd_road.py` is not there or crashes, the hook passes and logs NOT CHECKED. The light still refuses, and `pr-owner.py` picks the PR up.

One mutant for each decision point, and each must turn a named test red: (1) a receipt for an older head counts; (2) a PR with no ticket passes; (3) a draft is refused; (4) a crash of the road command refuses every PR; (5) `pr-owner.py` skips a PR with no receipts; (6) an adopted change skips verify; (7) the fleet's own call is refused.

The first required check is a new test file. Commit it red before the code. The settings change goes in through the apply script, never by hand.

RUN step (the deployed path, output kept): in a session, run `gh pr create` on a branch with no receipts and keep the refusal. Run the two commands it prints, then again. Then `launchctl kickstart gui/501/com.kipi.pr-owner` with one PR opened in the browser, and read its log: adopted, verified, sent to review.

Linear ticket: ASK-3829. Size: medium.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A session cannot open a change that is ready to merge without the opened and verified receipts, and the refusal prints the command
- [ ] A change that came in another way is adopted by pr-owner.py within the hour, or its missing order is started
- [ ] An adopted change passes the same verify as any other
- [ ] A crash in the hook never blocks a session, and the light still refuses
