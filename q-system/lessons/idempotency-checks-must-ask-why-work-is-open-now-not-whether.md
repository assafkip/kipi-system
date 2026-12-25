---
id: idempotency-checks-must-ask-why-work-is-open-now-not-whether
kind: methodology
title: Idempotency Checks Must Ask Why Work Is Open Now, Not Whether It Was Ever Done
date: 2026-12-23
prose_accepted: 2026-12-23 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Problem shape: automation often has an "already done" shortcut. Before redoing work for a task, it checks whether work for that task ever landed (a merge, a deploy, a completed job). If so, it closes the task as verified. This breaks when a task is reopened for a new reason. "Did work ever land for this?" stays true forever after the first completion, so the shortcut keeps closing the task. Meanwhile any new fix that was built for the reopen gets set aside, because the system thinks there is nothing left to do.

How to prevent it:

1. Ask about the current reason, not the history. An idempotency or "already satisfied" check should answer "is the condition that caused this item to be open right now resolved?" It should not answer "was this item ever satisfied?" Treat any reopen, or move back to an open state, that happens after the last completion as voiding that completion as evidence. Compare timestamps: if the last reopen is later than the last completion, the old completion proves nothing.

2. Put the rule in one shared place and use it from every gate. When a guard like this is found missing in one gate, list every path that can close or skip the item: sync jobs, live monitors, batch closers, manual commands. Put the rule in one shared function that all of them call. Fixing only the gate where the bug showed up leaves the same hole open in the others.

3. Make guards both block and undo. A guard that only refuses a bad close does nothing once another path has already closed the item. If the invariant matters, the periodic checker should also detect a wrong closure and reopen the item. It should not log "closed, OK" and move on.

4. Every write needs a reader. If the system parks or sets aside work (rejected edits, stashed builds, quarantined changes) and calls it "kept" or "recoverable", check that something actually reads it back. That could be a restore step, a handoff to the next run, or a report that a person will see. If the only references are a log counter, comments, or message text, the work is effectively lost. Either build the consumer or stop calling it recoverable.

5. Check root-cause follow-through. When a past incident review already named a cause, add a check that the named fix shipped and is reachable at runtime. A mention in comments or metrics does not count. Repeat incidents often come from causes that were found but never wired in.

Quick audit questions: Can this item be reopened? Does each "already done" check look at events after the most recent reopen? Do all closing paths share that check? Can the monitor reverse a bad close? Does every "saved for later" artifact have code that reads it?
