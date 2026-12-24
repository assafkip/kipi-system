# RCA: The checkout follower's change was refused in three review rounds, each time by a different reader of its output

**Date:** 2026-12-24
**Trigger:** PR #1600 (ASK-7405) reached its cap of 3 review rounds with a major still open
**Surface-fix commit:** the commit after this file's first one, on the same branch
**Structural-fix commit:** the same commit

## What happened

PR #1600 lets every project checkout merge its GitHub branch, where `--ff-only` had stopped for good.
The merge code held up in all three rounds. Each refusal named another program that reads what the
follower leaves behind, and that program was wrong for the new output. Two rounds fixed the reader
the review had named. No round began with the list of all readers, so the next one was found by the
next review.

## Surface symptom

| Round | Reader the change had missed | What it would have done |
|---|---|---|
| 1 | `kipi-update.sh`, its refusal for project work in shared files | stop the sync of that project, or write over the file every day |
| 2 | `kipi-update.sh`, its copy with `--delete` | delete a project's merged file that kipi-system once retired |
| 3 | `problem-classes.json`, class C09 | count the planned wait as the problem being back, on every tick |

Round 3, run again on 2026-12-24 against the pattern the PR shipped (True means "the problem printed"):

```
True  unlanded 1, ok 16
True  ok 16, rewritten 1
True  conflict 1, ok 16
False no-upstream 1, ok 16
```

## Surface root cause

C09 in `q-system/.q-system/problem-classes.json` lists the healthy words of the follower's `tick:`
line and treats every other word as the problem. The PR added the word `unlanded` for a wait that is
planned, and did not add it to that list.

type: code-defect

## Structural root cause

The follower's output has readers in other files, and the change was specified without them. The work
order of ASK-7405 says so itself: "built from the diff, readers/writers/callers/copies not stated".
Its allowed files were the follower, its config and their tests. A review then found one reader per
round, because a review looks for the worst fault and not for a complete list.

type: implicit-contract

The follower has three outputs, and only the first two are visible in a search for its name:

1. The `tick:` line and the log.
2. The state files in `~/.local/state/kipi/checkout-follow/`.
3. The checkout itself: which commits and files a project holds after a move. Its readers never name
   the follower, so a search for the name misses them. Rounds 1 and 2 were both of this kind.

type: process

## The readers

Searched on 2026-12-24: kipi-system, consulting and chief on origin/main, `~/Library/LaunchAgents`,
`~/.claude`, `~/.config/kipi`. "Right" means right for PR #1600.

| Reader | What it reads | Answer |
|---|---|---|
| `problem-classes.json` C09, through `problem_classes.py` | the words of the `tick:` line | WRONG: `unlanded` is missing. Fixed here |
| `q-system/hooks/git-health-check.sh`, at every session start | local and origin commits of the checkout | WRONG: on a diverged checkout it says "Run 'git merge origin/main'", which is the merge the follower holds back. Fixed here |
| `kipi-update.sh`, refusal and copy with `--delete` | the files a project holds | right since rounds 1 and 2: the default row waits in `unlanded`, and a file comes back once |
| `kipi-update.sh`, run marker | the marker both programs hold | right: `put_back` claims it like the merge does |
| `ticket-producers.json` | the text of a page: dirty, dirty-overlap, staged | right: the new words come from the default row, which never pages; the added "Next:" text comes after the matched part |
| `instance-mirror-push.py` | local commits on no remote | right: a merge only adds commits, so the mirror moves forward |
| `fleet-health-daily.py` | consulting's run checkout; commits on no remote, one finding per repo | right: that row is unchanged, and one more commit is no new finding |
| `fleet-replica-divergence.py` | shared files that differ from kipi-system | right: a project's merged work is reported as ahead, which is true |
| consulting `checkout-drift-run.sh` | how far consulting's checkout is behind | right: that row already merged |
| `skeleton_bytes.py` | nothing; the follower calls it | right: changed in this PR with its test |
| `pr-restack.py` | nothing; it shares the ledger merge flags | right: untouched |
| `plugin-follow.py` | nothing; it starts after each tick | right: it reads plugin versions, not the result |
| `queue-throughput-watch.py`, `kipi-job-pinned.sh` | nothing; they name the follower in text | right: both speak of the pinned checkout, whose row is unchanged |
| `job-checkouts.json`, both plists | nothing; where the job runs | right |
| `validate-separation.py` | the config file's instance names | right: the default row names none |
| chief `test_live_close_gate.py` | a stored ticket title | right: the text is a fixture |
| other files in the state folder | `<name>.putback.json` is new there | right: the follower is the only program that reads the folder, and it opens files by name |

