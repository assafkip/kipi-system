---
id: a-scheduled-job-must-find-the-program-it-calls
kind: pattern
title: A scheduled job must find the program it calls, or fail loudly
date: 2026-11-07
held_by: q-system/.q-system/scripts/test/test-open-loops-heartbeat-exit.sh
---

A scheduled job runs in a bare environment, not in the shell that tested it.
When the job cannot find the program it calls, the run must be a failure. A
skip that exits 0 looks exactly like a quiet period with no work, so a wrong
path can process zero items for days while every dashboard stays green.

How to apply:

1. Run the job the way the scheduler runs it: same working directory, same
   minimal environment, same user. Confirm the program resolves there.
2. If the program cannot be found, write an explicit failure and exit non-zero.
   Never exit 0 with "nothing to do" when the real reason is "nothing could run".
3. Let the non-zero exit reach the scheduler's failure detector. A failure only
   in a log nobody reads is the same silence with extra text.
4. Keep one positive case beside the negative one: with the program present,
   the job still runs and exits 0, so the failure path cannot be an always-fail.

Limit: this proves the job can start the program in the tested environment. It
does not prove the program found its own inputs or did the right work.
