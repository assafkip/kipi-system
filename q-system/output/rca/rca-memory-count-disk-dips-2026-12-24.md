# RCA: Free disk falls by 1 GB within a minute, several times a day

**Date:** 2026-12-24
**Trigger:** free-disk readings under the fleet's 5 GB stop, some lasting under a minute
**Surface-fix commit:** none
**Structural-fix commit:** pending (this PR)

## What happened

The Mac has 16 GB of memory. When it is full, macOS writes memory to swap files of 1 GB each on
the same disk. Free disk then fell from about 6 GB to under the 5 GB stop, and fleet work stopped.
The dispatcher has a check that should start no run without room for its memory.

## Surface symptom

From the sampler's record (`disk_dips.py dips`), 2026-12-24 PT:

- 12:11:40: free 6.8 to 5.7 GB in 86 s, swap files 5.37 to 6.44 GB.
- 12:24:20: free 4.95 GB. This one was files, not swap.

## Surface root cause

`linear-lanes.sh --capacity` read free memory from `memory_pressure`, which said 44% (7.56 GB) at
a moment when 0.51 GB was really free. The number counts memory that programs are using.

## Structural root cause

### Root cause #1

type: implicit-contract

"Free percentage" was taken to mean room for a new program. It means everything that is neither
wired nor compressed. No test compared the number with the machine's own page counters.

### Root cause #2

type: missing-test

Every test handed the script a memory number through a seam. None ran the reading itself on a
recorded full machine, so a reading that is always too high passed.

### Root cause #3

type: capacity

What holds the memory is mostly not the fleet. Measured the same day: the desktop app's sessions
about 6 GB, 3.3 GB of it 53 to 63 tool servers; the browser 4.6 to 5.0 GB. The check can hold back
new runs. It cannot shrink those.

## Verification

- `bash test-linear-lanes.sh`: PASS=14 FAIL=0. With the old script: red, 9/9 where 5/6 is right.
- `bash test-dispatch-capacity-lanes.sh`: 36 passed, 0 failed. Case 19b replays the reading of
  12:15:57: one tick starts 1 run, on the old number 3.
- `pytest test_disk_dips.py`: 16 passed. 12 planted breaks, all red.
- Live, 13:30 PT, same moment: the old script allows 6 more runs, the new one 2.
- Not verified: 24 hours without a reading under 5 GB. The clock started at 12:47 PT.

## Contributing factors

- The disk alarm looks every 5 minutes; the dips lasted 23 to 86 seconds.
- The first count of "90 claude processes" matched any command line with that word. Six were real.
- Reviews ask only for free disk, not for memory.

## Fixes shipped

- Surface fix: none. Room was made the same day by the janitor's own runs (#1644, #1713).
- Structural fix: this PR. The lane count reads free pages, purgeable pages and the file cache
  above the kernel's own minimum. `disk_dips.py` keeps the minute around each dip, and
  `disk_dips.py lowest` fails a day that has a reading under 5 GB or a record with holes.

## Action items

- [ ] Install com.kipi.disk-dips after the merge, then read `disk_dips.py lowest`. owner: sana, process
- [ ] One queue for reviews by free memory, that starts by itself. owner: sana, code
- [ ] Set maintenance.auto=false once for all tests, in capability-gate.py. owner: sana, test

## Lessons

- A resource number needs one test on a recorded full machine, not only a seam.
- A dip shorter than the check's interval does not exist for the check.
