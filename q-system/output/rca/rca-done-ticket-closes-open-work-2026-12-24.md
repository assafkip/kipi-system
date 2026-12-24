# RCA: a Done ticket closed an open pull request whose work was not on main

**Date:** 2026-12-24
**Trigger:** PR 1688 was closed at 10:15 AM PT with unmerged work
**Surface-fix commit:** this PR (ASK-4947), `pr_open_work.py` asked by three closers
**Structural-fix commit:** pending, PR 1663 (ASK-3866), which puts the ticket back to In Progress

## What happened

- Two PRs named one ticket. The first one merged, and Linear set the ticket to Done.
- The lane working on 1688 had a mark. The old mark ended one minute before the next one began.
- A release pass of `linear-worker.sh` ran in that minute. It saw a Done ticket and nobody on it, and closed the PR.
- The branch was kept, so no work was lost. The PR was opened again by hand.

## Surface symptom

A comment on the PR: "Closed by the fleet worker (ASK-3866): its ticket is closed."

## Surface root cause

The mark had a gap of one minute.

## Structural root cause

type: implicit-contract

The release pass asked two questions: is the ticket closed, and is somebody on it now. Neither one says whether the work is on main. Linear sets Done when ANY PR of the ticket merges, so Done is true for the first PR and says nothing about the second. The mark was the only thing that held the PR, and a mark is a clock.

## Every place that closes a pull request

Found with a search of main for `pr close`, `"pr", "close"`, `closePullRequest` and `state=closed`, outside the tests.

| Place | Closes when | Asked about unmerged work before | Now |
|---|---|---|---|
| `linear-worker.sh`, release pass | the ticket is Done or canceled | no | asks the module |
| `pr-owner.py`, `close-comment` | red or in conflict, 48 hours old, no open ticket | no | asks the module |
| `stall-sweep.py`, `close_pr` | no movement for 72 hours after its line | no | asks the module when the ticket is Done |
| `cap-ladder.py`, `closed_ticket_pr` | at the review cap, ticket closed | its own compare, and it closes unmerged work after three rungs | not changed here |

`pr-owner.py` has two more closes, and they stay as they are. One needs an open ticket, which gets the note to go on from the branch. The other has its own proof that main holds every lesson. `gates-red-filer.py` closes issues, not PRs.

Chief has no closer of its own. The consulting repo holds synced copies of the four files, and gets this fix with the sync.

## Why the earlier fixes did not end it

- PR 1357 and PR 1358 kept a PR that is approved at its head. 5e7e95a22 kept one that is approved and in conflict. b3ea93ca8 stopped the closes for a count.
- Each one named one more PR that must live. None asked what the PR still holds.
- The whole fix was already written, in PR 1663 (ASK-3866). It is not live: it waits for PR 1508, and its last two commits were not pushed.

## Fixes shipped

- `pr_open_work.py` is taken from PR 1663's branch without a change. It merges the PR into its base with `git merge-tree` and compares the result. When it cannot tell, the answer is "holds work".
- Three closers ask it. The change in each closer is a few lines, so PR 1508 merges beside it without a conflict.

## Verification

- `test-worker-wip-liveness.sh`, case L19: the shape of 1688, with real commits and the real mark writer. Marked, the PR is in work. In the gap it stays open and the log says why.
- The same case with the check cut out closes the PR. That is the old code's answer.
- L19b: a canceled ticket's PR still closes.

## Contributing factors

- A Done ticket's PR that is red now stays open and nothing repairs it, until PR 1663 puts the ticket back to In Progress.

## Action items

- [ ] `cap-ladder.py` asks the same module. Owner: sana, on ASK-4947, after PR 1508 is on main.
- [ ] The Done ticket goes back to In Progress. Owner: PR 1663 (ASK-3866), after PR 1508 is on main.
- [ ] The second reader's own carry counts the floor's red status (`approval_carry_live` in `pr-verdict-lib.sh`), so a start by hand on a clean close costs a full read. Owner: sana, on ASK-4947, after PR 1686 is merged.

## Lessons

- A mark says who works on something. It never says whether the work is finished, so no close may rest on a mark.
