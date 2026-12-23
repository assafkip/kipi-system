---
id: bind-locks-to-the-lifetime-of-the-process-doing-the-work
kind: pattern
title: Bind locks to the lifetime of the process doing the work
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a learning note, scrub gate cleared, no code holder yet
---

When a job acquires an exclusive resource (a lock file, mutex, slot, or lease), the lock should be held by the same process that performs the work, not by a separate wrapper, watcher, or sibling process. If the two are decoupled, killing one does not reliably kill the other. A timeout may kill the worker while the watcher keeps the lock alive, or kill the watcher and release the lock while the worker keeps running. Either way the lock no longer reflects reality. Later jobs then queue behind a phantom holder, or run concurrently with an orphan, and load piles up until unrelated operations start timing out.

How to apply:
1. Acquire the lock inside the worker process itself, or use a mechanism the OS releases automatically on process exit, such as an advisory file lock on an open descriptor or a lock scoped to a connection or session. Avoid a lock that some other process must remember to clean up.
2. If a wrapper is unavoidable, make the worker and wrapper share fate. Put them in one process group and signal the whole group on timeout. Have the worker exit when its parent dies. Avoid PID-file locks that outlive their owner.
3. On timeout, terminate the work and confirm it has exited before considering the lock released. Never release the lock first.
4. Add regression checks for the failure mode. First, kill the job mid-run and assert the lock is freed and no worker survives. Second, assert that a lock held by a dead or unrelated process is detected rather than waited on forever.
5. Watch for symptoms of the bug: a growing queue of waiting jobs, lock holders whose PIDs do not exist, and orphaned workers after timeouts.

Scope: this matters for work that can be interrupted or killed mid-run. It does not fix contention that comes from a genuinely serialized or exhausted resource, such as low disk space or a single slow device. There the bottleneck is real and needs capacity or scheduling changes, not lock ownership changes.
