# RCA: The cleanup job never sees the trees it is supposed to remove

**Date:** 2026-12-22
**Trigger:** founder, 2026-12-22: "Ensure that the work trees that are stale are continuously getting removed because that's what it's supposed to be doing." The lead found 22 linked worktrees under ~/projects that never appear in the reaper's log.
**Surface-fix commit:** none on purpose. A sixth glob is the patch RULE-2026-12-22-CORE stops.
**Structural-fix commit:** the janitor half is a569047bf (PR 1503), the reaper half is on branch sana/ask-7790-reaper-census (PR 1505), both ASK-7790
**Ticket:** ASK-7790

Problem-class: C15
Whole fix: cleanup takes its candidates from what git and the session registry record, never from name patterns. Every tree in `git worktree list` of every fleet repo gets a line in the log (removed, kept with an end, or pinned). The live number: trees git lists with no line in the reaper log, 71 on 2026-12-22, must be 0.

All times are Pacific.

## What happened

`com.kipi.worktree-reaper` runs every 2 hours and works. On its last run before this RCA it removed 4 trees and kept 25, each with a reason. It said nothing about the other trees, because it did not know they exist. It looks only where one of 23 glob patterns points.

The same shape sits in `disk_janitor.py`. Its `claude-session-scratch` rule takes only folders whose parent is named with a session UUID. Claude Code now names that parent with 12 digits. About 2,200 folders, 5.5 GB, were never considered.

## Surface symptom

A census on 2026-12-22 at 6:45 PM: `git worktree list` in every repo under ~/projects, compared with what the shipped globs match.

| Measure | Count |
|---|---|
| Linked trees git lists | 97 |
| of those, matched by a glob | 26 |
| of those, not matched, no line in any log | 71 |
| the 71: pinned machine checkouts | 46 |
| the 71: agent trees | 25 |
| Session scratch folders with a 12-digit parent | 2,204 (5.5 GB), 0 considered |

Agents cut trees as `kipi-road*`, `kipi-ask*`, `kipi-a7814`, `ks-*`, `wt-ask*` and `consulting-land7814`. No pattern has those shapes.

## Surface root cause

`candidates()` in `worktree-reaper.py` expands `roots` from `worktree-reaper.json` and keeps the folders with a `.git` file. A tree in any other place is not a candidate, so it has no verdict and no log line.

## Structural root cause

### Root cause #1: the list of trees is a guess about names, and git already holds the real list
type: code-defect

Any agent can cut a tree anywhere and call it anything. Git records each one in the repo at the moment it is cut. The reaper keeps a second, hand-written list of name patterns, and that list is right only until the next agent picks a new name.

### Root cause #2: nothing compares what was seen with what exists
type: missing-test

The log lists kept trees and removed trees. It has no number for "git lists this one and I did not look". So a person found the gap each time, by hand.

### Root cause #3: the globs also carried the safety, silently
type: code-defect

The pinned checkouts that launchd jobs run from sit at origin/main. The reaper removes a tree that is "already on origin/main". Only the absence of a glob kept those checkouts alive. That made a wide list look dangerous, so each fix added the narrowest pattern that covered that day's trees.

## Is the whole fix already built?

No. Searched origin/main for `worktree list` in `*.py`, `*.sh` and `kipi`. It is used in `converge.sh`, `pr-review-agent.sh`, `verify.sh` and `persona-reorg.py`, each for one repo and one purpose. `worktree-reaper.py` and `disk_janitor.py` have no hit. Control term: `worktree-reaper.py` does hit in `converge.sh`, so the search works. The 2026-12-21 fix ran this census by hand and turned the answer into nine more globs. The method was right, and the result was frozen into names.

## Verification

This is the diagnosis, measured before the fix.

