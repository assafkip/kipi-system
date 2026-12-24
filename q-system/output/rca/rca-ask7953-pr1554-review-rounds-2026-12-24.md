# RCA: each review round of PR 1554 found one more partial fleet copy that looked complete

**Date:** 2026-12-24
**Trigger:** the third review round (head b89033a89) blocked the PR again, with the same class of finding as round 1
**Surface-fix commit:** c9e0a55f2 (the fifth reader of the list)
**Structural-fix commit:** 3ce5df5ee

## What happened

PR 1554 moves the nightly fleet copy to its own checkout, pinned to main. The change itself held in every round. What did not hold is the verdict of a run: three rounds each found another way for a run that skipped an instance to end as "propagated to fleet", or for a step to read the wrong fleet list. The last round also found that the text added to report a partial run put instance names into a permanent ticket.

## Surface symptom

All findings of all rounds, sorted by class. "Self" means the lane or this RCA found it, not a reviewer.

| Round | Finding | Class |
|---|---|---|
| 1, seat 1 | Shared registry unreadable: main's shorter list was copied to, the run said "propagated to fleet", exit 0 | A |
| 1, self | The job's tree cannot find its primary checkout: main's list, nothing said | A |
| 1, self | The sweep ledger row of a partial run read as a full green sweep | A |
| 1, self | Arming new jobs failed and only the log said so | A |
| 2, seat 1 | No finding | |
| 2, seat 2 | The one test file ran 329 s against a 60 s limit | D |
| 3, seat 1 | The exclude writer read the job tree's list, the fifth reader found one at a time | B |
| 3, seat 2 | The PARTIAL alert carried machine-local instance names into a ticket | C |
| 3, seat 2 | A registered path that does not exist is a SKIP, exit 0, no alert | A |
| RCA, self | The list feed can crash half-way (a row with no path): the rows after it are never visited, exit 0 | A |
| RCA, self | With the registry unreadable the lesson writer checks names against main's list, so a machine-local name would pass its privacy check into a public lesson | B and C |
| RCA, self | The failure reason copies any failing instance's name and error lines into the alert | C |

- **A, a partial copy reads as complete:** 6
- **B, a reader uses the wrong list:** 2
- **C, a name leaves the machine:** 3, one of them shared with B
- **D, the test does not fit its limit:** 1

Reproduced from round 3, on b89033a89: a valid registry with one missing path gave `run rc=0`, `Skipped: 1` and `quiet week: fleet updated from main, nothing new, not slacked`.

## Surface root cause

`kipi-update.sh` ends with `[ "$FAIL" -eq 0 ] && [ -z "${GATE_FAIL:-}" ] && exit 0 || exit 1`. `SKIP` is counted and printed, and the exit line never reads it. `lessons-daily.sh` turns that exit 0 into "propagated to fleet".

## Structural root cause

### Root cause #1: success is what is left when no known failure was noticed

type: implicit-contract

The verdict is built by exclusion. Every way of falling short needs its own flag (`FAIL`, `GATE_FAIL`, `REGISTRY_BAD`, `ARM_FAIL`), and whatever has no flag yet is a success. No line in the chain compares who is on the fleet list with who received the copy. So a review can always find one more missing flag, and each fix adds one flag and leaves the default as it was.

The one place that can decide it is the end of `kipi-update.sh`. It is the only code that holds both numbers: the instances on the list and the instances that received main or are declared as not managed. `lessons-daily.sh` should read that verdict and not form its own.

### Root cause #2: "the fleet list" has a default, and in a pinned tree the default is wrong

type: implicit-contract

Before the pin, a script's own checkout and the list with every row were the same place, so every reader fell back to the file beside it. The pin separates them. A reader that is not given `--registry` still works and silently reads the shorter list. The recording check from c9e0a55f2 closes this for the control case. It did not cover the unreadable-registry branch, where the short list is passed on purpose, also to the step that needs every name for its privacy check.

### Root cause #3: the alert is assembled from raw text, and nothing separates log text from ticket text

type: missing-test

A log line stays on the machine. An alert becomes a permanent ticket. Both were filled from the same variables, so every improvement to the log's wording was also a change to what leaves the machine. The tests asserted that the alert did name the skipped instance, which pinned the leak as the wanted result.

## Contributing factors

- Round 2 listed nine older places that end as a success after something was skipped, and left them because they predate the PR. The missing path was on that list. The next round reported it.
- The second seat posted its round-3 result after the next lane had started, so its two findings reached nobody at first.
- Round 2's review judged names in the alert acceptable, and round 3's judged them a blocker. No test stated which one holds.

## Verification

The class in production, read from the live log of the nightly job (not rerun):

