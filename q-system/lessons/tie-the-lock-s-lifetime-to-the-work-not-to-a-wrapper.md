---
id: tie-the-lock-s-lifetime-to-the-work-not-to-a-wrapper
kind: methodology
title: Tie the lock's lifetime to the work, not to a wrapper
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Symptom: a concurrency guard (lock, throttle, semaphore) needs several review rounds, and each fix exposes a new failure. This usually means the lock holder and the guarded work are two different processes, and every fix is a hand-built way to keep their lifetimes in sync.

How it goes wrong:
- A shell-trap lock is released by the wrapper's exit handler. If the wrapper is killed, the lock is freed while the child keeps running. Stale-lock takeover logic then adds races.
- A kernel advisory lock held by a wrapper (for example, an fd opened close-on-exec and not inherited) is dropped when the wrapper dies, even though the child is still working.
- Moving the child into a new session or process group so the wrapper can signal it and wait also takes the child out of reach of the caller's group-wide kill. Cleanup handlers may also miss the caller's grace period before SIGKILL.
Each mechanism conflicts with the contract the orchestrator relies on: everything a job starts dies with the job's process group.

Fix the class, not the instance:
1. Have one lifetime. The process doing the work holds the lock. Either let the worker inherit the lock fd (no close-on-exec), or exec into the worker so it becomes the holder. The kernel then releases the lock exactly when the work ends, with no traps, handlers or stale-lock recovery.
2. Never detach children from the caller's process group or session just to manage them. Respect the caller's kill semantics and timeouts.
3. Write down the invariant explicitly, for example: "the lock is held if and only if guarded work is running, under every way the caller can terminate us." Check each proposed fix against the invariant, not against the reviewer's specific reproducer.

Testing:
- Test termination exactly as production does it: a signal to the whole process group, then a hard kill after the real grace period. Also cover a signal to the holder alone, and SIGKILL with no handler run.
- In each case, assert that no orphaned worker survives and that the lock is free only after the work has stopped.
- Make orphan checks wait, with a bound, for any late side effect (for example, a completion marker the orphan would write) before asserting. A check that runs too early passes even on broken code.
- Run each new test against the known-broken earlier version and confirm it fails. A test that cannot fail proves nothing.
- If a reviewer finds a bug by rebuilding the caller's harness by hand, turn that harness into an automated test.
