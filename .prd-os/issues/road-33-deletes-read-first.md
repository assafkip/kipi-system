---
id: road-33-deletes-read-first
title: A change that deletes gets its deletion review first, and auto merge is off until it approves
status: open
priority: p1
parent_prd: prd-one-road-2026-12-23
allowed_files:
  - q-system/.q-system/scripts/deletion_risk.py
  - q-system/.q-system/scripts/test/test_deletion_risk.py
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test__test_deletion_risk.py.json
  - q-system/.q-system/scripts/pr-verdict-lib.sh
  - q-system/.q-system/scripts/pr-owner.py
  - q-system/.q-system/scripts/test/test-pr-owner.py
  - q-system/.q-system/scripts/merge-bypass-gate.py
  - q-system/.q-system/scripts/test_merge_bypass_gate.py
  - q-system/.q-system/scripts/pr-review-agent.sh
  - q-system/.q-system/scripts/test/test-review-chain.sh
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test/test_deletion_risk.py
  - python3 q-system/.q-system/scripts/test/test-pr-owner.py
  - python3 -m pytest -q q-system/.q-system/scripts/test_merge_bypass_gate.py
  - bash q-system/.q-system/scripts/test/test-review-chain.sh
  - grep -qE '^DRY RUN exit 0 .+' .prd-os/issues/road-33-deletes-read-first.md
required_reviews: []
bypass_check: "python3 -m pytest -q q-system/.q-system/scripts/test/test_deletion_risk.py"
gate_lifecycle: regression
depends_on: [road-03-prdos-takes-tickets, road-08a-tools-fork, road-25-every-change-has-an-actor, road-35-builder-scratch]
deliverables_count: 5
---
<!-- generated-by: prd_split.py prd=prd-one-road-2026-12-23 finding=finding-34 at=2026-12-23T11:58:48Z -->

# A change that deletes gets its deletion review first, and auto merge is off until it approves

## Context

Parent PRD: `.prd-os/prds/prd-one-road-2026-12-23.md`

## Acceptance

Done when: 1503 and 1505 replay as needing a deletion review and are not armed, 0 changes that delete merge without that review on the merged head over 14 days, and at most 2 of 40 recorded ordinary changes are held.

### What happened

On 2026-12-22 the worktree reaper change (1505) was approved in two ordinary rounds, and auto merge was armed. The third round was the first one that tried to make it lose data. It found 1 blocker and 9 majors. Only a red test had kept the change off main. The janitor change (1503) had been approved by a seat with no tools, and the first read with tools found four ways to delete work that exists nowhere else. The rule from that day: a change that deletes gets its adversarial review first, and auto merge is not armed before it.

Two things in the code work against that today. `automerge_arm` in `pr-verdict-lib.sh` never asks what a change does. And `check_budget.py` gives a small change 0 adversarial reviews. Its own comment says there is no risk flag yet.

### Which change deletes

`deletion_risk.py` is new. It reads the diff and never asks a model. `deletion_risk.py --base <sha> --head <sha> [--repo <dir>]` prints JSON (`deletes`, and for each hit the file, the line and the rule) and exits 0 for no, 10 for yes, and 2 when it could not read the diff. 2 counts as yes.

- An added or changed line outside tests, fixtures and docs that calls a remove: `rm`, `rmdir`, `unlink`, `rmtree`, `os.remove`, `shutil.move` over an existing path, `find -delete`, `git worktree remove`, `git branch -D`, `git push --delete`, `git clean`, `git reset --hard`, `truncate`, `DELETE FROM`, `DROP TABLE`, an HTTP DELETE, or a delete mutation of Linear, Gmail or Notion.
- Any change to a file that already has such a line in a function the diff touches. Changing the test that guards a remove is as risky as changing the remove.
- Any change to a file in the `destructive_ops` class of `review-tier.py`.
- Not a hit: a remove of a path that the same function made with `mktemp`, `tempfile` or `TemporaryDirectory`, and a file deleted by the PR itself, because git keeps it.

### What it changes

- The deletion review is a flag of the reviewer, `pr-review-agent.sh --lens deletion`. The seat builds throwaway trees and data, runs the changed code on them and tries to lose something that exists nowhere else. The record says `lens: deletion`. Only a seat with tools may run it.
- `pr-review-agent.sh` asks `deletion_risk.py` first. On yes, with no approved deletion review on this head, it runs that lens first, before any ordinary round. A refusal ends the run there. An ordinary round does not start on code that loses data.
- `automerge_arm` asks too. Yes with no approved deletion record for this exact head means not armed, `AUTOMERGE_ARM_HELD=1`, the reason, and the next actor (`review-redrive.py`). A push after the approval needs a new one, for the new commits only.
- `pr-owner.py` merges by its own call, so it asks the same function. `merge-bypass-gate.py` refuses a `gh pr merge` typed in a session in the same case, with or without `--auto`.
- `merge-bypass-gate.py` lets `gh pr merge --disable-auto` through. It refused that on 2026-12-22, and the lane had to turn its PR into a draft. Taking the arm off is the safe direction.
- The PRD OS side, `check_budget.py`, is changed in `road-14-one-light`, because two issues never raise the same plugin's version in parallel. Until then the hold on the arm covers a small change too.

One mutant for each decision point, and each must turn a named test red: (1) an unreadable diff counts as no; (2) an edit of the check before a remove is missed; (3) a remove of a function's own temp folder is a hit; (4) `automerge_arm` arms without the record; (5) an approval of an older head counts; (6) `pr-owner.py` merges without it; (7) an ordinary round runs first; (8) `--disable-auto` is refused.

The first required check is a new test file. Commit it red before the code.

RUN step (the deployed path, output kept): from the pinned checkout, `deletion_risk.py` on the head of 1505 as it was on 2026-12-22 (c39e80ec6). It exits 10 and lists the removes. Then `pr-review-agent.sh` on the next open change that deletes. Its first record says `lens: deletion`, and `gh pr view` shows auto merge off until that record approves.

Linear ticket: ASK-3829. Size: large.

The status words are PLANNED, BUILT, RUN, VERIFIED. The spec closes at BUILT with its dry run, before the last push. The ticket stays open until the output of the RUN step is on it and the done number is met.

## Deliverables

<!-- Check each box when it ships; close refuses until checked count equals deliverables_count (locked at issue-start). -->
- [ ] One script says from the diff whether a change deletes, and an unreadable diff counts as yes
- [ ] A change that deletes gets a deletion review by a seat with tools before any ordinary round
- [ ] Auto merge is not armed, and no merge call goes through, without an approved deletion review on the exact head
- [ ] The size of a change does not matter: a one line change that deletes is held the same way
- [ ] Turning auto merge off is always allowed