| Run | Updated | Failed | Skipped | What the job said | Under the new rule |
|---|---|---|---|---|---|
| 2026-12-22 | 13 | 0 | 1, its path did not exist | "fleet updated from main", and the failure streak was reset | 13 of 14: exit 3, PARTIAL, streak untouched |
| 2026-12-24 | 12 | 1, refused because it is ahead of the skeleton | 0 | "propagate FAILED", exit 1 | the same: exit 1. A failure outranks a partial run |

The first row is the defect: one instance got nothing, and the run cleared the alarm. The same missing path was skipped on 12-20 and 12-21, when another instance's failure hid it. The last column is worked out from the logged counts. The new failure-reason code did run on the 12-24 log text: it gave the refusal's reason and no private name.

Before the fix, the feed's behaviour in isolation (a list whose second row crashes the reader). I ran it and got:

```text
rows=1 rc=0
```

After the fix, both reproducers of round 3 and the control are cases of the pinned-sync tests, on a scratch fleet:

```text
PASS: d unreadable shared registry: the private name is in the log and not in the alert
PASS: d: no lesson is written without the full list of names
PASS: g a listed folder is gone: the partial run is not a success
PASS: g a listed folder is gone: one alert, with the count and the log's path
PASS: a fleet list that breaks half-way ends the run PARTIAL
PASS: control: a planned skip alerts nobody
```

13 mutants, one per new decision, ran on a scratch clone and the tests caught all 13. Not verified: a run against the live fleet.

## Fixes shipped

- Surface fix: c9e0a55f2, `--registry` for the exclude writer, and a check that names any reader of the job tree's own list.
- Structural fix: 3ce5df5ee. The updater compares the list with who was reached, exit 3 is PARTIAL, and the alert is built from counts, the log's path and names that main's list already publishes.

The three skips of the updater:

| Skip | Decision | Why |
|---|---|---|
| Declared not managed | Planned, quiet, exit 0 | The registry says it receives nothing. A missing folder changes nothing for such a row |
| Registered path does not exist | Not planned, exit 3 | It should have received the copy |
| Dry-run model refused for disk space | Not planned, exit 3 | The dry run did not check that instance. Only a dry run gets here, and no job reads a dry run's exit code, so it alerts nobody |

Decision on the size of this PR: it is not split.

1. The pin makes a second fleet list normal, so the honest verdict and the pin belong together. Merged alone, the pin would hide exactly what this RCA lists.
2. The verdict is one comparison at the end of the updater plus one new exit code, not a rewrite.
3. The names fix changes text this PR added, and one reader it feeds.
4. A second PR would touch the same 60 lines and cost its own review rounds.
5. Left for later, on purpose: the ticket text of `fleet-health-daily.py`, a different job that this PR does not change.

## The next round: the history row was a second verdict (2026-12-24, 1:20 PM PT)

The review after this RCA found one more of the same class. A run that ended PARTIAL wrote a history
row that said nothing about it, so the next daily run read "fleet already current" and skipped.

- Surface cause: `record_sweep_history` ran before the outcome was decided, and its `population` is copied from the registry. That is who should have been reached, not who was.
- Structural cause: this RCA made the exit code the one verdict and did not list the run's other outputs. The history row is one, and a job acts on it.
- Fix: the outcome is decided once, before anything is written. The exit code and the row (`outcome`) carry the same value. `fleet_sweep_current.py` accepts only `outcome: 0`, so a row from before the field is refused too. The cost is one extra full sync.
- Readers of the row, from `git grep`: `fleet_sweep_current.py`, fixed here, and `fleet-health-daily.py`, which uses failed names and closes a ticket only on the instance's own section in the sync log.
- Lesson: one verdict means every output of the run carries it. List the outputs and who acts on each.

## Action items

- [x] The updater compares the fleet list with who received the copy and exits 3 when they differ, whatever the reason — owner: Sana — type: code
- [x] `lessons-daily.sh` maps exit 3 to PARTIAL: one alert, exit 1, streak untouched — owner: Sana — type: code
- [x] The alert carries counts and the log's path; an instance is named only if main's public list names it — owner: Sana — type: code
- [x] With an unreadable registry nothing is distilled, because the privacy check lacks names — owner: Sana — type: code
- [x] Both reproducers of round 3 are tests, with a quiet control that holds only a planned skip — owner: Sana — type: test

- [ ] `fleet-health-daily.py` puts the names of failing instances, private ones too, into its own tickets. Not this PR's job or file — owner: Sana — type: code

## Lessons

- A verdict needs a positive proof. Compare who should have received it with who did, and treat every difference as partial. A list of known failures is never finished.
- After the second finding of one class, look for the line that owns the default, not for the next missing flag.
- Text for a ticket is a separate output from text for the log. Decide per value what may leave the machine, and test for its absence.