## Verification

Before the fix, on head 052fe297d:

```
$ python3 -c "<C09 pattern from problem-classes.json against a tick line>"
True unlanded 1, ok 16
```

- The finding is real: ran the shipped pattern on four tick lines and got the four answers above.
- The session-start hook is wrong: its line 33 on origin/main prints `Run 'git merge origin/main' to
  reconcile` for any checkout with commits on both sides.
- What the new follower will say on this Mac, measured with the PR's code on scratch clones of the three
  projects that read `diverged` today: two merge with no conflict. The third holds 3 unlanded files,
  so it waits, and behind that wait are 11 files that conflict. `rewritten` is false for all three.

After the fix, the real reader (`problem_classes.read_seen`) on a scratch log:

```
no-upstream 1, ok 15, unlanded 1   -> C09 printed 0 times
ok 16, rewritten 1                 -> C09 printed 1 times
conflict 1, ok 15, unlanded 1      -> C09 printed 1 times
```

- Ran `test_problem_classes.py`: 29 passed. With `unlanded` taken off the list again 1 failed, and with
  `rewritten` put on it 1 failed.
- Ran `test-git-health-check-no-pull.sh`: PASS. Against the hook of origin/main it failed.
- Not proved yet: the live log. That needs the merge, and it is an action below.

## Contributing factors

- C09 names the healthy words and treats any other word as a fault. That is the safe direction, and it
  means that each new word needs a decision in a second file. Nothing says so where the word is made.
- The words are plain strings inside `checkout-follow.py`, not one list.
- Each round answered its finding with a fix and a test for that reader only.

## Fixes shipped

- Surface fix: `unlanded` is on C09's list of healthy words, and the test holds it.
- Structural fix: the list of readers above, and the second stale reader it found, the session-start hook.
  The work order of ASK-7405 now points at this list.
- Round 4 approved, with one minor on the new hook text: on a branch other than main the follower brings no
  origin/main, so the promise was wrong there. The hook now says it on main only.
- Round 5 refused the work order, not the code. It was closed with an open box for something only the
  deployed job can do after the merge, while the merge gate asks for a closed order before it. The order
  now promises what the PR ships, and names the step after the merge apart, with a dry run on a copy.
- The issue review after round 5 found a fault in the repair itself: a merge that kept our bytes because they
  already held the project's change looked like a dropped change, and the next tick took kipi-system's newer
  line away. The put-back now asks git to merge the same two parents and skips a file git settles the same
  way. The two files lost in the live checkout were real conflicts, so they still come back.
- `rewritten` stays off the list, against the review's proposal. `unlanded` ends by itself when
  kipi-system's main has the files. `rewritten` ends only when somebody compares two histories, so the
  checkout is held, and a held checkout is what C09 counts. `conflict` stays off for the same reason.
- `off-branch` stays off too. No default checkout is in that state today, and the log holds no tick with
  it. In a checkout that jobs run from it is a real fault.

## Action items

- [x] Add `unlanded` to C09's healthy words, with both words in its test — owner: this PR — type: code
- [x] Session-start hook sends a diverged checkout to the follower's reason, with a test — owner: this PR — type: code
- [x] A comment at the `tick:` line names C09 as its reader, so a new word is decided there — owner: this PR — type: doc
- [x] Run the put-back on a copy of the checkout that lost files: 0 of 2 were the merged version before, 2 of 2 after, and a second run changed nothing — owner: this PR — type: process
- [ ] Read the same two files in the live checkout after the merge, and put the output on ASK-7405 — owner: Sana, the agent on PR #1600 — type: process
- [ ] Read C09 on the live log after the merge: `unlanded` must not count — owner: Sana, the agent on PR #1600 — type: process

## Lessons

- When a program's output changes, list its readers before the first line of code. The checkout it
  leaves behind is an output too.
- A second refusal by another reader is the signal to stop and write the list.
- A reader that treats every unknown word as a fault is right to do so. The new word is what needs a decision.
