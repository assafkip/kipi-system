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
disallowed_files: []
required_checks:
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py
  - python3 -m pytest -q plugins/kipi-dsse/scripts/test_scope_hook_fails_closed.py
  - python3 -m pytest -q gates/opencode-bridge/test_install_bridge.py
required_reviews: []
bypass_check: "python3 -m pytest -q plugins/kipi-dsse/scripts/test_prd_road.py"
gate_lifecycle: regression
depends_on: [road-03-prdos-takes-tickets, road-06-opencode-fence, road-09-hold-writer, road-11-work-order]
deliverables_count: 9
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-14 at=2026-12-23T07:07:34Z -->

# Four road commands run PRD OS for one ticket: open, verify, review, close

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 5 of 5 hand runs finish (small, medium, small from another repo, one alert, one already done), and 4 of 4 cheats are refused in each.

RUN step (the deployed path, output kept): A Sana agent runs each command from the pinned checkout on the five recorded tickets and saves what each printed. No fleet script calls them yet.

Linear ticket: ASK-3829. Size: large.

Built and proved by hand before any caller changes, so a fault here cannot stop the fleet.

`open --adopt <pr>` is for a change that was made outside the road. It takes the PR's head as the change, needs a stamped order for the ticket like any open, and records `adopted: true` with the PR number. verify then runs in full. `road-34-sessions-join` is its caller. One case in `test_prd_road.py`: an adopted change whose test stays green with the change undone is refused at verify.

The status words are PLANNED, BUILT, RUN, VERIFIED. The issue closes at VERIFIED only.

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
