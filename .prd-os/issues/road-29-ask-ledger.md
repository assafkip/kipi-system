---
id: road-29-ask-ledger
title: Every ask from the founder is written down the same turn, and a plan with an unplaced ask is not approved
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/ask_ledger.py
  - q-system/.q-system/tests/test_ask_ledger.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__tests__test_ask_ledger.py.json
  - .claude/settings.json
  - settings-template.json
  - plugins/prd-os/scripts/prd_runner.py
  - plugins/prd-os/scripts/prd_split.py
  - plugins/prd-os/tests/test_prd_runner.py
  - plugins/prd-os/tests/test_prd_split_from_linear.py
  - plugins/prd-os/.claude-plugin/plugin.json
  - plugins/prd-os/commands/prd-review.md
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/tests/test_ask_ledger.py
  - python3 -m pytest -q plugins/prd-os/tests/test_prd_runner.py
  - python3 -m pytest -q plugins/prd-os/tests/test_prd_split_from_linear.py
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-29-ask-ledger.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/tests/test_ask_ledger.py"
gate_lifecycle: regression
depends_on: [road-03-prdos-takes-tickets, road-27-session-lanes]
deliverables_count: 7
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-5 at=2026-12-23T11:58:48Z -->

# Every ask from the founder is written down the same turn, and a plan with an unplaced ask is not approved

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: every ask in the founder's messages of 2026-12-22 is a row in the ledger, and a plan with one unplaced ask is refused at approval in 1 of 1 replay. Then 0 unplaced asks are older than one day.

Founder, voice, 2026-12-22 5:57 PM Pacific, verbatim: "Is there a full plan for this? Because I keep adding things to your plan. I just need to make sure that there is a complete plan that is reviewed and actually has all the points that were brought up." And at 5:58 PM: "I wonder how many other points that I asked to add to plans never went in."

### What happened

This PRD was approved at 160 placed items. In the next hour he added nine things. All of them lived in one log file that no script reads. Nothing counts how many earlier asks were lost the same way.

### What changes

- `ask_ledger.py` is new. `founder_asks.py` on main is another thing: it lists what the fleet asks him. As a `UserPromptSubmit` hook it writes one row for each message from him that asks for something: the time, his words, the session and `unplaced`. Voice lines come in as messages, so they count. Text from another agent is not his and is skipped.
- It matches words, so it takes too much rather than too little. `ask_ledger.py drop <id> "<why>"` clears a row that asks for nothing. `ask_ledger.py place <id> <spec, rule or PR>` places one, and it refuses a target that does not exist.
- The ledger is `~/.local/state/kipi/ask-ledger.jsonl`. It never goes in a repository, because his words can name a client.
- `prd_runner.py advance approved` refuses while the ledger has an unplaced ask that names this PRD or came in while it was open. It prints them. With no ledger it says NOT CHECKED and goes on, so other instances still work.
- `prd_runner.py` has no way to amend an approved PRD. It gets one, `amend --reason`: it records the reason, the old and new text hash and the time in the PRD's own history, then opens the review again. `prd_split.py` gets `--amend`, which rewrites only the specs whose manifest entry changed and refuses one that is in progress or closed. This amendment had to be done by hand.

The lead runs a read-only audit of the older sessions. Its output is `q-system/output/rca/founder-asks-vs-plans-2026-12-22.md`. The asks it finds that landed nowhere are the first rows to import.

One mutant for each decision point, and each must turn a named test red: (1) a voice line is skipped; (2) an agent's message is taken as his; (3) approval passes with an unplaced ask; (4) a place with a target that does not exist is taken; (5) the split rewrites a spec in progress; (6) an amendment keeps the old review as valid.

The first required check is a new test file. Commit it red before the code.

RUN step (the deployed path, output kept): `python3 ~/.local/state/kipi/dispatch/kipi-system/q-system/.q-system/scripts/ask_ledger.py status`. It prints asks taken, placed, dropped and unplaced, with the age of the oldest. Then send one message with an ask in a live session and run it again. The count goes up by one.

Linear ticket: ASK-3829. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] A hook writes one ledger row for each founder message that asks for something, voice lines too
- [ ] An ask leaves the ledger only as placed, with a target that exists, or as dropped with a reason
- [ ] Approval of a PRD is refused while an ask for it is unplaced, and the asks are printed
- [ ] `prd_runner.py amend` records a change to an approved PRD and opens its review again
- [ ] `prd_split.py --amend` rewrites only the changed specs and leaves one in progress alone
- [ ] The asks the audit finds with no home are imported
- [ ] `/prd-review` passes the PRD's path as the file list when it calls a seat without tools, because the door of road-08a refuses a review without one
