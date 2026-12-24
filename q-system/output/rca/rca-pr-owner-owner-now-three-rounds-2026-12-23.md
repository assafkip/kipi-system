# RCA: three review rounds on PR #1535, each found pr-owner.py reading another record's flag as more than it says

**Date:** 2026-12-23
**Trigger:** the 3-round review cap on kipi-system PR #1535 (ASK-3962). Round 3 was REQUEST CHANGES at head f349719c.
**Surface-fix commit:** the commit that adds this file.
**Structural-fix commit:** the same commit
Problem-class: C05
Whole fix: `alert_filed(pr, state, tag)` is the one reader that answers "is this alert filed at this head". The tag is a required argument. held_alert(), the sync-red result and the exit code all ask it, and the no-owner branch asks held_alert().

## What happened

PR #1535 makes `pr-owner.py` treat a PR as owned only when something is live on it now. A PR with nobody gets one alert and its own exit code. Three review rounds each found a PR that nobody moves and that the run reported as handled. The PR is not merged, so the live job still uses the 48 hour age rule.

## Surface symptom

| Round | Reviewed head | Finding |
|---|---|---|
| 1 | 02b64e8e | A capped PR with a closed ticket is given back to a ladder that is finished with it. The alert for an outside repo names a remedy that branch never reads. |
| 2 (second seat) | b61375e5 | Exit 2 for "no owner" keeps the watchdog red. `handled` is read as "the ladder is done", and it is a 20 hour memory. |
| 3 | f349719c | Any alert at this head counts as the no-owner alert, so none is filed, the run exits 4, and the watchdog says nothing. |

Round 3, reproduced in memory on f349719c:

```
another alert at this head: (False, 'its alert ASK-1 is filed at this head already', 'no-owner') filed calls [] counts as filed ASK-1
no alert at this head     : (False, 'alert filed', 'no-owner') filed calls ['no-owner']
```

## Surface root cause

`alert_filed()` returns the first ticket in `held[PR]["filed"]`, whatever write it was filed for. That map holds one entry per failed write, so a crashed review's alert answers for "no owner".

## Structural root cause

### Root cause #1

(type: implicit-contract)

The new rule reads four records other code writes: the lane marker, the ladder's state, the alert map, and the exit code. For the lane it asks the owning code. For the ladder's state and the alert map it read a field by hand and gave it a wider meaning: `handled` became "done", `filed` became "this alert is filed". The code that owns the alert map, `held_alert()`, already keys by write, and already says "filed for this write at this head already". The shortcut was a second reader without that key.

### Root cause #2

(type: missing-test)

The shortcut was in the first commit. It was low cost while every PR with no owner made the run exit 2, because the watchdog stayed red. The round 2 fix turned that exit into a declared answer, so the same line now decides whether anyone hears about the PR. The round 2 change was tested for its own new branches. Nothing re-tested the lines that feed the newly quiet path. The suite covered "no alert filed" and "the no-owner alert filed", and never "a different alert filed at this head".

## Verification

Run on 2026-12-23 in the worktree, with the new rows and before the fix, then with the fix:

- Before: ran `test-pr-owner-contract.py`, got 3 failed checks. The crash row filed no no-owner alert in 49 hours (got 0, want 1). Both new P64 rows failed: no alert at hour 1, and none two runs later, while the run exited 4.
- After: ran the same file, got `64 promises, 197 assertions`, `PASS`.
- The live record held 13 PRs when this was read. 7 of them had only a `review/review` alert, and each would have silenced a no-owner alert at that head.

Why the P12 row now expects one more alert. The crash alert says which write failed and asks for its cause. At hour 1 and hour 47 the PR is printed as NOBODY, with "one alert for this head; linear-alert-triage.py takes it" as its next step. No such alert existed, so the line was false. The new P64 row reads the alert's own words ("has no owner"), so a second crash alert cannot satisfy it.

The readers of the record, all in `pr-owner.py`:

| Reader | Key before | Now |
|---|---|---|
| `held_alert()` | action and write | `alert_filed()` with its tag |
| `act()`, sync-red | `sync-red/sync-red` | `alert_filed()` with that tag |
| `act()`, no-owner | none, the first ticket | asks `held_alert()` |
| `_run()`, the exit code | none, the first ticket | `alert_filed()` with `no-owner/no-owner` |

No other file in the repo reads this record.

## Contributing factors

- The first reviewer and the second seat read different things. Round 2's first seat approved the head the second seat refused.
- The second seat's review of the first commits came in round 2, so its two majors used up a round that could have been spent on round 1's delta.
- PR #1489, the first build of this rule, was also closed at its review cap. The rule touches four jobs, so each round has new ground to cover.

## Fixes shipped

- Round 3: the commit that adds this file. Rounds 1 and 2: b61375e54 and c54b743d9.

## Recurrence

- rca-pr-owner-round-4-2026-11-09.md: action "Held alert keyed per PR, head, action and failed write" failed to hold because it changed the writer only. A new reader could still take the first entry, and no test stopped it.
- rca-pr-owner-three-rounds-2026-11-08.md: action "Every promise pr-owner.py makes has one assertion that drives the real code" held for each promise alone. It has no row for two alerts on one PR at one head.

## Action items

- [x] Make the tag a required argument, set the P12 row's last value to 1, add the P64 rows; owner: the Sana agent that continued ASK-3962; type: code + test
- [x] List every state whose exit depends on this record, and give each a row with a different alert already at the head. There are two: no-owner (exit 4) and sync-red (exit 0). The other quiet states never read the record; owner: the same agent; type: test
- [ ] Record the break and verify through issue_runner.py, then one delta review; owner: the same agent; type: process
- [ ] After the merge: kickstart com.kipi.pr-owner once and read an owner and a next step on every line; owner: the same agent; type: process

## Lessons

- A change that makes an exit quiet has to re-test every line that feeds that exit, not only the new branch.
- A record with a key has one reader function. Taking "the first entry" from a keyed map drops the key.
