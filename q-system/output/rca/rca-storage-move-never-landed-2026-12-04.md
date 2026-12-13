# RCA: the approved Mac storage move was marked Done, and four days later the disk was under the 5 GB floor again

**Date:** 2026-12-04
**Trigger:** founder observation 2026-12-04, verbatim: "you did this before, this was a completed job that apparently ended up not happening". Free space measured 4.7 GiB at 14:15 PST (`df -h /System/Volumes/Data`), under the resource-gate floor of 5 GB.
**Surface-fix commit:** 4a87975a (PR #990, the PR #975 majors fixed, merged 2026-12-04)
**Structural-fix commit:** pending (ASK-6174, sweep by finished work on a schedule)

## What happened

The founder approved a storage-move plan on 2026-12-01 (`q-system/output/plans/mac-storage-move-2026-12-01.md`). One manual pass ran that day. ASK-6171 went to Done on 2026-12-02 00:51 UTC. The code never reached main: PR #975 was opened later and closed unmerged by pr-owner on 2026-12-03 with 3 majors. Nothing ran again, the disk refilled, and reviewers and agents were refused by the resource gate.

## Surface symptom

- `df -h /System/Volumes/Data` on 2026-12-04 14:15 PST: `Avail 4.7Gi`, `Capacity 98%`.
- `gh pr view 975`: `"state":"CLOSED","mergedAt":null`.
- ASK-6171 stateHistory: `Done` from 2026-12-02T00:51:57Z to 2026-12-04T22:11:48Z, while its own description said the code "sit[s] uncommitted in the worktree".
- `~/.local/state/kipi/storage-move/` holds `wt-sweep.jsonl` (one run, 2026-12-01 16:54 to 17:19) and no `remove-2026-12-01.sh`, which the plan's item 3 names as its output.

## Surface root cause

The ticket's done-line measured the one-time run, not the disk. It read: "Done when both copies are verified for all three cases and the dry run of the removal script lists zero tracked files." Both were true on 2026-12-01, so the ticket closed. Then the founder ruled the three cases stay on disk ("actually I don't want to remove these cases, so it's fine"). That ruling cut item 1's reclaim to 0 GB, and the done-line did not change.

## Structural root cause

### Root cause #1: the reclaim was one manual run, with no producer that repeats it

type: process

The worktree sweep that did free space on 2026-12-01 (43 trees removed, about 3.6 GB by its own `kb` fields) was an ad-hoc script. No file in `~/.config/kipi`, the state dir or the repo writes `wt-sweep.jsonl`, so it cannot run again. Worktrees refill fast: on 2026-12-04, 35 clean kipi-system worktrees had piled up again (1.53 GB), and 13 dirty consulting worktrees older than 2 days held 5.5 GB. The durable fix was filed the same day as ASK-6174 ("Worktree sweep by finished work") and stayed in Backlog. A one-time cleanup of a class that refills daily is not a fix.

### Root cause #2: Linear Done is not tied to the code landing

type: implicit-contract

No gate checks that a ticket's attached PR is merged before the ticket reaches Done. ASK-6171 was set Done while its description said the code was uncommitted. PR #975 was attached afterwards and closed unmerged on 2026-12-03, and nothing reopened the ticket. A closed PR on a Done ticket has no consumer: pr-owner closes the PR, and no actor reads "Done ticket, PR closed unmerged" as a reason to act.

### Root cause #3: the founder's ruling removed the GB source, and the plan was not re-measured

type: process

The plan expected its GB from cases (item 1) and worktrees (item 2). The ruling on 2026-12-01 kept the cases, which was the founder's call to make. The plan was then annotated "SUPERSEDED" but not re-measured against the goal (free space well above the floor). Item 3's removal script was never generated, and item 4 ("stop the refill") stayed as prose.

### Root cause #4: df is a noisy instrument at this scale

type: environmental-trigger

Three `df` readings 20 s apart on 2026-12-04 gave 5.7, 7.4 and 8.8 GB free. A janitor run that deleted 1.37 GB reported "free 6.9 -> 5.9 GB". A single df reading cannot show a 1 to 3 GB effect. Any "done" measured by one reading is a coin flip.

## Verification

- PR #990: `/usr/bin/python3 q-system/.q-system/scripts/test_storage_move.py` gave `Ran 18 tests ... OK`. Seven mutants, one per new decision point, 7 of 7 killed (`~/.local/state/kipi/storage-move/mutants-ask6171.py`). On live state, `archive --case case-052-...` (dry) prints `already archived (state.json has it); refusing to rebuild`, rc 1.
- Space freed today without founder approval: 35 clean kipi-system worktrees removed with plain `git worktree remove` (1.53 GB by du, log `wt-remove-2026-12-04.jsonl`); disk_janitor `--apply` run 4113c2ba (1.37 GB, 3 finished review trees); `uv cache prune` on `~/.cache/kipi-luar/uv` ("Removed 112645 files (3.1GiB)").
- Salvage: 13 dirty consulting worktrees bundled to Storage and Drive, both copies hash-checked. Two bundles (pivot-g11, hd4-voice) were rebuilt from HEAD plus the bundle and matched the live tree file for file (11,241 and 11,222 files). A corrupted copy of the bundle failed the same check.

## Contributing factors

- The done-line named the run's artifacts, not free GB, so it could pass while the goal failed.
- pr-owner closed PR #975 with findings, and nothing routes a closed-unmerged PR back to the ticket's owner.
- The plan's 14-day staleness gate skipped 83 of the trees on 2026-12-01 ("touched in last 14 days", 15 GB). Agent worktrees go stale in 2 to 4 days, so a 14-day gate misses most of the class.
- Removal of dirty trees needs `--force`, which only the founder's shell may run, and no script was handed to him.

## Fixes shipped

- Surface fix: PR #990 (4a87975a). The 3 majors of PR #975 fixed, plus 8 minors, with tests and mutants.
- Surface fix: 6.0 GB reclaimed by du across three classes on 2026-12-04 (above). A founder script for 5.5 GB more: `~/.local/state/kipi/storage-move/remove-worktrees-2026-12-04.sh` (dry by default; checks bundle hashes and HEAD before each removal).
- Structural fix: pending. ASK-6174 (sweep by finished work, scheduled) is the class fix for root cause #1.

## Recurrence

<!-- rca-recurrence-skip -->

## Action items

- [ ] Build ASK-6174: a scheduled sweep that removes clean worktrees whose branch is merged or pushed with no open PR, and salvages dirty ones older than 3 days. — owner: sana — type: code
- [ ] Add a check that refuses Linear Done on a ticket whose attached PR is not merged, or files a spillover when an attached PR closes unmerged on a Done ticket. — owner: sana — type: gate
- [ ] Done-lines for disk work name a free-GB target measured as the median of 5 df samples, not the run's artifacts. — owner: sana — type: process
- [ ] Re-measure plan GB after any founder ruling that removes a GB source, in the same session as the ruling. — owner: sana — type: process

## Lessons

- A cleanup of a class that refills daily is only done when something repeats it.
- A Done ticket with an unmerged PR is a lost ticket: no actor reads it again.
- When a ruling removes the GB source, the plan's goal is still the goal. Re-measure, then find the next source.
- Take the median of several df samples; one reading swings by 3 GB on this Mac.
