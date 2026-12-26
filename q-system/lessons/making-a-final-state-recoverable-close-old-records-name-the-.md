---
id: making-a-final-state-recoverable-close-old-records-name-the-
kind: methodology
title: Making a Final State Recoverable: Close Old Records, Name the Unit, Write Outcomes Atomically
date: 2026-12-26
prose_accepted: 2026-12-26 auto-distilled from a documented failure, scrub gate cleared, no code holder yet
---

When a change turns a terminal state into a recoverable one (for example, a refusal or failure that can now be retried and later succeed), every record that was written under the old 'final' assumption becomes an open obligation. Such a record used to be written once and never read again. Now something has to close it. Treat the change as a contract change, not a local fix.

1. Inventory the records the old assumption created.
- List every place that writes the 'terminal' marker. Include status rows, alerts, tickets, digests and dashboards.
- For each one, name what closes it now that recovery is possible.
- Fixing the writer stops new inconsistencies. It does nothing for rows already in storage. Plan a closer or a migration for existing records as a separate, explicit task.

2. Name the unit before you key anything.
- Write down the distinct entities involved. For example: a delivery (one item pushed to one recipient), a message (one logical post that may fan out into many deliveries), and an aggregate status row.
- Decide which entity each state belongs to. Success may belong to the individual delivery, while a policy rejection belongs to the message, because the rule judged the content and not each copy.
- Keying a state by the wrong unit causes two kinds of trouble. One rejected message can open one ticket per recipient, reopening a duplicate-alert problem you had already fixed. Messages with zero deliveries can force you to invent fake placeholder rows that can never resolve.

3. Make aggregate rows closable.
- If a status row is keyed by a coarse tuple (actor, job, channel, reason) rather than by item, then 'this item succeeded' cannot tell you whether the row may close.
- Closing it requires knowing every item behind it. Either store the membership explicitly, or key the row by the unit whose outcome actually determines it.

4. Record outcomes atomically.
- If the result of one action is written by several independent steps (perform the action, update memory, update the status row, append to the log), a crash between steps leaves an item with no recorded outcome.
- The next run then has to guess, and it may repeat the action or leave a false open state.
- Write the outcome in one transaction, or write an idempotent intent/outcome record first and derive everything else from it. Make retries safe by checking that record.

5. Test from legacy state and through the readers.
- Do not start tests only from an empty store. Seed the rows the previous code version would have written, then run the new flow.
- After a late success, assert what every downstream reader reports: summary lines, digests, tickets, alerts. A record can say 'not sent' while the recipient already has the message, and only a reader-level test catches that.

6. Watch for review-driven tunnel vision.
- Iterative review rounds tend to fix the specific instance a reviewer pointed at. After each round, re-ask the general question: which other records, units and readers share this assumption?

Checklist for any 'terminal becomes recoverable' change:
- every writer of the old terminal state is listed;
- each record has a named closer, including a backfill for existing rows;
- each state is keyed by the unit it semantically belongs to;
- aggregate rows can determine their own closure;
- the outcome is written atomically or idempotently;
- tests seed legacy rows and assert on every reader.
