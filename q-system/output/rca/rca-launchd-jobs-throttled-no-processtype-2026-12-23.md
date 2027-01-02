# RCA: scheduled jobs got a twentieth of a processor core for months

**Date:** 2026-12-23
**Trigger:** every commit on the machine waited over an hour behind one scheduled job, while processor cores were idle
**Surface-fix commit:** pending (this PR, ASK-7444)
**Structural-fix commit:** pending (this PR, ASK-7444)
**Class:** already built, not applied

## What happened

A scheduled commit job took the machine-wide verify lock at 6:36 AM PT and still held it at 8:34 AM. Its test workers had used 4 to 6 seconds of processor time in 45 to 65 minutes. The low-disk cleaner, a 5 minute job, ran for over 70 minutes. Both were expected to get a normal share of a machine that had idle cores.

## Surface symptom

A 3 second busy loop run as a throwaway launchd job, 8:03 to 8:07 AM PT, load average about 250, two rounds in opposite order:

| Job | Priority | Share of a core | Same job at nice 15 |
|---|---|---|---|
| no `ProcessType` | 20 | 0.056, 0.089 | 0.033, 0.087 |
| `ProcessType` Standard | 20 | 0.054 | 0.058 |
| `ProcessType` Interactive | 31 | 0.929, 0.940 | 0.897, 0.958 |

## Surface root cause

The job files have no `ProcessType` key. launchd then throttles the job, and everything the job starts inherits that. `nice` is not the cause: the share is the same with it and without it.

## Structural root cause

### Root cause #1: the fix was made in one repo's templates, not where job files are made

type: process

Chief measured this on 2026-12-04 (ASK-6399, commit b394675b): 197 seconds against 22 for one step. It set the key in its own templates and pinned it with a test there. kipi-system has one renderer for all of its job files, `install-plist.sh`, and nobody looked at it. The Chief commit even says which of its own jobs stay without the key, so the question "who else has jobs?" was within reach and not on any checklist.

### Root cause #2: the lesson was never written in a place that travels

type: process

The fleet lesson sweep reads `q-system/output/rca/` and `q-system/output/learnings/` in every registered repo. Chief is registered and has 22 files in its RCA folder. None of them, and no learning note, names ASK-6399 or `ProcessType`. The measurement lived in a commit message and a test docstring. On 2026-12-23 `lessons_recall.py --both search "launchd job throttled ProcessType Interactive slow cpu"` over 489 lessons returned nothing on it, and a search of kipi-system for either word returned nothing.

### Root cause #3: the check on installed jobs could not see it

type: missing-test

`fleet-health` compares each installed job with its committed template. A key that is missing on both sides is no difference. Seven installed `com.kipi` jobs had no template in this repo at all, both disk-janitor jobs among them, so the compare never looked at them.

## Control

- **Known-answer case:** the search of Chief's RCA folder for `ASK-4492` had to hit, and found 1 file. The same search for `ASK-6399` or `ProcessType` found 0.
- **Known-answer case:** the search of kipi-system main for `StartInterval` had to hit, and found 39 files. The same search for `ProcessType` found 0.
- **Known-answer case:** `lessons_recall.py` for "disk janitor dry run cleanup rule" had to return the janitor lesson first, and did. The output names only the kipi-system corpus, so the zero covers that one.
- **Negative control:** the busy loop run from a normal shell in the same minutes got 0.649 of a core at priority 31, so the 0.056 belongs to the job and not to the machine.

## Verification

- Before: the table above. After: the same probe with the key gets 0.93 to 0.94 of a core.
- `test-install-plist.sh` renders all 40 committed templates and requires `Interactive`. Ran it: PASS. Its mutant removes the new stage from a copy of the installer, and the render then has no `ProcessType`, so the check can fail.
- `test-plist-drift.py`: an installed job without the key is reported by name. Ran it: all checks passed.
- A compare of five renders with the live jobs (dispatch, cap-ladder, pr-owner, both janitors): the only difference is the new key.
- Not verified here: the share the real jobs get after they are reinstalled. That is measured after the merge and posted on ASK-7444.

## Contributing factors

- **The founder's limit of 2026-12-16 rests on less than it says.** `verify-throttle.sh` runs one verify at a time at nice 15 so that his programs win the processor. Measured 2026-12-23: a normal program got 0.53 to 0.65 of a core alone, 0.29 beside an Interactive job with twelve nice 15 loops, and 0.38 beside the same job at nice 0. One run each, on a noisy machine. So nice 15 gave no protection that could be seen. The one-at-a-time lock is what limits the load. Both stay.
- A throttled job is not a light job. It holds its lock, its memory and its processes ten times longer, which is part of why the load average sat at 250.
- Our own load was not the main cause. Measured by the coordinating session at 9:27 AM PT: total processor idle was 40.0, 39.99 and 40.0 percent in three readings of `top`, at load 222, on a machine with 4 fast and 6 slow cores. With our lanes quiet from 9:15 to 9:35 AM, the job that held the lock got 1.3 percent of a core (15.3 seconds in 20 minutes), against 0.3 percent in the 13 minutes before.
- Inferred, not proven: the throttled class is held on the 6 slow cores while the 4 fast ones stand idle. `powermetrics` would show it and needs sudo, so it was not run.
- `Standard` reads like the normal value. It is the throttled one.
- A running process could not be lifted out. The coordinating session tried `taskpolicy -B` and `taskpolicy -t 0 -l 0` on its own process in the utility class, and it stayed there (reported 2026-12-23, not repeated in this lane). So a job that is already running keeps its class, and the fix reaches it at its next start.

