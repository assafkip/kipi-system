---
id: give-failed-writes-their-own-end-state-and-fix-the-class-of-
kind: methodology
title: Give failed writes their own end state, and fix the class of defect rather than the finding
date: 2026-12-25
prose_accepted: 2026-12-25 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

Context: a background reconciler reads remote state, and sometimes asks the remote system to act, for example re-triggering a job. Reads usually have one clean failure rule: no answer means ask again later. Writes often get ad-hoc handling instead, and that is where silent failures hide.

1. Separate "done" from "gave up".
- A pending record that a write created should end in one of two different states. One is "confirmed done", meaning the remote system shows the effect. The other is "abandoned", which must be visible and must alert.
- Never use the same marker for both.
- A retry counter does not fix a conflated end state. It only moves the silent failure from the first attempt to the Nth.

2. Write down which events may end a pending record. Before changing retry logic, ask what is allowed to close a waiting record, and list those events. A typical list is:
- (a) the remote system confirms the effect
- (b) the remote system authoritatively shows the work is no longer needed, for example the target was superseded
- (c) an explicit, loud escalation
The following are not valid closing events:
- the number of attempts
- the local system's own note that it sent a request
- an ambiguous read

3. Treat ambiguous reads as no answer. An auth error, timeout, or other non-answer is not evidence that the target changed. Route it through the same "no answer, ask again" path that reads use. Do not let it drop a record.

4. Key records per attempt, not per target. If a target can need several write attempts over time, keep one record per attempt or per generation. Otherwise the second attempt never gets tracked, and it can sit unstarted with nothing watching it.

5. Do not let your own bookkeeping end the wait. Close the wait only on remote confirmation. If a write returns an error but actually succeeded, re-check the remote state before sending it again. This prevents duplicate actions.

6. Reroute writes through the same policy layer as reads. If reads go through a wrapper that encodes the refusal and retry policy, a write that calls the raw transport is a red flag. Either use the wrapper, or build an explicit write wrapper with the end states above.

7. Test the right end. Tests should assert the following:
- an unconfirmed write keeps waiting, or escalates loudly
- an ambiguous read keeps the record
- a second attempt gets its own record
- a write that errored but took effect is not re-sent
A test that asserts "after N tries, nothing happens" encodes the defect and will never catch it. Before merging a new test, ask whether it pins correct behavior or just the current behavior.

8. In review loops, answer the class, not the sentence.
- When a reviewer flags a symptom, such as "a failed write is marked done", restate it as the general question, such as "what may end a waiting record?". Then audit every path that can reach that end.
- When two reviewers independently touch the same spot, even if one calls it minor, treat it as a strong signal. Do not decline it as narrow.
- Before declaring a fix complete, write a failing test for each path to the bad end state, then make each test pass.
