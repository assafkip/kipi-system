---
id: never-end-a-run-on-an-action-that-fires-later
kind: pattern
title: Never end a run on an action that fires later
date: 2026-12-16
held_by: q-system/.q-system/scripts/test_memory_lessons_held.py
---

Never end a run with an action conditioned on something that has not happened yet. A background watcher, a monitor or a guarded "merge on green" started by the run dies with the run, so "it is armed and will fire" ends with nothing. Once a merge was reported as guarded; the watcher was gone the moment the task returned, the check went green, and nothing merged.

How to apply:
- Prefer the foreground even when it is slow. A blocking wait that takes minutes beats a watcher that takes zero and dies.
- Before ending, ask: if this process exited now, what re-enters this state? If the answer is nothing, or a watcher you spawned, it is not done.
- A background job is fine to start, but the run cannot end on it unless a durable consumer (a scheduler job, CI, a dispatcher) re-enters the state.
- If it cannot finish in-run, return the exact state, the blocking condition and the named mechanism that picks it up.
- A background command that pipes through `tail -N` keeps only the tail and destroys an earlier failure reason. Redirect the full stream to a file.