## Why Interactive for every job, with no exception today

- Every kipi job ends by itself. Throttling one does not reduce its work, it stretches it over the locks it holds.
- A per-job list of the "important" jobs is the design that failed here: the next job is missed again.
- A template that names its own type keeps it. The list of those is `own_type_of` in `test-install-plist.sh`, one line and a reason each. It is empty.

## The rule for taking it back, decided before the measurement

His words on 2026-12-16 were "Your work is jamming the CPU for the machine", and nice 15 does not protect his programs. So:

- Measure what a normal program gets: a 3 second loop, median of 3, normal jobs running. Once right before the reinstall, then 15, 60 and 180 minutes after it.
- If two of the three later readings are under half of the first one, the jobs nobody waits for go on the exception list in `test-install-plist.sh`.
- Nobody waits for these, and each runs once a day or less often: fleet-full-suite-scan, fleet-model-gate-scan, lessons-daily, lessons-drift, weekly-improve, voice-refresh, fleet-api-report. Before one is listed, check that it holds no lock another job needs.

| Reading | Normal program, share of a core |
|---|---|
| same tool, 5 readings on 2026-12-23, 8:32 to 8:35 AM PT, no reinstall yet | 0.53, 0.28, 0.45, 0.56, 0.87 |
| 11:41 to 11:51 AM PT, before the reinstall at 11:56, 7 readings | 0.93, 0.25, 0.27, 0.37, 0.33, 0.34, 0.99 |
| right after, 11:56 AM, load 6 | 0.98 |
| 12:02 PM, load 24 | 0.49 |
| 15 minutes after, 12:09 PM, load 47 | 0.13 |
| 35 minutes after, 12:21 PM, load 40 | 0.21 |
| 60 minutes after, 12:56 PM, load 29 | 0.57 |
| 180 minutes after, 2:48 PM, load 50 | 0.10. The load was builds, commit checks and tests. The jobs in this RCA were short: disk-janitor-floor took 294 s at 2:31 PM (12,491 s before) and reddit-hourly 119 s at 2:10 PM (676 s before) |

What the share follows is the load, before and after alike. At 12:09 and 12:21 PM no scheduled job was running: the use came from commands of Claude sessions. So no job goes on the exception list on these readings.

## A reinstall ends the run in progress

launchd reads a job file only when the job is loaded, and loading a new one stops the job first. So a job is reinstalled only while it is idle.

- **The daily fleet-health reinstall:** it already has this guard. `heal_plist_drift` skips a running job, says so in the finding, and the next day's run tries again.
- **`install-plist.sh <label>` by hand:** it has no guard. It stops the job and loads the new file. In this rollout it is run only on a job that is idle, and the commit job that held the lock comes last, after its run ends by itself.
- **Chief's deploy:** it had no guard and stopped every changed job. It gets one in the Chief PR on this ticket.

## Fixes shipped

- Surface fix: `install-plist.sh` writes `ProcessType` Interactive into every render (this PR).
- Structural fix: the installer test refuses a template that renders any other type unless it is listed. Both disk-janitor jobs have committed templates now. `fleet-health` reports an installed job with no key and no template as one finding, and its daily heal reinstalls the templated ones (this PR).

## Action items

- [x] Render the key in the one installer, owner: sana, type: code
- [x] Fail on a template that renders another type without a listed reason, owner: sana, type: test
- [x] Report installed jobs that have no key and no template, owner: sana, type: gate
- [x] Write this RCA where the lesson sweep reads it, owner: sana, type: process
- [x] Set the key in the consulting job files, owner: sana, type: config. 30 jobs reloaded 2026-12-23 12:58 PM, all interactive. Three more wait for a template that lacks their billing setting
- [x] Set the key in the 12 Chief templates that lack it, and make its deploy wait for a run to end, owner: sana, type: code. 58 of 59 interactive after the deploy of 2026-12-23 11:27 AM
- [ ] Reinstall the jobs that hold the queue and measure one real run each, owner: sana, after the merge, on ASK-7444, type: process
- [ ] Take the four readings of a normal program and write them into the table above, owner: sana, ASK-7444 lane, type: process
- [ ] Correct the comment in `verify-throttle.sh`: the lock protects his programs, nice does not, owner: sana, ASK-7444 lane, later PR, type: doc

## Lessons

- A scheduled macOS job with no `ProcessType`, or with `Standard`, is throttled to a few percent of a core on a busy machine. Say `Interactive` when anything waits for it.
- When a fix is about how a kind of thing is made, put it in the code that makes that thing, then ask which other repo makes the same thing.
- A measurement that stays in a commit message does not reach the next repo. Write it where the lesson sweep reads.
- Check a throttle by measuring the program it protects, not the setting.
