# RCA: PR 1745 took three reads and was not merged

**Date:** 2026-12-24
**Trigger:** The second reader refused PR 1745 at 2e030ad42 after the first reader had approved it in its third read.
**Surface-fix commit:** pending, the commit that adds this file
**Structural-fix commit:** pending, the same commit
**Ticket:** ASK-7562

## What happened

Each read found one more way in which a new cleanup rule could delete something that was not leftover. Every finding was real and was reproduced.

## Surface symptom

- Read 1: a backup Codex had renamed a second ago counted as old; a failed `lsof` read as "nothing open"; some test addresses were missing.
- Read 2: the `-w` added for read 1 hid that `lsof` could not open a folder.
- Read 3, first reader: approved. Second reader: `ci@kipi.invalid`, the global git identity of this Mac, passed as a made-up test address.

## Surface root cause

The rule took every address of the reserved domains `.invalid` and `.test`. The Mac's own identity lies in one of them.

## Structural root cause

### Root cause #1: the evidence was counted and not questioned
type: missing-test

A check of the dry list printed every author with its count. `ci@kipi.invalid` stood third, with 86 repos. It was read as one more test address, because it looks like one. Nothing asked `git config --global user.email`.

### Root cause #2: a rule that deletes was given a class where a list was enough
type: implicit-contract

A wrong entry that is missing keeps a folder. A wrong entry that is present deletes work. The brief asked for whole domains although the exact list already held every address that the scan had found.

## Verification

- `python3 -m pytest -q -p no:cacheprovider q-system/.q-system/tests/test_disk_janitor_test_repos.py q-system/.q-system/tests/test_disk_janitor_test_addresses.py`: `60 passed` in 83.69 s.
- The hollow test that the second reader named goes red now when its commit is taken out: `1 failed, 56 deselected`.
- A full dry run on the real folders at 7:42 PM (exit 0) lists no folder of unknown shape with a real identity. 21 listed folders hold commits by `ci@kipi.invalid`; all have the known shape of the updater test (`inst`, `out`, `skel`), a rule that main already has.

## Contributing factors

- The first reader checked only the difference to its last read, so it did not look at the address rule again.
- The two readers have separate records, so the second one read the whole change for the first time after the third round.

## Recurrence

<!-- rca-recurrence-skip -->

## Fixes shipped

- Surface fix: `is_test_address` compares with the exact list only.
- Structural fix: a test holds that the Mac's global identity, and any new address of a reserved domain, is no test address.

## Action items

- [x] Exact addresses only, with the test. Owner: ASK-7562.
- [ ] One full read of PR 1745 by a fresh agent, both readers. Owner: ASK-7562.

## Lessons

- Before a rule deletes by author, compare its list with the identities this machine commits as.
- Give a deleting rule the smallest list that does the job.
