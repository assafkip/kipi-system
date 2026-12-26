---
id: ASK-4617-push-chief
title: Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts
status: closed
priority: p1
parent_prd: linear:ASK-4617
allowed_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_size_push_door.py.json
  - q-system/.q-system/scripts/size-push-door.py
  - q-system/.q-system/scripts/test_size_push_door.py
  - kipi
disallowed_files: []
required_checks:
  - python3 -m pytest -q q-system/.q-system/scripts/test_size_push_door.py
required_reviews: []
work_order: stated
new_files:
  - q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_size_push_door.py.json
  - q-system/.q-system/scripts/size-push-door.py
  - q-system/.q-system/scripts/test_size_push_door.py
run_step: "python3 q-system/.q-system/scripts/size-push-door.py install chief"
---
<!-- generated-by: prd_split.py prd=linear:ASK-4617 finding=linear-dor at=2026-12-26T20:53:51Z -->

# Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Context

Parent PRD: `https://linear.app/ask-consulting/issue/ASK-4617`

## Acceptance

A push that would make a pull request over 300 changed lines is refused on this machine, in every repo where the hook is installed, first in chief. 1. The hook is a git pre-push config hook: it runs beside the repo's own hooks, in every worktree and on every branch, and adds no file to the repo. The limit and the count are change-size.py's. 2. There is no way around for an old PR, a PR that was read, a worker branch or a written reason. A push that does not grow a branch that is already over the limit goes on, so that closing records, a merge of main and a cut get through; it says that no model reads the branch until it is cut. 3. A branch on another pushed branch is counted from there; when the bases disagree, GitHub is asked for the base of the open PR. 4. What cannot be counted goes on and says so; the door in the review counts it again. 5. size-push-door.py install REPO... sets the hook, says covered or NOT covered for each repo, and exits 1 when one is not covered or the hook's script is missing. 6. `kipi size-door REPO...` runs that install.

## Work order

Outcome: A push that would make a pull request over 300 changed lines is refused on this machine, in every repo where the hook is installed, first in chief. 1. The hook is a git pre-push config hook: it runs beside the repo's own hooks, in every worktree and on every branch, and adds no file to the repo. The limit and the count are change-size.py's. 2. There is no way around for an old PR, a PR that was read, a worker branch or a written reason. A push that does not grow a branch that is already over the limit goes on, so that closing records, a merge of main and a cut get through; it says that no model reads the branch until it is cut. 3. A branch on another pushed branch is counted from there; when the bases disagree, GitHub is asked for the base of the open PR. 4. What cannot be counted goes on and says so; the door in the review counts it again. 5. size-push-door.py install REPO... sets the hook, says covered or NOT covered for each repo, and exits 1 when one is not covered or the hook's script is missing. 6. `kipi size-door REPO...` runs that install.
Readers: git runs the hook at every push in a repo that has it
Writers: size-push-door.py install is the one writer of the hook.kipi-size-door keys in a repo's git config
Callers: `kipi size-door`; the lead runs it for chief once, after the merge; kipi-update.sh calls it for the other repos in part 2
Copies: 1767 counts before gh pr create and leaves a branch with an open PR alone; the review's door counts before a read. Both use the same counter
Deliberate break: Every push to a branch that is already on the remote is let through as one that does not grow it; the test of the old big PR has to go red.
Live check: python3 q-system/.q-system/scripts/size-push-door.py install chief

## Deliverables

<!-- Check each box when it ships. -->
- [ ] Small changes in every repo: a new PR over the line limit is refused before its first review, and big jobs land in parts

## Amendments

### 2026-12-26T21:22:14Z
Reason: Closed a second time on the same commit: the ledger check refused the first receipt, its command held a web address. The first load had two amendments: kipi came into the scope at 20:54Z, because the capability gate wants a call site, and at 20:58Z a loop without effect went out and the named break became one the tests catch.

Before:
- allowed_files: ['q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_size_push_door.py.json', 'q-system/.q-system/scripts/size-push-door.py', 'q-system/.q-system/scripts/test_size_push_door.py', 'kipi']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_size_push_door.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/size-push-door.py install chief

After:
- allowed_files: ['q-system/.q-system/capability/expected_tests/q-system__.q-system__scripts__test_size_push_door.py.json', 'q-system/.q-system/scripts/size-push-door.py', 'q-system/.q-system/scripts/test_size_push_door.py', 'kipi']
- required_checks: ['python3 -m pytest -q q-system/.q-system/scripts/test_size_push_door.py']
- disallowed_files: []
- run_step: python3 q-system/.q-system/scripts/size-push-door.py install chief