- Ran the census script against the shipped config, got: listed 97, unseen 71, pinned 46, agent trees 25.
- Ran the id derivation on this session: the first 8 bytes of sha256(session UUID), big endian, mod 10^12, gave 356927675798, which is this session's scratch folder. The other hash and slice combinations tried did not match.
- Ran it on every session id on this Mac (14,557 from transcripts and 2,423 from temp folders): 1,852 of the 2,204 short folders map to a known session. The space is 10^12, so chance does not explain that. The other 352 map to no session id found on this Mac.
- Ran `git log` on the config: `roots` was extended on 11-12, 12-04 (twice), 12-19 and 12-21.

## Contributing factors

- Each fix was measured against the trees found that day, so each passed its own test.
- The list of machine checkouts exists only as a comment and a test list. The reaper itself does not know which trees are pinned.
- `reaper-orphans` in the janitor has its own fixed list of parents. An archived orphan anywhere else would be reported as "the janitor deletes it", and the janitor would never look there.

## Recurrence

- `rca-worktree-reaper-silent-noop-2026-12-21.md`: its actions made a run that does nothing go red. They judge the trees the run saw, so a tree it never saw still counted as nothing wrong.
- `rca-janitor-pr841-review-capped-on-chmod-2026-11-18.md`: about how the janitor deletes, not what it considers. It did not reach this cause.

## Fixes shipped

The PR for ASK-7790 carries all of these:

- Candidates from `git worktree list` of every repo under ~/projects, plus folders git has lost. The `roots` key is gone, and a test refuses its return.
- An explicit `pinned` list, plus any tree a launchd plist names. Each pinned tree gets a line.
- A repo that cannot be read is counted and printed, never silent.
- A tree cut in the last 6 hours with no commit yet is kept, because the job now sees lanes at the moment they start.
- The janitor reads the 12-digit folder name back to a session, and takes orphans from the archive record, not from a list of parents.
- A session's scratch folder that holds a worktree of an outside repo, or a clone with work no remote has, stays. One of each was there on 2026-12-22, among 3,654 test fixture repos.
- `/private/tmp` is one place with two rules. At 7:22 PM Pacific the same day it held 5.8 GB of idle folders named after tickets and 0.8 GB of pytest runs, and no rule looked there. A ticket number in the name shows a fleet lane made the folder. A document whose exact bytes are in no repo keeps its folder: 4,035 documents were there and one was the only copy. Any other name stays.
- A finished lane can release its folder inside a live session's scratchpad with a `.scratch-released` file.

## Action items

- [x] Replace `roots` with the git census in `worktree-reaper.py`, with one mutant per decision. Owner: Sana, ASK-7790.
- [x] Save what `git status` does not show before a tree goes. Owner: Sana, ASK-7790.
- [x] Give `disk_janitor.py` the 12-digit session id and the orphan record as its source. Owner: Sana, ASK-7790, PR 1503.
- [ ] After merge, compare `git worktree list` with the reaper log and report the number with no line. Target 0. Owner: Sana, ASK-7790.

## What the review of the first version found

The first version was reviewed with tools on 2026-12-22 (PR 1503). The review found four ways the janitor half could delete work, so the two halves were split. Checking the reaper for the same four faults found that it had two of them:

- **Files git ignores.** The first full dry run planned to remove kipi-road-prd. That tree held the only copy of its PRD's review findings, 16 KB in `.prd-os/findings/`, a folder git ignores. `git status` said nothing about it and the bundle did not hold it.
- **A linked tree inside another.** When the inner tree sits in an ignored folder, the outer tree reads as clean, and removing it takes both.

A wider list of trees raises the cost of each gap in the removal check. The census and the check have to grow together.

## What came after

Three review rounds did not end this fix. Why, and the shape that replaced the list of unsafe folders: `q-system/output/rca/rca-janitor-lists-what-is-unsafe-2026-12-22.md`.

## Lessons

- When a system already records a fact, read the record. A second list of guesses drifts from it on the first new name.
- A cleanup job must report what it did not look at. "Kept 25" reads as complete when 71 were never seen.
- If leaving something out of a list is what protects it, write the protection down. Otherwise nobody dares to fix the list.
