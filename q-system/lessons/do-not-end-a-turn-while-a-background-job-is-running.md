---
id: do-not-end-a-turn-while-a-background-job-is-running
kind: pattern
title: A Turn Does Not End While A Background Job Is Running
date: 2026-11-07
held_by: q-system/.q-system/tests/test_background_job_stop_gate.py
---

A background job started during a turn is still part of that turn. Ending on the promise that a wake-up alert will arrive leaves the job unobserved: it can finish red, stall, or be killed with no agent present to act on it.

## How to apply

- A Stop hook reads the harness's background task id from the transcript. It blocks when that job has no terminal notification and its output file is still held open by a live process.
- Do not treat the transcript's unmatched task id as the liveness signal by itself. A resumed or compacted session carries dead jobs forward; only the live process check distinguishes them.
- When the hook blocks, wait for the job or do independent work, then act on the job's result before ending the turn.