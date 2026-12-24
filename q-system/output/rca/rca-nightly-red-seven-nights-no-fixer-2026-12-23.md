# RCA: the nightly run was red 7 nights in a row and nothing fixed it

**Date:** 2026-12-23
**Trigger:** ASK-7719 was about to run fewer tests per change and measured the net under it: 7 red nights of 7
**Surface-fix commit:** pending
**Structural-fix commit:** pending
Problem-class: C10
Whole fix: A red nightly check becomes one ticket that `linear-worker.sh` can pick at once: Urgent, with a Definition of Ready, and the worker named as its consumer. Every check runs every night, so no red hides another. Proof: `problem_classes.py number C10` reaches 0 while `review-outcome-watch.jsonl` gets a new row every day.

## What happened

- The scheduled `gates.yml` run was red on each night from 2026-12-17 to 2026-12-23.
- Expected: a red night gets fixed the next day.
- The alert route worked every night. Tickets were filed. No script or agent was able to pick them.

## Surface symptom

Scheduled runs, read from GitHub on 2026-12-23:

| Night | Coverage | Full suite | q-system tests | Separation | prd-os tests |
|---|---|---|---|---|---|
| Dec 17 to 20 | green | green | RED | skipped | skipped |
| Dec 21 to 23 | green | green | green | RED | skipped |

- The q-system red was one test, `test_lean_call.py::test_dor_drafter_call_is_lean`, since PR 1226.
- The separation red was new files each time, after PR 1339 had cleaned the sweep.
- One run was green in every step, prd-os tests included: the hand-started run 50874112629, 2026-12-21, 10:53 AM PT.

Who was told:

- GitHub issue 1234 (opened Dec 16) and issue 1446 (opened Dec 22), with a "Still red" comment per night.
- `fleet-health-daily.py` turned them into ASK-7164 and ASK-7886. Both sat in Backlog with no priority.
- `review-outcome-watch.py` filed ASK-7832 on Dec 21. It sat until a session took it on Dec 23.

## Surface root cause

`linear-worker.sh` `ready()` refuses a ticket with no Definition of Ready, and its queue sorts "No priority" last. ASK-7886 had neither. ASK-7164 got its section later, with "Files: unknown", and stayed behind every ticket that had a priority.

## Structural root cause

### Root cause #1: the ticket named its own watcher as the consumer

type: implicit-contract

`ticket-producers.json` had one row for every fleet-health finding: consumer `fleet-health-daily.py`, action "re-runs the finding's own check daily". That is a re-check. No row, field or test said who changes the code. The gate that asks for a consumer was satisfied by the script that filed the ticket.

### Root cause #2: one red step skipped the steps after it

type: implicit-contract

GitHub stops a job at the first failed step. The q-system red hid the separation red for 4 nights, and one or the other hid the prd-os tests on all 7. ASK-6811 met this and moved one step earlier in the order, which moved the blind spot.

### Root cause #3: the loop that counts red nights went blind

type: capacity

`review-outcome-watch.py` asks GitHub for 42 days of push runs with a limit of 1000. On 2026-12-22 main passed 1000. The loop printed "COULD NOT READ, nothing judged" and wrote no row after 2026-12-21, 6:59 PM PT. This class's live number reads that file, so in 7 days it would have closed on silence.

## Verification

- The same red, with and without a priority. ASK-7164, filed by script on Dec 16 with none: never picked. ASK-7794, filed by hand as Urgent on Dec 21 for the same test: Done the same day. ASK-7808, Urgent, for the sweep: Done the same day.
- Is the whole fix already built? Searched origin/main for `gates-red` and `gates_red`: the filer, the detector and their tests, and no reader that changes code. Control term `heartbeat-red`: present in the same detector file, same shape.
- Read from GitHub on 2026-12-23, `gh api .../actions/runs/<id>/jobs`:

```
51296168856 (Dec 23)  q-system tests success | Skeleton separation failure | prd-os tests skipped | report-red success
50018947092 (Dec 17)  q-system tests failure | Skeleton separation skipped | prd-os tests skipped | report-red success
push runs on main since 2026-11-04, --limit 1000: 1000 rows, oldest 2026-11-22 (truncated)
review-outcome-watch.err.log: COULD NOT READ, nothing judged: gh run list returned 1000 rows = --limit 1000
```

- After the change, `test-fleet-health-daily.py` files the two real issue bodies through the real ticket gate. Each ticket is Urgent, carries the section and names `linear-worker.sh`.
- The GitHub runs that show every step running are in the pull request and in ASK-7886, because they exist only after the push.

## Contributing factors

- Three earlier fixes improved the notice: ASK-2262 (an issue per red run), ASK-3828 (the breaking commit named), ASK-7794 (a count of red nights). None added a fixer.
- The separation sweep ran only at night, so a pull request could break it and merge green. PR 1542 fixes that.
- A failed watcher exits 1 into a log, next to other failing jobs in one bundled ticket.

## The same fault in other watchers

Counted on 2026-12-23 over the 302 open tickets of the team, read-only, ASK-7886 left out. Listed here, not fixed in this change. A first count said 23 tickets. It was wrong: it took tickets in state Duplicate, which is a closed state, as open.

| Producer | Consumer it names | Open | No priority | No Definition of Ready |
|---|---|---|---|---|
| `fleet-health-daily.py` | itself | 21 | 21 | 4 |
| `linear-dor-drafter.py` (run failure) | itself | 1 | 1 | 0 |
| `stall-sweep.py` | itself | 0 | 0 | 0 |
| `chief/ping_gate.py` | `linear-route-decide.py`, retired | 4 | 4 | 4 |

- 3 of 15 producers name the script that files the ticket.
- 5 of 15, all `chief-*`, name `linear-route-decide.py`. Its job was retired on 2026-12-22, so on this machine no schedule runs it.
- 8 open tickets have no priority, no Definition of Ready and a consumer that will not build them: 4 from `fleet-health-daily.py` (`launchd-failing`, `launchd-never-installed`, `heartbeat-red`, `useless-lines`) and 4 from `chief/ping_gate.py`.
- PR 1548 turns ordinary alerts into log rows, which stops most new tickets of this kind. It keeps `fleet-health/gates-red/` as a named exception. Its gate was run on a merge of both changes: a red nightly answers "file", a failing launchd job answers "log".

## Fixes shipped

- Surface fix: ASK-7886 is worked in this change. PR 1542 cleans the five files the sweep names.
- Structural fix:
  - `gates.yml`: each check runs unless setup failed. No step may swallow its failure, so one red still fails the job. `test_gates_workflow.py` holds the exact condition on every check.
  - `fleet-health-daily.py`: a gates-red ticket is filed Urgent, with the step, the files, and the command that proves it.
  - `ticket-producers.json`: `linear-worker.sh` is the named consumer of a gates-red ticket.
  - `review-outcome-watch.py`: reads one week per request, so the 1000-run limit no longer ends the count.

## Action items

- [ ] Merge, start `gates.yml` by hand, and report each step. Owner: Sana, this change. Type: process
- [ ] Merge PR 1542, which makes the separation step green. Owner: the session that holds ASK-7832. Type: code
- [ ] Run `review-outcome-watch.py` after the merge and confirm a new row. Owner: Sana, this change. Type: process

## Lessons

- "Consumer" has to mean the one who changes the code. A script that looks again is a watcher.
- When a red repeats, compare the ticket that got fixed with the one that did not.
- A count that comes from a log needs proof that the log is still being written.
